"""Inventory Intelligence Agent: stock health, multi-level shortage classification, and food waste prevention."""
from __future__ import annotations

from datetime import date, datetime, timedelta
import json
from typing import Any, Dict, List, Optional

from app.agents.base import BaseAgent
from app.models.base import AgentName
from app.models.catalog import Ingredient, Product, RecipeItem
from app.schemas.ai import AgentMessagePayload
from app.services import insights, inventory as inventory_service


class InventoryAgent(BaseAgent):
    name = AgentName.INVENTORY.value
    purpose = "Monitors stock levels, classifies shortage risks, calculates dynamic safety stock, and prevents ingredient spoilage."
    tools = ["get_inventory_status", "get_expiring_ingredients", "check_availability"]

    def scan(self, workflow_id: Optional[int] = None) -> dict:
        """Scan real-time stock levels, low-stock warnings, and expiring ingredients."""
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

        scan_payload = {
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
                    "cost_per_unit": i.cost_per_unit,
                    "value_at_risk": round(i.current_stock * i.cost_per_unit, 2),
                }
                for i in expiring
            ],
            "stock_value": stock_value,
        }

        self.record_observation(
            summary=f"Inventory scan: {len(low)} low stock, {len(expiring)} expiring items. Total stock value ${stock_value:,.2f}.",
            evidence={"low_count": len(low), "expiring_count": len(expiring), "total_value": stock_value},
            workflow_id=workflow_id,
        )
        return scan_payload

    def classify_stock_shortages(
        self,
        requirements: Dict[int, float],
        lead_time_days: int = 2,
        workflow_id: Optional[int] = None,
    ) -> dict:
        """Classify shortages into actual shortages, upcoming shortages, or safety-stock breaches with dynamic buffer calculations."""
        actual_shortages: List[dict] = []
        upcoming_shortages: List[dict] = []
        safety_breaches: List[dict] = []
        healthy_items: List[dict] = []
        all_shortages: List[dict] = []

        for ingredient_id, required in requirements.items():
            ingredient = self.db.get(Ingredient, ingredient_id)
            if ingredient is None:
                continue

            available = ingredient.current_stock
            min_stock = ingredient.min_stock

            # Dynamic safety stock buffer based on lead time and required demand
            dynamic_safety_stock = round(max(min_stock, required * 0.20 * max(lead_time_days, 1)), 2)

            remaining_after_demand = round(available - required, 3)

            item_info = {
                "ingredient_id": ingredient.id,
                "ingredient": ingredient.name,
                "unit": ingredient.unit,
                "required": round(required, 3),
                "available": round(available, 3),
                "min_stock": min_stock,
                "dynamic_safety_stock": dynamic_safety_stock,
                "remaining_after_demand": remaining_after_demand,
                "unit_cost": ingredient.cost_per_unit,
            }

            if available <= 0 or remaining_after_demand < 0:
                shortfall = round(abs(remaining_after_demand), 3) if remaining_after_demand < 0 else round(required, 3)
                suggested_order = round(shortfall + dynamic_safety_stock, 2)
                item_info.update({
                    "classification": "actual_shortage",
                    "severity": "critical",
                    "shortfall": shortfall,
                    "suggested_order_qty": suggested_order,
                })
                actual_shortages.append(item_info)
                all_shortages.append(item_info)
            elif remaining_after_demand < min_stock:
                shortfall = round(min_stock - remaining_after_demand, 3)
                suggested_order = round(shortfall + (dynamic_safety_stock - min_stock), 2)
                item_info.update({
                    "classification": "safety_stock_breach",
                    "severity": "warning",
                    "shortfall": shortfall,
                    "suggested_order_qty": max(suggested_order, round(min_stock * 1.5, 2)),
                })
                safety_breaches.append(item_info)
                all_shortages.append(item_info)
            elif remaining_after_demand < dynamic_safety_stock:
                shortfall = round(dynamic_safety_stock - remaining_after_demand, 3)
                item_info.update({
                    "classification": "upcoming_shortage",
                    "severity": "moderate",
                    "shortfall": shortfall,
                    "suggested_order_qty": round(dynamic_safety_stock, 2),
                })
                upcoming_shortages.append(item_info)
                all_shortages.append(item_info)
            else:
                item_info.update({
                    "classification": "healthy",
                    "severity": "none",
                    "shortfall": 0.0,
                    "suggested_order_qty": 0.0,
                })
                healthy_items.append(item_info)

        summary = (
            f"Shortage classification complete: {len(actual_shortages)} critical shortage(s), "
            f"{len(safety_breaches)} safety stock breach(es), {len(upcoming_shortages)} upcoming deficit(s), "
            f"{len(healthy_items)} healthy item(s)."
        )

        ai_mode = self.is_ai_enabled()
        ai_investigation = None
        if ai_mode and all_shortages:
            ai_investigation = self.investigate_shortages_with_ai(all_shortages, workflow_id=workflow_id)
            if ai_investigation.get("recommended_mitigation"):
                summary += f" AI Recommendation: {ai_investigation['recommended_mitigation']}"

        self.log(
            summary,
            event_type="analysis",
            tool="check_availability",
            detail={
                "critical": [s["ingredient"] for s in actual_shortages],
                "safety_breaches": [s["ingredient"] for s in safety_breaches],
            },
            workflow_id=workflow_id,
        )

        self.record_observation(
            summary=summary,
            evidence={
                "actual_shortages_count": len(actual_shortages),
                "safety_breaches_count": len(safety_breaches),
                "upcoming_shortages_count": len(upcoming_shortages),
            },
            workflow_id=workflow_id,
            mode="llm_reasoning" if ai_mode else "deterministic",
        )

        return {
            "all_shortages": all_shortages,
            "actual_shortages": actual_shortages,
            "safety_breaches": safety_breaches,
            "upcoming_shortages": upcoming_shortages,
            "healthy_items": healthy_items,
            "ai_investigation": ai_investigation,
            "summary": summary,
        }

    def investigate_shortages_with_ai(
        self,
        shortages: List[dict],
        workflow_id: Optional[int] = None,
        user=None,
        provider=None,
    ) -> Dict[str, Any]:
        """Investigate shortages/expiry and evaluate mitigation strategies using LLMProvider."""
        llm = self.get_ai_provider(provider)
        compact = [
            {
                "ingredient": s.get("ingredient"),
                "severity": s.get("severity"),
                "available": s.get("available"),
                "required": s.get("required"),
                "shortfall": s.get("shortfall"),
            }
            for s in shortages[:10]
        ]
        prompt = (
            f"Analyze these inventory shortage risks and propose operational mitigation.\n"
            f"Shortages: {json.dumps(compact)}\n"
            f"Return JSON with severity, root_cause, recommended_mitigation, affected_menu_items (list), urgency_level."
        )
        res = llm.generate_structured(
            prompt=prompt,
            schema={"type": "object"},
            system_instruction="You are BizPilot Inventory Intelligence Agent. Evaluate stockouts and spoilage risks accurately. Return a single JSON object summarizing findings.",
        )
        if isinstance(res, list):
            if res and isinstance(res[0], dict):
                first = dict(res[0])
                first["all_items"] = res
                res = first
            else:
                res = {"recommended_mitigation": str(res), "severity": "high"}
        usage = getattr(llm, "last_usage", None)
        self.log_llm_execution(
            provider_name=llm.name,
            model_name=llm.model,
            summary=f"Investigated {len(shortages)} shortage(s) via {llm.name}/{llm.model}",
            duration_ms=getattr(llm, "last_duration_ms", 0.0),
            prompt_tokens=usage.prompt_tokens if usage else 0,
            completion_tokens=usage.completion_tokens if usage else 0,
            total_tokens=usage.total_tokens if usage else 0,
            mode="llm_reasoning",
            workflow_id=workflow_id,
        )
        return res

    def investigate_with_tools(
        self,
        question: str,
        user=None,
        workflow_id: Optional[int] = None,
        provider=None,
    ) -> Dict[str, Any]:
        """Investigate inventory conditions autonomously using authorized inventory tools."""
        return self.run_ai_tool_loop(
            prompt=question,
            system_instruction=(
                "You are BizPilot Inventory Agent. Investigate stock levels, expiring ingredients, "
                "and product availability strictly through your authorized tools."
            ),
            user=user,
            channel="workflow",
            workflow_id=workflow_id,
            provider=provider,
        )

    def check_shortages(
        self, requirements: Dict[int, float], workflow_id: Optional[int] = None
    ) -> List[dict]:
        """Backward-compatible shortage evaluation returning standard list of deficit dictionaries."""
        res = self.classify_stock_shortages(requirements, workflow_id=workflow_id)
        return res["all_shortages"]

    def analyze_food_waste_and_expiry(
        self, within_days: int = 5, workflow_id: Optional[int] = None
    ) -> dict:
        """Scan expiring ingredients, compute financial value at risk, and identify candidate menu items for promotional specials."""
        expiring = inventory_service.expiring_items(self.db, within_days=within_days)
        total_value_at_risk = sum(i.current_stock * i.cost_per_unit for i in expiring)

        at_risk_details = []
        promotional_candidates: List[dict] = []

        # Find products that utilize these expiring ingredients
        for ing in expiring:
            at_risk_details.append({
                "ingredient_id": ing.id,
                "name": ing.name,
                "current_stock": ing.current_stock,
                "unit": ing.unit,
                "expiry_date": ing.expiry_date.isoformat() if ing.expiry_date else None,
                "days_left": (ing.expiry_date - date.today()).days if ing.expiry_date else 0,
                "unit_cost": ing.cost_per_unit,
                "value_at_risk": round(ing.current_stock * ing.cost_per_unit, 2),
            })

            # Check recipes using this ingredient
            recipe_items = self.db.query(RecipeItem).filter(RecipeItem.ingredient_id == ing.id).all()
            for r in recipe_items:
                product = r.product
                if product and product.is_active:
                    promotional_candidates.append({
                        "product_id": product.id,
                        "product_name": product.name,
                        "original_price": product.price,
                        "recommended_discount_pct": 20,
                        "special_price": round(product.price * 0.80, 2),
                        "expiring_ingredient": ing.name,
                        "ingredient_stock": ing.current_stock,
                        "rationale": f"Uses expiring {ing.name} (expires in {(ing.expiry_date - date.today()).days if ing.expiry_date else 0}d).",
                    })

        # Deduplicate promotional candidates by product_id
        seen_prods = set()
        deduped_promos = []
        for p in promotional_candidates:
            if p["product_id"] not in seen_prods:
                seen_prods.add(p["product_id"])
                deduped_promos.append(p)

        summary = (
            f"Found {len(expiring)} ingredient(s) expiring within {within_days} days "
            f"with ${total_value_at_risk:.2f} total value at risk. "
            f"Identified {len(deduped_promos)} menu candidate(s) for waste-mitigation specials."
        )

        self.record_observation(
            summary=summary,
            evidence={"expiring_items": len(expiring), "value_at_risk": total_value_at_risk},
            workflow_id=workflow_id,
        )

        return {
            "within_days": within_days,
            "expiring_ingredients": at_risk_details,
            "total_value_at_risk": round(total_value_at_risk, 2),
            "promotional_candidates": deduped_promos,
            "summary": summary,
        }

    def prepare_procurement_handoff(
        self, shortages: List[dict], workflow_id: Optional[int] = None
    ) -> AgentMessagePayload:
        """Send structured shortage notification to ProcurementAgent."""
        return self.send_message(
            recipient=AgentName.PROCUREMENT.value,
            message_type="task_delegation",
            summary=f"Inventory shortage alert: {len(shortages)} ingredient(s) need replenishment.",
            workflow_id=workflow_id,
            input_payload={"handoff_type": "inventory_shortage_alert", "shortages": shortages},
            output_payload={"status": "dispatched"},
            execution_status="success",
        )

    def prepare_waste_mitigation_handoff(
        self, waste_data: dict, workflow_id: Optional[int] = None
    ) -> AgentMessagePayload:
        """Send structured waste-mitigation specials request to CustomerAgent."""
        candidates = waste_data.get("promotional_candidates", [])
        return self.send_message(
            recipient=AgentName.CUSTOMER.value,
            message_type="task_delegation",
            summary=f"Waste prevention request: promote {len(candidates)} item(s) to utilize expiring stock.",
            workflow_id=workflow_id,
            input_payload={"handoff_type": "waste_mitigation_promotion_request", **waste_data},
            output_payload={"status": "dispatched"},
            execution_status="success",
        )

    prepare_customer_waste_mitigation_handoff = prepare_waste_mitigation_handoff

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
