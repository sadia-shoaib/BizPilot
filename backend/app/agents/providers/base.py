"""Base abstractions and schemas for multi-provider AI integration."""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Type, Union

from pydantic import BaseModel


@dataclass
class ToolCall:
    name: str
    arguments: Dict[str, Any]
    id: Optional[str] = None


@dataclass
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def to_dict(self) -> Dict[str, int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
        }


@dataclass
class LLMResult:
    text: str = ""
    tool_calls: List[ToolCall] = field(default_factory=list)
    token_usage: TokenUsage = field(default_factory=TokenUsage)
    model: str = ""
    provider: str = ""
    duration_ms: float = 0.0
    raw: Optional[Any] = None
    is_mock: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "tool_calls": [
                {"name": t.name, "arguments": t.arguments, "id": t.id}
                for t in self.tool_calls
            ],
            "token_usage": self.token_usage.to_dict(),
            "model": self.model,
            "provider": self.provider,
            "duration_ms": self.duration_ms,
            "is_mock": self.is_mock,
        }


@dataclass
class ProviderHealth:
    provider: str
    status: str  # "healthy" | "unconfigured" | "unreachable" | "error"
    model: str
    message: str
    authenticated: bool
    latency_ms: Optional[float] = None
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "status": self.status,
            "model": self.model,
            "message": self.message,
            "authenticated": self.authenticated,
            "latency_ms": self.latency_ms,
            "details": self.details,
        }


class LLMError(RuntimeError):
    """Base error for LLM invocation failures."""
    pass


class LLMAuthenticationError(LLMError):
    """Raised when provider credentials (API key, ADC, SA) are missing or invalid."""
    pass


class LLMProviderUnavailableError(LLMError):
    """Raised when local/remote provider host is unreachable or down."""
    pass


class LLMQuotaError(LLMError):
    """Raised when rate limit or quota exceeded."""
    pass


class LLMProvider(ABC):
    """Abstract provider contract for LLM generation, tool-calling, and structured outputs."""

    name: str = "base"
    model: str = "default"
    last_usage: TokenUsage = TokenUsage()
    last_duration_ms: float = 0.0

    @abstractmethod
    def generate_text(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        temperature: float = 0.2,
        max_output_tokens: Optional[int] = None,
        thinking_level: Optional[str] = None,
        **kwargs: Any,
    ) -> LLMResult:
        """Generate freeform grounded text response."""
        pass

    @abstractmethod
    def generate_structured(
        self,
        prompt: str,
        schema: Union[Type[BaseModel], Dict[str, Any]],
        system_instruction: Optional[str] = None,
        temperature: float = 0.2,
        thinking_level: Optional[str] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Generate strictly structured JSON conforming to a schema."""
        pass

    @abstractmethod
    def generate_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        system_instruction: Optional[str] = None,
        temperature: float = 0.2,
        thinking_level: Optional[str] = None,
        **kwargs: Any,
    ) -> LLMResult:
        """Generate response with function/tool calling capability."""
        pass

    @abstractmethod
    def health_check(self) -> ProviderHealth:
        """Check provider connectivity, authentication status, and return health diagnostics."""
        pass
