"""Provider-independent interfaces for supervisory agent operations.

Defines the contracts for:
- Goal Planner (goal understanding & objective parsing)
- Plan Generator (dynamic plan generation)
- Agent Delegator (task delegation & message formatting)
- Result Evaluator (intermediate evaluation & constraint detection)
- Dynamic Replanner (adaptive replanning upon constraint/blocker discovery)

These interfaces allow either deterministic heuristics (for offline tests/dev)
or genuine LLM-powered reasoning (e.g. Gemini) to be plugged in interchangeably.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from app.schemas.ai import (
    AgentMessagePayload,
    GoalUnderstanding,
    PlanStep,
    StepEvaluation,
    SupervisoryPlan,
)


class BaseGoalPlanner(ABC):
    """Interface for parsing high-level business goals into structured objectives."""

    @abstractmethod
    def understand_goal(
        self,
        raw_goal: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> GoalUnderstanding:
        """Parse natural language goal into structured domain, constraints, and criteria."""
        pass


class BasePlanGenerator(ABC):
    """Interface for generating multi-step execution plans across specialized agents."""

    @abstractmethod
    def generate_plan(
        self,
        goal: GoalUnderstanding,
        available_agents: List[str],
        context: Optional[Dict[str, Any]] = None,
    ) -> SupervisoryPlan:
        """Synthesize an ordered, bounded plan with agent assignments and success criteria."""
        pass


class BaseAgentDelegator(ABC):
    """Interface for formulating structured task delegation payloads to specialized agents."""

    @abstractmethod
    def create_delegation_message(
        self,
        step: PlanStep,
        workflow_id: Optional[int],
        shared_state: Dict[str, Any],
    ) -> AgentMessagePayload:
        """Generate structured inter-agent task delegation message."""
        pass


class BaseResultEvaluator(ABC):
    """Interface for evaluating intermediate step results against success criteria."""

    @abstractmethod
    def evaluate_step(
        self,
        step: PlanStep,
        result_payload: Dict[str, Any],
        goal: Optional[GoalUnderstanding] = None,
    ) -> StepEvaluation:
        """Evaluate agent output, detect new constraints, and decide next action (proceed/replan/approval)."""
        pass


class BaseDynamicReplanner(ABC):
    """Interface for dynamically revising the plan when constraints or failures occur."""

    @abstractmethod
    def replan(
        self,
        current_plan: SupervisoryPlan,
        failed_step: PlanStep,
        evaluation: StepEvaluation,
        context: Dict[str, Any],
    ) -> SupervisoryPlan:
        """Generate adaptive plan steps to recover from blocker or address new constraints."""
        pass
