"""Inventory Intelligence Agent: stock health, expiry risk and shortages."""
from __future__ import annotations

from datetime import date
from typing import Dict, List, Optional

from app.agents.base import BaseAgent
from app.models.base import AgentName
from app.models.catalog import Ingredient
from app.services import insights, inventory as inventory_service


class InventoryAgent(BaseAgent):
    name = AgentName.INVENTORY.value
    purpose = "Monitors stock levels, expiry risk and ingredient consumption to prevent shortages and waste."
    tools = ["get_inventory_status", "get_expiring_ingredients", "check_availability"]

    def scan(self, workflow_id: Optional[int] = None) -> dict:
        self.log("Scanning ingredient stock levels and expiry dates.", event_type="task_started", workflow_id=workflow_id)
        low = inventory_service.low_stock_items(self.db)
        expiring = inventory_service.expiring_items(self.db, within_days=5)
        stock_value = inventory_service.total_stock_value(self.db)
        if low:
            self.log(
                "Low stock detected: " + ", ".join(i.name for i in low[:5]) + ("…" if len(low) > 5 else ""),
                event_type="alert",
                status="warning",
                tool="get_inventory_status",
                detail={"low_stock": [i.name for i in low]},
                workflow_id=workflow_id,
            )
        else:
            self.log(
                "All ingredients are above safety thresholds.",
                event_type="analysis",
                tool="get_inventory_status",
                workflow_id=workflow_id,
            )
        if expiring:
            self.log(
                f"{len(expiring)} ingredient(s) expire within 5 days; wastage risk identified.",
                event_type="alert",
                status="warning",
                tool="get_expiring_ingredients",
                detail={i.name: i.expiry_date.isoformat() for i in expiring if i.expiry_date},
                workflow_id=workflow_id,
            )
        return {
            "low_stock": [
                {
                    "ingredient_id": i.id,
                    "name": i.name,
                    "unit": i.unit,
                    "current_stock": i.current_stock,
                    "min_stock": i.min_stock,
                }
                for i in low
            ],
            "expiring": [
                {
                    "ingredient_id": i.id,
                    "name": i.name,
                    "quantity": i.current_stock,
                    "unit": i.unit,
                    "expiry_date": i.expiry_date.isoformat() if i.expiry_date else None,
                }
                for i in expiring
            ],
            "stock_value": stock_value,
        }

    def generate_recommendations(self, workflow_id: Optional[int] = None) -> List:
        recs = insights.analyze_inventory(self.db) + insights.analyze_expiry(self.db)
        for rec in recs:
            self.log(
                f"Recommendation created: {rec.title}",
                event_type="recommendation",
                detail={"recommendation_id": rec.id, "priority": rec.priority},
                workflow_id=workflow_id,
            )
        return recs

    def check_shortages(
        self, requirements: Dict[int, float], workflow_id: Optional[int] = None
    ) -> List[dict]:
        """Compare forecast ingredient requirements against current stock."""
        shortages: List[dict] = []
        for ingredient_id, required in requirements.items():
            ingredient = self.db.get(Ingredient, ingredient_id)
            if ingredient is None:
                continue
            if ingredient.current_stock < required:
                shortfall = round(required - ingredient.current_stock, 3)
                buffer = round(max(required * 0.15, ingredient.min_stock * 0.5), 3)
                shortages.append(
                    {
                        "ingredient_id": ingredient.id,
                        "ingredient": ingredient.name,
                        "unit": ingredient.unit,
                        "required": round(required, 3),
                        "available": round(ingredient.current_stock, 3),
                        "shortfall": shortfall,
                        "suggested_order_qty": round(shortfall + buffer, 2),
                        "unit_cost": ingredient.cost_per_unit,
                    }
                )
        if shortages:
            self.log(
                "Shortage detected for forecast demand: "
                + ", ".join(f"{s['ingredient']} (-{s['shortfall']:g} {s['unit']})" for s in shortages),
                event_type="alert",
                status="warning",
                tool="check_availability",
                detail={"shortages": shortages},
                workflow_id=workflow_id,
            )
        else:
            self.log(
                "Ingredient stock covers the forecast demand.",
                event_type="analysis",
                tool="check_availability",
                workflow_id=workflow_id,
            )
        return shortages
