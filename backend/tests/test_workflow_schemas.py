"""Tests for supervisory workflow schemas, data contracts, and provider-independent interfaces."""
import pytest
from datetime import datetime
from pydantic import ValidationError

from app.schemas.ai import (
    AgentMessagePayload,
    ApprovalDetails,
    GoalUnderstanding,
    PlanStep,
    StepEvaluation,
    SupervisoryPlan,
    SupervisoryWorkflowOut,
    SupervisoryWorkflowStateSchema,
    WorkflowRunRequest,
)
from app.agents.interfaces import (
    BaseAgentDelegator,
    BaseDynamicReplanner,
    BaseGoalPlanner,
    BasePlanGenerator,
    BaseResultEvaluator,
)


def test_goal_understanding_schema():
    goal = GoalUnderstanding(
        raw_goal="Forecast demand for 3 days and source ingredient deficits",
        intent="demand_and_supply",
        horizon_days=3,
        target_entities={"product_ids": [1, 2]},
        constraints={"max_lead_time_days": 3, "budget_limit": 5000.0},
        success_criteria=["forecast_generated", "shortages_sourced"],
        confidence=0.95,
        reasoning="Multi-day demand surge anticipated for weekend.",
        mode="deterministic",
    )
    assert goal.intent == "demand_and_supply"
    assert goal.horizon_days == 3
    assert goal.mode == "deterministic"
    assert goal.confidence == 0.95

    # Boundary testing: horizon_days must be between 1 and 14
    with pytest.raises(ValidationError):
        GoalUnderstanding(raw_goal="Test", horizon_days=0)
    with pytest.raises(ValidationError):
        GoalUnderstanding(raw_goal="Test", horizon_days=15)


def test_plan_step_schema():
    step = PlanStep(
        step_id="step_1",
        agent="Demand Agent",
        action="forecast_demand",
        description="Forecast product demand for target days",
        required_tools=["get_demand_forecast"],
        input_payload={"days_ahead": 3},
        expected_outcome="Demand forecast and ingredient requirements calculated",
    )
    assert step.step_id == "step_1"
    assert step.status == "pending"
    assert step.retry_count == 0
    assert step.max_retries == 2

    # Status must be one of allowed enum values
    with pytest.raises(ValidationError):
        PlanStep(step_id="step_x", agent="A", action="act", status="invalid_status")


def test_supervisory_plan_schema():
    steps = [
        PlanStep(step_id="s1", agent="Demand Agent", action="forecast"),
        PlanStep(step_id="s2", agent="Inventory Agent", action="check_stock"),
    ]
    plan = SupervisoryPlan(
        plan_id="plan_001",
        goal="Prepare weekend stock",
        objective_type="demand_and_supply",
        steps=steps,
        current_step_index=0,
        planner_mode="deterministic",
    )
    assert len(plan.steps) == 2
    assert plan.current_step_index == 0
    assert plan.planner_mode == "deterministic"

    # Must reject invalid planner mode
    with pytest.raises(ValidationError):
        SupervisoryPlan(plan_id="p", goal="g", planner_mode="unknown_mode")


def test_agent_message_payload_schema():
    msg = AgentMessagePayload(
        sender="Operations Manager",
        recipient="Procurement Agent",
        workflow_id=42,
        task_id="step_3",
        message_type="task_delegation",
        input_payload={"shortages": [{"ingredient_id": 1, "quantity": 10.0}]},
        summary="Evaluate suppliers and draft purchase orders",
    )
    assert msg.sender == "Operations Manager"
    assert msg.recipient == "Procurement Agent"
    assert msg.workflow_id == 42
    assert msg.task_id == "step_3"
    assert msg.execution_status == "pending"
    assert isinstance(msg.timestamp, datetime)

    # Must reject invalid message_type
    with pytest.raises(ValidationError):
        AgentMessagePayload(
            sender="A",
            recipient="B",
            message_type="unauthorized_chat",
            summary="Invalid",
        )


def test_step_evaluation_schema():
    eval_res = StepEvaluation(
        step_id="step_2",
        status="partial_success",
        criteria_met=False,
        discovered_constraints=["Supplier lead time exceeds 3 days"],
        decision="replan",
        summary="Lead time constraint discovered; alternative supplier needed.",
        recommended_action="evaluate_secondary_suppliers",
        evaluator_mode="deterministic",
    )
    assert eval_res.decision == "replan"
    assert eval_res.status == "partial_success"
    assert len(eval_res.discovered_constraints) == 1

    # Must reject invalid decision
    with pytest.raises(ValidationError):
        StepEvaluation(step_id="s", status="success", decision="invalid_decision")


def test_approval_details_schema():
    approval = ApprovalDetails(
        approval_id=10,
        request_type="purchase_order",
        reference_id=105,
        title="PO-20261202-001 Approval",
        summary="Total $1,250.00 requires manager authorization",
        payload={"po_number": "PO-001", "total": 1250.0},
        status="pending",
    )
    assert approval.status == "pending"
    assert approval.resumed is False
    assert approval.reference_id == 105


def test_supervisory_workflow_state_schema():
    state = SupervisoryWorkflowStateSchema(
        workflow_id=1,
        raw_goal="Resolve low stock",
        replan_count=1,
        max_replans=3,
        max_steps=10,
        is_paused_for_approval=True,
        idempotency_key="bizpilot-exec-uuid-12345",
    )
    assert state.max_steps == 10
    assert state.max_replans == 3
    assert state.is_paused_for_approval is True
    assert state.idempotency_key == "bizpilot-exec-uuid-12345"


def test_workflow_run_request_backward_compatibility():
    # Legacy invocation without goal
    legacy_req = WorkflowRunRequest(
        workflow="demand_to_procurement",
        days_ahead=2,
        product_ids=[1, 2],
    )
    assert legacy_req.workflow == "demand_to_procurement"
    assert legacy_req.goal is None
    assert legacy_req.days_ahead == 2

    # New goal-oriented invocation
    goal_req = WorkflowRunRequest(
        goal="Ensure inventory readiness for weekend rush",
        days_ahead=3,
        idempotency_key="idemp-key-999",
    )
    assert goal_req.goal == "Ensure inventory readiness for weekend rush"
    assert goal_req.idempotency_key == "idemp-key-999"


def test_abstract_interfaces_contracts():
    # Verify that incomplete subclass cannot be instantiated
    class IncompletePlanner(BaseGoalPlanner):
        pass

    with pytest.raises(TypeError):
        IncompletePlanner()

    # Verify that complete subclass can be instantiated
    class ConcretePlanner(BaseGoalPlanner):
        def understand_goal(self, raw_goal, context=None):
            return GoalUnderstanding(raw_goal=raw_goal, intent="custom")

    planner = ConcretePlanner()
    res = planner.understand_goal("Test goal")
    assert res.raw_goal == "Test goal"
    assert res.intent == "custom"
