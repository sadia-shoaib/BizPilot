"""Agent Activity Center endpoints and workflow execution."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.agents import WORKFLOWS, WorkflowError
from app.agents.base import sanitize_data
from app.agents.operations_agent import OperationsAgent
from app.config import settings
from app.database import get_db
from app.models.base import AgentName
from app.models.intelligence import AgentActivity, ApprovalRequest, WorkflowExecution
from app.models.user import User
from app.schemas.ai import ActivityOut, WorkflowOut, WorkflowResumeRequest, WorkflowRunRequest
from app.security import get_current_user, require_roles

router = APIRouter(prefix="/agents", tags=["Agents"])

AGENT_META = [
    {
        "name": AgentName.DEMAND.value,
        "slug": "demand",
        "purpose": "Forecasts demand, explains patterns and recommends preparation quantities.",
        "tools": ["get_demand_forecast", "get_product_sales", "get_sales_summary"],
    },
    {
        "name": AgentName.INVENTORY.value,
        "slug": "inventory",
        "purpose": "Monitors stock, expiry risk and ingredient consumption.",
        "tools": ["get_inventory_status", "get_expiring_ingredients", "check_availability"],
    },
    {
        "name": AgentName.PROCUREMENT.value,
        "slug": "procurement",
        "purpose": "Compares suppliers, optimises cost and drafts purchase orders for approval.",
        "tools": ["compare_suppliers", "create_purchase_order", "get_pending_purchases"],
    },
    {
        "name": AgentName.CUSTOMER.value,
        "slug": "customer",
        "purpose": "Answers menu and order questions and accepts customer orders with live stock checks.",
        "tools": ["get_menu", "check_availability", "place_order", "get_order_status"],
    },
    {
        "name": AgentName.OPERATIONS.value,
        "slug": "operations",
        "purpose": "Coordinates agents, prioritises problems and produces operational summaries.",
        "tools": ["get_financials", "get_recommendations", "create_purchase_order"],
    },
]


def serialize_workflow(execution: WorkflowExecution) -> dict:
    return {
        "id": execution.id,
        "workflow_name": execution.workflow_name,
        "trigger": execution.trigger,
        "status": execution.status,
        "started_at": execution.started_at,
        "finished_at": execution.finished_at,
        "state": execution.state or {},
        "error": execution.error,
    }


@router.get("")
def list_agents(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager", "staff")),
):
    activities = (
        db.query(AgentActivity).order_by(AgentActivity.created_at.desc()).limit(400).all()
    )
    counts = dict(
        db.query(AgentActivity.agent, func.count(AgentActivity.id)).group_by(AgentActivity.agent).all()
    )
    now = datetime.utcnow()
    result = []
    for meta in AGENT_META:
        agent_activities = [a for a in activities if a.agent == meta["name"]]
        latest = agent_activities[0] if agent_activities else None
        busy = (
            latest is not None
            and latest.event_type == "task_started"
            and (now - latest.created_at) < timedelta(minutes=10)
        )
        result.append(
            {
                **meta,
                "status": "working" if busy else "online",
                "current_task": latest.message if latest else None,
                "last_activity": latest.created_at if latest else None,
                "tasks_completed": counts.get(meta["name"], 0),
                "recent_activities": [
                    {
                        "id": a.id,
                        "event_type": a.event_type,
                        "message": a.message,
                        "status": a.status,
                        "tool_name": a.tool_name,
                        "created_at": a.created_at.isoformat(),
                    }
                    for a in agent_activities[:4]
                ],
            }
        )
    return {
        "agents": result,
        "ai_provider": settings.effective_llm_provider,
        "ai_model": settings.active_llm_model,
        "ai_mode": "deterministic" if settings.demo_mode else "llm_reasoning",
        "generated_at": now.isoformat(),
    }


@router.get("/activity", response_model=list[ActivityOut])
def list_activity(
    agent: Optional[str] = None,
    workflow_id: Optional[int] = None,
    event_type: Optional[str] = None,
    search: Optional[str] = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=60, ge=1, le=300),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager", "staff")),
):
    query = db.query(AgentActivity)
    if agent:
        query = query.filter(AgentActivity.agent == agent)
    if workflow_id:
        query = query.filter(AgentActivity.workflow_id == workflow_id)
    if event_type:
        query = query.filter(AgentActivity.event_type == event_type)
    if search:
        query = query.filter(AgentActivity.message.ilike(f"%{search}%"))

    is_staff = getattr(current_user, "role_name", None) == "staff"
    if is_staff:
        # Hide sensitive wholesale supplier comparison tools from staff
        query = query.filter(AgentActivity.tool_name != "compare_suppliers")

    activities = query.order_by(AgentActivity.created_at.desc()).offset(offset).limit(limit).all()

    if is_staff:
        sanitized_activities = []
        for act in activities:
            clean_detail = sanitize_data(act.detail) if act.detail else None
            sanitized_activities.append(
                ActivityOut(
                    id=act.id,
                    agent=act.agent,
                    event_type=act.event_type,
                    message=act.message,
                    status=act.status,
                    tool_name=act.tool_name,
                    detail=clean_detail,
                    workflow_id=act.workflow_id,
                    created_at=act.created_at,
                )
            )
        return sanitized_activities

    return activities


@router.get("/workflows")
def list_workflows(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    rows = db.query(WorkflowExecution).order_by(WorkflowExecution.started_at.desc()).limit(limit).all()
    return {
        "definitions": WORKFLOWS,
        "executions": [serialize_workflow(row) for row in rows],
    }


@router.get("/workflows/{workflow_id}", response_model=WorkflowOut)
def get_workflow(
    workflow_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    execution = db.get(WorkflowExecution, workflow_id)
    if execution is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return serialize_workflow(execution)


@router.get("/workflows/{workflow_id}/timeline")
def get_workflow_timeline(
    workflow_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    execution = db.get(WorkflowExecution, workflow_id)
    if execution is None:
        raise HTTPException(status_code=404, detail="Workflow not found")

    messages: list[dict] = []
    seen_signatures = set()

    state = execution.state or {}
    for m in state.get("agent_messages", []):
        sig = (m.get("sender"), m.get("recipient"), m.get("task_id"), m.get("summary"))
        seen_signatures.add(sig)
        messages.append({
            "sender": m.get("sender", "Agent"),
            "recipient": m.get("recipient", "Operations Manager Agent"),
            "task_id": m.get("task_id"),
            "correlation_id": m.get("correlation_id") or m.get("workflow_id") or workflow_id,
            "message_type": m.get("message_type", "agent_message"),
            "summary": m.get("summary", ""),
            "execution_status": m.get("execution_status", "success"),
            "input_payload": sanitize_data(m.get("input_payload") or {}),
            "output_payload": sanitize_data(m.get("output_payload") or {}),
            "timestamp": m.get("timestamp") or (execution.started_at.isoformat() if execution.started_at else datetime.utcnow().isoformat()),
        })

    acts = (
        db.query(AgentActivity)
        .filter(
            AgentActivity.workflow_id == workflow_id,
            AgentActivity.event_type.in_(["agent_message", "task_delegation", "task_result", "constraint_alert"]),
        )
        .order_by(AgentActivity.created_at.asc())
        .all()
    )
    for act in acts:
        detail = act.detail or {}
        sig = (act.agent, detail.get("recipient"), detail.get("task_id"), act.message)
        if sig not in seen_signatures:
            seen_signatures.add(sig)
            messages.append({
                "sender": act.agent,
                "recipient": detail.get("recipient", "Operations Manager Agent"),
                "task_id": detail.get("task_id"),
                "correlation_id": workflow_id,
                "message_type": detail.get("message_type", act.event_type),
                "summary": act.message,
                "execution_status": detail.get("execution_status", act.status),
                "input_payload": sanitize_data(detail.get("input_payload") or {}),
                "output_payload": sanitize_data(detail.get("output_payload") or {}),
                "timestamp": act.created_at.isoformat(),
            })

    return {
        "workflow_id": workflow_id,
        "workflow_name": execution.workflow_name,
        "status": execution.status,
        "timeline": messages,
        "messages": messages,
    }


@router.get("/workflows/{workflow_id}/tools")
def get_workflow_tools(
    workflow_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    execution = db.get(WorkflowExecution, workflow_id)
    if execution is None:
        raise HTTPException(status_code=404, detail="Workflow not found")

    tool_activities = (
        db.query(AgentActivity)
        .filter(AgentActivity.workflow_id == workflow_id, AgentActivity.event_type == "tool_execution")
        .order_by(AgentActivity.created_at.asc())
        .all()
    )

    tools = []
    for act in tool_activities:
        detail = act.detail or {}
        tools.append({
            "id": act.id,
            "agent": act.agent,
            "tool_name": act.tool_name or detail.get("tool_name", "tool"),
            "duration_ms": detail.get("duration_ms", 0.0),
            "status": act.status or detail.get("status", "success"),
            "arguments": sanitize_data(detail.get("arguments") or {}),
            "result_summary": detail.get("result_summary") or detail.get("error", ""),
            "timestamp": act.created_at.isoformat(),
        })

    return {
        "workflow_id": workflow_id,
        "tools": tools,
    }


def _serialize_llm_activity(act: AgentActivity) -> dict:
    detail = act.detail or {}
    tokens = detail.get("tokens") or {}
    return {
        "id": act.id,
        "agent": act.agent,
        "workflow_id": act.workflow_id,
        "provider": detail.get("provider", settings.effective_llm_provider),
        "model": detail.get("model", settings.active_llm_model),
        "duration_ms": detail.get("duration_ms", 0.0),
        "prompt_tokens": detail.get("prompt_tokens", tokens.get("prompt_tokens", 0)),
        "completion_tokens": detail.get("completion_tokens", tokens.get("completion_tokens", 0)),
        "total_tokens": detail.get("total_tokens", tokens.get("total_tokens", 0)),
        "tool_calls": detail.get("tool_calls", []),
        "status": act.status or detail.get("status", "success"),
        "mode": detail.get("mode", "llm_reasoning"),
        "message": act.message,
        "error": detail.get("error"),
        "timestamp": act.created_at.isoformat(),
    }


@router.get("/llm-executions")
def list_llm_executions(
    agent: Optional[str] = None,
    workflow_id: Optional[int] = None,
    limit: int = Query(default=40, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager", "staff")),
):
    """Return recent LLM execution traces with provider, model, token usage, duration, and mode."""
    query = db.query(AgentActivity).filter(AgentActivity.event_type == "llm_reasoning")
    if agent:
        query = query.filter(AgentActivity.agent == agent)
    if workflow_id is not None:
        query = query.filter(AgentActivity.workflow_id == workflow_id)
    rows = query.order_by(AgentActivity.created_at.desc()).limit(limit).all()
    executions = [_serialize_llm_activity(r) for r in rows]
    return {
        "active_provider": settings.effective_llm_provider,
        "active_model": settings.active_llm_model,
        "ai_mode": "deterministic" if settings.demo_mode else "llm_reasoning",
        "executions": executions,
    }


@router.get("/workflows/{workflow_id}/llm")
def get_workflow_llm_executions(
    workflow_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    """Return LLM reasoning telemetry for a specific workflow execution."""
    execution = db.get(WorkflowExecution, workflow_id)
    if execution is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    rows = (
        db.query(AgentActivity)
        .filter(AgentActivity.workflow_id == workflow_id, AgentActivity.event_type == "llm_reasoning")
        .order_by(AgentActivity.created_at.asc())
        .all()
    )
    executions = [_serialize_llm_activity(r) for r in rows]
    total_tokens = sum(e["total_tokens"] for e in executions)
    total_duration = round(sum(e["duration_ms"] for e in executions), 2)
    return {
        "workflow_id": workflow_id,
        "total_tokens": total_tokens,
        "total_duration_ms": total_duration,
        "llm_calls": executions,
    }


@router.get("/workflows/{workflow_id}/decisions")
def get_workflow_decisions(
    workflow_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    execution = db.get(WorkflowExecution, workflow_id)
    if execution is None:
        raise HTTPException(status_code=404, detail="Workflow not found")

    decisions: list[dict] = []
    seen = set()

    state = execution.state or {}
    for ev in state.get("evaluation_history", []):
        step_id = ev.get("step_id", "step")
        sig = (step_id, ev.get("decision"), ev.get("summary"))
        seen.add(sig)
        decisions.append({
            "step_id": step_id,
            "decision": ev.get("decision", "proceed"),
            "status": ev.get("status", "success"),
            "criteria_met": ev.get("criteria_met", True),
            "discovered_constraints": ev.get("discovered_constraints", []),
            "summary": ev.get("summary", ""),
            "recommended_action": ev.get("recommended_action"),
            "mode": ev.get("evaluator_mode", "deterministic"),
            "timestamp": ev.get("timestamp") or (execution.started_at.isoformat() if execution.started_at else datetime.utcnow().isoformat()),
        })

    acts = (
        db.query(AgentActivity)
        .filter(
            AgentActivity.workflow_id == workflow_id,
            AgentActivity.event_type.in_(["evaluation", "observation", "goal_analysis", "replanning"]),
        )
        .order_by(AgentActivity.created_at.asc())
        .all()
    )
    for act in acts:
        detail = act.detail or {}
        sig = (detail.get("step_id", act.event_type), detail.get("decision", "proceed"), act.message)
        if sig not in seen:
            seen.add(sig)
            decisions.append({
                "step_id": detail.get("step_id", act.event_type),
                "decision": detail.get("decision", "proceed"),
                "status": act.status,
                "criteria_met": detail.get("criteria_met", True),
                "discovered_constraints": detail.get("constraints", detail.get("discovered_constraints", [])),
                "summary": act.message,
                "recommended_action": detail.get("recommended_action"),
                "mode": detail.get("mode", detail.get("evaluator_mode", "deterministic")),
                "timestamp": act.created_at.isoformat(),
            })

    return {
        "workflow_id": workflow_id,
        "decisions": decisions,
    }


@router.get("/approvals")
def list_approvals(
    status: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    query = db.query(ApprovalRequest)
    if status:
        query = query.filter(ApprovalRequest.status == status)
    rows = query.order_by(ApprovalRequest.created_at.desc()).limit(limit).all()

    # Look up awaiting workflows to link approval requests directly to workflow executions
    awaiting_workflows = (
        db.query(WorkflowExecution)
        .filter(WorkflowExecution.status == "awaiting_approval")
        .all()
    )
    po_to_wf: dict[int, int] = {}
    app_to_wf: dict[int, int] = {}
    for wf in awaiting_workflows:
        wf_state = wf.state or {}
        for req in wf_state.get("approval_requests", []):
            if isinstance(req, dict):
                if req.get("approval_id"):
                    app_to_wf[req["approval_id"]] = wf.id
                if req.get("reference_id"):
                    po_to_wf[req["reference_id"]] = wf.id
        for po in wf_state.get("purchase_orders", []):
            if isinstance(po, dict) and po.get("id"):
                po_to_wf[po["id"]] = wf.id

    approvals = []
    for r in rows:
        payload = r.payload or {}
        total = float(payload.get("total") or payload.get("estimated_cost") or payload.get("amount") or 0.0)
        wf_id = payload.get("workflow_id") or app_to_wf.get(r.id) or po_to_wf.get(r.reference_id)
        approvals.append({
            "id": r.id,
            "request_type": r.request_type,
            "reference_id": r.reference_id,
            "title": r.title,
            "summary": r.summary,
            "status": r.status,
            "payload": payload,
            "total_amount": total,
            "workflow_id": wf_id,
            "requested_by_agent": r.requested_by_agent,
            "reviewed_by": r.reviewed_by,
            "review_comment": r.review_comment,
            "created_at": r.created_at.isoformat(),
            "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
        })
    return {"approvals": approvals}


@router.post("/run", response_model=WorkflowOut)
def run_workflow_endpoint(
    payload: WorkflowRunRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    from app.agents.workflows import run_workflow

    try:
        execution = run_workflow(
            db,
            workflow=payload.workflow,
            user=user,
            trigger="manual",
            days_ahead=payload.days_ahead,
            product_ids=payload.product_ids,
            items=payload.items,
            goal=payload.goal,
            idempotency_key=payload.idempotency_key,
        )
    except WorkflowError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return serialize_workflow(execution)


@router.post("/workflows/{workflow_id}/resume", response_model=WorkflowOut)
def resume_workflow_endpoint(
    workflow_id: int,
    payload: WorkflowResumeRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    from app.agents.workflows import resume_workflow_after_approval

    execution = db.get(WorkflowExecution, workflow_id)
    if execution is None:
        raise HTTPException(status_code=404, detail="Workflow not found")

    try:
        resumed = resume_workflow_after_approval(
            db,
            execution_id=workflow_id,
            approved=payload.approved,
            decision=payload.decision,
            user=user,
            comment=payload.comment or "",
            notes=payload.notes or "",
        )
    except WorkflowError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return serialize_workflow(resumed)


@router.post("/briefing")
def daily_briefing(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    agent = OperationsAgent(db)
    return agent.daily_briefing()
