"""AI assistant endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.agents.assistant import chat as run_chat
from app.config import settings
from app.database import get_db
from app.models.user import User
from app.schemas.ai import ChatRequest, ChatResponse
from app.security import get_current_user
from app.tools.registry import ToolContext, tools_for
from app.utils.common import SlidingWindowLimiter

router = APIRouter(prefix="/ai", tags=["AI Assistant"])
chat_limiter = SlidingWindowLimiter(settings.chat_rate_limit_per_minute)


@router.post("/chat", response_model=ChatResponse)
def chat(
    payload: ChatRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    allowed, retry_after = chat_limiter.allow(f"user:{user.id}")
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Too many messages. Retry in {retry_after}s.",
            headers={"Retry-After": str(retry_after)},
        )
    channel = "customer" if user.role_name == "customer" else "assistant"
    ctx = ToolContext(user=user, role=user.role_name, db=db, channel=channel)
    result = run_chat(
        db,
        ctx,
        payload.message,
        [turn.model_dump() for turn in payload.history],
        channel=channel,
    )
    db.commit()
    return ChatResponse(
        reply=result["reply"],
        mode=result["mode"],
        provider=result["provider"],
        tools_used=result.get("tools_used", []),
        suggestions=result.get("suggestions", []),
        disclaimer=result.get("disclaimer"),
    )


@router.get("/status")
def ai_status(_: User = Depends(get_current_user)):
    channel_tool_counts = {
        channel: len(tools_for(channel)) for channel in ("assistant", "workflow", "customer")
    }
    return {
        "mode": "demo" if settings.demo_mode else "live",
        "provider": settings.effective_llm_provider,
        "model": (
            "rule-based demo engine"
            if settings.demo_mode
            else (settings.openai_model if settings.effective_llm_provider == "openai" else settings.gemini_model)
        ),
        "requested_provider": settings.llm_provider,
        "available_tools": channel_tool_counts,
        "note": (
            "No LLM API key configured. The assistant runs a deterministic, tool-grounded "
            "rule engine and labels every answer as demo mode."
            if settings.demo_mode
            else "Live LLM function calling is enabled with authorized tools only."
        ),
    }
