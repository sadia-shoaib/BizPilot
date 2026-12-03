"""Google Gemini Developer API provider implementation using official google-genai SDK."""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, List, Optional, Type, Union

from pydantic import BaseModel

from app.agents.providers.base import (
    LLMAuthenticationError,
    LLMError,
    LLMProvider,
    LLMQuotaError,
    LLMResult,
    ProviderHealth,
    TokenUsage,
    ToolCall,
)
from app.config import settings

logger = logging.getLogger("bizpilot.ai.gemini")


class GeminiDeveloperProvider(LLMProvider):
    name = "gemini"

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None, default_thinking_level: Optional[str] = None):
        self.api_key = (api_key if api_key is not None else settings.gemini_api_key).strip()
        self.model = model or settings.gemini_model or "gemini-2.5-flash"
        self.default_thinking_level = (default_thinking_level or "MEDIUM").strip().upper()
        self._client = None

    def _build_thinking_config(self, thinking_level: Optional[str] = None) -> Any:
        """Construct ThinkingConfig using thinking_level (MEDIUM default) with private thoughts hidden."""
        from google.genai import types

        level_str = (thinking_level or self.default_thinking_level or "MEDIUM").strip().upper()
        if level_str not in ("MINIMAL", "LOW", "MEDIUM", "HIGH"):
            level_str = "MEDIUM"

        level_enum = getattr(types.ThinkingLevel, level_str, types.ThinkingLevel.MEDIUM)
        return types.ThinkingConfig(
            thinking_level=level_enum,
            include_thoughts=False,
        )

    def _get_client(self):
        if not self.api_key:
            raise LLMAuthenticationError(
                "GEMINI_API_KEY environment variable is not configured. "
                "Obtain an API key from Google AI Studio at https://aistudio.google.com/ "
                "and set GEMINI_API_KEY in your environment or .env file."
            )
        if self._client is None:
            try:
                from google import genai
                self._client = genai.Client(api_key=self.api_key)
            except Exception as exc:
                raise LLMError(f"Failed to initialize Google Gen AI Client: {exc}") from exc
        return self._client

    def _execute_with_retry(self, func, max_retries: int = 3, base_delay: float = 1.0):
        last_exc = None
        for attempt in range(max_retries):
            try:
                return func()
            except Exception as exc:
                last_exc = exc
                err_str = str(exc).lower()
                if "429" in err_str or "quota" in err_str or "resource_exhausted" in err_str:
                    if attempt < max_retries - 1:
                        delay = base_delay * (2 ** attempt)
                        logger.warning("Gemini rate limit hit, backing off for %.1fs (attempt %d/%d)", delay, attempt + 1, max_retries)
                        time.sleep(delay)
                        continue
                    raise LLMQuotaError(f"Gemini API rate limit or quota exceeded: {exc}") from exc
                elif "401" in err_str or "403" in err_str or "api_key" in err_str or "unauthenticated" in err_str:
                    raise LLMAuthenticationError(f"Gemini authentication failed: {exc}") from exc
                elif "503" in err_str or "unavailable" in err_str:
                    if attempt < max_retries - 1:
                        delay = base_delay * (2 ** attempt)
                        logger.warning("Gemini service unavailable, retrying in %.1fs (attempt %d/%d)", delay, attempt + 1, max_retries)
                        time.sleep(delay)
                        continue
                    raise LLMError(f"Gemini service unavailable after {max_retries} retries: {exc}") from exc
                else:
                    raise LLMError(f"Gemini API invocation failed: {exc}") from exc
        raise last_exc

    def _extract_usage(self, response: Any) -> TokenUsage:
        if hasattr(response, "usage_metadata") and response.usage_metadata:
            u = response.usage_metadata
            return TokenUsage(
                prompt_tokens=getattr(u, "prompt_token_count", 0) or 0,
                completion_tokens=getattr(u, "candidates_token_count", 0) or 0,
                total_tokens=getattr(u, "total_token_count", 0) or 0,
            )
        return TokenUsage()

    def generate_text(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        temperature: float = 0.2,
        max_output_tokens: Optional[int] = None,
        thinking_level: Optional[str] = None,
        **kwargs: Any,
    ) -> LLMResult:
        client = self._get_client()
        from google.genai import types

        thinking_config = self._build_thinking_config(thinking_level)
        config_kwargs: Dict[str, Any] = {
            "system_instruction": system_instruction,
            "temperature": temperature,
            "thinking_config": thinking_config,
        }
        if max_output_tokens is not None:
            config_kwargs["max_output_tokens"] = max_output_tokens

        config = types.GenerateContentConfig(**config_kwargs)

        start_time = time.perf_counter()
        response = self._execute_with_retry(
            lambda: client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=config,
            )
        )
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        usage = self._extract_usage(response)
        self.last_usage = usage
        self.last_duration_ms = duration_ms

        return LLMResult(
            text=response.text or "",
            tool_calls=[],
            token_usage=usage,
            model=self.model,
            provider=self.name,
            duration_ms=duration_ms,
            raw=response,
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
        client = self._get_client()
        from google.genai import types

        thinking_config = self._build_thinking_config(thinking_level)
        config_kwargs: Dict[str, Any] = {
            "system_instruction": system_instruction,
            "temperature": temperature,
            "response_mime_type": "application/json",
            "thinking_config": thinking_config,
        }
        if isinstance(schema, type) and issubclass(schema, BaseModel):
            config_kwargs["response_schema"] = schema

        config = types.GenerateContentConfig(**config_kwargs)

        start_time = time.perf_counter()
        response = self._execute_with_retry(
            lambda: client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=config,
            )
        )
        self.last_duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        self.last_usage = self._extract_usage(response)
        try:
            return json.loads(response.text)
        except Exception as exc:
            raise LLMError(f"Failed to parse Gemini structured JSON response: {response.text[:200]}") from exc

    def generate_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        system_instruction: Optional[str] = None,
        temperature: float = 0.2,
        thinking_level: Optional[str] = None,
        **kwargs: Any,
    ) -> LLMResult:
        client = self._get_client()
        from google.genai import types

        thinking_config = self._build_thinking_config(thinking_level)

        # Build function declarations
        function_declarations = []
        for t in tools:
            name = t.get("name")
            desc = t.get("description", "")
            params = t.get("parameters", {"type": "OBJECT", "properties": {}})
            function_declarations.append(
                {"name": name, "description": desc, "parameters": params}
            )

        gen_tools = [types.Tool(function_declarations=function_declarations)] if function_declarations else None

        # Build contents from messages
        contents = []
        for msg in messages:
            role = msg.get("role")
            if role == "system":
                continue
            elif role == "tool":
                tool_name = msg.get("name", "tool")
                content = msg.get("content")
                if not isinstance(content, dict):
                    content = {"result": content}
                part = types.Part.from_function_response(name=tool_name, response=content)
                contents.append(types.Content(role="user", parts=[part]))
            elif role == "assistant":
                text = msg.get("content") or ""
                tool_calls = msg.get("tool_calls") or []
                parts = []
                if text:
                    parts.append(types.Part.from_text(text=text))
                for tc in tool_calls:
                    fn = tc.get("function", {})
                    fn_name = fn.get("name") or tc.get("name")
                    fn_args = fn.get("arguments") or tc.get("arguments") or {}
                    if isinstance(fn_args, str):
                        try:
                            fn_args = json.loads(fn_args)
                        except json.JSONDecodeError:
                            fn_args = {}
                    parts.append(types.Part.from_function_call(name=fn_name, args=fn_args))
                contents.append(types.Content(role="model", parts=parts))
            else:
                text = msg.get("content") or ""
                contents.append(types.Content(role="user", parts=[types.Part.from_text(text=text)]))

        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=temperature,
            tools=gen_tools,
            thinking_config=thinking_config,
        )

        start_time = time.perf_counter()
        response = self._execute_with_retry(
            lambda: client.models.generate_content(
                model=self.model,
                contents=contents,
                config=config,
            )
        )
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        usage = self._extract_usage(response)
        self.last_usage = usage
        self.last_duration_ms = duration_ms

        tool_calls: List[ToolCall] = []
        text_parts = []
        if response.candidates and response.candidates[0].content:
            for part in response.candidates[0].content.parts:
                if getattr(part, "thought", False):
                    continue
                if hasattr(part, "function_call") and part.function_call:
                    fc = part.function_call
                    args = dict(fc.args) if hasattr(fc, "args") and fc.args else {}
                    tool_calls.append(ToolCall(name=fc.name, arguments=args))
                elif hasattr(part, "text") and part.text:
                    text_parts.append(part.text)

        return LLMResult(
            text="".join(text_parts).strip(),
            tool_calls=tool_calls,
            token_usage=usage,
            model=self.model,
            provider=self.name,
            duration_ms=duration_ms,
            raw=response,
            is_mock=False,
        )

    def health_check(self) -> ProviderHealth:
        if not self.api_key:
            return ProviderHealth(
                provider=self.name,
                status="unconfigured",
                model=self.model,
                message="GEMINI_API_KEY is not set. Set GEMINI_API_KEY in environment or .env.",
                authenticated=False,
                details={"api_key_configured": False},
            )
        try:
            self._get_client()
            return ProviderHealth(
                provider=self.name,
                status="healthy",
                model=self.model,
                message=f"Gemini Developer API configured with model '{self.model}'.",
                authenticated=True,
                details={"api_key_configured": True, "model": self.model},
            )
        except Exception as exc:
            return ProviderHealth(
                provider=self.name,
                status="error",
                model=self.model,
                message=f"Gemini client initialization error: {exc}",
                authenticated=False,
                details={"error": str(exc)},
            )
