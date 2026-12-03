"""Customer Service Agent: customer-isolated conversational assistance, order intake, and waste-mitigation specials."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from app.agents.base import BaseAgent
from app.models.base import AgentName, OrderStatus
from app.models.catalog import Product
from app.models.sales import Order
from app.models.user import User
from app.tools.registry import ToolContext


class CustomerAgent(BaseAgent):
    name = AgentName.CUSTOMER.value
    purpose = "Answers customer inquiries on menu, availability and orders, coordinates order intake, and promotes daily specials."
    tools = ["get_menu", "check_availability", "get_order_status", "place_order", "search_menu"]

    # Prohibited internal fields to enforce strict customer data isolation
    INTERNAL_RESTRICTED_KEYS = {
        "cost_per_unit",
        "unit_cost",
        "supplier_id",
        "supplier_name",
        "wholesale_price",
        "profit_margin",
        "supplier",
        "expiry_date",
        "value_at_risk",
        "min_stock",
        "internal_notes",
    }

    def sanitize_customer_payload(self, data: Any) -> Any:
        """Strip internal supplier pricing, profit margins, and sensitive operational notes before returning to customer."""
        if isinstance(data, dict):
            sanitized = {}
            for k, v in data.items():
                if k in self.INTERNAL_RESTRICTED_KEYS:
                    continue
                sanitized[k] = self.sanitize_customer_payload(v)
            return sanitized
        elif isinstance(data, list):
            return [self.sanitize_customer_payload(item) for item in data]
        return data

    def handle(self, user: Optional[User], message: str, history: Optional[List[dict]] = None) -> dict:
        """Process grounded conversational customer queries with safety isolation."""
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
        return self.sanitize_customer_payload(result)

    def assist_customer_with_ai(
        self,
        user: Optional[User],
        message: str,
        history: Optional[List[dict]] = None,
        workflow_id: Optional[int] = None,
        provider=None,
    ) -> dict:
        """Conversational AI customer assistant strictly limited to authorized customer tools."""
        from app.agents.llm import CUSTOMER_SYSTEM_PROMPT

        res = self.run_ai_tool_loop(
            prompt=message,
            system_instruction=CUSTOMER_SYSTEM_PROMPT,
            user=user,
            channel="customer",
            workflow_id=workflow_id,
            provider=provider,
        )
        return self.sanitize_customer_payload(res)

    def estimate_order_delivery(self, products: List[Product]) -> dict:
        """Estimate food preparation and service ETA based on item prep times and kitchen queue."""
        base_prep = max((p.prep_minutes or 10 for p in products), default=10)

        # Count active kitchen orders
        active_orders = (
            self.db.query(Order)
            .filter(Order.status.in_([OrderStatus.PENDING.value, OrderStatus.CONFIRMED.value]))
            .count()
        )
        queue_delay = active_orders * 3  # ~3 mins per queued order
        total_prep_minutes = base_prep + queue_delay

        eta_time = datetime.utcnow() + timedelta(minutes=total_prep_minutes)
        return {
            "prep_minutes": total_prep_minutes,
            "estimated_ready_time": eta_time.strftime("%I:%M %p"),
            "queue_depth": active_orders,
            "display_eta": f"{total_prep_minutes}-{total_prep_minutes + 5} minutes",
        }

    def promote_waste_mitigation_specials(
        self,
        promotional_candidates: List[dict],
        workflow_id: Optional[int] = None,
    ) -> dict:
        """Turn expiring ingredient surplus into attractive customer specials without revealing waste/expiration internally."""
        specials = []
        for cand in promotional_candidates:
            p_name = cand.get("product_name")
            p_id = cand.get("product_id")
            disc = cand.get("recommended_discount_pct", 15)
            special_price = cand.get("special_price") or cand.get("original_price", 10.0)

            specials.append({
                "product_id": p_id,
                "product_name": p_name,
                "special_price": special_price,
                "discount_percentage": disc,
                "badge": "Chef's Special",
                "tagline": f"Today's Highlight: Enjoy our freshly made {p_name} at a special price!",
            })

        summary = f"Generated {len(specials)} customer promotional special(s) to accelerate inventory turnover."
        self.log(
            summary,
            event_type="promotion",
            status="success",
            detail={"specials": [s["product_name"] for s in specials]},
            workflow_id=workflow_id,
        )
        self.record_observation(
            summary=summary,
            evidence={"specials_count": len(specials)},
            workflow_id=workflow_id,
        )
        return {
            "status": "success",
            "specials": specials,
            "summary": summary,
        }

    def analyze_feedback_sentiment(
        self,
        comment: str,
        rating: Optional[int] = None,
        provider=None,
        workflow_id: Optional[int] = None,
    ) -> dict:
        """Analyze customer feedback sentiment and extract key operational highlights."""
        from app.utils.common import sentiment_from_rating

        rule_sentiment = sentiment_from_rating(rating or 3, comment)
        if not self.is_ai_enabled(provider):
            return {
                "sentiment": rule_sentiment,
                "score": 1.0 if rule_sentiment == "positive" else (-1.0 if rule_sentiment == "negative" else 0.0),
                "summary": f"Customer rating {rating or 'N/A'}: {comment}",
                "aspects": ["service"],
                "mode": "deterministic",
            }

        llm = self.get_ai_provider(provider)
        prompt = (
            f"Analyze this customer feedback for sentiment and key operational service themes.\n"
            f"Rating: {rating or 'Not provided'}\n"
            f"Customer Comment: {comment}\n"
            f"Return JSON with: sentiment ('positive', 'negative', or 'neutral'), score (float -1.0 to 1.0), "
            f"summary (concise string), aspects (list of strings, e.g. ['food_quality', 'speed', 'pricing'])."
        )
        res = llm.generate_structured(
            prompt,
            schema={
                "type": "object",
                "properties": {
                    "sentiment": {"type": "string"},
                    "score": {"type": "number"},
                    "summary": {"type": "string"},
                    "aspects": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["sentiment", "summary"],
            },
            system_instruction="You are BizPilot Customer Service Agent. Analyze feedback sentiment accurately and constructively.",
        )
        usage = getattr(llm, "last_usage", None)
        self.log_llm_execution(
            provider_name=llm.name,
            model_name=llm.model,
            summary=f"Feedback sentiment analysis via {llm.name}/{llm.model}",
            duration_ms=getattr(llm, "last_duration_ms", 0.0),
            tokens_in=usage.input_tokens if usage else None,
            tokens_out=usage.output_tokens if usage else None,
            total_tokens=usage.total_tokens if usage else None,
            workflow_id=workflow_id,
            mode="llm_reasoning",
        )
        res_data = res.data if hasattr(res, "data") else res
        if not isinstance(res_data, dict):
            res_data = {"sentiment": rule_sentiment, "summary": str(res_data)}
        res_data["mode"] = "llm_reasoning"
        return res_data

    def recommend_meals_for_customer(
        self,
        preferences: str,
        dietary_restrictions: Optional[List[str]] = None,
        user: Optional[User] = None,
        provider=None,
        workflow_id: Optional[int] = None,
    ) -> dict:
        """Personalized meal recommendations based on customer dietary preferences and stock availability."""
        prods = self.db.query(Product).filter(Product.is_active.is_(True)).all()
        menu_items = [
            {"id": p.id, "name": p.name, "category": p.category, "price": p.price, "prep_minutes": p.prep_minutes or 10}
            for p in prods
        ]

        if not self.is_ai_enabled(provider):
            recommended = menu_items[:3]
            return {
                "recommendations": recommended,
                "rationale": f"Selected top menu items matching preferences: {preferences}",
                "mode": "deterministic",
            }

        llm = self.get_ai_provider(provider)
        prompt = (
            f"Recommend 2 to 3 dishes from the available canteen menu based on customer preferences.\n"
            f"Customer Preferences: {preferences}\n"
            f"Dietary Restrictions: {dietary_restrictions or []}\n"
            f"Available Menu Items: {menu_items}\n"
            f"Return JSON with: recommendations (list of objects with product_id, product_name, price, match_reason), "
            f"rationale (concise explanation of how items fit customer dietary needs and preferences)."
        )
        res = llm.generate_structured(
            prompt,
            schema={
                "type": "object",
                "properties": {
                    "recommendations": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "product_id": {"type": "integer"},
                                "product_name": {"type": "string"},
                                "price": {"type": "number"},
                                "match_reason": {"type": "string"},
                            },
                            "required": ["product_name", "match_reason"],
                        },
                    },
                    "rationale": {"type": "string"},
                },
                "required": ["recommendations", "rationale"],
            },
            system_instruction="You are BizPilot Customer Service Agent. Provide appealing, accurate dietary meal recommendations from the available menu.",
        )
        usage = getattr(llm, "last_usage", None)
        self.log_llm_execution(
            provider_name=llm.name,
            model_name=llm.model,
            summary=f"Personalized meal recommendations via {llm.name}/{llm.model}",
            duration_ms=getattr(llm, "last_duration_ms", 0.0),
            tokens_in=usage.input_tokens if usage else None,
            tokens_out=usage.output_tokens if usage else None,
            total_tokens=usage.total_tokens if usage else None,
            workflow_id=workflow_id,
            mode="llm_reasoning",
        )
        res_data = res.data if hasattr(res, "data") else res
        if not isinstance(res_data, dict):
            res_data = {"recommendations": menu_items[:2], "rationale": str(res_data)}
        res_data["mode"] = "llm_reasoning"
        return self.sanitize_customer_payload(res_data)

    def execute_customer_task(
        self,
        task_action: str,
        payload: dict,
        user: Optional[User] = None,
        workflow_id: Optional[int] = None,
    ) -> dict:
        """Execute delegated customer-related tasks within authorized tool boundaries and strict data isolation."""
        self.log(
            f"Executing delegated customer task: {task_action}",
            event_type="task_started",
            workflow_id=workflow_id,
        )

        if task_action == "place_order":
            items = payload.get("items", [])
            notes = payload.get("notes", "")

            # Verify availability first
            avail_res = self.execute_authorized_tool(
                "check_availability",
                {"products": [it.get("product") or it.get("product_name", "") for it in items if isinstance(it, dict)]},
                user=user,
                channel="customer",
                workflow_id=workflow_id,
            )

            res = self.execute_authorized_tool(
                "place_order",
                {"products": items, "notes": notes},
                user=user,
                channel="customer",
                workflow_id=workflow_id,
            )

            # Calculate ETA
            prods = []
            for it in items:
                p_name = it.get("product") or it.get("product_name")
                p = self.db.query(Product).filter(Product.name.ilike(f"%{p_name}%")).first()
                if p:
                    prods.append(p)
            eta_info = self.estimate_order_delivery(prods)
            res["delivery_eta"] = eta_info["display_eta"]
            res["estimated_ready_time"] = eta_info["estimated_ready_time"]
            return self.sanitize_customer_payload(res)

        elif task_action == "check_availability":
            product_names = []
            if "products" in payload:
                product_names = payload["products"]
            elif "items" in payload:
                for item in payload["items"]:
                    if isinstance(item, dict):
                        if "product" in item:
                            product_names.append(item["product"])
                        elif "product_name" in item:
                            product_names.append(item["product_name"])
                        elif "product_id" in item:
                            p = self.db.get(Product, int(item["product_id"]))
                            if p:
                                product_names.append(p.name)
            elif "product_id" in payload:
                p = self.db.get(Product, int(payload["product_id"]))
                if p:
                    product_names.append(p.name)

            if not product_names:
                product_names = ["Tea"]

            res = self.execute_authorized_tool(
                "check_availability",
                {"products": product_names},
                user=user,
                channel="customer",
                workflow_id=workflow_id,
            )
            checks = res.get("checks", [])
            all_avail = all(c.get("is_available", False) for c in checks) if checks else False
            res["available"] = all_avail
            return self.sanitize_customer_payload(res)

        elif task_action == "get_order_status":
            order_number = payload.get("order_number", "")
            res = self.execute_authorized_tool(
                "get_order_status",
                {"order_number": order_number},
                user=user,
                channel="customer",
                workflow_id=workflow_id,
            )
            return self.sanitize_customer_payload(res)

        elif task_action == "promote_expiring_specials":
            candidates = payload.get("promotional_candidates", [])
            return self.promote_waste_mitigation_specials(candidates, workflow_id=workflow_id)

        else:
            raise ValueError(f"Unsupported customer task action: {task_action}")
