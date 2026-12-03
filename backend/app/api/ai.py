"""AI assistant and multi-provider diagnostic endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.agents.assistant import chat as run_chat
from app.agents.gcp_verifier import verify_gcp_setup
from app.agents.providers import (
    LLMAuthenticationError,
    LLMError,
    LLMProviderUnavailableError,
    LLMQuotaError,
    get_active_provider_info,
    get_llm_provider,
)
from app.config import settings
from app.database import get_db
from app.models.user import User
from app.schemas.ai import ChatRequest, ChatResponse
from app.security import get_current_user, require_roles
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
    try:
        result = run_chat(
            db,
            ctx,
            payload.message,
            [turn.model_dump() for turn in payload.history],
            channel=channel,
        )
    except LLMAuthenticationError as exc:
        db.commit()
        raise HTTPException(status_code=503, detail=f"AI provider authentication required: {exc}")
    except LLMProviderUnavailableError as exc:
        db.commit()
        raise HTTPException(status_code=503, detail=f"AI provider unavailable: {exc}")
    except LLMQuotaError as exc:
        db.commit()
        raise HTTPException(status_code=429, detail=f"AI provider rate/quota limit reached: {exc}")
    except LLMError as exc:
        db.commit()
        raise HTTPException(status_code=502, detail=f"AI provider error: {exc}")

    db.commit()
    return ChatResponse(
        reply=result["reply"],
        mode=result["mode"],
        provider=result["provider"],
        model=result.get("model"),
        token_usage=result.get("token_usage"),
        duration_ms=result.get("duration_ms"),
        tools_used=result.get("tools_used", []),
        suggestions=result.get("suggestions", []),
        disclaimer=result.get("disclaimer"),
    )


@router.get("/status")
def ai_status(_: User = Depends(get_current_user)):
    channel_tool_counts = {
        channel: len(tools_for(channel)) for channel in ("assistant", "workflow", "customer")
    }
    provider = settings.effective_llm_provider
    mode = "demo" if settings.demo_mode else ("mock" if provider == "mock" else "live")

    if settings.demo_mode:
        note = (
            "Demo mode active. The assistant runs a deterministic, tool-grounded "
            "rule engine and labels every answer as demo mode."
        )
        health_info = {
            "status": "healthy",
            "authenticated": True,
            "message": "Deterministic rule-based demo engine active.",
        }
    elif provider == "mock":
        note = "Mock AI provider active for automated offline testing."
        health_info = get_llm_provider("mock").health_check().to_dict()
    else:
        note = f"Live AI provider '{provider}' ({settings.active_llm_model}) configured with authorized tools only."
        if provider == "openai":
            health_info = {
                "status": "healthy" if bool(settings.openai_api_key) else "unconfigured",
                "authenticated": bool(settings.openai_api_key),
                "message": "OpenAI API configured." if settings.openai_api_key else "OPENAI_API_KEY not set.",
            }
        else:
            health_info = get_llm_provider(provider).health_check().to_dict()

    return {
        "mode": mode,
        "provider": provider,
        "model": settings.active_llm_model,
        "requested_provider": settings.llm_provider,
        "health": health_info,
        "available_tools": channel_tool_counts,
        "supported_providers": ["demo", "mock", "gemini", "vertex_ai", "ollama"],
        "note": note,
    }


@router.get("/providers/health")
def providers_health(_: User = Depends(require_roles("admin", "manager"))):
    """Check readiness and authentication status of all supported AI providers (never exposes keys)."""
    info = get_active_provider_info()
    providers = {
        name: get_llm_provider(name).health_check().to_dict()
        for name in ("mock", "gemini", "vertex_ai", "ollama")
    }
    return {
        "active": {
            "provider": settings.effective_llm_provider,
            "model": settings.active_llm_model,
            "mode": "demo" if settings.demo_mode else ("mock" if settings.effective_llm_provider == "mock" else "live"),
        },
        "providers": providers,
        "gcp_vertex_setup": verify_gcp_setup(),
        "factory_diagnostic": info,
    }
