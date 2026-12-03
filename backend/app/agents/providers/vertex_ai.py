"""Google Cloud Gemini Enterprise Agent Platform / Vertex AI provider."""
from __future__ import annotations

import json
import logging
import os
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

logger = logging.getLogger("bizpilot.ai.vertex")


class VertexAIProvider(LLMProvider):
    name = "vertex_ai"

    def __init__(
        self,
        project_id: Optional[str] = None,
        location: Optional[str] = None,
        model: Optional[str] = None,
        default_thinking_level: Optional[str] = None,
    ):
        self.project_id = project_id or settings.google_cloud_project or "bizpilot-516417"
        self.location = location or settings.google_cloud_location or "global"
        self.model = model or settings.vertex_model or "gemini-3.8-flash"
        self.default_thinking_level = (
            default_thinking_level
            or getattr(settings, "vertex_thinking_level", "MEDIUM")
            or "MEDIUM"
        ).strip().upper()
        self._client = None

    def _check_credentials_present(self) -> bool:
        """Check if Application Default Credentials or Service Account file exist in the environment."""
        if os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
            return True
        try:
            import google.auth
            credentials, _ = google.auth.default()
            return credentials is not None
        except Exception:
            return False

    def _get_client(self):
        if not self._check_credentials_present():
            raise LLMAuthenticationError(
                f"Google Cloud credentials not found for project '{self.project_id}'. "
                "For local development, authenticate by running:\n"
                "  gcloud auth application-default login\n"
                "For service accounts, set GOOGLE_APPLICATION_CREDENTIALS=/path/to/key.json."
            )

        if self._client is None:
            try:
                from google import genai
                # Configure enterprise flag
                os.environ["GOOGLE_GENAI_USE_ENTERPRISE"] = "true"
                self._client = genai.Client(
                    vertexai=True,
                    project=self.project_id,
                    location=self.location,
                )
            except Exception as exc:
                err_str = str(exc).lower()
                if "credentials" in err_str or "unauthenticated" in err_str:
                    raise LLMAuthenticationError(
                        f"Google Cloud authentication failed for project '{self.project_id}': {exc}\n"
                        "Run 'gcloud auth application-default login' to refresh credentials."
                    ) from exc
                elif "aiplatform.googleapis.com" in err_str or "service disabled" in err_str:
                    raise LLMError(
                        f"Vertex AI API is not enabled for project '{self.project_id}'.\n"
                        f"Enable it with: gcloud services enable aiplatform.googleapis.com --project={self.project_id}"
                    ) from exc
                raise LLMError(f"Failed to initialize Vertex AI client: {exc}") from exc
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
                        logger.warning("Vertex AI rate limit hit, backing off for %.1fs (attempt %d/%d)", delay, attempt + 1, max_retries)
                        time.sleep(delay)
                        continue
                    raise LLMQuotaError(f"Vertex AI rate limit or quota exceeded: {exc}") from exc
                elif "401" in err_str or "403" in err_str or "credentials" in err_str or "unauthenticated" in err_str:
                    raise LLMAuthenticationError(
                        f"Vertex AI authentication failed: {exc}. "
                        "Verify ADC or Service Account permissions for 'roles/aiplatform.user'."
                    ) from exc
                elif "billing" in err_str:
                    raise LLMError(
                        f"Google Cloud billing is not active for project '{self.project_id}': {exc}\n"
                        f"Visit https://console.cloud.google.com/billing to link a billing account."
                    ) from exc
                elif "aiplatform.googleapis.com" in err_str or "not enabled" in err_str:
                    raise LLMError(
                        f"Vertex AI API is not enabled on project '{self.project_id}': {exc}\n"
                        f"Run: gcloud services enable aiplatform.googleapis.com --project={self.project_id}"
                    ) from exc
                elif "503" in err_str or "unavailable" in err_str:
                    if attempt < max_retries - 1:
                        delay = base_delay * (2 ** attempt)
                        logger.warning("Vertex AI service unavailable, retrying in %.1fs", delay)
                        time.sleep(delay)
                        continue
                    raise LLMError(f"Vertex AI unavailable after {max_retries} attempts: {exc}") from exc
                else:
                    raise LLMError(f"Vertex AI invocation failed: {exc}") from exc
        raise last_exc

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
            raise LLMError(f"Failed to parse Vertex AI structured JSON: {response.text[:200]}") from exc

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

        function_declarations = []
        for t in tools:
            name = t.get("name")
            desc = t.get("description", "")
            params = t.get("parameters", {"type": "OBJECT", "properties": {}})
            function_declarations.append(
                {"name": name, "description": desc, "parameters": params}
            )

        gen_tools = [types.Tool(function_declarations=function_declarations)] if function_declarations else None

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
        has_creds = self._check_credentials_present()
        if not has_creds:
            return ProviderHealth(
                provider=self.name,
                status="unconfigured",
                model=self.model,
                message=(
                    f"ADC / Service Account credentials not found for Google Cloud project '{self.project_id}'. "
                    "Run 'gcloud auth application-default login' to configure local credentials."
                ),
                authenticated=False,
                details={
                    "project_id": self.project_id,
                    "location": self.location,
                    "adc_detected": False,
                },
            )
        try:
            self._get_client()
            return ProviderHealth(
                provider=self.name,
                status="healthy",
                model=self.model,
                message=f"Vertex AI enterprise client configured for project '{self.project_id}' ({self.location}).",
                authenticated=True,
                details={
                    "project_id": self.project_id,
                    "location": self.location,
                    "adc_detected": True,
                    "model": self.model,
                    "default_thinking_level": self.default_thinking_level,
                },
            )
        except Exception as exc:
            return ProviderHealth(
                provider=self.name,
                status="error",
                model=self.model,
                message=f"Vertex AI initialization error: {exc}",
                authenticated=False,
                details={"error": str(exc), "project_id": self.project_id},
            )
