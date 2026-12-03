"""Operations Manager Agent: the supervisory coordination layer for all workflows."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.agents.base import BaseAgent
from app.agents.interfaces import (
    BaseAgentDelegator,
    BaseDynamicReplanner,
    BaseGoalPlanner,
    BasePlanGenerator,
    BaseResultEvaluator,
)
from app.agents.supervisory_logic import (
    DeterministicAgentDelegator,
    DeterministicDynamicReplanner,
    DeterministicGoalPlanner,
    DeterministicPlanGenerator,
    DeterministicResultEvaluator,
)
from app.config import settings
from app.models.base import AgentName
from app.models.user import User
from app.schemas.ai import (
    AgentMessagePayload,
    GoalUnderstanding,
    PlanStep,
    StepEvaluation,
    SupervisoryPlan,
)
from app.services import finance as finance_service, insights, inventory as inventory_service
from app.utils.common import money

logger = logging.getLogger("bizpilot.operations")


class OperationsAgent(BaseAgent):
    name = AgentName.OPERATIONS.value
    purpose = "Coordinates specialised agents, prioritises problems and produces operational summaries."
    tools = [
        "get_sales_summary",
        "get_inventory_status",
        "get_recommendations",
        "create_purchase_order",
        "get_pending_purchases",
    ]

    def __init__(
        self,
        db: Session,
        planner: Optional[BaseGoalPlanner] = None,
        generator: Optional[BasePlanGenerator] = None,
        delegator: Optional[BaseAgentDelegator] = None,
        evaluator: Optional[BaseResultEvaluator] = None,
        replanner: Optional[BaseDynamicReplanner] = None,
        provider=None,
    ):
        super().__init__(db)
        self._provider = provider
        self._active_workflow_id: Optional[int] = None

        use_llm = provider is not None or not settings.demo_mode
        if use_llm:
            from app.agents.llm_supervisory import (
                LLMAgentDelegator,
                LLMDynamicReplanner,
                LLMGoalPlanner,
                LLMPlanGenerator,
                LLMResultEvaluator,
            )

            llm = self.get_ai_provider(provider)
            hook = self._on_llm_telemetry
            self.planner = planner or LLMGoalPlanner(provider=llm, telemetry_hook=hook)
            self.generator = generator or LLMPlanGenerator(provider=llm, telemetry_hook=hook)
            self.delegator = delegator or LLMAgentDelegator(provider=llm)
            self.evaluator = evaluator or LLMResultEvaluator(provider=llm, telemetry_hook=hook)
            self.replanner = replanner or LLMDynamicReplanner(provider=llm, telemetry_hook=hook)
        else:
            self.planner = planner or DeterministicGoalPlanner()
            self.generator = generator or DeterministicPlanGenerator()
            self.delegator = delegator or DeterministicAgentDelegator()
            self.evaluator = evaluator or DeterministicResultEvaluator()
            self.replanner = replanner or DeterministicDynamicReplanner()

    def _on_llm_telemetry(self, telemetry: Dict[str, Any]) -> None:
        self.log_llm_execution(
            provider_name=telemetry.get("provider", "unknown"),
            model_name=telemetry.get("model", "unknown"),
            summary=f"Operations Manager {telemetry.get('stage', 'reasoning')} via {telemetry.get('provider')}/{telemetry.get('model')}",
            duration_ms=telemetry.get("duration_ms", 0.0),
            prompt_tokens=telemetry.get("prompt_tokens", 0),
            completion_tokens=telemetry.get("completion_tokens", 0),
            total_tokens=telemetry.get("total_tokens", 0),
            status="success",
            mode=telemetry.get("mode", "llm_reasoning"),
            workflow_id=self._active_workflow_id,
        )

    def understand_goal(
        self, goal: str, context: Optional[Dict[str, Any]] = None, workflow_id: Optional[int] = None
    ) -> GoalUnderstanding:
        self._active_workflow_id = workflow_id
        self.log(
            f"Understanding business objective: '{goal}'",
            event_type="goal_analysis",
            workflow_id=workflow_id,
        )
        parsed = self.planner.understand_goal(goal, context)
        self.record_observation(
            summary=f"Objective analyzed: intent '{parsed.intent}', horizon {parsed.horizon_days}d.",
            evidence={"constraints": parsed.constraints, "criteria": parsed.success_criteria},
            workflow_id=workflow_id,
            mode=parsed.mode,
        )
        return parsed

    def create_plan(
        self,
        goal: GoalUnderstanding,
        available_agents: Optional[List[str]] = None,
        context: Optional[Dict[str, Any]] = None,
        workflow_id: Optional[int] = None,
    ) -> SupervisoryPlan:
        self._active_workflow_id = workflow_id
        agents = available_agents or [
            AgentName.DEMAND.value,
            AgentName.INVENTORY.value,
            AgentName.PROCUREMENT.value,
            AgentName.CUSTOMER.value,
            AgentName.OPERATIONS.value,
        ]
        plan = self.generator.generate_plan(goal, agents, context)
        self.log(
            f"Formulated dynamic execution plan {plan.plan_id} with {len(plan.steps)} step(s).",
            event_type="planning",
            detail={"steps": [s.model_dump() for s in plan.steps], "mode": plan.planner_mode},
            workflow_id=workflow_id,
        )
        return plan

    def delegate_step(
        self,
        step: PlanStep,
        workflow_id: Optional[int],
        shared_state: Dict[str, Any],
    ) -> AgentMessagePayload:
        msg = self.delegator.create_delegation_message(step, workflow_id, shared_state)
        return msg

    def evaluate_step(
        self,
        step: PlanStep,
        result_payload: Dict[str, Any],
        goal: Optional[GoalUnderstanding] = None,
        workflow_id: Optional[int] = None,
    ) -> StepEvaluation:
        self._active_workflow_id = workflow_id
        evaluation = self.evaluator.evaluate_step(step, result_payload, goal)
        self.log(
            f"Evaluated step {step.step_id}: {evaluation.decision.upper()} - {evaluation.summary}",
            event_type="evaluation",
            detail=evaluation.model_dump(),
            workflow_id=workflow_id,
        )
        return evaluation

    def replan_plan(
        self,
        current_plan: SupervisoryPlan,
        failed_step: PlanStep,
        evaluation: StepEvaluation,
        context: Dict[str, Any],
        workflow_id: Optional[int] = None,
    ) -> SupervisoryPlan:
        self._active_workflow_id = workflow_id
        revised = self.replanner.replan(current_plan, failed_step, evaluation, context)
        self.log(
            f"Replanned execution after constraint in {failed_step.step_id}. New steps: {len(revised.steps)}.",
            event_type="replanning",
            detail={"new_plan_id": revised.plan_id, "mode": revised.planner_mode},
            workflow_id=workflow_id,
        )
        return revised

    def evaluate_final_outcome(
        self,
        goal: Optional[GoalUnderstanding],
        step_results: Dict[str, Any],
        plan_steps_count: int,
        workflow_id: Optional[int] = None,
        provider=None,
    ) -> Dict[str, Any]:
        """Evaluate overall workflow outcome against objective criteria using AI when enabled."""
        has_errors = any("error" in r for r in step_results.values())
        achieved = not has_errors and len(step_results) >= plan_steps_count
        intent = goal.intent if goal else "custom"

        if self.is_ai_enabled(provider):
            llm = self.get_ai_provider(provider)
            prompt = (
                f"Evaluate final workflow outcome for business objective '{goal.raw_goal if goal else intent}'.\n"
                f"Steps executed: {len(step_results)}/{plan_steps_count}. Errors present: {has_errors}.\n"
                f"Criteria: {goal.success_criteria if goal else []}.\n"
                f"Provide a crisp 2-sentence executive summary of operational outcomes."
            )
            res = llm.generate_text(
                prompt=prompt,
                system_instruction="You are BizPilot Operations Manager AI. Summarize verified outcomes concisely.",
                max_output_tokens=150,
            )
            self.log_llm_execution(
                provider_name=res.provider,
                model_name=res.model,
                summary=f"Final outcome evaluated via {res.provider}/{res.model}",
                duration_ms=res.duration_ms,
                prompt_tokens=res.token_usage.prompt_tokens,
                completion_tokens=res.token_usage.completion_tokens,
                total_tokens=res.token_usage.total_tokens,
                mode="llm_reasoning",
                workflow_id=workflow_id,
            )
            return {
                "summary": res.text.strip() or f"Workflow '{intent}' completed ({len(step_results)} steps).",
                "objective_achieved": achieved,
                "mode": "llm_reasoning",
                "provider": res.provider,
                "model": res.model,
            }

        summary = (
            f"Supervisory workflow for objective '{intent}' completed with {len(step_results)} step(s) executed. "
            f"Goal achievement status: {'VERIFIED' if achieved else 'COMPLETED WITH EXCEPTIONS'}."
        )
        return {
            "summary": summary,
            "objective_achieved": achieved,
            "mode": "deterministic",
            "provider": "demo",
            "model": "deterministic",
        }

    def run_workflow(
        self,
        user: Optional[User],
        workflow: str = "demand_to_procurement",
        trigger: str = "manual",
        days_ahead: int = 1,
        product_ids: Optional[List[int]] = None,
        items: Optional[List[dict]] = None,
        goal: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ):
        from app.agents.workflows import run_workflow

        return run_workflow(
            self.db,
            workflow=workflow,
            user=user,
            trigger=trigger,
            days_ahead=days_ahead,
            product_ids=product_ids,
            items=items,
            goal=goal,
            idempotency_key=idempotency_key,
        )

    def daily_briefing(self) -> dict:
        self.log("Generating daily operational briefing.", event_type="task_started")
        summary_week = finance_service.financial_summary(self.db, date.today() - timedelta(days=6), date.today())
        today = finance_service.financial_summary(self.db, date.today(), date.today())
        low_stock = inventory_service.low_stock_items(self.db)
        expiring = inventory_service.expiring_items(self.db, within_days=5)
        recommendations = insights.generate_all(self.db)
        waste = finance_service.wastage_summary(self.db, date.today() - timedelta(days=6), date.today())
        lines = [
            f"Daily briefing for {date.today().isoformat()}",
            f"• Today: {today['revenue']:.0f} revenue from {today['orders']} order(s); gross profit {today['gross_profit']:.0f}.",
            f"• Last 7 days: {summary_week['revenue']:.0f} revenue, {summary_week['margin_pct']}% margin.",
            f"• Inventory value {money(inventory_service.total_stock_value(self.db))}; {len(low_stock)} low-stock item(s).",
            f"• {len(expiring)} ingredient(s) expiring within 5 days; 7-day wastage {waste['value']:.0f}.",
            f"• {len(recommendations)} new evidence-backed recommendation(s) generated.",
        ]
        briefing = "\n".join(lines)
        self.log(
            briefing,
            event_type="summary",
            detail={
                "revenue_today": today["revenue"],
                "recommendations": len(recommendations),
                "low_stock": len(low_stock),
            },
        )
        self.db.commit()
        return {
            "briefing": briefing,
            "today": today,
            "week": summary_week,
            "low_stock": len(low_stock),
            "expiring": len(expiring),
            "wastage": waste,
            "recommendations_created": len(recommendations),
            "generated_at": datetime.utcnow().isoformat(),
        }
