"""Procurement Intelligence Agent: multi-criteria supplier ranking, failure recovery, and idempotent PO drafting."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
import json
from typing import Any, Dict, List, Optional

from app.agents.base import BaseAgent
from app.models.base import AgentName
from app.models.catalog import Ingredient
from app.models.procurement import Supplier, SupplierProduct
from app.schemas.ai import AgentMessagePayload
from app.services import insights, procurement as procurement_service


class ProcurementAgent(BaseAgent):
    name = AgentName.PROCUREMENT.value
    purpose = "Ranks suppliers via multi-criteria optimization, handles supplier failures, and safely drafts purchase orders for human approval."
    tools = ["compare_suppliers", "create_purchase_order", "get_pending_purchases"]

    def rank_suppliers_multi_criteria(
        self,
        ingredient_id: int,
        quantity: float,
        max_lead_time_days: Optional[int] = None,
        weight_cost: float = 0.45,
        weight_lead_time: float = 0.35,
        weight_rating: float = 0.20,
    ) -> dict:
        """Rank suppliers using a composite score balancing cost, lead time, and supplier reliability rating."""
        comparison = procurement_service.compare_suppliers(self.db, ingredient_id, quantity)
        options = comparison.get("options", [])
        if not options:
            return comparison

        # Determine min and max for normalization
        costs = [opt["estimated_cost"] for opt in options]
        lead_times = [opt["lead_time_days"] for opt in options]
        ratings = [opt.get("rating", 4.0) for opt in options]

        min_c, max_c = min(costs), max(costs)
        min_lt, max_lt = min(lead_times), max(lead_times)
        min_r, max_r = min(ratings), max(ratings)

        scored_options = []
        for opt in options:
            c = opt["estimated_cost"]
            lt = opt["lead_time_days"]
            r = opt.get("rating", 4.0)

            # Normalization (0.0 to 1.0, higher is better)
            norm_cost = 1.0 if max_c == min_c else 1.0 - ((c - min_c) / (max_c - min_c))
            norm_lt = 1.0 if max_lt == min_lt else 1.0 - ((lt - min_lt) / (max_lt - min_lt))
            norm_rating = 1.0 if max_r == min_r else ((r - min_r) / (max_r - min_r))

            score = round(
                (norm_cost * weight_cost) + (norm_lt * weight_lead_time) + (norm_rating * weight_rating),
                3,
            )

            # Hard penalty if exceeding max allowed lead time
            if max_lead_time_days is not None and lt > max_lead_time_days:
                score -= 0.50

            trade_off_note = (
                f"Score {score:.2f} (cost ${c:.2f}, lead time {lt}d, rating {r:.1f}/5.0)"
            )
            opt_copy = dict(opt)
            opt_copy["composite_score"] = score
            opt_copy["trade_off_explanation"] = trade_off_note
            scored_options.append(opt_copy)

        # Sort descending by composite score
        scored_options.sort(key=lambda o: o["composite_score"], reverse=True)
        comparison["options"] = scored_options
        comparison["recommended_supplier"] = scored_options[0]["supplier_name"]
        return comparison

    def source_shortages(
        self,
        shortages: List[dict],
        workflow_id: Optional[int] = None,
        constraints: Optional[Dict[str, Any]] = None,
        prefer_alternative: bool = False,
    ) -> dict:
        """Evaluate suppliers via multi-criteria optimization, handle constraints and fallback, and draft idempotent POs."""
        if not shortages:
            return {
                "purchase_orders": [],
                "comparisons": [],
                "alternatives_considered": [],
                "constraints_detected": [],
                "status": "success",
            }

        constraints = constraints or {}
        max_lead_time = constraints.get("max_lead_time_days")
        disallowed_suppliers = set(constraints.get("disallowed_supplier_ids", []))
        split_urgent = constraints.get("split_urgent_orders", False)

        self.log(
            f"Evaluating suppliers for {len(shortages)} short ingredient(s) with constraints {constraints}.",
            event_type="task_started",
            workflow_id=workflow_id,
        )

        comparisons = []
        alternatives_considered = []
        constraints_detected = []
        by_supplier: Dict[int, List[dict]] = defaultdict(list)
        delivery_estimates: Dict[int, str] = {}

        for shortage in shortages:
            comp = self.rank_suppliers_multi_criteria(
                ingredient_id=shortage["ingredient_id"],
                quantity=shortage["suggested_order_qty"],
                max_lead_time_days=max_lead_time,
            )
            comparisons.append(comp)

            available_options = [
                opt for opt in comp["options"] if opt["supplier_id"] not in disallowed_suppliers
            ]

            if not available_options:
                self.log(
                    f"No available supplier for {shortage['ingredient']}.",
                    event_type="error",
                    status="error",
                    tool="compare_suppliers",
                    workflow_id=workflow_id,
                )
                constraints_detected.append(f"No active supplier available for {shortage['ingredient']}")
                continue

            selected = available_options[0]

            # Check lead time constraint
            if max_lead_time is not None and selected["lead_time_days"] > max_lead_time:
                constraints_detected.append(
                    f"Primary supplier {selected['supplier_name']} lead time ({selected['lead_time_days']}d) "
                    f"exceeds max allowed ({max_lead_time}d) for {shortage['ingredient']}."
                )
                faster_alternatives = [
                    opt for opt in available_options[1:] if opt["lead_time_days"] <= max_lead_time
                ]
                if faster_alternatives:
                    selected = faster_alternatives[0]
                    self.log(
                        f"Lead time constraint triggered fallback: Selected alternative {selected['supplier_name']} "
                        f"({selected['lead_time_days']}d lead time, score {selected.get('composite_score', 0):.2f}).",
                        event_type="decision",
                        tool="compare_suppliers",
                        workflow_id=workflow_id,
                    )
                else:
                    constraints_detected.append(
                        f"No alternative supplier meets the {max_lead_time}d lead time threshold for {shortage['ingredient']}."
                    )
            elif prefer_alternative and len(available_options) > 1:
                selected = available_options[1]
                self.log(
                    f"Requested alternative supplier selection: {selected['supplier_name']} chosen.",
                    event_type="decision",
                    tool="compare_suppliers",
                    workflow_id=workflow_id,
                )

            # Record trade-off analysis
            if len(available_options) > 1:
                alternatives_considered.append(
                    {
                        "ingredient": shortage["ingredient"],
                        "selected_supplier": selected["supplier_name"],
                        "selected_cost": selected["estimated_cost"],
                        "selected_lead_time": selected["lead_time_days"],
                        "composite_score": selected.get("composite_score", 0.0),
                        "other_options": [
                            {
                                "supplier_name": opt["supplier_name"],
                                "estimated_cost": opt["estimated_cost"],
                                "lead_time_days": opt["lead_time_days"],
                                "composite_score": opt.get("composite_score", 0.0),
                            }
                            for opt in available_options
                            if opt["supplier_id"] != selected["supplier_id"]
                        ],
                    }
                )

            self.log(
                f"Selected {selected['supplier_name']} for {shortage['ingredient']} "
                f"(cost ${selected['estimated_cost']:.2f}, lead time {selected['lead_time_days']}d).",
                event_type="decision",
                tool="compare_suppliers",
                detail={"comparison": comp, "selected": selected["supplier_name"]},
                workflow_id=workflow_id,
            )

            # Calculate ETA
            eta_date = (date.today() + timedelta(days=selected["lead_time_days"])).isoformat()
            delivery_estimates[selected["supplier_id"]] = eta_date

            qty = max(shortage["suggested_order_qty"], selected["min_order_quantity"])
            by_supplier[selected["supplier_id"]].append(
                {
                    "ingredient_id": shortage["ingredient_id"],
                    "quantity": round(qty, 2),
                    "unit_price": selected["unit_price"],
                }
            )

        # Create idempotent purchase orders
        purchase_orders = []
        for supplier_id, items in by_supplier.items():
            eta = delivery_estimates.get(supplier_id)
            try:
                po = procurement_service.create_purchase_order(
                    self.db,
                    supplier_id=supplier_id,
                    items=items,
                    notes=f"Prepared by Procurement Agent. Expected delivery: {eta}. Awaiting owner approval.",
                    created_by_agent=self.name,
                )
                purchase_orders.append(
                    {
                        "id": po.id,
                        "po_number": po.po_number,
                        "supplier": po.supplier.name,
                        "total": po.total,
                        "status": po.status,
                        "expected_delivery_date": eta,
                        "reused": False,
                        "items": [
                            {
                                "ingredient": i.ingredient.name,
                                "quantity": i.ordered_quantity,
                                "unit_price": i.unit_price,
                            }
                            for i in po.items
                        ],
                    }
                )
                self.log(
                    f"Drafted purchase order {po.po_number} for {po.supplier.name} (${po.total:.2f}), "
                    f"expected delivery {eta}. Pausing for owner approval.",
                    event_type="action",
                    tool="create_purchase_order",
                    detail={"purchase_order": po.po_number, "total": po.total, "eta": eta},
                    workflow_id=workflow_id,
                )
            except procurement_service.ProcurementError as exc:
                # Idempotency check: Reuse existing open purchase order if duplicate detected
                existing_po = procurement_service.find_duplicate_po(
                    self.db, supplier_id, [i["ingredient_id"] for i in items]
                )
                if existing_po is not None:
                    purchase_orders.append(
                        {
                            "id": existing_po.id,
                            "po_number": existing_po.po_number,
                            "supplier": existing_po.supplier.name,
                            "total": existing_po.total,
                            "status": existing_po.status,
                            "expected_delivery_date": eta,
                            "reused": True,
                            "items": [
                                {
                                    "ingredient": i.ingredient.name,
                                    "quantity": i.ordered_quantity,
                                    "unit_price": i.unit_price,
                                }
                                for i in existing_po.items
                            ],
                        }
                    )
                    self.log(
                        f"Reused open purchase order {existing_po.po_number} to prevent duplicate financial commitment.",
                        event_type="decision",
                        status="success",
                        tool="create_purchase_order",
                        detail={"reused_po": existing_po.po_number},
                        workflow_id=workflow_id,
                    )
                else:
                    self.log(
                        f"Skipped purchase order for supplier {supplier_id}: {exc}",
                        event_type="error",
                        status="warning",
                        tool="create_purchase_order",
                        workflow_id=workflow_id,
                    )

        ai_mode = self.is_ai_enabled()
        ai_tradeoff_analysis = None
        if ai_mode and (alternatives_considered or purchase_orders):
            ai_tradeoff_analysis = self.analyze_supplier_tradeoffs_with_ai(
                alternatives_considered, purchase_orders, constraints_detected, workflow_id=workflow_id
            )

        status = "success" if purchase_orders else ("no_action" if not shortages else "partial_success")
        result_payload = {
            "purchase_orders": purchase_orders,
            "comparisons": comparisons,
            "alternatives_considered": alternatives_considered,
            "constraints_detected": constraints_detected,
            "ai_tradeoff_analysis": ai_tradeoff_analysis,
            "status": status,
        }

        self.record_observation(
            summary=f"Sourced shortages: {len(purchase_orders)} PO(s) drafted, {len(alternatives_considered)} trade-offs evaluated.",
            evidence={"po_count": len(purchase_orders), "constraints": constraints_detected},
            workflow_id=workflow_id,
            mode="llm_reasoning" if ai_mode else "deterministic",
        )
        return result_payload

    def analyze_supplier_tradeoffs_with_ai(
        self,
        alternatives_considered: List[dict],
        purchase_orders: List[dict],
        constraints_detected: List[str],
        workflow_id: Optional[int] = None,
        provider=None,
    ) -> Dict[str, Any]:
        """Use LLMProvider to justify PO selection and evaluate supplier trade-offs."""
        llm = self.get_ai_provider(provider)
        prompt = (
            f"Evaluate supplier selection trade-offs and justify purchase order recommendations.\n"
            f"Alternatives Considered: {json.dumps(alternatives_considered[:6], default=str)}\n"
            f"Drafted POs: {json.dumps([{'po': p.get('po_number'), 'supplier': p.get('supplier'), 'total': p.get('total')} for p in purchase_orders])}\n"
            f"Constraints Detected: {constraints_detected}\n"
            f"Return JSON with analysis, recommended_supplier, tradeoff_rationale, alternative_options (list), risk_assessment."
        )
        res = llm.generate_structured(
            prompt=prompt,
            schema={"type": "object"},
            system_instruction="You are BizPilot Procurement Agent. Justify supplier trade-offs clearly. Return a single JSON object. POs always require owner approval.",
        )
        if isinstance(res, list):
            res = res[0] if (res and isinstance(res[0], dict)) else {"tradeoff_rationale": str(res)}
        usage = getattr(llm, "last_usage", None)
        self.log_llm_execution(
            provider_name=llm.name,
            model_name=llm.model,
            summary=f"Analyzed supplier trade-offs for {len(purchase_orders)} PO(s) via {llm.name}/{llm.model}",
            duration_ms=getattr(llm, "last_duration_ms", 0.0),
            prompt_tokens=usage.prompt_tokens if usage else 0,
            completion_tokens=usage.completion_tokens if usage else 0,
            total_tokens=usage.total_tokens if usage else 0,
            mode="llm_reasoning",
            workflow_id=workflow_id,
        )
        return res

    def source_with_tools(
        self,
        request_text: str,
        user=None,
        workflow_id: Optional[int] = None,
        provider=None,
    ) -> Dict[str, Any]:
        """Evaluate suppliers and pending orders autonomously via authorized procurement tools."""
        return self.run_ai_tool_loop(
            prompt=request_text,
            system_instruction=(
                "You are BizPilot Procurement Agent. Compare suppliers and draft purchase orders using "
                "authorized tools. Purchase orders are always placed in pending_approval state."
            ),
            user=user,
            channel="workflow",
            workflow_id=workflow_id,
            provider=provider,
        )

    def handle_supplier_failure(
        self,
        failed_supplier_id: int,
        affected_ingredient_ids: List[int],
        workflow_id: Optional[int] = None,
    ) -> dict:
        """Recover from primary supplier delivery failure by automatically switching to secondary ranked suppliers."""
        failed_supplier = self.db.get(Supplier, failed_supplier_id)
        supplier_name = failed_supplier.name if failed_supplier else f"ID {failed_supplier_id}"

        self.log(
            f"Supplier failure detected for '{supplier_name}'. Initiating emergency alternative supplier recovery.",
            event_type="alert",
            status="warning",
            workflow_id=workflow_id,
        )

        recovery_actions = []
        for ing_id in affected_ingredient_ids:
            ingredient = self.db.get(Ingredient, ing_id)
            if not ingredient:
                continue

            order_qty = max(ingredient.min_stock, 10.0)
            comp = self.rank_suppliers_multi_criteria(ing_id, order_qty)
            alternatives = [
                opt for opt in comp.get("options", []) if opt["supplier_id"] != failed_supplier_id
            ]

            if alternatives:
                backup = alternatives[0]
                recovery_actions.append({
                    "ingredient_id": ing_id,
                    "ingredient_name": ingredient.name,
                    "quantity": order_qty,
                    "failed_supplier": supplier_name,
                    "replacement_supplier": backup["supplier_name"],
                    "replacement_supplier_id": backup["supplier_id"],
                    "lead_time_days": backup["lead_time_days"],
                    "unit_price": backup["unit_price"],
                })

        summary = (
            f"Supplier recovery plan: {len(recovery_actions)} item(s) rerouted from failed supplier "
            f"'{supplier_name}' to verified alternative suppliers."
        )

        self.record_observation(
            summary=summary,
            evidence={"failed_supplier": supplier_name, "rerouted_items": len(recovery_actions)},
            workflow_id=workflow_id,
        )

        return {
            "failed_supplier_id": failed_supplier_id,
            "failed_supplier_name": supplier_name,
            "recovery_actions": recovery_actions,
            "status": "recovered" if recovery_actions else "failed",
            "summary": summary,
        }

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
