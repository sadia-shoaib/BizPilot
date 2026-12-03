"""Provider factory and registration for multi-provider AI architecture."""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from app.agents.providers.base import LLMProvider, ProviderHealth
from app.agents.providers.gemini_developer import GeminiDeveloperProvider
from app.agents.providers.mock import MockProvider
from app.agents.providers.ollama import OllamaProvider
from app.agents.providers.vertex_ai import VertexAIProvider
from app.config import settings

logger = logging.getLogger("bizpilot.ai.factory")

_PROVIDER_INSTANCES: Dict[str, LLMProvider] = {}


def get_llm_provider(provider_name: Optional[str] = None) -> LLMProvider:
    """Return an initialized LLMProvider instance based on configuration or explicit name."""
    name = (provider_name or settings.llm_provider or "mock").strip().lower()

    # Normalize aliases
    if name in ("demo", "mock"):
        name = "mock"
    elif name in ("vertex", "vertex_ai", "enterprise"):
        name = "vertex_ai"
    elif name in ("gemini", "gemini_developer"):
        name = "gemini"
    elif name in ("ollama", "local"):
        name = "ollama"

    if name == "mock":
        return MockProvider()
    elif name == "gemini":
        return GeminiDeveloperProvider()
    elif name == "vertex_ai":
        return VertexAIProvider()
    elif name == "ollama":
        return OllamaProvider()
    else:
        logger.warning("Unrecognized LLM provider '%s', defaulting to mock provider", name)
        return MockProvider()


def get_active_provider_info() -> Dict[str, Any]:
    """Return diagnostic metadata about the current AI provider configuration without secrets."""
    provider = get_llm_provider()
    health = provider.health_check()

    # Determine status details
    return {
        "active_provider": provider.name,
        "active_model": provider.model,
        "is_mock": provider.name == "mock",
        "demo_mode": provider.name == "mock",
        "status": health.status,
        "authenticated": health.authenticated,
        "message": health.message,
        "details": health.details,
        "supported_providers": ["mock", "gemini", "vertex_ai", "ollama"],
    }
