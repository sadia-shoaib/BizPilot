"""Assistant orchestration: live LLM when configured, honest demo mode otherwise."""
from __future__ import annotations

import logging
from typing import List, Optional

from sqlalchemy.orm import Session

from app.agents import demo_brain
from app.agents.llm import LLMError, run_llm_agent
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
    try:
        return run_llm_agent(db, ctx, message, history, channel=channel)
    except Exception as exc:  # network, quota, provider errors
        logger.warning("LLM call failed, falling back to demo engine: %s", exc)
        result = demo_brain.answer(db, ctx, message, history)
        result["mode"] = "demo-fallback"
        result["provider"] = "rule-based demo engine (LLM unavailable)"
        result["disclaimer"] = (
            f"Live {settings.effective_llm_provider} model could not be reached "
            f"({type(exc).__name__}); this answer was produced by the deterministic demo engine."
        )
        return result
