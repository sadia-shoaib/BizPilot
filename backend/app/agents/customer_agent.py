"""Customer Service Agent: grounded chat over menu, orders and availability."""
from __future__ import annotations

from typing import List, Optional

from app.agents.base import BaseAgent
from app.models.base import AgentName
from app.models.user import User
from app.tools.registry import ToolContext


class CustomerAgent(BaseAgent):
    name = AgentName.CUSTOMER.value
    purpose = "Answers menu, price and order-status questions and accepts customer orders using live data."
    tools = ["get_menu", "check_availability", "get_order_status", "place_order", "search_menu"]

    def handle(self, user: Optional[User], message: str, history: Optional[List[dict]] = None) -> dict:
        from app.agents.assistant import chat

        self.log(
            f"Customer query received: {message[:120]}",
            event_type="task_started",
            tool=None,
        )
        ctx = ToolContext(user=user, role=user.role_name if user else "customer", db=self.db, channel="customer")
        result = chat(self.db, ctx, message, history or [], channel="customer")
        tools_used = [t["tool"] for t in result.get("tools_used", [])]
        self.log(
            "Answered using " + (", ".join(tools_used) if tools_used else "no external tools") + ".",
            event_type="response",
            tool=tools_used[-1] if tools_used else None,
            detail={"ordered": "place_order" in tools_used, "mode": result.get("mode")},
        )
        return result
