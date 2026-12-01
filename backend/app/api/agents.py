"""Agent Activity Center endpoints and workflow execution."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.agents import WORKFLOWS, WorkflowError
from app.agents.operations_agent import OperationsAgent
from app.database import get_db
from app.models.base import AgentName
from app.models.intelligence import AgentActivity, WorkflowExecution
from app.models.user import User
from app.schemas.ai import ActivityOut, WorkflowOut, WorkflowRunRequest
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
def list_agents(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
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
    return {"agents": result, "generated_at": now.isoformat()}


@router.get("/activity", response_model=list[ActivityOut])
def list_activity(
    agent: Optional[str] = None,
    workflow_id: Optional[int] = None,
    limit: int = Query(default=60, ge=1, le=300),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    query = db.query(AgentActivity)
    if agent:
        query = query.filter(AgentActivity.agent == agent)
    if workflow_id:
        query = query.filter(AgentActivity.workflow_id == workflow_id)
    return query.order_by(AgentActivity.created_at.desc()).limit(limit).all()


@router.get("/workflows")
def list_workflows(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    rows = db.query(WorkflowExecution).order_by(WorkflowExecution.started_at.desc()).limit(limit).all()
    return {
        "definitions": WORKFLOWS,
        "executions": [serialize_workflow(row) for row in rows],
    }


@router.get("/workflows/{workflow_id}", response_model=WorkflowOut)
def get_workflow(workflow_id: int, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    execution = db.get(WorkflowExecution, workflow_id)
    if execution is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return serialize_workflow(execution)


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
        )
    except WorkflowError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return serialize_workflow(execution)


@router.post("/briefing")
def daily_briefing(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    agent = OperationsAgent(db)
    return agent.daily_briefing()
