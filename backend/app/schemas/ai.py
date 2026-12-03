"""AI assistant, recommendation, agent and workflow schemas."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional, Self

from pydantic import BaseModel, Field, model_validator

from app.models.base import RecommendationStatus
from app.schemas.common import ORMModel


class ChatTurn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    history: List[ChatTurn] = []
    session_id: Optional[str] = None


class ToolTrace(BaseModel):
    tool: str
    arguments: Dict[str, Any] = {}
    result_preview: str = ""


class ChatResponse(BaseModel):
    reply: str
    mode: str  # "demo" (rule-based), "mock", or "llm"
    provider: str
    model: Optional[str] = None
    token_usage: Optional[Dict[str, int]] = None
    duration_ms: Optional[float] = None
    tools_used: List[ToolTrace] = []
    suggestions: List[str] = []
    disclaimer: Optional[str] = None


class RecommendationOut(ORMModel):
    id: int
    agent: str
    title: str
    problem: str
    evidence: Dict[str, Any] = {}
    reasoning: str
    suggested_action: str
    expected_impact: str
    confidence: float
    priority: str
    status: str
    recommendation_type: str
    created_at: datetime
    acted_at: Optional[datetime] = None


class RecommendationAction(BaseModel):
    action: str = Field(pattern="^(accept|reject|defer)$")
    comment: Optional[str] = ""


class AgentInfo(BaseModel):
    name: str
    purpose: str
    status: str
    current_task: Optional[str] = None
    last_activity: Optional[datetime] = None
    tasks_completed: int = 0
    tools: List[str] = []
    recent_activities: List[dict] = []


class ActivityOut(ORMModel):
    id: int
    agent: str
    event_type: str
    message: str
    status: str
    tool_name: Optional[str] = None
    detail: Optional[Dict[str, Any]] = None
    workflow_id: Optional[int] = None
    created_at: datetime


class WorkflowOut(ORMModel):
    id: int
    workflow_name: str
    trigger: str
    status: str
    started_at: datetime
    finished_at: Optional[datetime] = None
    state: Dict[str, Any] = {}
    error: Optional[str] = None


class GoalUnderstanding(BaseModel):
    raw_goal: str
    intent: str = Field(default="custom", description="Intent type, e.g. demand_and_supply, waste_mitigation, inventory_recovery, order_fulfillment, custom")
    horizon_days: int = Field(default=1, ge=1, le=14)
    target_entities: Dict[str, List[Any]] = Field(default_factory=dict)
    constraints: Dict[str, Any] = Field(default_factory=dict)
    success_criteria: List[str] = Field(default_factory=list)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    reasoning: str = Field(default="")
    mode: str = Field(default="deterministic", pattern="^(deterministic|llm_reasoning)$")


class PlanStep(BaseModel):
    step_id: str
    agent: str
    action: str
    description: str = ""
    required_tools: List[str] = Field(default_factory=list)
    input_payload: Dict[str, Any] = Field(default_factory=dict)
    expected_outcome: str = ""
    status: str = Field(default="pending", pattern="^(pending|in_progress|completed|failed|skipped|replanned)$")
    retry_count: int = Field(default=0, ge=0)
    max_retries: int = Field(default=2, ge=0)


class SupervisoryPlan(BaseModel):
    plan_id: str
    goal: str
    objective_type: str = "custom"
    steps: List[PlanStep] = Field(default_factory=list)
    current_step_index: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    planner_mode: str = Field(default="deterministic", pattern="^(deterministic|llm_reasoning)$")


class AgentMessagePayload(BaseModel):
    sender: str
    recipient: str
    workflow_id: Optional[int] = None
    correlation_id: Optional[int] = None
    task_id: Optional[str] = None
    message_type: str = Field(
        pattern="^(task_delegation|task_result|constraint_alert|investigation_request|evaluation_feedback|replan_directive|approval_request)$"
    )
    input_payload: Dict[str, Any] = Field(default_factory=dict)
    output_payload: Dict[str, Any] = Field(default_factory=dict)
    execution_status: str = Field(default="pending", pattern="^(pending|success|warning|error)$")
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    summary: str = ""

    @model_validator(mode="after")
    def sync_correlation_id(self) -> Self:
        if self.correlation_id is None and self.workflow_id is not None:
            self.correlation_id = self.workflow_id
        elif self.workflow_id is None and self.correlation_id is not None:
            self.workflow_id = self.correlation_id
        return self


class StepEvaluation(BaseModel):
    step_id: str
    status: str = Field(pattern="^(success|partial_success|blocked|failed)$")
    criteria_met: bool = True
    discovered_constraints: List[str] = Field(default_factory=list)
    decision: str = Field(pattern="^(proceed|replan|request_approval|halt)$")
    summary: str = ""
    recommended_action: Optional[str] = None
    evaluator_mode: str = Field(default="deterministic", pattern="^(deterministic|llm_reasoning)$")


class ApprovalDetails(BaseModel):
    approval_id: Optional[int] = None
    request_type: str = "purchase_order"
    reference_id: Optional[int] = None
    title: str = ""
    summary: str = ""
    payload: Dict[str, Any] = Field(default_factory=dict)
    status: str = Field(default="pending", pattern="^(pending|approved|rejected)$")
    decision_by: Optional[int] = None
    decision_comment: Optional[str] = None
    resumed: bool = False


class SupervisoryWorkflowStateSchema(BaseModel):
    workflow_id: Optional[int] = None
    raw_goal: Optional[str] = None
    goal: Optional[GoalUnderstanding] = None
    plan: Optional[SupervisoryPlan] = None
    current_step_index: int = Field(default=0, ge=0)
    agent_messages: List[AgentMessagePayload] = Field(default_factory=list)
    step_results: Dict[str, Any] = Field(default_factory=dict)
    evaluation_history: List[StepEvaluation] = Field(default_factory=list)
    replan_count: int = Field(default=0, ge=0)
    max_replans: int = Field(default=3, ge=1)
    max_steps: int = Field(default=10, ge=1)
    is_paused_for_approval: bool = False
    approval_requests: List[ApprovalDetails] = Field(default_factory=list)
    final_summary: str = ""
    objective_achieved: bool = False
    stage: str = "initialized"
    idempotency_key: Optional[str] = None
    error: Optional[str] = None


class WorkflowRunRequest(BaseModel):
    workflow: Optional[str] = Field(default="demand_to_procurement")
    goal: Optional[str] = Field(default=None, max_length=1000)
    product_ids: Optional[List[int]] = None
    days_ahead: int = Field(default=1, ge=1, le=14)
    items: Optional[List[Dict[str, Any]]] = None
    idempotency_key: Optional[str] = Field(default=None, max_length=128)


class WorkflowResumeRequest(BaseModel):
    approved: Optional[bool] = None
    decision: Optional[str] = Field(default=None, pattern="^(approved|rejected)$")
    comment: Optional[str] = ""
    notes: Optional[str] = ""

    @model_validator(mode="after")
    def normalize_fields(self) -> Self:
        if self.approved is None:
            if self.decision:
                self.approved = (self.decision.lower() == "approved")
            else:
                self.approved = True
        if not self.comment and self.notes:
            self.comment = self.notes
        return self


class SupervisoryWorkflowOut(ORMModel):
    id: int
    workflow_name: str
    trigger: str
    status: str
    started_at: datetime
    finished_at: Optional[datetime] = None
    state: Dict[str, Any] = {}
    error: Optional[str] = None
    goal: Optional[Dict[str, Any]] = None
    plan: Optional[Dict[str, Any]] = None
    agent_messages: List[Dict[str, Any]] = []
    evaluation_history: List[Dict[str, Any]] = []
    approval_requests: List[Dict[str, Any]] = []
    objective_achieved: bool = False


class ApprovalOut(ORMModel):
    id: int
    request_type: str
    reference_id: Optional[int] = None
    title: str
    summary: str
    payload: Dict[str, Any] = {}
    status: str
    requested_by_agent: str
    created_at: datetime
    reviewed_at: Optional[datetime] = None
    review_comment: Optional[str] = None


class ForecastOut(ORMModel):
    id: int
    product_id: int
    forecast_date: date
    predicted_quantity: float
    lower_bound: float
    upper_bound: float
    confidence: float
    model_name: str
    generated_at: datetime
    actual_quantity: Optional[float] = None
    product_name: Optional[str] = None


class SettingsUpdate(BaseModel):
    values: Dict[str, str]


class ReseedRequest(BaseModel):
    confirm: bool = False
