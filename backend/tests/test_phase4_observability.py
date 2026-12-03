"""Phase 4 Test Suite: Live Multi-Agent Observability & Workflow Visibility.

Verifies all 15 observability, audit trace and RBAC requirements:
1. Workflow activity persistence.
2. Inter-agent message visibility.
3. Tool execution traces and duration.
4. Decision and evaluation history (deterministic vs LLM reasoning).
5. Workflow state transitions.
6. Approval event visibility and spend amounts.
7. Observability restart resilience across database sessions.
8. Admin permissions.
9. Manager permissions.
10. Staff restrictions and sensitive supplier data masking.
11. Customer block (403 Forbidden).
12. Sensitive credential and margin data masking.
13. Activity pagination, offset, search, and filtering.
14. API contract and schema validation.
15. Empty and error states (404 and graceful empty lists).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.agents.base import sanitize_data
from app.agents.demand_agent import DemandAgent
from app.agents.operations_agent import OperationsAgent
from app.agents.procurement_agent import ProcurementAgent
from app.database import SessionLocal
from app.models.base import AgentName, POStatus, WorkflowStatus
from app.models.catalog import Product
from app.models.intelligence import AgentActivity, ApprovalRequest, WorkflowExecution
from app.models.procurement import PurchaseOrder, Supplier
from app.models.user import User


# ==============================================================================
# 1. Workflow Activity Persistence
# ==============================================================================
def test_requirement_1_workflow_activity_persistence(client: TestClient, tokens: dict, db: Session):
    """Verify that workflow actions, steps, and events are persisted in DB."""
    admin_headers = tokens["admin"]
    resp = client.post(
        "/api/agents/run",
        headers=admin_headers,
        json={"workflow": "demand_to_procurement", "days_ahead": 1},
    )
    assert resp.status_code == 200, resp.text
    wf_data = resp.json()
    wf_id = wf_data["id"]

    # Verify execution row exists in DB
    exec_row = db.get(WorkflowExecution, wf_id)
    assert exec_row is not None
    assert exec_row.workflow_name == "demand_to_procurement"

    # Verify activities are persisted with matching workflow_id
    activities = (
        db.query(AgentActivity)
        .filter(AgentActivity.workflow_id == wf_id)
        .all()
    )
    assert len(activities) > 0
    event_types = {a.event_type for a in activities}
    assert "task_started" in event_types or "info" in event_types or "summary" in event_types


# ==============================================================================
# 2. Inter-Agent Message Visibility
# ==============================================================================
def test_requirement_2_inter_agent_message_visibility(client: TestClient, tokens: dict, db: Session):
    """Verify GET /agents/workflows/{id}/timeline returns structured inter-agent messages."""
    admin_headers = tokens["admin"]
    # Run supervisory or demand workflow
    resp = client.post(
        "/api/agents/run",
        headers=admin_headers,
        json={"workflow": "supervisory", "goal": "Forecast demand and review supply shortages"},
    )
    assert resp.status_code == 200
    wf_id = resp.json()["id"]

    # Also log an explicit inter-agent message to verify formatting
    demand = DemandAgent(db)
    demand.send_message(
        recipient=AgentName.OPERATIONS.value,
        message_type="task_result",
        summary="Forecast calculated for 3 products",
        workflow_id=wf_id,
        task_id="step_forecast_1",
        input_payload={"horizon": 1},
        output_payload={"predicted_units": 150},
        execution_status="success",
    )
    db.commit()

    timeline_resp = client.get(f"/api/agents/workflows/{wf_id}/timeline", headers=admin_headers)
    assert timeline_resp.status_code == 200
    data = timeline_resp.json()
    assert "timeline" in data
    assert "messages" in data
    assert data["workflow_id"] == wf_id
    messages = data["timeline"]
    assert len(messages) >= 1

    msg = next((m for m in messages if m.get("task_id") == "step_forecast_1"), messages[0])
    assert "sender" in msg
    assert "recipient" in msg
    assert "task_id" in msg
    assert "correlation_id" in msg
    assert "message_type" in msg
    assert "summary" in msg
    assert "execution_status" in msg
    assert "input_payload" in msg
    assert "output_payload" in msg
    assert "timestamp" in msg


# ==============================================================================
# 3. Tool Execution Traces and Duration
# ==============================================================================
def test_requirement_3_tool_execution_traces_and_duration(client: TestClient, tokens: dict, db: Session):
    """Verify GET /agents/workflows/{id}/tools captures duration_ms and sanitized inputs/outputs."""
    admin_headers = tokens["admin"]
    # Create workflow
    execution = WorkflowExecution(
        workflow_name="test_tool_trace_wf",
        trigger="manual",
        status=WorkflowStatus.RUNNING.value,
    )
    db.add(execution)
    db.flush()
    wf_id = execution.id

    # Execute authorized tool through DemandAgent
    admin_user = db.query(User).filter(User.email == "admin@bizpilot.local").first()
    demand = DemandAgent(db)
    result = demand.execute_authorized_tool(
        tool_name="get_sales_summary",
        arguments={"days": 7},
        user=admin_user,
        workflow_id=wf_id,
    )
    assert result is not None
    db.commit()

    tools_resp = client.get(f"/api/agents/workflows/{wf_id}/tools", headers=admin_headers)
    assert tools_resp.status_code == 200
    tools_data = tools_resp.json()
    assert "tools" in tools_data
    tools = tools_data["tools"]
    assert len(tools) >= 1

    tool_trace = tools[0]
    assert tool_trace["tool_name"] == "get_sales_summary"
    assert tool_trace["agent"] == AgentName.DEMAND.value
    assert isinstance(tool_trace["duration_ms"], (int, float))
    assert tool_trace["duration_ms"] >= 0.0
    assert tool_trace["status"] == "success"
    assert "arguments" in tool_trace
    assert tool_trace["arguments"]["days"] == 7
    assert "result_summary" in tool_trace


# ==============================================================================
# 4. Decision and Evaluation History
# ==============================================================================
def test_requirement_4_decision_and_evaluation_history(client: TestClient, tokens: dict, db: Session):
    """Verify GET /agents/workflows/{id}/decisions differentiates deterministic vs LLM reasoning."""
    admin_headers = tokens["admin"]
    execution = WorkflowExecution(
        workflow_name="test_decisions_wf",
        trigger="manual",
        status=WorkflowStatus.RUNNING.value,
        state={
            "evaluation_history": [
                {
                    "step_id": "step_inventory_check",
                    "status": "success",
                    "criteria_met": True,
                    "discovered_constraints": ["Stock depleted below reorder point"],
                    "decision": "proceed",
                    "summary": "Verified inventory levels and flagged required procurement",
                    "recommended_action": "Draft purchase order",
                    "evaluator_mode": "deterministic",
                }
            ]
        },
    )
    db.add(execution)
    db.flush()
    wf_id = execution.id

    # Also log an observation activity
    ops = OperationsAgent(db)
    ops.record_observation(
        summary="Supplier lead time evaluated under deterministic rules",
        evidence={"lead_time_days": 2},
        constraints=["Max delivery window 3 days"],
        workflow_id=wf_id,
        mode="deterministic",
        decision="proceed",
    )
    db.commit()

    dec_resp = client.get(f"/api/agents/workflows/{wf_id}/decisions", headers=admin_headers)
    assert dec_resp.status_code == 200
    data = dec_resp.json()
    assert "decisions" in data
    decisions = data["decisions"]
    assert len(decisions) >= 1

    d = decisions[0]
    assert "step_id" in d
    assert "decision" in d
    assert "criteria_met" in d
    assert isinstance(d["criteria_met"], bool)
    assert "discovered_constraints" in d
    assert isinstance(d["discovered_constraints"], list)
    assert "summary" in d
    assert d["mode"] in ("deterministic", "llm_reasoning")


# ==============================================================================
# 5. Workflow State Transitions
# ==============================================================================
def test_requirement_5_workflow_state_transitions(client: TestClient, tokens: dict, db: Session):
    """Verify state transitions from running to awaiting_approval and then completed."""
    admin_headers = tokens["admin"]
    run_resp = client.post(
        "/api/agents/run",
        headers=admin_headers,
        json={"workflow": "demand_to_procurement", "days_ahead": 1},
    )
    assert run_resp.status_code == 200
    wf_id = run_resp.json()["id"]

    # Verify awaiting approval state
    exec_row = db.get(WorkflowExecution, wf_id)
    assert exec_row.status == WorkflowStatus.AWAITING_APPROVAL.value

    # Resume workflow with approval
    resume_resp = client.post(
        f"/api/agents/workflows/{wf_id}/resume",
        headers=admin_headers,
        json={"approved": True, "comment": "Approved by Operations Manager"},
    )
    assert resume_resp.status_code == 200
    resumed_data = resume_resp.json()
    assert resumed_data["status"] == WorkflowStatus.COMPLETED.value
    assert resumed_data["finished_at"] is not None


# ==============================================================================
# 6. Approval Event Visibility and Spend Amounts
# ==============================================================================
def test_requirement_6_approval_event_visibility_and_spend(client: TestClient, tokens: dict, db: Session):
    """Verify GET /agents/approvals returns pending approvals, spend amounts, and requester."""
    admin_headers = tokens["admin"]
    supplier = db.query(Supplier).first()

    po = PurchaseOrder(
        po_number=f"PO-OBS-{int(datetime.utcnow().timestamp())}",
        supplier_id=supplier.id if supplier else 1,
        total=12500.0,
        status=POStatus.PENDING_APPROVAL.value,
    )
    db.add(po)
    db.flush()

    approval = ApprovalRequest(
        request_type="purchase_order",
        reference_id=po.id,
        title=f"Approval for {po.po_number}",
        summary="Requires authorization for seasonal stock replenishment",
        payload={"po_id": po.id, "total": 12500.0, "supplier": supplier.name if supplier else "Test Supplier"},
        requested_by_agent="Procurement Agent",
    )
    db.add(approval)
    db.commit()

    resp = client.get("/api/agents/approvals", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "approvals" in data
    approvals = data["approvals"]
    matched = next((a for a in approvals if a["id"] == approval.id), None)
    assert matched is not None
    assert matched["request_type"] == "purchase_order"
    assert matched["status"] == "pending"
    assert matched["total_amount"] == 12500.0
    assert matched["requested_by_agent"] == "Procurement Agent"


# ==============================================================================
# 7. Observability Restart Resilience
# ==============================================================================
def test_requirement_7_observability_restart_resilience(client: TestClient, tokens: dict, db: Session):
    """Verify observability endpoints return persisted records after a simulated restart."""
    admin_headers = tokens["admin"]

    # 1. Create and commit workflow with timeline and tool activity
    execution = WorkflowExecution(
        workflow_name="restart_resilience_wf",
        trigger="manual",
        status=WorkflowStatus.AWAITING_APPROVAL.value,
        state={
            "agent_messages": [
                {
                    "sender": AgentName.OPERATIONS.value,
                    "recipient": AgentName.PROCUREMENT.value,
                    "task_id": "step_restart_1",
                    "message_type": "task_delegation",
                    "summary": "Source ingredients from approved suppliers",
                    "execution_status": "success",
                }
            ]
        },
    )
    db.add(execution)
    db.flush()
    wf_id = execution.id

    activity = AgentActivity(
        agent=AgentName.PROCUREMENT.value,
        event_type="tool_execution",
        message="Executed compare_suppliers",
        status="success",
        tool_name="compare_suppliers",
        detail={"duration_ms": 24.5, "arguments": {"ingredient_id": 1}},
        workflow_id=wf_id,
    )
    db.add(activity)
    db.commit()

    # 2. Simulate restart: Close DB session and open fresh session
    db.close()
    fresh_db = SessionLocal()
    try:
        # Check via client endpoints
        t_resp = client.get(f"/api/agents/workflows/{wf_id}/timeline", headers=admin_headers)
        assert t_resp.status_code == 200
        assert len(t_resp.json()["timeline"]) >= 1

        tools_resp = client.get(f"/api/agents/workflows/{wf_id}/tools", headers=admin_headers)
        assert tools_resp.status_code == 200
        assert len(tools_resp.json()["tools"]) >= 1
        assert tools_resp.json()["tools"][0]["tool_name"] == "compare_suppliers"
    finally:
        fresh_db.close()


# ==============================================================================
# 8. Admin Full Permissions
# ==============================================================================
def test_requirement_8_admin_full_observability_permissions(client: TestClient, tokens: dict):
    """Verify admin has unrestricted access to all observability and action endpoints."""
    headers = tokens["admin"]
    assert client.get("/api/agents", headers=headers).status_code == 200
    assert client.get("/api/agents/activity", headers=headers).status_code == 200
    assert client.get("/api/agents/workflows", headers=headers).status_code == 200
    assert client.get("/api/agents/approvals", headers=headers).status_code == 200


# ==============================================================================
# 9. Manager Full Permissions
# ==============================================================================
def test_requirement_9_manager_full_observability_permissions(client: TestClient, tokens: dict):
    """Verify manager has full access to workflows, timeline, tools, decisions, and approvals."""
    headers = tokens["manager"]
    assert client.get("/api/agents", headers=headers).status_code == 200
    assert client.get("/api/agents/activity", headers=headers).status_code == 200
    assert client.get("/api/agents/workflows", headers=headers).status_code == 200
    assert client.get("/api/agents/approvals", headers=headers).status_code == 200


# ==============================================================================
# 10. Staff Restrictions and Data Protection
# ==============================================================================
def test_requirement_10_staff_restrictions_and_data_protection(client: TestClient, tokens: dict, db: Session):
    """Verify staff can view agent status and general feed, but is blocked from executive controls."""
    staff_headers = tokens["staff"]

    # Staff can view agents and general activity
    assert client.get("/api/agents", headers=staff_headers).status_code == 200
    assert client.get("/api/agents/activity", headers=staff_headers).status_code == 200

    # Staff is blocked from workflow endpoints and approvals
    assert client.get("/api/agents/workflows", headers=staff_headers).status_code == 403
    assert client.get("/api/agents/workflows/1/timeline", headers=staff_headers).status_code == 403
    assert client.get("/api/agents/workflows/1/tools", headers=staff_headers).status_code == 403
    assert client.get("/api/agents/workflows/1/decisions", headers=staff_headers).status_code == 403
    assert client.get("/api/agents/approvals", headers=staff_headers).status_code == 403
    assert client.post("/api/agents/run", headers=staff_headers, json={"workflow": "supervisory"}).status_code == 403

    # Sensitive supplier comparison activities are masked/filtered from staff
    supplier_act = AgentActivity(
        agent=AgentName.PROCUREMENT.value,
        event_type="tool_execution",
        message="Supplier price comparison evaluated with wholesale margin",
        status="success",
        tool_name="compare_suppliers",
        detail={"wholesale_margin": 0.28, "unit_cost": 150.0},
    )
    db.add(supplier_act)
    db.commit()

    staff_act_resp = client.get("/api/agents/activity", headers=staff_headers)
    assert staff_act_resp.status_code == 200
    staff_items = staff_act_resp.json()
    assert not any(item.get("tool_name") == "compare_suppliers" for item in staff_items)


# ==============================================================================
# 11. Customer Complete Block (403 Forbidden)
# ==============================================================================
def test_requirement_11_customer_complete_block_403(client: TestClient, tokens: dict):
    """Verify customer role receives 403 Forbidden on all internal agent endpoints."""
    cust_headers = tokens["customer"]

    assert client.get("/api/agents", headers=cust_headers).status_code == 403
    assert client.get("/api/agents/activity", headers=cust_headers).status_code == 403
    assert client.get("/api/agents/workflows", headers=cust_headers).status_code == 403
    assert client.get("/api/agents/workflows/1", headers=cust_headers).status_code == 403
    assert client.get("/api/agents/workflows/1/timeline", headers=cust_headers).status_code == 403
    assert client.get("/api/agents/workflows/1/tools", headers=cust_headers).status_code == 403
    assert client.get("/api/agents/workflows/1/decisions", headers=cust_headers).status_code == 403
    assert client.get("/api/agents/approvals", headers=cust_headers).status_code == 403
    assert client.post("/api/agents/run", headers=cust_headers, json={"workflow": "supervisory"}).status_code == 403
    assert client.post("/api/agents/workflows/1/resume", headers=cust_headers, json={"approved": True}).status_code == 403


# ==============================================================================
# 12. Sensitive Data Masking
# ==============================================================================
def test_requirement_12_sensitive_data_masking(db: Session):
    """Verify sanitize_data masks passwords, secret keys, tokens, and wholesale margins."""
    raw_payload = {
        "user_email": "admin@bizpilot.local",
        "api_key": "sk-live-secret-12345",
        "password": "SuperSecretPassword123",
        "access_token": "jwt-token-abcdef",
        "wholesale_margin": 0.35,
        "nested": {
            "credit_card": "4111222233334444",
            "safe_metric": 42,
        },
    }
    sanitized = sanitize_data(raw_payload)

    assert sanitized["user_email"] == "admin@bizpilot.local"
    assert sanitized["api_key"] == "******"
    assert sanitized["password"] == "******"
    assert sanitized["access_token"] == "******"
    assert sanitized["wholesale_margin"] == "******"
    assert sanitized["nested"]["credit_card"] == "******"
    assert sanitized["nested"]["safe_metric"] == 42


# ==============================================================================
# 13. Activity Pagination, Offset, Search, and Filtering
# ==============================================================================
def test_requirement_13_activity_pagination_and_filtering(client: TestClient, tokens: dict, db: Session):
    """Verify GET /agents/activity supports offset, limit, agent, event_type, and search filters."""
    admin_headers = tokens["admin"]

    # Seed distinct activities
    ts = int(datetime.utcnow().timestamp())
    for i in range(5):
        db.add(
            AgentActivity(
                agent=AgentName.DEMAND.value,
                event_type="goal_analysis",
                message=f"Unique demand analysis benchmark {ts} idx_{i}",
                status="success",
            )
        )
    for i in range(3):
        db.add(
            AgentActivity(
                agent=AgentName.CUSTOMER.value,
                event_type="observation",
                message=f"Customer enquiry observation {ts} idx_{i}",
                status="success",
            )
        )
    db.commit()

    # 1. Limit
    limit_resp = client.get("/api/agents/activity?limit=2", headers=admin_headers)
    assert limit_resp.status_code == 200
    assert len(limit_resp.json()) == 2

    # 2. Agent filter
    agent_resp = client.get(f"/api/agents/activity?agent={AgentName.CUSTOMER.value}&limit=20", headers=admin_headers)
    assert agent_resp.status_code == 200
    assert all(a["agent"] == AgentName.CUSTOMER.value for a in agent_resp.json())

    # 3. Event type filter
    type_resp = client.get("/api/agents/activity?event_type=goal_analysis&limit=20", headers=admin_headers)
    assert type_resp.status_code == 200
    assert all(a["event_type"] == "goal_analysis" for a in type_resp.json())

    # 4. Search query
    search_resp = client.get(f"/api/agents/activity?search=benchmark%20{ts}&limit=20", headers=admin_headers)
    assert search_resp.status_code == 200
    assert len(search_resp.json()) == 5


# ==============================================================================
# 14. API Contract and Schema Validation
# ==============================================================================
def test_requirement_14_api_contracts_and_schema_validation(client: TestClient, tokens: dict, db: Session):
    """Verify contract response shapes for all Phase 4 endpoints."""
    admin_headers = tokens["admin"]

    # Create dummy execution
    exec_row = WorkflowExecution(
        workflow_name="contract_check_wf",
        trigger="manual",
        status=WorkflowStatus.COMPLETED.value,
    )
    db.add(exec_row)
    db.commit()

    # /timeline contract
    t_resp = client.get(f"/api/agents/workflows/{exec_row.id}/timeline", headers=admin_headers)
    assert t_resp.status_code == 200
    t_json = t_resp.json()
    assert isinstance(t_json["workflow_id"], int)
    assert isinstance(t_json["timeline"], list)

    # /tools contract
    tools_resp = client.get(f"/api/agents/workflows/{exec_row.id}/tools", headers=admin_headers)
    assert tools_resp.status_code == 200
    tools_json = tools_resp.json()
    assert isinstance(tools_json["workflow_id"], int)
    assert isinstance(tools_json["tools"], list)

    # /decisions contract
    dec_resp = client.get(f"/api/agents/workflows/{exec_row.id}/decisions", headers=admin_headers)
    assert dec_resp.status_code == 200
    dec_json = dec_resp.json()
    assert isinstance(dec_json["workflow_id"], int)
    assert isinstance(dec_json["decisions"], list)

    # /approvals contract
    app_resp = client.get("/api/agents/approvals", headers=admin_headers)
    assert app_resp.status_code == 200
    app_json = app_resp.json()
    assert isinstance(app_json["approvals"], list)


# ==============================================================================
# 15. Empty and Error States
# ==============================================================================
def test_requirement_15_empty_and_error_states(client: TestClient, tokens: dict, db: Session):
    """Verify 404 for missing workflows and graceful empty responses for fresh workflows."""
    admin_headers = tokens["admin"]

    # 404 for non-existent workflow
    assert client.get("/api/agents/workflows/999999/timeline", headers=admin_headers).status_code == 404
    assert client.get("/api/agents/workflows/999999/tools", headers=admin_headers).status_code == 404
    assert client.get("/api/agents/workflows/999999/decisions", headers=admin_headers).status_code == 404

    # Graceful empty lists for empty workflow
    empty_wf = WorkflowExecution(
        workflow_name="empty_wf",
        trigger="manual",
        status=WorkflowStatus.RUNNING.value,
        state={},
    )
    db.add(empty_wf)
    db.commit()

    t_resp = client.get(f"/api/agents/workflows/{empty_wf.id}/timeline", headers=admin_headers)
    assert t_resp.status_code == 200
    assert t_resp.json()["timeline"] == []

    tools_resp = client.get(f"/api/agents/workflows/{empty_wf.id}/tools", headers=admin_headers)
    assert tools_resp.status_code == 200
    assert tools_resp.json()["tools"] == []

    dec_resp = client.get(f"/api/agents/workflows/{empty_wf.id}/decisions", headers=admin_headers)
    assert dec_resp.status_code == 200
    assert dec_resp.json()["decisions"] == []
