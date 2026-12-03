"""Deterministic Mock AI provider for automated testing and offline development."""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Type, Union

from pydantic import BaseModel

from app.agents.providers.base import (
    LLMProvider,
    LLMResult,
    ProviderHealth,
    TokenUsage,
    ToolCall,
)


class MockProvider(LLMProvider):
    name = "mock"
    model = "mock-agent-brain-v1"

    def __init__(
        self,
        canned_text: Optional[str] = None,
        canned_tool_calls: Optional[List[ToolCall]] = None,
        canned_structured: Optional[Dict[str, Any]] = None,
    ):
        self.canned_text = canned_text
        self.canned_tool_calls = list(canned_tool_calls or [])
        self.canned_structured = canned_structured
        self.call_history: List[Dict[str, Any]] = []
        self.last_usage = TokenUsage()
        self.last_duration_ms = 0.0

    def generate_text(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        temperature: float = 0.2,
        max_output_tokens: Optional[int] = None,
        thinking_level: Optional[str] = None,
        **kwargs: Any,
    ) -> LLMResult:
        start_time = time.perf_counter()
        self.call_history.append({"method": "generate_text", "prompt": prompt})

        if self.canned_text is not None:
            text = self.canned_text
        else:
            text = f"[Mock AI] Analyzed input: {prompt[:100]}... Grounded response generated successfully."

        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        p_tokens = max(len(prompt.split()), 10)
        c_tokens = len(text.split())
        usage = TokenUsage(prompt_tokens=p_tokens, completion_tokens=c_tokens, total_tokens=p_tokens + c_tokens)
        self.last_usage = usage
        self.last_duration_ms = duration_ms

        return LLMResult(
            text=text,
            tool_calls=[],
            token_usage=usage,
            model=self.model,
            provider=self.name,
            duration_ms=duration_ms,
            is_mock=True,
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
        start_time = time.perf_counter()
        self.call_history.append({"method": "generate_structured", "prompt": prompt, "schema": str(schema)})
        schema_name = schema.__name__ if isinstance(schema, type) else ""

        p_tokens = max(len(prompt.split()), 15)
        c_tokens = 35
        self.last_usage = TokenUsage(prompt_tokens=p_tokens, completion_tokens=c_tokens, total_tokens=p_tokens + c_tokens)

        if self.canned_structured is not None:
            self.last_duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return self.canned_structured

        p_lower = prompt.lower()
        result: Dict[str, Any]

        if schema_name == "GoalUnderstanding" or (not schema_name and ("goal" in p_lower or "intent" in p_lower)):
            intent = "demand_and_supply"
            criteria = ["forecast_generated", "shortages_evaluated", "procurement_arranged_or_verified"]
            if any(w in p_lower for w in ["waste", "expiry", "spoilage", "slow mover"]):
                intent = "waste_mitigation"
                criteria = ["slow_movers_identified", "expiry_risks_detected", "prep_adjustments_recommended"]
            elif any(w in p_lower for w in ["supplier failure", "supplier down", "failover", "emergency supplier"]):
                intent = "supplier_recovery"
                criteria = ["stockout_impact_assessed", "alternative_suppliers_ranked", "recovery_po_drafted"]
            elif "order" in p_lower and "purchase" not in p_lower:
                intent = "order_fulfillment"
                criteria = ["availability_verified", "order_placed", "inventory_deducted"]
            elif any(w in p_lower for w in ["shortage", "stockout", "inventory recovery"]):
                intent = "inventory_recovery"
                criteria = ["stock_audited", "shortages_identified", "procurement_prepared"]

            result = {
                "raw_goal": prompt.splitlines()[0][:200],
                "intent": intent,
                "horizon_days": 7 if "week" in p_lower or "7" in p_lower else 1,
                "target_entities": {},
                "constraints": {},
                "success_criteria": criteria,
                "confidence": 0.94,
                "reasoning": f"Mock LLM parsed objective into intent '{intent}'.",
                "mode": "llm_reasoning",
            }
        elif schema_name == "SupervisoryPlan" and "replan" in p_lower:
            result = {
                "plan_id": f"replan_{int(time.time())}",
                "goal": "Adaptive replan after constraint",
                "objective_type": "supplier_recovery",
                "steps": [
                    {
                        "step_id": "step_alt_1",
                        "agent": "Procurement Agent",
                        "action": "source_and_optimize",
                        "description": "Engage secondary fast supplier for urgent stock.",
                        "required_tools": ["compare_suppliers", "create_purchase_order"],
                        "input_payload": {"prefer_alternative": True},
                        "expected_outcome": "Supplier alternate quote and recovery PO drafted.",
                        "status": "pending",
                    }
                ],
                "current_step_index": 0,
                "metadata": {"reason": "Adapted plan following constraint discovery"},
                "planner_mode": "llm_reasoning",
            }
        elif schema_name == "SupervisoryPlan" or ("plan" in p_lower and "replan" not in p_lower):
            result = {
                "plan_id": f"plan_llm_{int(time.time())}",
                "goal": "Operational execution plan",
                "objective_type": "demand_and_supply",
                "steps": [
                    {
                        "step_id": "step_1",
                        "agent": "Demand Intelligence Agent",
                        "action": "forecast_demand",
                        "description": "Forecast product sales for the planning horizon",
                        "required_tools": ["get_demand_forecast"],
                        "input_payload": {"days_ahead": 1},
                        "expected_outcome": "Projected product demand and ingredient requirements",
                        "status": "pending",
                    },
                    {
                        "step_id": "step_2",
                        "agent": "Inventory Agent",
                        "action": "evaluate_shortages",
                        "description": "Evaluate stock availability against projected forecast requirements",
                        "required_tools": ["get_inventory_status", "check_availability"],
                        "input_payload": {},
                        "expected_outcome": "Shortage classification complete",
                        "status": "pending",
                    },
                    {
                        "step_id": "step_3",
                        "agent": "Procurement Agent",
                        "action": "source_and_optimize",
                        "description": "Compare suppliers and draft purchase orders for shortages",
                        "required_tools": ["compare_suppliers", "create_purchase_order"],
                        "input_payload": {},
                        "expected_outcome": "Suppliers compared and PO drafted for approval",
                        "status": "pending",
                    },
                ],
                "current_step_index": 0,
                "metadata": {"planner": "mock_llm"},
                "planner_mode": "llm_reasoning",
            }
        elif schema_name == "StepEvaluation" or (not schema_name and "evaluat" in p_lower and "supplier" not in p_lower and "tradeoff" not in p_lower):
            result = {
                "step_id": "step_evaluated",
                "status": "success",
                "criteria_met": True,
                "discovered_constraints": [],
                "decision": "proceed",
                "summary": "AI evaluation: step satisfied operational success criteria.",
                "recommended_action": None,
                "evaluator_mode": "llm_reasoning",
            }
        elif "tradeoff" in p_lower or "supplier" in p_lower:
            result = {
                "analysis": "Supplier trade-off analysis completed based on cost, speed, and reliability.",
                "recommended_supplier": "Primary Wholesaler",
                "tradeoff_rationale": "Balances fastest lead time with competitive total acquisition cost.",
                "alternative_options": ["Express Grocers"],
                "risk_assessment": "Low stockout risk with scheduled delivery.",
            }
        elif "forecast" in p_lower or "anomaly" in p_lower:
            result = {
                "interpretation": "Sales demand shows consistent daily throughput with predictable peak hours.",
                "anomalies_detected": [],
                "actionable_recommendations": ["Maintain standard safety buffer for top-selling beverages."],
                "business_narrative": "Forecast aligns with recent canteen sales velocity and weekday demand.",
            }
        elif "shortage" in p_lower or "inventory" in p_lower:
            result = {
                "severity": "high" if "critical" in p_lower else "moderate",
                "root_cause": "Projected demand exceeds current on-hand safety stock buffer.",
                "recommended_mitigation": "Raise approval-gated purchase order with reliable fast-lead supplier.",
                "affected_menu_items": [],
                "urgency_level": "immediate" if "critical" in p_lower else "normal",
            }
        else:
            result = {
                "status": "success",
                "message": "Structured output generated from mock provider",
                "data": {},
            }

        self.last_duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        return result

    def generate_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        system_instruction: Optional[str] = None,
        temperature: float = 0.2,
        thinking_level: Optional[str] = None,
        **kwargs: Any,
    ) -> LLMResult:
        start_time = time.perf_counter()
        self.call_history.append({"method": "generate_with_tools", "messages": messages, "tools_count": len(tools)})

        if self.canned_tool_calls:
            calls = self.canned_tool_calls
            self.canned_tool_calls = []  # consume canned calls
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            usage = TokenUsage(prompt_tokens=40, completion_tokens=20, total_tokens=60)
            self.last_usage = usage
            self.last_duration_ms = duration_ms
            return LLMResult(
                text="",
                tool_calls=calls,
                token_usage=usage,
                model=self.model,
                provider=self.name,
                duration_ms=duration_ms,
                is_mock=True,
            )

        last_msg = messages[-1] if messages else {}
        if last_msg.get("role") == "tool":
            content = last_msg.get("content", "")
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            usage = TokenUsage(prompt_tokens=50, completion_tokens=30, total_tokens=80)
            self.last_usage = usage
            self.last_duration_ms = duration_ms
            return LLMResult(
                text=f"Based on live operational data from the tool results: {str(content)[:250]}",
                tool_calls=[],
                token_usage=usage,
                model=self.model,
                provider=self.name,
                duration_ms=duration_ms,
                is_mock=True,
            )

        user_msgs = [m for m in messages if m.get("role") == "user"]
        last_user_text = (user_msgs[-1].get("content") or "").lower() if user_msgs else ""
        tool_names = [t.get("name") or t.get("function", {}).get("name") for t in tools]

        calls = []
        if ("low stock" in last_user_text or "inventory" in last_user_text or "shortage" in last_user_text) and "get_inventory_status" in tool_names:
            calls.append(ToolCall(name="get_inventory_status", arguments={"low_only": "low" in last_user_text}))
        elif ("expiring" in last_user_text or "waste" in last_user_text) and "get_expiring_ingredients" in tool_names:
            calls.append(ToolCall(name="get_expiring_ingredients", arguments={"days": 5}))
        elif ("menu" in last_user_text or "available" in last_user_text) and "get_menu" in tool_names:
            calls.append(ToolCall(name="get_menu", arguments={}))
        elif "forecast" in last_user_text and "get_demand_forecast" in tool_names:
            calls.append(ToolCall(name="get_demand_forecast", arguments={"days_ahead": 1}))
        elif "compare" in last_user_text and "compare_suppliers" in tool_names:
            calls.append(ToolCall(name="compare_suppliers", arguments={"ingredient": "Coffee", "quantity": 10.0}))

        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        if calls:
            usage = TokenUsage(prompt_tokens=35, completion_tokens=15, total_tokens=50)
            self.last_usage = usage
            self.last_duration_ms = duration_ms
            return LLMResult(
                text="",
                tool_calls=calls,
                token_usage=usage,
                model=self.model,
                provider=self.name,
                duration_ms=duration_ms,
                is_mock=True,
            )

        text = self.canned_text or (
            f"I have reviewed your request regarding '{last_user_text[:60]}'. "
            f"BizPilot AI operations are functioning normally."
        )
        usage = TokenUsage(prompt_tokens=30, completion_tokens=25, total_tokens=55)
        self.last_usage = usage
        self.last_duration_ms = duration_ms
        return LLMResult(
            text=text,
            tool_calls=[],
            token_usage=usage,
            model=self.model,
            provider=self.name,
            duration_ms=duration_ms,
            is_mock=True,
        )

    def health_check(self) -> ProviderHealth:
        return ProviderHealth(
            provider=self.name,
            status="healthy",
            model=self.model,
            message="Mock AI provider is active and healthy (100% offline, deterministic mode).",
            authenticated=True,
            latency_ms=1.2,
            details={"mode": "deterministic_mock", "offline": True},
        )
