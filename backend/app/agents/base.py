"""Base class for the specialised agents with shared activity logging."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.intelligence import AgentActivity


class BaseAgent:
    name: str = "Agent"
    purpose: str = ""
    tools: List[str] = []

    def __init__(self, db: Session):
        self.db = db

    def log(
        self,
        message: str,
        event_type: str = "info",
        status: str = "success",
        tool: Optional[str] = None,
        detail: Optional[Dict[str, Any]] = None,
        workflow_id: Optional[int] = None,
    ) -> AgentActivity:
        activity = AgentActivity(
            agent=self.name,
            event_type=event_type,
            message=message,
            status=status,
            tool_name=tool,
            detail=detail,
            workflow_id=workflow_id,
        )
        self.db.add(activity)
        self.db.flush()
        return activity
