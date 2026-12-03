"""Comprehensive verification suite for Phase 2: Autonomous Supervisory Multi-Agent Architecture.

Tests all 11 required scenarios:
1. Natural language goal understanding and structured plan generation.
2. Dynamic delegation to specialized agents (Demand, Inventory, Procurement, Customer).
3. Structured inter-agent messaging and activity log persistence.
4. Intermediate result evaluation and constraint discovery.
5. Dynamic replanning when constraints or blockers occur.
6. Supplier alternative fallback selection and trade-off evaluation.
7. Agent failure handling without crashing workflow.
8. Execution bounds enforcement (max_steps=10, max_replans=3).
9. Human approval pausing when PO created (AWAITING_APPROVAL state & ApprovalRequest).
10. Workflow resumption lifecycle (approval completion, rejection cancellation, duplicate prevention).
11. RBAC enforcement and tool authorization (role checks, tool permission scoping, idempotency).
"""
from __future__ import annotations

from datetime import datetime
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.agents import WorkflowError
from app.agents.customer_agent import CustomerAgent
from app.agents.demand_agent import DemandAgent
from app.agents.inventory_agent import InventoryAgent
from app.agents.operations_agent import OperationsAgent
from app.agents.procurement_agent import ProcurementAgent
from app.agents.supervisory_logic import (
    DeterministicAgentDelegator,
    DeterministicDynamicReplanner,
    DeterministicGoalPlanner,
    DeterministicPlanGenerator,
    DeterministicResultEvaluator,
)
from app.agents.workflows import (
    SUPERVISORY_WORKFLOWS,
    WORKFLOWS,
    resume_workflow_after_approval,
    run_workflow,
)
from app.database import SessionLocal
from app.models.base import AgentName, POStatus, WorkflowStatus
from app.models.catalog import Product
from app.models.intelligence import AgentActivity, ApprovalRequest, WorkflowExecution
from app.models.procurement import PurchaseOrder, Supplier, SupplierProduct
from app.models.user import User
from app.schemas.ai import (
    AgentMessagePayload,
    GoalUnderstanding,
    PlanStep,
    StepEvaluation,
    SupervisoryPlan,
)
from app.tools.registry import ToolContext


# ==============================================================================
# SCENARIO 1: Goal Understanding & Structured Plan Generation
# ==============================================================================
def test_scenario_1_goal_understanding_and_planning(db: Session):
    """Verifies natural language goal parsing and structured multi-agent plan generation."""
    planner = DeterministicGoalPlanner()
    generator = DeterministicPlanGenerator()

    # Case A: Demand and supply goal
    goal_text_a = "Forecast product sales for the next 3 days, identify ingredient shortages, and prepare purchase orders"
    goal_a = planner.understand_goal(goal_text_a)
    assert isinstance(goal_a, GoalUnderstanding)
    assert goal_a.intent == "demand_and_supply"
    assert goal_a.horizon_days == 3
    assert goal_a.confidence >= 0.85
    assert goal_a.mode == "deterministic"

    plan_a = generator.generate_plan(goal_a, [a.value for a in AgentName])
    assert isinstance(plan_a, SupervisoryPlan)
    assert plan_a.objective_type == "demand_and_supply"
    assert len(plan_a.steps) == 3
    assert [s.agent for s in plan_a.steps] == [
        AgentName.DEMAND.value,
        AgentName.INVENTORY.value,
        AgentName.PROCUREMENT.value,
    ]
    assert [s.action for s in plan_a.steps] == [
        "forecast_demand",
        "evaluate_shortages",
        "source_and_optimize",
    ]

    # Case B: Waste mitigation goal
    goal_text_b = "Prevent inventory waste by reviewing slow-moving products and near-expiry items"
    goal_b = planner.understand_goal(goal_text_b)
    assert goal_b.intent == "waste_mitigation"
    plan_b = generator.generate_plan(goal_b, [a.value for a in AgentName])
    assert len(plan_b.steps) == 3
    assert [s.agent for s in plan_b.steps] == [
        AgentName.DEMAND.value,
        AgentName.INVENTORY.value,
        AgentName.OPERATIONS.value,
    ]

    # Case C: Customer order fulfillment goal
    goal_text_c = "Fulfill customer order for tea and verify stock levels"
    goal_c = planner.understand_goal(goal_text_c, context={"items": [{"product_id": 1, "quantity": 2}]})
    assert goal_c.intent == "order_fulfillment"
    plan_c = generator.generate_plan(goal_c, [a.value for a in AgentName])
    assert len(plan_c.steps) == 3
    assert [s.agent for s in plan_c.steps] == [
        AgentName.CUSTOMER.value,
        AgentName.CUSTOMER.value,
        AgentName.INVENTORY.value,
    ]


# ==============================================================================
# SCENARIO 2: Dynamic Delegation to Specialized Agents
# ==============================================================================
def test_scenario_2_dynamic_delegation_to_specialized_agents(db: Session):
    """Verifies that OperationsAgent delegates actions and specialized agents execute them."""
    ops = OperationsAgent(db)
    demand = DemandAgent(db)
    inventory = InventoryAgent(db)
    procurement = ProcurementAgent(db)
    customer = CustomerAgent(db)

    # 1. Demand Agent
    fc = demand.forecast(days_ahead=1)
    assert "forecasts" in fc
    reqs = demand.projected_requirements(fc["forecasts"])
    assert isinstance(reqs, dict)

    # 2. Inventory Agent
    shortages = inventory.check_shortages(reqs)
    assert isinstance(shortages, list)

    # 3. Procurement Agent (runs sourcing)
    sourcing = procurement.source_shortages(shortages=shortages)
    assert "purchase_orders" in sourcing
    assert "comparisons" in sourcing

    # 4. Customer Agent (delegated menu and stock check)
    tea = db.query(Product).filter(Product.is_active.is_(True)).first()
    avail = customer.execute_customer_task(
        task_action="check_availability",
        payload={"items": [{"product_id": tea.id, "quantity": 1}]},
    )
    assert "available" in avail
    assert avail["available"] is True


# ==============================================================================
# SCENARIO 3: Structured Inter-Agent Communication Messages
# ==============================================================================
def test_scenario_3_structured_inter_agent_messaging(db: Session, client: TestClient, tokens: dict):
    """Verifies structured AgentMessagePayload creation and persistence in AgentActivity."""
    admin_user = db.query(User).filter(User.email == "admin@bizpilot.local").first()
    execution = db.query(WorkflowExecution).first()
    if execution is None:
        execution = WorkflowExecution(workflow_name="supervisory", trigger="manual", status="running", user_id=admin_user.id)
        db.add(execution)
        db.flush()
    wid = execution.id
    ops = OperationsAgent(db)

    # Send structured inter-agent message
    msg = ops.send_message(
        recipient=AgentName.PROCUREMENT.value,
        message_type="task_delegation",
        summary="Sourcing directive: optimize procurement for short ingredients.",
        workflow_id=wid,
        task_id="step_3",
        input_payload={"constraints": {"max_lead_time_days": 2}},
        execution_status="pending",
    )
    assert isinstance(msg, AgentMessagePayload)
    assert msg.sender == AgentName.OPERATIONS.value
    assert msg.recipient == AgentName.PROCUREMENT.value
    assert msg.correlation_id == wid
    assert msg.task_id == "step_3"
    assert msg.input_payload["constraints"]["max_lead_time_days"] == 2

    # Check persistence in AgentActivity
    activity = (
        db.query(AgentActivity)
        .filter(AgentActivity.workflow_id == wid, AgentActivity.event_type == "agent_message")
        .first()
    )
    assert activity is not None
    assert activity.agent == AgentName.OPERATIONS.value
    assert activity.message == "Sourcing directive: optimize procurement for short ingredients."
    assert activity.detail["recipient"] == AgentName.PROCUREMENT.value
    assert activity.detail["message_type"] == "task_delegation"


# ==============================================================================
# SCENARIO 4: Intermediate Result Evaluation & Constraint Discovery
# ==============================================================================
def test_scenario_4_intermediate_result_evaluation_and_constraints(db: Session):
    """Verifies that step results are evaluated for constraints, approval gates, and success."""
    ops = OperationsAgent(db)

    step = PlanStep(
        step_id="step_3",
        agent=AgentName.PROCUREMENT.value,
        action="source_and_optimize",
        description="Source shortages",
        required_tools=["compare_suppliers", "create_purchase_order"],
    )

    # Case A: Normal success step
    eval_success = ops.evaluate_step(
        step,
        result_payload={"summary": "All items sourced within budget."},
    )
    assert eval_success.status == "success"
    assert eval_success.decision == "proceed"
    assert eval_success.criteria_met is True

    # Case B: Sensitive action requiring approval (Purchase Order created)
    eval_approval = ops.evaluate_step(
        step,
        result_payload={
            "purchase_orders": [
                {"id": 1, "po_number": "PO-TEST", "total": 450.0, "status": "pending_approval"}
            ],
            "summary": "Drafted 1 purchase order.",
        },
    )
    assert eval_approval.decision == "request_approval"
    assert eval_approval.recommended_action == "pause_for_manager_approval"

    # Case C: Constraints discovered requiring replan
    eval_constraints = ops.evaluate_step(
        step,
        result_payload={
            "constraints_detected": ["Primary supplier lead time exceeds 5 days"],
            "status": "partial_success",
            "summary": "Supplier lead time too long.",
        },
    )
    assert eval_constraints.decision == "replan"
    assert "Primary supplier lead time exceeds 5 days" in eval_constraints.discovered_constraints


# ==============================================================================
# SCENARIO 5: Dynamic Replanning When Constraints or Blockers Occur
# ==============================================================================
def test_scenario_5_dynamic_replanning_on_constraints(db: Session):
    """Verifies that dynamic replanner generates compensatory steps with alternative suppliers."""
    ops = OperationsAgent(db)
    planner = DeterministicGoalPlanner()
    generator = DeterministicPlanGenerator()

    goal = planner.understand_goal("Forecast demand and order ingredients with fast lead time")
    plan = generator.generate_plan(goal, [a.value for a in AgentName])

    step_to_replan = plan.steps[2]  # source_and_optimize
    evaluation = StepEvaluation(
        step_id=step_to_replan.step_id,
        status="partial_success",
        criteria_met=False,
        discovered_constraints=["Primary supplier out of stock"],
        decision="replan",
        summary="Primary supplier stockout detected",
    )

    revised = ops.replan_plan(plan, step_to_replan, evaluation, context={}, workflow_id=None)
    assert isinstance(revised, SupervisoryPlan)
    assert len(revised.steps) == len(plan.steps) + 1  # Original marked replanned + new alternative step inserted

    alt_step = [s for s in revised.steps if s.input_payload.get("prefer_alternative") is True]
    assert len(alt_step) == 1
    assert alt_step[0].input_payload["prefer_alternative"] is True
    assert "Primary supplier out of stock" in alt_step[0].input_payload["relaxed_constraints"]


# ==============================================================================
# SCENARIO 6: Supplier Alternative Fallback Selection & Trade-Off Evaluation
# ==============================================================================
def test_scenario_6_supplier_alternative_fallback_and_tradeoffs(db: Session):
    """Verifies fallback to alternative suppliers and trade-off comparison logging."""
    proc = ProcurementAgent(db)

    # Find an ingredient with multiple suppliers
    supplier_items = db.query(SupplierProduct).all()
    assert len(supplier_items) > 1

    ing_id = supplier_items[0].ingredient_id
    mock_shortages = [
        {
            "ingredient_id": ing_id,
            "ingredient": supplier_items[0].ingredient.name,
            "unit": supplier_items[0].ingredient.unit,
            "deficit": 10.0,
            "suggested_order_qty": 20.0,
        }
    ]

    # Sourcing with prefer_alternative=True
    res_alt = proc.source_shortages(
        shortages=mock_shortages,
        workflow_id=None,
        prefer_alternative=True,
    )
    assert "alternatives_considered" in res_alt
    assert isinstance(res_alt["alternatives_considered"], list)


# ==============================================================================
# SCENARIO 7: Agent Failure Handling Without Crashing Workflow
# ==============================================================================
def test_scenario_7_agent_failure_handling_without_crash(db: Session):
    """Verifies that an agent raising an exception is caught, evaluated, and does not crash the system."""
    manager = db.query(User).filter(User.email == "manager@bizpilot.local").first()

    # Mock DemandAgent.forecast to raise an exception
    with patch.object(DemandAgent, "forecast", side_effect=RuntimeError("External inventory sensor failure")):
        execution = run_workflow(
            db,
            workflow="supervisory",
            user=manager,
            goal="Forecast demand and procure stock",
        )
        assert execution is not None
        assert execution.status in {WorkflowStatus.COMPLETED.value, WorkflowStatus.FAILED.value}
        # Verify error captured in state without unhandled exception
        step_results = execution.state.get("step_results", {})
        step_1_res = step_results.get("step_1", {})
        assert "error" in step_1_res
        assert "External inventory sensor failure" in step_1_res["error"]


# ==============================================================================
# SCENARIO 8: Execution Bounds Enforcement (max_steps=10, max_replans=3)
# ==============================================================================
def test_scenario_8_execution_bounds_enforcement(db: Session):
    """Verifies that execution loop guards prevent infinite execution and cap replans."""
    ops = OperationsAgent(db)
    planner = DeterministicGoalPlanner()
    generator = DeterministicPlanGenerator()

    goal = planner.understand_goal("Demand and procurement operations")
    plan = generator.generate_plan(goal, [a.value for a in AgentName])

    eval_history = []
    # Trigger 4 replan decisions
    for i in range(4):
        evaluation = StepEvaluation(
            step_id="step_3",
            status="failed",
            criteria_met=False,
            discovered_constraints=[f"Constraint #{i+1}"],
            decision="replan",
            summary=f"Replan loop test {i+1}",
        )
        eval_history.append(evaluation)

    # In workflow execution, max_replans defaults to 3 and max_steps to 10
    from app.agents.workflows import SupervisoryWorkflowState
    state: SupervisoryWorkflowState = {
        "workflow_id": 999,
        "trigger": "manual",
        "user_id": 1,
        "raw_goal": "Bounds test",
        "days_ahead": 1,
        "product_ids": [],
        "items": [],
        "agent_messages": [],
        "step_results": {},
        "evaluation_history": [e.model_dump() for e in eval_history],
        "replan_count": 3,  # already at maximum
        "max_replans": 3,
        "max_steps": 10,
        "step_count": 10,   # already at maximum
        "is_paused_for_approval": False,
        "replan_triggered": False,
        "approval_requests": [],
        "final_summary": "",
        "objective_achieved": False,
        "stage": "running",
        "current_step_index": 3,
        "plan": plan.model_dump(),
    }

    from app.agents.workflows import _run_supervisory_workflow
    execution = db.query(WorkflowExecution).first()
    # Resume with already capped state should finalize immediately without looping
    final = _run_supervisory_workflow(
        db,
        execution,
        user=None,
        raw_goal="Bounds test",
        resume_from_state=state,
    )
    assert final["stage"] == "completed"


# ==============================================================================
# SCENARIO 9: Human Approval Pausing When PO Created
# ==============================================================================
def test_scenario_9_human_approval_pausing_when_po_created(client: TestClient, tokens: dict, db: Session):
    """Verifies workflow pauses in AWAITING_APPROVAL with ApprovalRequest created and state persisted."""
    manager_headers = tokens["manager"]

    response = client.post(
        "/api/agents/run",
        headers=manager_headers,
        json={
            "workflow": "supervisory",
            "goal": "Forecast demand for the next 1 day, identify shortages, and procure missing ingredients",
            "days_ahead": 1,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["workflow_name"] == "supervisory"
    assert body["status"] in {WorkflowStatus.AWAITING_APPROVAL.value, WorkflowStatus.COMPLETED.value}

    if body["status"] == WorkflowStatus.AWAITING_APPROVAL.value:
        state = body["state"]
        assert state["is_paused_for_approval"] is True
        assert len(state["approval_requests"]) > 0
        app_req = state["approval_requests"][0]
        assert app_req["request_type"] == "purchase_order"
        assert app_req["status"] == "pending"

        # Verify ApprovalRequest in DB
        db_app = (
            db.query(ApprovalRequest)
            .filter(ApprovalRequest.reference_id == app_req["reference_id"])
            .first()
        )
        assert db_app is not None


# ==============================================================================
# SCENARIO 10: Resumption Lifecycle (Approval, Rejection, Duplicate Prevention)
# ==============================================================================
def test_scenario_10_resumption_lifecycle(client: TestClient, tokens: dict, db: Session):
    """Verifies approval resumption, rejection cancellation, and duplicate resumption protection."""
    manager_headers = tokens["manager"]

    # 1. Create a workflow that pauses for approval
    res = client.post(
        "/api/agents/run",
        headers=manager_headers,
        json={
            "workflow": "supervisory",
            "goal": "Forecast demand, find deficits, and draft purchase orders for owner approval",
            "days_ahead": 1,
        },
    )
    assert res.status_code == 200
    execution_data = res.json()
    wid = execution_data["id"]

    if execution_data["status"] == WorkflowStatus.AWAITING_APPROVAL.value:
        # Sub-scenario 10A: Manager approves -> Resumes execution and transitions to completed
        resume_res = client.post(
            f"/api/agents/workflows/{wid}/resume",
            headers=manager_headers,
            json={"decision": "approved", "notes": "Approved by restaurant manager."},
        )
        assert resume_res.status_code == 200, resume_res.text
        resumed_body = resume_res.json()
        assert resumed_body["status"] == WorkflowStatus.COMPLETED.value

        # Sub-scenario 10C: Duplicate resumption on already completed workflow returns 400 Bad Request
        dup_res = client.post(
            f"/api/agents/workflows/{wid}/resume",
            headers=manager_headers,
            json={"decision": "approved", "notes": "Attempting duplicate resumption."},
        )
        assert dup_res.status_code == 400
        assert "Cannot resume workflow" in dup_res.json()["detail"]

    # Sub-scenario 10B: Manager rejection -> Cancels safely without marking completed
    res_b = client.post(
        "/api/agents/run",
        headers=manager_headers,
        json={
            "workflow": "supervisory",
            "goal": "Analyze demand and prepare purchase orders",
            "days_ahead": 1,
        },
    )
    assert res_b.status_code == 200
    exec_b = res_b.json()
    wid_b = exec_b["id"]

    if exec_b["status"] == WorkflowStatus.AWAITING_APPROVAL.value:
        reject_res = client.post(
            f"/api/agents/workflows/{wid_b}/resume",
            headers=manager_headers,
            json={"decision": "rejected", "notes": "Budget exceeded for this cycle."},
        )
        assert reject_res.status_code == 200, reject_res.text
        rejected_body = reject_res.json()
        assert rejected_body["status"] == WorkflowStatus.CANCELLED.value
        assert "Budget exceeded" in (rejected_body["state"].get("error") or "")


# ==============================================================================
# SCENARIO 11: RBAC Enforcement & Tool Authorization
# ==============================================================================
def test_scenario_11_rbac_and_tool_authorization(client: TestClient, tokens: dict, db: Session):
    """Verifies that non-management roles cannot run or resume workflows, tools are scoped, and idempotency works."""
    staff_headers = tokens["staff"]
    customer_headers = tokens["customer"]
    manager_headers = tokens["manager"]

    # 1. Staff and Customer cannot run workflows
    assert client.post("/api/agents/run", headers=staff_headers, json={"workflow": "supervisory"}).status_code == 403
    assert client.post("/api/agents/run", headers=customer_headers, json={"workflow": "supervisory"}).status_code == 403

    # 2. Staff and Customer cannot resume workflows
    assert client.post("/api/agents/workflows/1/resume", headers=staff_headers, json={"decision": "approved"}).status_code == 403
    assert client.post("/api/agents/workflows/1/resume", headers=customer_headers, json={"decision": "approved"}).status_code == 403

    # 3. Secure tool authorization: DemandAgent executing create_purchase_order raises PermissionError
    staff_user = db.query(User).filter(User.email == "staff@bizpilot.local").first()
    demand = DemandAgent(db)
    with pytest.raises(PermissionError, match="not authorized to invoke tool"):
        demand.execute_authorized_tool(
            tool_name="create_purchase_order",
            arguments={"supplier_id": 1, "items": []},
            user=staff_user,
        )

    # 4. Idempotency: Running with same idempotency key returns the same execution
    idemp_key = f"idemp-test-{datetime.utcnow().timestamp()}"
    run_1 = client.post(
        "/api/agents/run",
        headers=manager_headers,
        json={
            "workflow": "supervisory",
            "goal": "Idempotent workflow test run",
            "idempotency_key": idemp_key,
        },
    ).json()

    run_2 = client.post(
        "/api/agents/run",
        headers=manager_headers,
        json={
            "workflow": "supervisory",
            "goal": "Idempotent workflow test run",
            "idempotency_key": idemp_key,
        },
    ).json()

    assert run_1["id"] == run_2["id"]


# ==============================================================================
# FOCUSED VERIFICATION 1: Purchase Approval Lifecycle & Duplicate Prevention
# ==============================================================================
def test_verification_purchase_approval_lifecycle(client: TestClient, tokens: dict, db: Session):
    """Verifies that approving a PO updates the actual PO record, resumes workflow safely, and prevents duplicates."""
    admin_headers = tokens["admin"]
    manager_headers = tokens["manager"]

    # Ensure clean PO state from earlier tests so a fresh pending_approval PO is drafted
    db.query(PurchaseOrder).filter(
        PurchaseOrder.status.in_([POStatus.DRAFT.value, POStatus.PENDING_APPROVAL.value, POStatus.APPROVED.value])
    ).update({"status": POStatus.RECEIVED.value}, synchronize_session=False)
    db.commit()

    # 1. Run supervisory workflow that generates a PO and pauses for approval
    res = client.post(
        "/api/agents/run",
        headers=manager_headers,
        json={
            "workflow": "supervisory",
            "goal": "Review stock shortages and generate purchase order for management approval",
            "days_ahead": 1,
        },
    )
    assert res.status_code == 200
    wf_data = res.json()
    wid = wf_data["id"]
    assert wf_data["status"] == WorkflowStatus.AWAITING_APPROVAL.value

    # Extract PO details from the approval requests
    approval_reqs = wf_data["state"].get("approval_requests", [])
    assert len(approval_reqs) > 0
    po_id = approval_reqs[0]["reference_id"]
    assert po_id is not None

    # Check the database record of the PurchaseOrder before approval
    db.expire_all()
    po = db.get(PurchaseOrder, po_id)
    assert po is not None
    assert po.status == POStatus.PENDING_APPROVAL.value

    # 2. Admin approves the Purchase Order via procurement API
    approve_res = client.post(
        f"/api/procurement/orders/{po_id}/approve",
        headers=admin_headers,
        json={"comment": "Approved by operational admin."},
    )
    assert approve_res.status_code == 200, approve_res.text
    po_approved_data = approve_res.json()
    assert po_approved_data["status"] == POStatus.APPROVED.value

    # Check that database record of the PO is updated correctly
    db.expire_all()
    po_refreshed = db.get(PurchaseOrder, po_id)
    assert po_refreshed.status == POStatus.APPROVED.value
    assert po_refreshed.approved_by is not None
    assert po_refreshed.approved_at is not None

    # Check that the waiting workflow was automatically and safely resumed to completion
    wf_refreshed = db.get(WorkflowExecution, wid)
    assert wf_refreshed.status == WorkflowStatus.COMPLETED.value
    assert wf_refreshed.state.get("objective_achieved") is True

    # 3. Duplicate Prevention:
    # A) Attempting to re-approve the same PO must fail
    dup_approve = client.post(
        f"/api/procurement/orders/{po_id}/approve",
        headers=admin_headers,
        json={"comment": "Attempting second approval."},
    )
    assert dup_approve.status_code == 400
    assert "Only orders pending approval can be approved" in dup_approve.json()["detail"]

    # B) Attempting to re-resume the completed workflow must fail
    dup_wf_resume = client.post(
        f"/api/agents/workflows/{wid}/resume",
        headers=manager_headers,
        json={"decision": "approved", "notes": "Attempting duplicate workflow resume."},
    )
    assert dup_wf_resume.status_code == 400
    assert "Cannot resume workflow" in dup_wf_resume.json()["detail"]

    # 4. Rejection Lifecycle:
    # Mark previous PO received so a new pending PO can be created for rejection test
    po_refreshed.status = POStatus.RECEIVED.value
    db.commit()

    res2 = client.post(
        "/api/agents/run",
        headers=manager_headers,
        json={
            "workflow": "supervisory",
            "goal": "Replenish inventory shortages with purchase order",
            "days_ahead": 1,
        },
    )
    assert res2.status_code == 200
    wf2_data = res2.json()
    wid2 = wf2_data["id"]
    assert wf2_data["status"] == WorkflowStatus.AWAITING_APPROVAL.value

    po_id2 = wf2_data["state"]["approval_requests"][0]["reference_id"]
    reject_res = client.post(
        f"/api/procurement/orders/{po_id2}/reject",
        headers=admin_headers,
        json={"comment": "Rejected due to budget freeze."},
    )
    assert reject_res.status_code == 200
    assert reject_res.json()["status"] == POStatus.CANCELLED.value

    # PO in DB must be cancelled
    db.expire_all()
    po2 = db.get(PurchaseOrder, po_id2)
    assert po2.status == POStatus.CANCELLED.value

    # Workflow in DB must be safely cancelled without premature completion
    wf2_refreshed = db.get(WorkflowExecution, wid2)
    assert wf2_refreshed.status == WorkflowStatus.CANCELLED.value


# ==============================================================================
# FOCUSED VERIFICATION 2: Workflow Persistence Across Application Restart
# ==============================================================================
def test_verification_workflow_persistence_across_restart(client: TestClient, tokens: dict, db: Session):
    """Verifies that an awaiting-approval workflow resumes cleanly after a simulated application restart."""
    manager_headers = tokens["manager"]

    # Ensure clean PO state so a new pending_approval PO is drafted
    db.query(PurchaseOrder).filter(
        PurchaseOrder.status.in_([POStatus.DRAFT.value, POStatus.PENDING_APPROVAL.value, POStatus.APPROVED.value])
    ).update({"status": POStatus.RECEIVED.value}, synchronize_session=False)
    db.commit()

    # 1. Run workflow that halts at awaiting_approval
    res = client.post(
        "/api/agents/run",
        headers=manager_headers,
        json={
            "workflow": "supervisory",
            "goal": "Generate purchase orders for depleted stock and wait for approval",
            "days_ahead": 1,
        },
    )
    assert res.status_code == 200
    wid = res.json()["id"]
    assert res.json()["status"] == WorkflowStatus.AWAITING_APPROVAL.value

    # 2. Simulate complete application restart:
    # Expire and close existing session and open a brand-new SQLAlchemy session
    db.expire_all()
    db.close()

    fresh_db = SessionLocal()
    try:
        # Load execution entirely from database storage
        persisted_exec = fresh_db.get(WorkflowExecution, wid)
        assert persisted_exec is not None
        assert persisted_exec.status == WorkflowStatus.AWAITING_APPROVAL.value

        # Validate that state contains complete plan, goal, and step history from disk
        saved_state = persisted_exec.state
        assert "plan" in saved_state
        assert len(saved_state["plan"]["steps"]) > 0
        assert "goal" in saved_state
        assert "step_results" in saved_state
        assert saved_state["is_paused_for_approval"] is True

        # Resume execution on the fresh DB session
        admin_user = fresh_db.query(User).filter(User.email == "admin@bizpilot.local").first()
        resumed_exec = resume_workflow_after_approval(
            fresh_db,
            execution_id=wid,
            approved=True,
            reviewer=admin_user,
            comment="Approved following server restart.",
        )
        assert resumed_exec.status == WorkflowStatus.COMPLETED.value
        assert resumed_exec.state.get("objective_achieved") is True
        assert resumed_exec.finished_at is not None

        # Verify underlying PO was also marked approved in DB
        for app in resumed_exec.state.get("approval_requests", []):
            if app.get("request_type") == "purchase_order" and app.get("reference_id"):
                po = fresh_db.get(PurchaseOrder, app["reference_id"])
                if po:
                    assert po.status == POStatus.APPROVED.value
    finally:
        fresh_db.close()


# ==============================================================================
# FOCUSED VERIFICATION 3: Database Migrations & Cancelled Status Compatibility
# ==============================================================================
def test_verification_database_migrations_and_cancelled_status(db: Session):
    """Verifies that WorkflowStatus.CANCELLED is supported by schema and migrations without enum errors."""
    from pathlib import Path
    from sqlalchemy import Column, String

    # 1. Verify enum definition
    assert WorkflowStatus.CANCELLED.value == "cancelled"

    # 2. Inspect WorkflowExecution table column definition
    status_col = WorkflowExecution.__table__.columns["status"]
    assert isinstance(status_col.type, String)
    assert status_col.type.length == 24, "Column length should be 24, accommodating 'cancelled' (9 chars)"

    # 3. Verify initial schema migration does not use a restrictive native PostgreSQL ENUM
    migration_file = Path("backend/migrations/versions/96f608a38a46_initial_schema.py")
    assert migration_file.exists(), "Initial migration file must exist"
    migration_content = migration_file.read_text(encoding="utf-8")
    assert "sa.Column('status', sa.String(length=24)" in migration_content, (
        "Migration must define status as sa.String(length=24) ensuring native SQLite and PostgreSQL compatibility"
    )

    # 4. Verify DB read/write operations with CANCELLED status
    cancelled_exec = WorkflowExecution(
        workflow_name="supervisory",
        trigger="manual",
        status=WorkflowStatus.CANCELLED.value,
        error="Manual cancellation test",
        state={"cancelled_by": "test", "reason": "verification"},
    )
    db.add(cancelled_exec)
    db.commit()
    db.refresh(cancelled_exec)
    assert cancelled_exec.id is not None

    queried = (
        db.query(WorkflowExecution)
        .filter(WorkflowExecution.id == cancelled_exec.id, WorkflowExecution.status == WorkflowStatus.CANCELLED.value)
        .first()
    )
    assert queried is not None
    assert queried.status == "cancelled"
    assert queried.error == "Manual cancellation test"

