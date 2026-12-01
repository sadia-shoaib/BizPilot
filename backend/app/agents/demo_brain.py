"""Deterministic, tool-grounded assistant used when no LLM key is configured.

This is intentionally rule-based: intent routing + live database tools. It is
always reported to the client as ``mode="demo"`` so nobody mistakes it for an LLM.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.agents.llm import DISCLAIMER
from app.models.catalog import Ingredient, Product
from app.tools.registry import ToolContext, ToolError, execute_tool


def _money(value: Any) -> str:
    try:
        return "Rs " + f"{float(value):,.0f}"
    except (TypeError, ValueError):
        return "Rs 0"


def _days_from_text(text: str, default: int = 30) -> int:
    if "today" in text or "yesterday" in text:
        return 1
    if "week" in text:
        return 7
    if "month" in text:
        return 30
    match = re.search(r"(\d+)\s*day", text)
    if match:
        return max(1, min(int(match.group(1)), 365))
    return default


def _match_products(db: Session, text: str) -> List[Product]:
    products = db.query(Product).filter(Product.is_active.is_(True)).all()
    matches = []
    for product in products:
        tokens = product.name.lower().split()
        if product.name.lower() in text or (tokens and all(t in text for t in tokens)):
            matches.append(product)
    return matches


def _match_ingredients(db: Session, text: str) -> List[Ingredient]:
    ingredients = db.query(Ingredient).filter(Ingredient.is_active.is_(True)).all()
    return [i for i in ingredients if i.name.lower() in text]


def _run(db: Session, ctx: ToolContext, name: str, arguments: Dict[str, Any], traces: List[dict]) -> Any:
    try:
        result = execute_tool(db, name, arguments, ctx)
        traces.append(
            {
                "tool": name,
                "arguments": arguments,
                "result_preview": json.dumps(result, default=str)[:400],
            }
        )
        return result
    except ToolError as exc:
        traces.append({"tool": name, "arguments": arguments, "result_preview": f"error: {exc}"})
        return {"error": str(exc)}


def _quantity_near(text: str, product_name: str) -> int:
    name = re.escape(product_name.lower())
    patterns = [
        rf"(\d+)\s*(?:x\s*)?{name}",
        rf"{name}\s*(?:x\s*)?(\d+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return max(1, min(int(match.group(1)), 10))
    return 1


def _menu_reply(result: dict) -> str:
    lines = ["Here's the current menu:"]
    by_category: Dict[str, List[dict]] = {}
    for item in result.get("menu", []):
        by_category.setdefault(item["category"], []).append(item)
    for category, items in by_category.items():
        lines.append(f"\n**{category}**")
        for item in items:
            status = "available" if item["available"] else "sold out today"
            lines.append(f"• {item['product']} — {_money(item['price'])} ({status})")
    return "\n".join(lines)


def _forecast_reply(result: dict) -> str:
    forecasts = result.get("forecasts", [])
    if not forecasts:
        return "I don't have a forecast yet. Run the Demand Agent to generate one."
    forecasts = sorted(forecasts, key=lambda f: f["predicted_units"], reverse=True)
    lines = [f"Predicted demand for {forecasts[0]['date']}:"]
    for f in forecasts[:8]:
        lines.append(
            f"• {f['product']}: ~{f['predicted_units']:.0f} units "
            f"(range {f['range'][0]:.0f}–{f['range'][1]:.0f}, confidence {f['confidence']*100:.0f}%)"
        )
    top = forecasts[0]
    lines.append(f"\n{top['explanation']}")
    return "\n".join(lines)


def _financial_reply(data: dict) -> str:
    if data.get("error"):
        return f"I couldn't retrieve the financials: {data['error']}"
    lines = [
        f"Financial summary ({data.get('period_days', data.get('start', ''))} days ending {data.get('end', '')}):",
        f"• Revenue: {_money(data.get('revenue'))}",
        f"• Cost of ingredients: {_money(data.get('cogs'))}",
        f"• Gross profit: {_money(data.get('gross_profit'))} ({data.get('margin_pct', 0)}% margin)",
        f"• Recorded expenses: {_money(data.get('expenses'))}",
        f"• Net profit: {_money(data.get('net_profit'))}",
        f"• Orders: {data.get('orders', 0)} · Average order: {_money(data.get('average_order_value'))}",
    ]
    if data.get("wastage"):
        lines.append(
            f"• Wastage: {_money(data['wastage'].get('value'))} ({data['wastage'].get('quantity', 0):g} units)"
        )
    lines.append("\nAll figures come from recorded sales and expenses in the database.")
    return "\n".join(lines)


def _inventory_reply(result: dict) -> str:
    items = result.get("items", [])
    if not items:
        return "All ingredients are above their safety thresholds right now."
    lines = [f"{len(items)} ingredient(s) need attention (total stock value {_money(result.get('total_stock_value'))}):"]
    for item in items[:10]:
        lines.append(
            f"• {item['ingredient']}: {item['stock']:g} {item['unit']} "
            f"(min {item['min_stock']:g}) — value {_money(item['stock_value'])}"
        )
    return "\n".join(lines)


def _availability_reply(result: dict) -> str:
    lines = []
    for check in result.get("checks", []):
        if not check.get("found"):
            lines.append(f"• {check['requested']}: not on the menu.")
        elif check["is_available"]:
            lines.append(
                f"• {check['product']}: available at {_money(check['price'])} "
                f"(~{check['units_possible']} servings possible from stock)."
            )
        else:
            lines.append(f"• {check['product']}: temporarily unavailable due to ingredient stock.")
    return "\n".join(lines) or "I couldn't find that item."


def _supplier_reply(result: dict) -> str:
    options = result.get("options", [])
    if not options:
        return result.get("reasoning") or "No supplier quotes found."
    lines = [f"Supplier comparison for {result['ingredient_name']} ({result['quantity']:g} units):"]
    for option in options[:4]:
        lines.append(
            f"• {option['supplier_name']}: {_money(option['unit_price'])}/unit, "
            f"lead time {option['lead_time_days']}d, rating {option['rating']:.1f}/5 "
            f"→ est. {_money(option['estimated_cost'])}"
        )
    lines.append(f"\nRecommendation: {result['reasoning']}")
    lines.append("Creating a purchase order still requires the owner's approval.")
    return "\n".join(lines)


def _recommendation_reply(result: dict) -> str:
    items = result.get("recommendations", [])
    if not items:
        return "No open recommendations right now. The agents will surface new ones on their next run."
    lines = ["Open AI recommendations:"]
    for item in items[:8]:
        lines.append(
            f"• [{item['priority'].upper()}] {item['title']}\n  {item['problem']}\n  → {item['action']}"
        )
    return "\n".join(lines)


def _order_reply(result: dict) -> str:
    if result.get("error"):
        return f"I couldn't place that order: {result['error']}"
    return (
        f"Order **{result['order_number']}** placed for {_money(result['total'])} "
        f"(status: {result['status']}). {result.get('message', '')}".strip()
    )


def _report_reply(db: Session, ctx: ToolContext, traces: List[dict], days: int) -> str:
    financials = _run(db, ctx, "get_financials", {"days": days}, traces)
    products = _run(db, ctx, "get_product_sales", {"days": days, "limit": 5}, traces)
    forecast = _run(db, ctx, "get_demand_forecast", {"days_ahead": 1}, traces)
    recommendations = _run(db, ctx, "get_recommendations", {"status": "open"}, traces)
    lines = [f"**Business report — last {days} days**", "", _financial_reply(financials), "", "**Top products**"]
    for item in products.get("products", []):
        lines.append(f"• {item['name']}: {item['quantity']} units, {_money(item['revenue'])} revenue")
    lines.append("")
    lines.append("**Tomorrow's demand**")
    for f in sorted(forecast.get("forecasts", []), key=lambda x: x["predicted_units"], reverse=True)[:5]:
        lines.append(f"• {f['product']}: ~{f['predicted_units']:.0f} units")
    lines.append("")
    lines.append("**Recommended actions**")
    for item in recommendations.get("recommendations", [])[:5]:
        lines.append(f"• {item['title']}")
    return "\n".join(lines)


HELP_TEXT = """I can help with live canteen data. Try asking:
• How much did we earn today?
• Which products sell the most?
• What ingredients need restocking?
• What should we prepare tomorrow?
• Which supplier is cheapest for chicken?
• Why is food wastage increasing?
• Generate my weekly business report."""

CUSTOMER_HELP = """I can help with the canteen menu and your orders. Try:
• What's on the menu today?
• How much is the Zinger Burger?
• Is Chicken Biryani available?
• I want 2 chicken rolls, please.
• What's the status of my order ORD-..."""


def answer(db: Session, ctx: ToolContext, message: str, history: Optional[List[dict]] = None) -> dict:
    text = message.lower().strip()
    traces: List[dict] = []
    customer = ctx.channel == "customer"
    suggestions = [
        "What should we prepare tomorrow?",
        "Which ingredients need restocking?",
        "How much did we earn this week?",
    ] if not customer else [
        "What's on the menu?",
        "Is Chicken Biryani available?",
        "I want 1 Zinger Burger",
    ]

    def respond(reply: str) -> dict:
        return {
            "reply": reply,
            "mode": "demo",
            "provider": "rule-based demo engine",
            "tools_used": traces,
            "suggestions": suggestions,
            "disclaimer": DISCLAIMER,
        }

    if not text:
        return respond(HELP_TEXT if not customer else CUSTOMER_HELP)

    # Order status lookup works in every channel.
    order_match = re.search(r"(ord[- ]?\d{6}[- ]?[a-z0-9]{6})", text, re.IGNORECASE)
    if order_match or ("order" in text and ("status" in text or "where" in text)):
        number = order_match.group(1).upper().replace(" ", "-") if order_match else ""
        if number:
            result = _run(db, ctx, "get_order_status", {"order_number": number}, traces)
            if result.get("error"):
                return respond(f"I couldn't find order {number}. Please check the order number.")
            items = ", ".join(f"{i['quantity']}x {i['product']}" for i in result["items"])
            return respond(
                f"Order **{result['order_number']}** is **{result['status']}** "
                f"({result['payment_status']}), total {_money(result['total'])}. Items: {items}."
            )

    if customer:
        if any(word in text for word in ("menu", "what do you have", "what's available", "price", "how much is")):
            matched = _match_products(db, text)
            if matched and ("price" in text or "how much" in text):
                result = _run(db, ctx, "check_availability", {"products": [matched[0].name]}, traces)
                return respond(_availability_reply(result))
            result = _run(db, ctx, "get_menu", {}, traces)
            return respond(_menu_reply(result))

        if "available" in text or "in stock" in text:
            matched = _match_products(db, text)
            if matched:
                result = _run(db, ctx, "check_availability", {"products": [p.name for p in matched]}, traces)
                return respond(_availability_reply(result))
            return respond("Which item would you like me to check? For example: \"Is Chicken Biryani available?\"")

        if any(word in text for word in ("want", "order", "buy", "get me", "add")):
            matched = _match_products(db, text)
            if matched:
                products = [{"product": p.name, "quantity": _quantity_near(text, p.name)} for p in matched]
                result = _run(db, ctx, "place_order", {"products": products, "notes": message[:200]}, traces)
                return respond(_order_reply(result) if not result.get("error") else f"I couldn't place that order: {result['error']}")

        if "thank" in text:
            return respond("You're welcome! Enjoy your meal.")
        if any(word in text for word in ("hi", "hello", "hey")):
            return respond("Hi! I can help with the menu, availability, prices and orders. " + CUSTOMER_HELP)
        return respond(CUSTOMER_HELP)

    # ---- Owner / staff intents ----
    if any(word in text for word in ("report", "summary", "summarise", "summarize")):
        return respond(_report_reply(db, ctx, traces, _days_from_text(text, 7)))

    if any(word in text for word in ("cheap", "supplier")) and _match_ingredients(db, text):
        ingredient = _match_ingredients(db, text)[0]
        qty = max(ingredient.min_stock, ingredient.current_stock * 0.5, 1)
        result = _run(db, ctx, "compare_suppliers", {"ingredient": ingredient.name, "quantity": qty}, traces)
        if result.get("error"):
            return respond(f"I couldn't compare suppliers: {result['error']}")
        return respond(_supplier_reply(result))

    if "supplier" in text:
        result = _run(db, ctx, "get_suppliers", {}, traces)
        lines = ["Active suppliers:"]
        for s in result.get("suppliers", []):
            lines.append(f"• {s['name']} — lead time {s['lead_time_days']}d, rating {s['rating']:.1f}/5")
        return respond("\n".join(lines) or "No suppliers registered.")

    if any(word in text for word in ("restock", "low stock", "running out", "shortage", "need to order", "reorder")):
        result = _run(db, ctx, "get_inventory_status", {"low_only": True}, traces)
        return respond(_inventory_reply(result))

    if any(word in text for word in ("expire", "expiry", "wastage", "waste", "throw")):
        expiring = _run(db, ctx, "get_expiring_ingredients", {"days": 5}, traces)
        waste = _run(db, ctx, "get_wastage", {"days": 7}, traces)
        lines = [f"Wastage in the last 7 days: {_money(waste.get('value'))} ({waste.get('quantity', 0):g} units)."]
        if expiring.get("items"):
            lines.append("\nApproaching expiry:")
            for item in expiring["items"][:6]:
                lines.append(f"• {item['ingredient']}: {item['quantity']:g} {item['unit']} expires {item['expiry_date']}")
        else:
            lines.append("Nothing is expiring in the next 5 days.")
        return respond("\n".join(lines))

    if any(word in text for word in ("predict", "forecast", "tomorrow", "prepare", "demand")):
        result = _run(db, ctx, "get_demand_forecast", {"days_ahead": 1}, traces)
        return respond(_forecast_reply(result))

    if any(word in text for word in ("popular", "best sell", "top product", "most sold", "best-selling", "which products")):
        days = _days_from_text(text, 7)
        result = _run(db, ctx, "get_product_sales", {"days": days, "limit": 6}, traces)
        lines = [f"Top sellers over the last {days} days:"]
        for index, item in enumerate(result.get("products", []), start=1):
            lines.append(f"{index}. {item['name']} — {item['quantity']} units, {_money(item['revenue'])}")
        return respond("\n".join(lines) or "No completed sales in that period.")

    if any(word in text for word in ("revenue", "earn", "profit", "sales", "expense", "income", "turnover", "margin")):
        days = _days_from_text(text, 30)
        result = _run(db, ctx, "get_financials", {"days": days}, traces)
        return respond(_financial_reply(result))

    if any(word in text for word in ("recommend", "insight", "advice", "what should", "suggest")):
        result = _run(db, ctx, "get_recommendations", {"status": "open"}, traces)
        reply = _recommendation_reply(result)
        if result.get("recommendations") is not None and not result["recommendations"]:
            _run(db, ctx, "get_inventory_status", {"low_only": True}, traces)
        return respond(reply)

    if any(word in text for word in ("order", "sold", "receipt")) and not customer:
        result = _run(db, ctx, "get_recent_orders", {"limit": 8}, traces)
        lines = ["Recent orders:"]
        for order in result.get("orders", []):
            lines.append(
                f"• {order['order_number']} — {order['customer']} — {_money(order['total'])} — {order['status']}"
            )
        return respond("\n".join(lines) or "No orders yet.")

    if any(word in text for word in ("menu", "price", "sell", "available")):
        result = _run(db, ctx, "get_menu", {}, traces)
        return respond(_menu_reply(result))

    if any(word in text for word in ("hi", "hello", "hey", "help")):
        return respond(HELP_TEXT)

    # Unknown request: offer a grounded snapshot rather than inventing an answer.
    inventory = _run(db, ctx, "get_inventory_status", {"low_only": True}, traces)
    return respond(
        "I can only answer from live business data, and I didn't understand that request. "
        "Here's a quick snapshot:\n\n" + _inventory_reply(inventory) + "\n\n" + HELP_TEXT
    )
