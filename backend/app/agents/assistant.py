"""Assistant orchestration: configured LLMProvider when enabled, explicit rule-based demo mode otherwise.

Live provider failures (missing credentials, unreachable Ollama server, quota errors)
propagate transparently instead of silently falling back to simulated or mock responses.
"""
from __future__ import annotations

import logging
from typing import List, Optional

from sqlalchemy.orm import Session

from app.agents import demo_brain
from app.agents.llm import run_llm_agent
from app.config import settings
from app.tools.registry import ToolContext

logger = logging.getLogger("bizpilot.assistant")


def chat(
    db: Session,
    ctx: ToolContext,
    message: str,
    history: Optional[List[dict]] = None,
    channel: str = "assistant",
) -> dict:
    history = history or []
    if settings.demo_mode:
        return demo_brain.answer(db, ctx, message, history)
    return run_llm_agent(db, ctx, message, history, channel=channel)
