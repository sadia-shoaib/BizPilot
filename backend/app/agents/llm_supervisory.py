"""LLM-powered supervisory implementations for Operations Manager Agent."""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional
from uuid import uuid4

from app.agents.interfaces import (
    BaseAgentDelegator,
    BaseDynamicReplanner,
    BaseGoalPlanner,
    BasePlanGenerator,
    BaseResultEvaluator,
)
from app.agents.providers.base import LLMProvider
from app.agents.providers.factory import get_llm_provider
from app.agents.supervisory_logic import DeterministicAgentDelegator
from app.models.base import AgentName
from app.schemas.ai import (
    AgentMessagePayload,
    GoalUnderstanding,
    PlanStep,
    StepEvaluation,
    SupervisoryPlan,
)

logger = logging.getLogger("bizpilot.ai.supervisory")

TelemetryHook = Callable[[Dict[str, Any]], None]

KNOWN_AGENTS = [
    AgentName.DEMAND.value,
    AgentName.INVENTORY.value,
    AgentName.PROCUREMENT.value,
    AgentName.CUSTOMER.value,
    AgentName.OPERATIONS.value,
]

AGENT_ALLOWED_ACTIONS = {
    AgentName.DEMAND.value: ["forecast_demand", "analyze_slow_movers"],
    AgentName.INVENTORY.value: ["evaluate_shortages", "scan_expiry_risk", "audit_stock", "verify_inventory_deduction"],
    AgentName.PROCUREMENT.value: ["source_and_optimize"],
    AgentName.CUSTOMER.value: ["check_availability", "place_order", "get_order_status", "promote_expiring_specials"],
    AgentName.OPERATIONS.value: ["synthesize_prep_recommendations"],
}


def _emit_telemetry(provider: LLMProvider, hook: Optional[TelemetryHook], stage: str) -> None:
    if not hook:
        return
    usage = getattr(provider, "last_usage", None)
    hook(
        {
            "stage": stage,
            "provider": provider.name,
            "model": provider.model,
            "duration_ms": getattr(provider, "last_duration_ms", 0.0),
            "prompt_tokens": usage.prompt_tokens if usage else 0,
            "completion_tokens": usage.completion_tokens if usage else 0,
            "total_tokens": usage.total_tokens if usage else 0,
            "mode": "llm_reasoning",
        }
    )


class LLMGoalPlanner(BaseGoalPlanner):
    """Uses configured LLMProvider to parse business goals into structured objectives."""

    def __init__(self, provider: Optional[LLMProvider] = None, telemetry_hook: Optional[TelemetryHook] = None):
        self.provider = provider
        self.telemetry_hook = telemetry_hook

    def understand_goal(
        self,
        raw_goal: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> GoalUnderstanding:
        llm = self.provider or get_llm_provider()
        ctx = context or {}
        prompt = (
            f"Analyze the following canteen business goal and extract structured operational intent.\n"
            f"Goal: {raw_goal}\n"
            f"Context: {json.dumps(ctx, default=str)}\n\n"
            f"Return JSON with fields: intent (one of demand_and_supply, waste_mitigation, "
            f"inventory_recovery, supplier_recovery, order_fulfillment, custom), "
            f"horizon_days (1-14), constraints (object), success_criteria (list of strings), "
            f"confidence (0.0-1.0), reasoning (brief concise summary)."
        )
        data = llm.generate_structured(
            prompt=prompt,
            schema=GoalUnderstanding,
            system_instruction=(
                "You are BizPilot's Operations Manager AI. Parse business goals accurately "
                "without inventing data. Keep reasoning concise."
            ),
        )
        _emit_telemetry(llm, self.telemetry_hook, "goal_analysis")

        horizon = int(data.get("horizon_days") or ctx.get("days_ahead") or 1)
        horizon = max(1, min(horizon, 14))
        target_entities = dict(data.get("target_entities") or {})
        if "product_ids" in ctx and "product_ids" not in target_entities:
            target_entities["product_ids"] = ctx["product_ids"]
        if "items" in ctx and "items" not in target_entities:
            target_entities["items"] = ctx["items"]

        constraints = dict(data.get("constraints") or {})
        for k, v in (ctx.get("constraints") or {}).items():
            constraints.setdefault(k, v)

        return GoalUnderstanding(
            raw_goal=raw_goal,
            intent=str(data.get("intent") or "custom"),
            horizon_days=horizon,
            target_entities=target_entities,
            constraints=constraints,
            success_criteria=list(data.get("success_criteria") or ["plan_executed", "results_verified"]),
            confidence=min(max(float(data.get("confidence", 0.9)), 0.0), 1.0),
            reasoning=str(data.get("reasoning") or "Parsed business objective via AI reasoning."),
            mode="llm_reasoning",
        )


class LLMPlanGenerator(BasePlanGenerator):
    """Uses configured LLMProvider to formulate bounded, executable multi-agent plans."""

    def __init__(self, provider: Optional[LLMProvider] = None, telemetry_hook: Optional[TelemetryHook] = None):
        self.provider = provider
        self.telemetry_hook = telemetry_hook

    def generate_plan(
        self,
        goal: GoalUnderstanding,
        available_agents: List[str],
        context: Optional[Dict[str, Any]] = None,
    ) -> SupervisoryPlan:
        llm = self.provider or get_llm_provider()
        ctx = context or {}
        prompt = (
            f"Create a bounded multi-agent execution plan for this business goal.\n"
            f"Goal: {goal.raw_goal}\n"
            f"Intent: {goal.intent}\n"
            f"Horizon: {goal.horizon_days} days\n"
            f"Constraints: {json.dumps(goal.constraints)}\n"
            f"Available agents and allowed actions: {json.dumps(AGENT_ALLOWED_ACTIONS)}\n"
            f"Context: {json.dumps(ctx, default=str)}\n\n"
            f"Return JSON with plan_id, objective_type, and steps (list of 2-4 PlanStep objects with "
            f"step_id, agent, action, description, required_tools, input_payload, expected_outcome)."
        )
        data = llm.generate_structured(
            prompt=prompt,
            schema=SupervisoryPlan,
            system_instruction=(
                "You are BizPilot's Operations Manager AI. Select ONLY valid agent names and allowed actions "
                "from the provided map. Never invent SQL or unauthorized tools."
            ),
            thinking_level="HIGH",
        )
        _emit_telemetry(llm, self.telemetry_hook, "planning")

        raw_steps = data.get("steps") or []
        validated_steps: List[PlanStep] = []
        for idx, st in enumerate(raw_steps[:6], start=1):
            agent_name = st.get("agent")
            if agent_name not in KNOWN_AGENTS:
                agent_name = AgentName.OPERATIONS.value
            allowed_actions = AGENT_ALLOWED_ACTIONS.get(agent_name, [])
            action = st.get("action")
            if action not in allowed_actions and allowed_actions:
                action = allowed_actions[0]

            input_payload = dict(st.get("input_payload") or {})
            if agent_name == AgentName.DEMAND.value and action == "forecast_demand":
                input_payload.setdefault("days_ahead", goal.horizon_days)
                if goal.target_entities.get("product_ids"):
                    input_payload.setdefault("product_ids", goal.target_entities["product_ids"])
            elif agent_name == AgentName.PROCUREMENT.value:
                input_payload.setdefault("constraints", goal.constraints)
            elif agent_name == AgentName.CUSTOMER.value and goal.target_entities.get("items"):
                input_payload.setdefault("items", goal.target_entities["items"])

            validated_steps.append(
                PlanStep(
                    step_id=str(st.get("step_id") or f"step_{idx}"),
                    agent=agent_name,
                    action=str(action),
                    description=str(st.get("description") or f"Execute {action}"),
                    required_tools=list(st.get("required_tools") or []),
                    input_payload=input_payload,
                    expected_outcome=str(st.get("expected_outcome") or "Step completed"),
                )
            )

        if not validated_steps:
            from app.agents.supervisory_logic import DeterministicPlanGenerator

            fallback = DeterministicPlanGenerator().generate_plan(goal, available_agents, ctx)
            fallback.planner_mode = "llm_reasoning"
            return fallback

        plan_id = str(data.get("plan_id") or f"plan_llm_{uuid4().hex[:8]}")
        return SupervisoryPlan(
            plan_id=plan_id,
            goal=goal.raw_goal,
            objective_type=str(data.get("objective_type") or goal.intent),
            steps=validated_steps,
            current_step_index=0,
            metadata={"horizon_days": goal.horizon_days, "constraints": goal.constraints, "provider": llm.name},
            planner_mode="llm_reasoning",
        )


class LLMAgentDelegator(BaseAgentDelegator):
    """Wraps deterministic payload-linking with LLM-aware delegation context."""

    def __init__(self, provider: Optional[LLMProvider] = None):
        self.provider = provider
        self._linker = DeterministicAgentDelegator()

    def create_delegation_message(
        self,
        step: PlanStep,
        workflow_id: Optional[int],
        shared_state: Dict[str, Any],
    ) -> AgentMessagePayload:
        return self._linker.create_delegation_message(step, workflow_id, shared_state)


class LLMResultEvaluator(BaseResultEvaluator):
    """Evaluates intermediate step outputs using configured LLMProvider while enforcing safety gates."""

    def __init__(self, provider: Optional[LLMProvider] = None, telemetry_hook: Optional[TelemetryHook] = None):
        self.provider = provider
        self.telemetry_hook = telemetry_hook

    def evaluate_step(
        self,
        step: PlanStep,
        result_payload: Dict[str, Any],
        goal: Optional[GoalUnderstanding] = None,
    ) -> StepEvaluation:
        # Hard governance rule: Pending Purchase Orders ALWAYS require human approval
        purchase_orders = result_payload.get("purchase_orders", [])
        pending_pos = [po for po in purchase_orders if po.get("status") in ("pending_approval", "draft")]
        if pending_pos:
            total_spend = sum(po.get("total", 0.0) for po in pending_pos)
            return StepEvaluation(
                step_id=step.step_id,
                status="success",
                criteria_met=True,
                discovered_constraints=list(result_payload.get("constraints_detected", [])),
                decision="request_approval",
                summary=(
                    f"AI Governance Gate: {len(pending_pos)} purchase order(s) totaling ${total_spend:.2f} "
                    f"require owner/manager approval before finalization."
                ),
                recommended_action="pause_for_manager_approval",
                evaluator_mode="llm_reasoning",
            )

        llm = self.provider or get_llm_provider()
        prompt = (
            f"Evaluate the execution result of workflow step '{step.step_id}' ({step.agent}: {step.action}).\n"
            f"Expected Outcome: {step.expected_outcome}\n"
            f"Goal Criteria: {goal.success_criteria if goal else []}\n"
            f"Step Output Summary: {json.dumps(result_payload, default=str)[:1500]}\n\n"
            f"Return JSON with status (success|partial_success|blocked|failed), criteria_met (bool), "
            f"discovered_constraints (list), decision (proceed|replan|halt), summary, recommended_action."
        )
        data = llm.generate_structured(
            prompt=prompt,
            schema=StepEvaluation,
            system_instruction=(
                "You are BizPilot's Operations Manager AI. Evaluate step outcomes strictly against "
                "observed data. Decide 'replan' if errors or blocking constraints appeared, otherwise 'proceed'."
            ),
        )
        _emit_telemetry(llm, self.telemetry_hook, "evaluation")

        has_error = bool(result_payload.get("error"))
        constraints = list(data.get("discovered_constraints") or result_payload.get("constraints_detected") or [])
        decision = str(data.get("decision") or ("replan" if has_error else "proceed")).lower()
        if decision not in ("proceed", "replan", "request_approval", "halt"):
            decision = "replan" if has_error else "proceed"
        if has_error and decision == "proceed":
            decision = "replan"

        status_val = str(data.get("status") or ("failed" if has_error else "success")).lower()
        if status_val not in ("success", "partial_success", "blocked", "failed"):
            status_val = "failed" if has_error else "success"

        return StepEvaluation(
            step_id=step.step_id,
            status=status_val,
            criteria_met=bool(data.get("criteria_met", not has_error)),
            discovered_constraints=[str(c) for c in constraints],
            decision=decision,
            summary=str(data.get("summary") or f"AI evaluated step {step.step_id}: {decision}"),
            recommended_action=data.get("recommended_action"),
            evaluator_mode="llm_reasoning",
        )


class LLMDynamicReplanner(BaseDynamicReplanner):
    """Generates adaptive recovery steps via LLMProvider when blockers or constraints occur."""

    def __init__(self, provider: Optional[LLMProvider] = None, telemetry_hook: Optional[TelemetryHook] = None):
        self.provider = provider
        self.telemetry_hook = telemetry_hook

    def replan(
        self,
        current_plan: SupervisoryPlan,
        failed_step: PlanStep,
        evaluation: StepEvaluation,
        context: Dict[str, Any],
    ) -> SupervisoryPlan:
        llm = self.provider or get_llm_provider()
        prompt = (
            f"Replan execution after blocker/constraint in step '{failed_step.step_id}' ({failed_step.agent}).\n"
            f"Evaluation summary: {evaluation.summary}\n"
            f"Discovered constraints: {evaluation.discovered_constraints}\n"
            f"Current plan goal: {current_plan.goal}\n"
            f"Allowed actions per agent: {json.dumps(AGENT_ALLOWED_ACTIONS)}\n\n"
            f"Return JSON with plan_id, rationale, and recovery steps."
        )
        data = llm.generate_structured(
            prompt=prompt,
            schema=SupervisoryPlan,
            system_instruction=(
                "You are BizPilot's Operations Manager AI. Produce bounded compensatory steps to recover "
                "using alternative suppliers or adapted actions."
            ),
            thinking_level="HIGH",
        )
        _emit_telemetry(llm, self.telemetry_hook, "replanning")

        new_steps: List[PlanStep] = []
        for s in current_plan.steps:
            if s.step_id == failed_step.step_id:
                s_copy = s.model_copy()
                s_copy.status = "replanned"
                new_steps.append(s_copy)
                recovery_steps = data.get("steps") or []
                if recovery_steps:
                    rs = recovery_steps[0]
                    new_steps.append(
                        PlanStep(
                            step_id=f"{failed_step.step_id}_ai_alt_{len(new_steps)}",
                            agent=rs.get("agent") if rs.get("agent") in KNOWN_AGENTS else failed_step.agent,
                            action=rs.get("action") if rs.get("action") in AGENT_ALLOWED_ACTIONS.get(failed_step.agent, []) else failed_step.action,
                            description=str(rs.get("description") or f"AI-adapted recovery for {failed_step.action}"),
                            required_tools=list(failed_step.required_tools),
                            input_payload={
                                **failed_step.input_payload,
                                "prefer_alternative": True,
                                "relaxed_constraints": evaluation.discovered_constraints,
                            },
                            expected_outcome=str(rs.get("expected_outcome") or "Recovery completed via AI adaptation"),
                            status="pending",
                        )
                    )
                else:
                    new_steps.append(
                        PlanStep(
                            step_id=f"{failed_step.step_id}_ai_alt_{len(new_steps)}",
                            agent=failed_step.agent,
                            action=failed_step.action,
                            description=f"AI adaptive retry for {failed_step.action}",
                            required_tools=list(failed_step.required_tools),
                            input_payload={
                                **failed_step.input_payload,
                                "prefer_alternative": True,
                                "relaxed_constraints": evaluation.discovered_constraints,
                            },
                            expected_outcome="Recovery completed with alternative supplier/parameters",
                            status="pending",
                        )
                    )
            else:
                new_steps.append(s.model_copy())

        return SupervisoryPlan(
            plan_id=f"{current_plan.plan_id}_ai_revised",
            goal=current_plan.goal,
            objective_type=current_plan.objective_type,
            steps=new_steps,
            current_step_index=current_plan.current_step_index,
            metadata={
                **current_plan.metadata,
                "replanned_at": datetime.utcnow().isoformat(),
                "reason": evaluation.summary,
                "provider": llm.name,
            },
            planner_mode="llm_reasoning",
        )
