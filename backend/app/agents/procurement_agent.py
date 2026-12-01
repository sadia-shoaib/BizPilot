"""Procurement Agent: supplier comparison and purchase order preparation."""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Optional

from app.agents.base import BaseAgent
from app.models.base import AgentName
from app.services import insights, procurement as procurement_service


class ProcurementAgent(BaseAgent):
    name = AgentName.PROCUREMENT.value
    purpose = "Compares suppliers, optimises purchase cost and prepares purchase orders for owner approval."
    tools = ["compare_suppliers", "create_purchase_order", "get_pending_purchases"]

    def source_shortages(self, shortages: List[dict], workflow_id: Optional[int] = None) -> dict:
        if not shortages:
            return {"purchase_orders": [], "comparisons": []}

        self.log(
            f"Evaluating suppliers for {len(shortages)} short ingredient(s).",
            event_type="task_started",
            workflow_id=workflow_id,
        )

        comparisons = []
        by_supplier: Dict[int, List[dict]] = defaultdict(list)
        for shortage in shortages:
            comparison = procurement_service.compare_suppliers(
                self.db, shortage["ingredient_id"], shortage["suggested_order_qty"]
            )
            comparisons.append(comparison)
            best = comparison["options"][0] if comparison["options"] else None
            if best is None:
                self.log(
                    f"No available supplier for {shortage['ingredient']}.",
                    event_type="error",
                    status="error",
                    tool="compare_suppliers",
                    workflow_id=workflow_id,
                )
                continue
            self.log(
                f"Compared suppliers for {shortage['ingredient']}: {best['supplier_name']} selected "
                f"(cost {best['estimated_cost']:.0f}, lead time {best['lead_time_days']}d).",
                event_type="decision",
                tool="compare_suppliers",
                detail={"comparison": comparison},
                workflow_id=workflow_id,
            )
            qty = max(shortage["suggested_order_qty"], best["min_order_quantity"])
            by_supplier[best["supplier_id"]].append(
                {
                    "ingredient_id": shortage["ingredient_id"],
                    "quantity": round(qty, 2),
                    "unit_price": best["unit_price"],
                }
            )

        purchase_orders = []
        for supplier_id, items in by_supplier.items():
            try:
                po = procurement_service.create_purchase_order(
                    self.db,
                    supplier_id=supplier_id,
                    items=items,
                    notes="Prepared by Procurement Agent from demand-driven shortage analysis.",
                    created_by_agent=self.name,
                )
                purchase_orders.append(
                    {
                        "id": po.id,
                        "po_number": po.po_number,
                        "supplier": po.supplier.name,
                        "total": po.total,
                        "status": po.status,
                        "items": [
                            {"ingredient": i.ingredient.name, "quantity": i.ordered_quantity, "unit_price": i.unit_price}
                            for i in po.items
                        ],
                    }
                )
                self.log(
                    f"Created purchase order {po.po_number} for {po.supplier.name} "
                    f"({po.total:.0f}) awaiting owner approval.",
                    event_type="action",
                    tool="create_purchase_order",
                    detail={"purchase_order": po.po_number, "total": po.total},
                    workflow_id=workflow_id,
                )
            except procurement_service.ProcurementError as exc:
                self.log(
                    f"Skipped purchase order for supplier {supplier_id}: {exc}",
                    event_type="error",
                    status="warning",
                    tool="create_purchase_order",
                    workflow_id=workflow_id,
                )

        return {"purchase_orders": purchase_orders, "comparisons": comparisons}

    def generate_recommendations(self, workflow_id: Optional[int] = None) -> List:
        recs = insights.analyze_supplier_pricing(self.db)
        for rec in recs:
            self.log(
                f"Recommendation created: {rec.title}",
                event_type="recommendation",
                detail={"recommendation_id": rec.id},
                workflow_id=workflow_id,
            )
        return recs
