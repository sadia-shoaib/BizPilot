"""AI assistant, recommendation, agent and workflow schemas."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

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
    mode: str  # "demo" (rule-based) or "llm"
    provider: str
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


class WorkflowRunRequest(BaseModel):
    workflow: str = Field(default="demand_to_procurement")
    product_ids: Optional[List[int]] = None
    days_ahead: int = Field(default=1, ge=1, le=14)
    items: Optional[List[Dict[str, Any]]] = None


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
