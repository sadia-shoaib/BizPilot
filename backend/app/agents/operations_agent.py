"""Operations Manager Agent: the coordination layer for all workflows."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import List, Optional

from app.agents.base import BaseAgent
from app.models.base import AgentName
from app.models.user import User
from app.services import finance as finance_service, insights, inventory as inventory_service
from app.utils.common import money

logger = logging.getLogger("bizpilot.operations")


class OperationsAgent(BaseAgent):
    name = AgentName.OPERATIONS.value
    purpose = "Coordinates specialised agents, prioritises problems and produces operational summaries."
    tools = [
        "get_sales_summary",
        "get_inventory_status",
        "get_recommendations",
        "create_purchase_order",
        "get_pending_purchases",
    ]

    def run_workflow(
        self,
        user: Optional[User],
        workflow: str = "demand_to_procurement",
        trigger: str = "manual",
        days_ahead: int = 1,
        product_ids: Optional[List[int]] = None,
        items: Optional[List[dict]] = None,
    ):
        from app.agents.workflows import run_workflow

        return run_workflow(
            self.db,
            workflow=workflow,
            user=user,
            trigger=trigger,
            days_ahead=days_ahead,
            product_ids=product_ids,
            items=items,
        )

    def daily_briefing(self) -> dict:
        self.log("Generating daily operational briefing.", event_type="task_started")
        summary_week = finance_service.financial_summary(self.db, date.today() - timedelta(days=6), date.today())
        today = finance_service.financial_summary(self.db, date.today(), date.today())
        low_stock = inventory_service.low_stock_items(self.db)
        expiring = inventory_service.expiring_items(self.db, within_days=5)
        recommendations = insights.generate_all(self.db)
        waste = finance_service.wastage_summary(self.db, date.today() - timedelta(days=6), date.today())
        lines = [
            f"Daily briefing for {date.today().isoformat()}",
            f"• Today: {today['revenue']:.0f} revenue from {today['orders']} order(s); gross profit {today['gross_profit']:.0f}.",
            f"• Last 7 days: {summary_week['revenue']:.0f} revenue, {summary_week['margin_pct']}% margin.",
            f"• Inventory value {money(inventory_service.total_stock_value(self.db))}; {len(low_stock)} low-stock item(s).",
            f"• {len(expiring)} ingredient(s) expiring within 5 days; 7-day wastage {waste['value']:.0f}.",
            f"• {len(recommendations)} new evidence-backed recommendation(s) generated.",
        ]
        briefing = "\n".join(lines)
        self.log(
            briefing,
            event_type="summary",
            detail={
                "revenue_today": today["revenue"],
                "recommendations": len(recommendations),
                "low_stock": len(low_stock),
            },
        )
        self.db.commit()
        return {
            "briefing": briefing,
            "today": today,
            "week": summary_week,
            "low_stock": len(low_stock),
            "expiring": len(expiring),
            "wastage": waste,
            "recommendations_created": len(recommendations),
            "generated_at": datetime.utcnow().isoformat(),
        }
