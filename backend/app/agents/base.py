"""Base class for the specialised agents with shared activity logging and structured messaging."""
from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.models.intelligence import AgentActivity
from app.models.user import User
from app.schemas.ai import AgentMessagePayload

SENSITIVE_KEYS = {
    "password",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "access_token",
    "refresh_token",
    "credit_card",
    "card_number",
    "cvv",
    "private_key",
    "wholesale_margin",
    "margin_rate",
}


def sanitize_data(data: Any, max_depth: int = 5) -> Any:
    """Recursively mask sensitive keys in payloads and dictionaries."""
    if max_depth <= 0:
        return "..."
    if isinstance(data, dict):
        cleaned = {}
        for k, v in data.items():
            if any(s in str(k).lower() for s in SENSITIVE_KEYS):
                cleaned[k] = "******"
            else:
                cleaned[k] = sanitize_data(v, max_depth - 1)
        return cleaned
    elif isinstance(data, list):
        return [sanitize_data(item, max_depth - 1) for item in data]
    return data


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

    def send_message(
        self,
        recipient: str,
        message_type: str,
        summary: str,
        workflow_id: Optional[int] = None,
        task_id: Optional[str] = None,
        input_payload: Optional[Dict[str, Any]] = None,
        output_payload: Optional[Dict[str, Any]] = None,
        execution_status: str = "pending",
    ) -> AgentMessagePayload:
        """Send a validated, structured inter-agent communication message and record it."""
        sanitized_input = sanitize_data(input_payload or {})
        sanitized_output = sanitize_data(output_payload or {})
        payload = AgentMessagePayload(
            sender=self.name,
            recipient=recipient,
            workflow_id=workflow_id,
            task_id=task_id,
            message_type=message_type,
            input_payload=sanitized_input,
            output_payload=sanitized_output,
            execution_status=execution_status,
            summary=summary,
        )
        self.log(
            message=summary,
            event_type="agent_message",
            status="success" if execution_status in ("pending", "success") else "warning",
            detail={
                "message_type": message_type,
                "recipient": recipient,
                "task_id": task_id,
                "input_payload": sanitized_input,
                "output_payload": sanitized_output,
                "execution_status": execution_status,
            },
            workflow_id=workflow_id,
        )
        return payload

    def record_observation(
        self,
        summary: str,
        evidence: Optional[Dict[str, Any]] = None,
        constraints: Optional[List[str]] = None,
        workflow_id: Optional[int] = None,
        mode: str = "deterministic",
        decision: Optional[str] = None,
    ) -> None:
        """Record structured decision observations and evidence without exposing private chain-of-thought."""
        self.log(
            message=summary,
            event_type="observation",
            status="success",
            detail={
                "evidence": sanitize_data(evidence or {}),
                "constraints": constraints or [],
                "mode": mode,
                "decision": decision or "proceed",
            },
            workflow_id=workflow_id,
        )

    def execute_authorized_tool(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        user: Optional[User] = None,
        channel: str = "workflow",
        workflow_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Execute a tool strictly verified against this agent's declared tools and role permissions."""
        if tool_name not in self.tools:
            raise PermissionError(
                f"Agent '{self.name}' is not authorized to invoke tool '{tool_name}'. Allowed: {self.tools}"
            )
        from app.tools.registry import ToolContext, execute_tool

        role = user.role_name if user and hasattr(user, "role_name") and user.role_name else "manager"
        ctx = ToolContext(user=user, role=role, db=self.db, channel=channel)
        sanitized_args = sanitize_data(arguments)
        start_time = time.perf_counter()
        try:
            result = execute_tool(self.db, tool_name, arguments, ctx)
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            sanitized_res = sanitize_data(result)
            self.log(
                f"Executed tool {tool_name}",
                event_type="tool_execution",
                status="success",
                tool=tool_name,
                detail={
                    "arguments": sanitized_args,
                    "result_summary": str(sanitized_res)[:300],
                    "duration_ms": duration_ms,
                    "status": "success",
                },
                workflow_id=workflow_id,
            )
            return result
        except Exception as exc:
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            self.log(
                f"Tool {tool_name} failed: {exc}",
                event_type="tool_execution",
                status="failure",
                tool=tool_name,
                detail={
                    "arguments": sanitized_args,
                    "error": str(exc),
                    "duration_ms": duration_ms,
                    "status": "failure",
                },
                workflow_id=workflow_id,
            )
            raise

    def get_ai_provider(self, provider=None):
        """Return explicit LLMProvider or resolve from active configuration."""
        if provider is not None:
            return provider
        from app.agents.providers import get_llm_provider

        return get_llm_provider()

    def is_ai_enabled(self, provider=None) -> bool:
        """True when an explicit provider is supplied or active config uses a real/mock LLM provider."""
        if provider is not None:
            return True
        return not settings.demo_mode

    def log_llm_execution(
        self,
        provider_name: str,
        model_name: str,
        summary: str,
        duration_ms: float = 0.0,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        tool_calls: Optional[List[str]] = None,
        status: str = "success",
        mode: str = "llm_reasoning",
        workflow_id: Optional[int] = None,
        error: Optional[str] = None,
    ) -> AgentActivity:
        """Log LLM execution telemetry for the Agent Activity Center observability UI."""
        detail: Dict[str, Any] = {
            "provider": provider_name,
            "model": model_name,
            "duration_ms": round(duration_ms, 2),
            "tokens": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
            },
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "tool_calls": tool_calls or [],
            "mode": mode,
            "status": status,
        }
        if error:
            detail["error"] = error
        return self.log(
            message=summary,
            event_type="llm_reasoning",
            status=status,
            tool=tool_calls[-1] if tool_calls else None,
            detail=detail,
            workflow_id=workflow_id,
        )

    def run_ai_tool_loop(
        self,
        prompt: str,
        system_instruction: str,
        user: Optional[User] = None,
        channel: str = "workflow",
        workflow_id: Optional[int] = None,
        max_rounds: int = 4,
        provider=None,
    ) -> Dict[str, Any]:
        """Run a multi-round LLM reasoning + authorized tool-calling loop strictly bounded by self.tools."""
        from app.agents.providers.base import LLMError
        from app.tools.registry import ToolError, tool_schemas

        llm = self.get_ai_provider(provider)
        role = user.role_name if user and hasattr(user, "role_name") and user.role_name else "manager"
        all_schemas = tool_schemas(channel, role)
        allowed_schemas = [s for s in all_schemas if s["name"] in self.tools]

        messages: List[Dict[str, Any]] = [{"role": "user", "content": prompt}]
        tools_used: List[Dict[str, Any]] = []
        total_prompt = 0
        total_completion = 0
        total_tokens = 0
        total_duration = 0.0

        for _round in range(max_rounds):
            try:
                result = llm.generate_with_tools(
                    messages=messages,
                    tools=allowed_schemas,
                    system_instruction=system_instruction,
                )
            except Exception as exc:
                self.log_llm_execution(
                    provider_name=llm.name,
                    model_name=llm.model,
                    summary=f"{self.name} LLM call failed ({type(exc).__name__}): {exc}",
                    duration_ms=total_duration,
                    prompt_tokens=total_prompt,
                    completion_tokens=total_completion,
                    total_tokens=total_tokens,
                    tool_calls=[t["tool"] for t in tools_used],
                    status="failure",
                    mode="llm_reasoning",
                    workflow_id=workflow_id,
                    error=str(exc),
                )
                if isinstance(exc, LLMError):
                    raise
                raise LLMError(str(exc)) from exc

            total_prompt += result.token_usage.prompt_tokens
            total_completion += result.token_usage.completion_tokens
            total_tokens += result.token_usage.total_tokens
            total_duration += result.duration_ms

            if not result.tool_calls:
                self.log_llm_execution(
                    provider_name=result.provider or llm.name,
                    model_name=result.model or llm.model,
                    summary=f"{self.name} completed AI reasoning via {llm.name}/{llm.model}.",
                    duration_ms=total_duration,
                    prompt_tokens=total_prompt,
                    completion_tokens=total_completion,
                    total_tokens=total_tokens,
                    tool_calls=[t["tool"] for t in tools_used],
                    status="success",
                    mode="llm_reasoning",
                    workflow_id=workflow_id,
                )
                return {
                    "reply": result.text.strip(),
                    "provider": result.provider or llm.name,
                    "model": result.model or llm.model,
                    "token_usage": {
                        "prompt_tokens": total_prompt,
                        "completion_tokens": total_completion,
                        "total_tokens": total_tokens,
                    },
                    "duration_ms": round(total_duration, 2),
                    "tools_used": tools_used,
                    "mode": "llm_reasoning",
                    "is_mock": result.is_mock,
                }

            messages.append(
                {
                    "role": "assistant",
                    "content": result.text or "",
                    "tool_calls": [
                        {
                            "id": call.id or f"call_{i}",
                            "type": "function",
                            "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
                        }
                        for i, call in enumerate(result.tool_calls)
                    ],
                }
            )

            for call in result.tool_calls:
                try:
                    tool_output = self.execute_authorized_tool(
                        call.name,
                        call.arguments or {},
                        user=user,
                        channel=channel,
                        workflow_id=workflow_id,
                    )
                    payload: Any = tool_output
                except (PermissionError, ToolError) as exc:
                    payload = {"error": str(exc)}
                tools_used.append(
                    {
                        "tool": call.name,
                        "arguments": sanitize_data(call.arguments or {}),
                        "result_preview": json.dumps(sanitize_data(payload), default=str)[:400],
                    }
                )
                messages.append(
                    {
                        "role": "tool",
                        "name": call.name,
                        "content": payload,
                    }
                )

        self.log_llm_execution(
            provider_name=llm.name,
            model_name=llm.model,
            summary=f"{self.name} reached max tool rounds ({max_rounds}).",
            duration_ms=total_duration,
            prompt_tokens=total_prompt,
            completion_tokens=total_completion,
            total_tokens=total_tokens,
            tool_calls=[t["tool"] for t in tools_used],
            status="warning",
            mode="llm_reasoning",
            workflow_id=workflow_id,
        )
        return {
            "reply": "Reached maximum tool reasoning steps.",
            "provider": llm.name,
            "model": llm.model,
            "token_usage": {
                "prompt_tokens": total_prompt,
                "completion_tokens": total_completion,
                "total_tokens": total_tokens,
            },
            "duration_ms": round(total_duration, 2),
            "tools_used": tools_used,
            "mode": "llm_reasoning",
            "is_mock": llm.name == "mock",
        }

