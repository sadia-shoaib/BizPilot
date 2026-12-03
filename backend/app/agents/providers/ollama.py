"""Ollama provider for locally hosted models using Ollama HTTP REST API."""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, List, Optional, Type, Union

import httpx
from pydantic import BaseModel

from app.agents.providers.base import (
    LLMError,
    LLMProvider,
    LLMProviderUnavailableError,
    LLMResult,
    ProviderHealth,
    TokenUsage,
    ToolCall,
)
from app.config import settings

logger = logging.getLogger("bizpilot.ai.ollama")


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self, base_url: Optional[str] = None, model: Optional[str] = None):
        self.base_url = (base_url or settings.ollama_base_url or "http://localhost:11434").rstrip("/")
        self.model = model or settings.ollama_model or "llama3.2"
        self.timeout = settings.llm_timeout_seconds or 30.0

    def _post(self, endpoint: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{self.base_url}{endpoint}"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(url, json=payload)
            if response.status_code >= 400:
                raise LLMError(f"Ollama server returned error {response.status_code}: {response.text[:200]}")
            return response.json()
        except httpx.ConnectError as exc:
            raise LLMProviderUnavailableError(
                f"Ollama is unreachable at {self.base_url}. "
                "Ensure the Ollama daemon is running with 'ollama serve' "
                f"and that model '{self.model}' is pulled with 'ollama pull {self.model}'."
            ) from exc
        except httpx.TimeoutException as exc:
            raise LLMProviderUnavailableError(
                f"Ollama request to {self.base_url} timed out after {self.timeout}s."
            ) from exc
        except Exception as exc:
            if isinstance(exc, (LLMError, LLMProviderUnavailableError)):
                raise
            raise LLMError(f"Ollama call failed: {exc}") from exc

    def _extract_usage(self, data: Dict[str, Any]) -> TokenUsage:
        prompt_tokens = data.get("prompt_eval_count", 0) or 0
        completion_tokens = data.get("eval_count", 0) or 0
        return TokenUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        )

    def generate_text(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        temperature: float = 0.2,
        max_output_tokens: Optional[int] = None,
        thinking_level: Optional[str] = None,
        **kwargs: Any,
    ) -> LLMResult:
        messages = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature},
        }
        if max_output_tokens:
            payload["options"]["num_predict"] = max_output_tokens

        start_time = time.perf_counter()
        data = self._post("/api/chat", payload)
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        usage = self._extract_usage(data)
        self.last_usage = usage
        self.last_duration_ms = duration_ms

        message = data.get("message", {})
        text = message.get("content", "")

        return LLMResult(
            text=text,
            tool_calls=[],
            token_usage=usage,
            model=self.model,
            provider=self.name,
            duration_ms=duration_ms,
            raw=data,
            is_mock=False,
        )

    def generate_structured(
        self,
        prompt: str,
        schema: Union[Type[BaseModel], Dict[str, Any]],
        system_instruction: Optional[str] = None,
        temperature: float = 0.2,
        thinking_level: Optional[str] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        messages = []
        instruction = system_instruction or "Respond strictly with valid JSON."
        if isinstance(schema, type) and issubclass(schema, BaseModel):
            schema_json = json.dumps(schema.model_json_schema())
            instruction += f"\nConform output strictly to this JSON schema: {schema_json}"
        elif isinstance(schema, dict):
            instruction += f"\nConform output strictly to this JSON schema: {json.dumps(schema)}"

        messages.append({"role": "system", "content": instruction})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "format": "json",
            "options": {"temperature": temperature},
        }

        start_time = time.perf_counter()
        data = self._post("/api/chat", payload)
        self.last_duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        self.last_usage = self._extract_usage(data)
        message = data.get("message", {})
        text = message.get("content", "")
        try:
            return json.loads(text)
        except Exception as exc:
            raise LLMError(f"Failed to parse JSON response from Ollama: {text[:200]}") from exc

    def generate_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        system_instruction: Optional[str] = None,
        temperature: float = 0.2,
        thinking_level: Optional[str] = None,
        **kwargs: Any,
    ) -> LLMResult:
        ollama_messages = []
        if system_instruction:
            ollama_messages.append({"role": "system", "content": system_instruction})

        for msg in messages:
            role = msg.get("role")
            if role == "system" and not system_instruction:
                ollama_messages.append(msg)
            elif role == "tool":
                # Ollama accepts tool response messages
                ollama_messages.append({
                    "role": "tool",
                    "content": json.dumps(msg.get("content")) if isinstance(msg.get("content"), (dict, list)) else str(msg.get("content", "")),
                })
            elif role == "assistant":
                content = msg.get("content") or ""
                tcs = msg.get("tool_calls")
                item: Dict[str, Any] = {"role": "assistant", "content": content}
                if tcs:
                    item["tool_calls"] = tcs
                ollama_messages.append(item)
            else:
                ollama_messages.append({"role": "user", "content": msg.get("content") or ""})

        ollama_tools = [
            {
                "type": "function",
                "function": {
                    "name": t.get("name"),
                    "description": t.get("description", ""),
                    "parameters": t.get("parameters", {}),
                },
            }
            for t in tools
        ]

        payload = {
            "model": self.model,
            "messages": ollama_messages,
            "tools": ollama_tools if ollama_tools else None,
            "stream": False,
            "options": {"temperature": temperature},
        }

        start_time = time.perf_counter()
        data = self._post("/api/chat", payload)
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        usage = self._extract_usage(data)
        self.last_usage = usage
        self.last_duration_ms = duration_ms

        msg_out = data.get("message", {})
        text = msg_out.get("content", "")
        tool_calls: List[ToolCall] = []

        for tc in msg_out.get("tool_calls") or []:
            fn = tc.get("function", {})
            name = fn.get("name")
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            if name:
                tool_calls.append(ToolCall(name=name, arguments=args))

        return LLMResult(
            text=text,
            tool_calls=tool_calls,
            token_usage=usage,
            model=self.model,
            provider=self.name,
            duration_ms=duration_ms,
            raw=data,
            is_mock=False,
        )

    def health_check(self) -> ProviderHealth:
        url = f"{self.base_url}/api/tags"
        try:
            start = time.perf_counter()
            with httpx.Client(timeout=1.0) as client:
                res = client.get(url)
            latency = round((time.perf_counter() - start) * 1000, 2)
            if res.status_code == 200:
                models = [m.get("name") for m in res.json().get("models", [])]
                has_model = any(self.model in m for m in models)
                return ProviderHealth(
                    provider=self.name,
                    status="healthy" if has_model else "warning",
                    model=self.model,
                    message=(
                        f"Ollama running at {self.base_url} with model '{self.model}'."
                        if has_model
                        else f"Ollama running at {self.base_url}, but model '{self.model}' was not found in installed models: {models}."
                    ),
                    authenticated=True,
                    latency_ms=latency,
                    details={"available_models": models, "base_url": self.base_url},
                )
            return ProviderHealth(
                provider=self.name,
                status="error",
                model=self.model,
                message=f"Ollama responded with status {res.status_code}",
                authenticated=False,
                latency_ms=latency,
            )
        except Exception as exc:
            return ProviderHealth(
                provider=self.name,
                status="unreachable",
                model=self.model,
                message=f"Ollama is unreachable at {self.base_url}: {exc}. Run 'ollama serve' to start.",
                authenticated=False,
                details={"base_url": self.base_url, "error": str(exc)},
            )
