"""Deterministic implementations of supervisory planner, generator, delegator, evaluator and replanner.

Provides robust, provider-independent baseline logic for offline development,
demonstrations, and automated testing, with clean contracts that can be
swapped for genuine LLM-powered implementations (e.g. Gemini) when integrated.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import uuid4

from app.agents.interfaces import (
    BaseAgentDelegator,
    BaseDynamicReplanner,
    BaseGoalPlanner,
    BasePlanGenerator,
    BaseResultEvaluator,
)
from app.models.base import AgentName
from app.schemas.ai import (
    AgentMessagePayload,
    GoalUnderstanding,
    PlanStep,
    StepEvaluation,
    SupervisoryPlan,
)


class DeterministicGoalPlanner(BaseGoalPlanner):
    """Deterministic natural language goal parser and objective classifier."""

    def understand_goal(
        self,
        raw_goal: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> GoalUnderstanding:
        ctx = context or {}
        text = raw_goal.lower()

        # Extract horizon days (e.g. "3 days", "7-day", "14 days")
        days = 1
        days_match = re.search(r"(\d+)\s*[-_]?\s*day", text)
        if days_match:
            try:
                parsed_days = int(days_match.group(1))
                if 1 <= parsed_days <= 14:
                    days = parsed_days
            except ValueError:
                pass
        elif "days_ahead" in ctx:
            days = min(max(int(ctx["days_ahead"]), 1), 14)

        # Classify intent
        if any(w in text for w in ["supplier failure", "supplier delay", "supplier down", "emergency supplier", "supplier recovery", "failover"]):
            intent = "supplier_recovery"
            criteria = ["stockout_impact_assessed", "alternative_suppliers_ranked", "recovery_po_drafted"]
        elif any(w in text for w in ["waste", "expiry", "slow mover", "expiring", "spoilage"]):
            intent = "waste_mitigation"
            criteria = ["slow_movers_identified", "expiry_risks_detected", "prep_adjustments_recommended"]
        elif any(w in text for w in ["demand", "surge", "forecast", "weekend", "prepare", "supply", "procure", "purchase order"]):
            intent = "demand_and_supply"
            criteria = ["forecast_generated", "shortages_evaluated", "procurement_arranged_or_verified"]
        elif any(w in text for w in ["stockout", "shortage", "deficit", "inventory recovery"]):
            intent = "inventory_recovery"
            criteria = ["stock_audited", "shortages_identified", "procurement_prepared"]
        elif any(w in text for w in ["customer order", "place order", "order food", "order tea", "menu order", "table"]) or ("order" in text and "purchase" not in text):
            intent = "order_fulfillment"
            criteria = ["availability_verified", "order_placed", "inventory_deducted"]
        else:
            intent = "custom"
            criteria = ["plan_executed", "results_verified"]

        # Extract constraints from context or text
        constraints: Dict[str, Any] = dict(ctx.get("constraints", {}))
        lead_match = re.search(r"lead\s*time\s*(?:under|less\s*than|<=|<)\s*(\d+)", text)
        if lead_match:
            constraints["max_lead_time_days"] = int(lead_match.group(1))
        elif "max_lead_time_days" in ctx:
            constraints["max_lead_time_days"] = int(ctx["max_lead_time_days"])

        budget_match = re.search(r"budget\s*(?:under|less\s*than|<=|<|\$)?\s*(\d+)", text)
        if budget_match:
            constraints["budget_limit"] = float(budget_match.group(1))
        elif "budget_limit" in ctx:
            constraints["budget_limit"] = float(ctx["budget_limit"])

        target_entities: Dict[str, List[Any]] = {}
        if "product_ids" in ctx:
            target_entities["product_ids"] = ctx["product_ids"]
        if "items" in ctx:
            target_entities["items"] = ctx["items"]

        return GoalUnderstanding(
            raw_goal=raw_goal,
            intent=intent,
            horizon_days=days,
            target_entities=target_entities,
            constraints=constraints,
            success_criteria=criteria,
            confidence=0.92,
            reasoning=f"Identified intent '{intent}' across a {days}-day planning horizon.",
            mode="deterministic",
        )


class DeterministicPlanGenerator(BasePlanGenerator):
    """Deterministic dynamic plan generator synthesizing bounded multi-agent steps."""

    def generate_plan(
        self,
        goal: GoalUnderstanding,
        available_agents: List[str],
        context: Optional[Dict[str, Any]] = None,
    ) -> SupervisoryPlan:
        ctx = context or {}
        plan_id = f"plan_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}_{uuid4().hex[:6]}"
        steps: List[PlanStep] = []

        if goal.intent == "demand_and_supply":
            steps = [
                PlanStep(
                    step_id="step_1",
                    agent=AgentName.DEMAND.value,
                    action="forecast_demand",
                    description=f"Forecast product sales for the next {goal.horizon_days} day(s)",
                    required_tools=["get_demand_forecast"],
                    input_payload={
                        "days_ahead": goal.horizon_days,
                        "product_ids": goal.target_entities.get("product_ids", []),
                    },
                    expected_outcome="Projected requirements for all menu items calculated",
                ),
                PlanStep(
                    step_id="step_2",
                    agent=AgentName.INVENTORY.value,
                    action="evaluate_shortages",
                    description="Evaluate stock availability against projected forecast requirements",
                    required_tools=["get_inventory_status", "check_availability"],
                    input_payload={},
                    expected_outcome="Deficit ingredient quantities and shortages identified",
                ),
                PlanStep(
                    step_id="step_3",
                    agent=AgentName.PROCUREMENT.value,
                    action="source_and_optimize",
                    description="Compare suppliers and optimize purchase orders for short ingredients",
                    required_tools=["compare_suppliers", "create_purchase_order"],
                    input_payload={"constraints": goal.constraints},
                    expected_outcome="Suppliers compared and purchase orders drafted for human approval",
                ),
            ]
        elif goal.intent == "waste_mitigation":
            steps = [
                PlanStep(
                    step_id="step_1",
                    agent=AgentName.DEMAND.value,
                    action="analyze_slow_movers",
                    description="Analyze sales history to identify slow-moving products",
                    required_tools=["get_product_sales"],
                    input_payload={"days": 14},
                    expected_outcome="Slow mover list generated",
                ),
                PlanStep(
                    step_id="step_2",
                    agent=AgentName.INVENTORY.value,
                    action="scan_expiry_risk",
                    description="Scan inventory for ingredients approaching expiry date",
                    required_tools=["get_expiring_ingredients"],
                    input_payload={"within_days": 5},
                    expected_outcome="Expiring ingredients flagged",
                ),
                PlanStep(
                    step_id="step_3",
                    agent=AgentName.OPERATIONS.value,
                    action="synthesize_prep_recommendations",
                    description="Synthesize actionable recommendations to prevent ingredient spoilage",
                    required_tools=["get_recommendations"],
                    input_payload={},
                    expected_outcome="Actionable waste mitigation recommendations created",
                ),
            ]
        elif goal.intent == "order_fulfillment":
            items = goal.target_entities.get("items", ctx.get("items", []))
            steps = [
                PlanStep(
                    step_id="step_1",
                    agent=AgentName.CUSTOMER.value,
                    action="check_availability",
                    description="Verify item availability and stock before accepting customer order",
                    required_tools=["check_availability"],
                    input_payload={"items": items},
                    expected_outcome="Stock availability verified",
                ),
                PlanStep(
                    step_id="step_2",
                    agent=AgentName.CUSTOMER.value,
                    action="place_order",
                    description="Create customer order in system with line items",
                    required_tools=["place_order"],
                    input_payload={"items": items, "table_number": ctx.get("table_number")},
                    expected_outcome="Order created with reference number",
                ),
                PlanStep(
                    step_id="step_3",
                    agent=AgentName.INVENTORY.value,
                    action="verify_inventory_deduction",
                    description="Verify recipe ingredient deductions and inventory health",
                    required_tools=["get_inventory_status"],
                    input_payload={},
                    expected_outcome="Inventory deduction confirmed",
                ),
            ]
        elif goal.intent == "supplier_recovery":
            steps = [
                PlanStep(
                    step_id="step_1",
                    agent=AgentName.INVENTORY.value,
                    action="audit_stock",
                    description="Assess current stock levels and shortage impact of supplier failure",
                    required_tools=["get_inventory_status"],
                    input_payload={},
                    expected_outcome="Stock levels and deficits audited",
                ),
                PlanStep(
                    step_id="step_2",
                    agent=AgentName.PROCUREMENT.value,
                    action="source_and_optimize",
                    description="Rank alternative suppliers and draft emergency purchase order",
                    required_tools=["compare_suppliers", "create_purchase_order"],
                    input_payload={
                        "constraints": {**goal.constraints, "prefer_alternative": True},
                        "prefer_alternative": True,
                    },
                    expected_outcome="Alternative supplier selected and recovery PO drafted",
                ),
                PlanStep(
                    step_id="step_3",
                    agent=AgentName.OPERATIONS.value,
                    action="synthesize_prep_recommendations",
                    description="Confirm supplier recovery status and mitigation steps",
                    required_tools=["get_recommendations"],
                    input_payload={},
                    expected_outcome="Mitigation verified and operations stabilized",
                ),
            ]
        else:  # Custom or inventory recovery
            steps = [
                PlanStep(
                    step_id="step_1",
                    agent=AgentName.INVENTORY.value,
                    action="audit_stock",
                    description="Audit current stock levels and detect low stock",
                    required_tools=["get_inventory_status"],
                    input_payload={},
                    expected_outcome="Stock levels and deficits audited",
                ),
                PlanStep(
                    step_id="step_2",
                    agent=AgentName.PROCUREMENT.value,
                    action="source_and_optimize",
                    description="Source required items from active suppliers",
                    required_tools=["compare_suppliers", "create_purchase_order"],
                    input_payload={"constraints": goal.constraints},
                    expected_outcome="Purchase orders drafted for human approval",
                ),
            ]

        return SupervisoryPlan(
            plan_id=plan_id,
            goal=goal.raw_goal,
            objective_type=goal.intent,
            steps=steps,
            current_step_index=0,
            metadata={"horizon_days": goal.horizon_days, "constraints": goal.constraints},
            planner_mode="deterministic",
        )


class DeterministicAgentDelegator(BaseAgentDelegator):
    """Prepares structured task delegation payloads linking context from preceding steps."""

    def create_delegation_message(
        self,
        step: PlanStep,
        workflow_id: Optional[int],
        shared_state: Dict[str, Any],
    ) -> AgentMessagePayload:
        step_results = shared_state.get("step_results", {})
        payload = dict(step.input_payload)

        # Dynamic parameter passing from prior step outputs:
        if step.agent == AgentName.INVENTORY.value and step.action == "evaluate_shortages":
            demand_result = step_results.get("step_1", {})
            if "requirements" in demand_result:
                payload["requirements"] = demand_result["requirements"]

        elif step.agent == AgentName.PROCUREMENT.value and step.action == "source_and_optimize":
            inventory_result = step_results.get("step_2", {}) or step_results.get("step_1", {})
            if "shortages" in inventory_result:
                payload["shortages"] = inventory_result["shortages"]
            elif "low_stock" in inventory_result and inventory_result["low_stock"]:
                payload["shortages"] = [
                    {
                        "ingredient_id": item["ingredient_id"],
                        "ingredient": item["name"],
                        "unit": item["unit"],
                        "shortfall": max(item["min_stock"] - item["current_stock"], 5.0),
                        "suggested_order_qty": max(item["min_stock"] * 2.0, 10.0),
                    }
                    for item in inventory_result["low_stock"]
                ]

        return AgentMessagePayload(
            sender=AgentName.OPERATIONS.value,
            recipient=step.agent,
            workflow_id=workflow_id,
            task_id=step.step_id,
            message_type="task_delegation",
            input_payload=payload,
            execution_status="pending",
            summary=f"Delegating action '{step.action}' to {step.agent}.",
        )


class DeterministicResultEvaluator(BaseResultEvaluator):
    """Evaluates intermediate findings, identifies constraints, and determines next routing decision."""

    def evaluate_step(
        self,
        step: PlanStep,
        result_payload: Dict[str, Any],
        goal: Optional[GoalUnderstanding] = None,
    ) -> StepEvaluation:
        # Check for explicit failure / error
        if "error" in result_payload and result_payload["error"]:
            return StepEvaluation(
                step_id=step.step_id,
                status="failed",
                criteria_met=False,
                discovered_constraints=[str(result_payload["error"])],
                decision="replan",
                summary=f"Step {step.step_id} failed with error: {result_payload['error']}",
                recommended_action="attempt_replan_or_fallback",
                evaluator_mode="deterministic",
            )

        discovered_constraints: List[str] = list(result_payload.get("constraints_detected", []))

        # Check for sensitive action requiring human approval (e.g. purchase orders created)
        purchase_orders = result_payload.get("purchase_orders", [])
        pending_pos = [po for po in purchase_orders if po.get("status") in ("pending_approval", "draft")]
        if pending_pos:
            total_spend = sum(po.get("total", 0.0) for po in pending_pos)
            return StepEvaluation(
                step_id=step.step_id,
                status="success",
                criteria_met=True,
                discovered_constraints=discovered_constraints,
                decision="request_approval",
                summary=(
                    f"Procurement drafted {len(pending_pos)} purchase order(s) totaling ${total_spend:.2f}. "
                    f"Human approval required before finalizing."
                ),
                recommended_action="pause_for_manager_approval",
                evaluator_mode="deterministic",
            )

        # Check for discovered constraint requiring replanning
        if discovered_constraints:
            if result_payload.get("status") == "partial_success":
                return StepEvaluation(
                    step_id=step.step_id,
                    status="partial_success",
                    criteria_met=False,
                    discovered_constraints=discovered_constraints,
                    decision="replan",
                    summary=f"Constraints detected in step {step.step_id}: {'; '.join(discovered_constraints)}",
                    recommended_action="replan_with_alternative_suppliers",
                    evaluator_mode="deterministic",
                )

        return StepEvaluation(
            step_id=step.step_id,
            status="success",
            criteria_met=True,
            discovered_constraints=discovered_constraints,
            decision="proceed",
            summary=f"Step {step.step_id} executed successfully.",
            recommended_action=None,
            evaluator_mode="deterministic",
        )


class DeterministicDynamicReplanner(BaseDynamicReplanner):
    """Formulates compensatory steps when constraints or failures occur."""

    def replan(
        self,
        current_plan: SupervisoryPlan,
        failed_step: PlanStep,
        evaluation: StepEvaluation,
        context: Dict[str, Any],
    ) -> SupervisoryPlan:
        new_steps: List[PlanStep] = []
        for s in current_plan.steps:
            if s.step_id == failed_step.step_id:
                s_copy = s.model_copy()
                s_copy.status = "replanned"
                new_steps.append(s_copy)

                # Insert compensatory step: retry with alternative options or relaxed constraints
                replan_id = f"{failed_step.step_id}_alt_{len(new_steps)}"
                new_steps.append(
                    PlanStep(
                        step_id=replan_id,
                        agent=failed_step.agent,
                        action=failed_step.action,
                        description=f"Alternative execution for {failed_step.action} after constraint discovery",
                        required_tools=list(failed_step.required_tools),
                        input_payload={
                            **failed_step.input_payload,
                            "prefer_alternative": True,
                            "relaxed_constraints": evaluation.discovered_constraints,
                        },
                        expected_outcome="Execution completed using secondary supplier or adapted parameters",
                        status="pending",
                    )
                )
            else:
                new_steps.append(s.model_copy())

        return SupervisoryPlan(
            plan_id=f"{current_plan.plan_id}_revised",
            goal=current_plan.goal,
            objective_type=current_plan.objective_type,
            steps=new_steps,
            current_step_index=current_plan.current_step_index,
            metadata={
                **current_plan.metadata,
                "replanned_at": datetime.utcnow().isoformat(),
                "reason": evaluation.summary,
            },
            planner_mode="deterministic",
        )
