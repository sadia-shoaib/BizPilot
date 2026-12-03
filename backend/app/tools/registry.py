"""Authorized backend tools exposed to AI agents and the assistant.

Every tool validates its arguments and returns JSON-serialisable data. Agents never
receive database sessions or raw SQL access beyond these functions.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.base import OrderStatus
from app.models.catalog import Ingredient, Product
from app.models.intelligence import AIRecommendation
from app.models.procurement import PurchaseOrder, Supplier
from app.models.sales import Order
from app.services import finance as finance_service
from app.services import forecasting, insights, inventory as inventory_service, orders as order_service
from app.services import procurement as procurement_service
from app.utils.common import money


class ToolError(ValueError):
    pass


@dataclass
class ToolContext:
    user: Any = None
    role: str = "admin"
    db: Optional[Session] = None
    channel: str = "assistant"  # assistant | customer | workflow


@dataclass
class Tool:
    name: str
    description: str
    parameters: Dict[str, Any]
    handler: Callable[..., dict]
    scopes: tuple = ("assistant", "workflow")
    financial: bool = False
    allowed_roles: tuple = ("admin", "manager")


def _summarise(text: str, limit: int = 300) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def tool_sales_summary(db: Session, ctx: ToolContext, days: int = 30) -> dict:
    days = max(1, min(int(days), 365))
    end = date.today()
    start = end - timedelta(days=days - 1)
    summary = finance_service.financial_summary(db, start, end)
    return {"period_days": days, **summary}


def tool_product_sales(db: Session, ctx: ToolContext, days: int = 7, limit: int = 10) -> dict:
    days = max(1, min(int(days), 365))
    end = date.today()
    start = end - timedelta(days=days - 1)
    rows = finance_service.top_products(db, start, end, limit=max(1, min(int(limit), 30)))
    return {"period_days": days, "products": rows}


def tool_forecast(db: Session, ctx: ToolContext, product_name: Optional[str] = None, days_ahead: int = 1) -> dict:
    days_ahead = max(1, min(int(days_ahead), 14))
    query = db.query(Product).filter(Product.is_active.is_(True))
    if product_name:
        query = query.filter(Product.name.ilike(f"%{product_name}%"))
    products = query.limit(30).all()
    if not products:
        raise ToolError(f"No menu item matches '{product_name}'")
    series = forecasting.product_daily_sales(db, 45)
    results = []
    for offset in range(1, days_ahead + 1):
        target = date.today() + timedelta(days=offset)
        for product in products:
            payload = forecasting.forecast_product(db, product, target_date=target, cached_series=series)
            results.append(
                {
                    "product": product.name,
                    "date": target.isoformat(),
                    "predicted_units": payload["predicted_quantity"],
                    "range": [payload["lower_bound"], payload["upper_bound"]],
                    "confidence": payload["confidence"],
                    "model": payload["model_name"],
                    "explanation": payload["explanation"],
                }
            )
    return {"days_ahead": days_ahead, "forecasts": results}


def tool_inventory_status(db: Session, ctx: ToolContext, low_only: bool = False) -> dict:
    query = db.query(Ingredient).filter(Ingredient.is_active.is_(True))
    if low_only:
        query = query.filter(Ingredient.current_stock <= Ingredient.min_stock)
    rows = query.order_by(Ingredient.current_stock.asc()).all()
    return {
        "items": [
            {
                "ingredient": i.name,
                "stock": i.current_stock,
                "unit": i.unit,
                "min_stock": i.min_stock,
                "stock_value": i.stock_value,
                "expiry_date": i.expiry_date.isoformat() if i.expiry_date else None,
                "low": i.current_stock <= i.min_stock,
            }
            for i in rows
        ],
        "total_stock_value": money(sum(i.current_stock * i.cost_per_unit for i in rows)),
        "low_stock_count": sum(1 for i in rows if i.current_stock <= i.min_stock),
    }


def tool_expiring(db: Session, ctx: ToolContext, days: int = 5) -> dict:
    days = max(0, min(int(days), 30))
    rows = inventory_service.expiring_items(db, within_days=days)
    return {
        "within_days": days,
        "items": [
            {
                "ingredient": i.name,
                "quantity": i.current_stock,
                "unit": i.unit,
                "expiry_date": i.expiry_date.isoformat() if i.expiry_date else None,
                "value_at_risk": i.stock_value,
            }
            for i in rows
        ],
    }


def tool_compare_suppliers(db: Session, ctx: ToolContext, ingredient: str, quantity: float) -> dict:
    ingredient_row = db.query(Ingredient).filter(Ingredient.name.ilike(f"%{ingredient}%")).first()
    if ingredient_row is None:
        raise ToolError(f"Ingredient '{ingredient}' not found")
    return procurement_service.compare_suppliers(db, ingredient_row.id, max(float(quantity), 0.1))


def tool_pending_purchases(db: Session, ctx: ToolContext) -> dict:
    rows = (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.status.in_(["draft", "pending_approval", "approved", "ordered"]))
        .order_by(PurchaseOrder.created_at.desc())
        .limit(20)
        .all()
    )
    return {
        "purchase_orders": [
            {
                "po_number": po.po_number,
                "supplier": po.supplier.name if po.supplier else "",
                "status": po.status,
                "total": po.total,
                "items": len(po.items),
                "created_at": po.created_at.isoformat(),
            }
            for po in rows
        ]
    }


def tool_create_purchase_order(
    db: Session,
    ctx: ToolContext,
    items: List[dict],
    supplier_id: Optional[int] = None,
    notes: str = "",
) -> dict:
    """Create a purchase order that always waits for human approval."""
    if not items:
        raise ToolError("At least one item is required")
    resolved = []
    for item in items:
        ingredient = None
        if item.get("ingredient_id"):
            ingredient = db.get(Ingredient, int(item["ingredient_id"]))
        elif item.get("ingredient"):
            ingredient = db.query(Ingredient).filter(Ingredient.name.ilike(f"%{item['ingredient']}%")).first()
        if ingredient is None:
            raise ToolError(f"Ingredient not found: {item}")
        qty = float(item.get("quantity", 0))
        if qty <= 0:
            raise ToolError("Quantity must be positive")
        price = float(item.get("unit_price") or 0)
        if price <= 0:
            quote = procurement_service.compare_suppliers(db, ingredient.id, qty)
            options = [o for o in quote["options"] if supplier_id is None or o["supplier_id"] == supplier_id]
            if not options:
                raise ToolError(f"No supplier quote available for {ingredient.name}")
            price = options[0]["unit_price"]
            supplier_id = supplier_id or options[0]["supplier_id"]
        resolved.append({"ingredient_id": ingredient.id, "quantity": qty, "unit_price": price})

    if supplier_id is None:
        raise ToolError("supplier_id could not be determined")

    po = procurement_service.create_purchase_order(
        db,
        supplier_id=supplier_id,
        items=resolved,
        notes=notes,
        created_by_agent="Procurement Agent",
    )
    return {
        "po_number": po.po_number,
        "status": po.status,
        "supplier": po.supplier.name if po.supplier else "",
        "total": po.total,
        "requires_owner_approval": True,
        "items": [
            {"ingredient": i.ingredient.name, "quantity": i.ordered_quantity, "unit_price": i.unit_price}
            for i in po.items
        ],
    }


def tool_menu(db: Session, ctx: ToolContext, category: Optional[str] = None) -> dict:
    products = db.query(Product).filter(Product.is_active.is_(True)).all()
    result = []
    for product in products:
        available, max_units = inventory_service.product_availability(db, product)
        result.append(
            {
                "product": product.name,
                "category": product.category.name if product.category else "Uncategorised",
                "price": product.price,
                "prep_minutes": product.prep_minutes,
                "available": product.is_available and available,
                "units_possible": max_units,
            }
        )
    if category:
        result = [r for r in result if category.lower() in r["category"].lower()]
    return {"menu": result, "count": len(result)}


def tool_check_availability(db: Session, ctx: ToolContext, products: List[str]) -> dict:
    if not products:
        raise ToolError("Provide at least one product name")
    checks = []
    for name in products:
        product = db.query(Product).filter(Product.name.ilike(f"%{name}%")).first()
        if product is None:
            checks.append({"requested": name, "found": False})
            continue
        available, max_units = inventory_service.product_availability(db, product)
        checks.append(
            {
                "requested": name,
                "found": True,
                "product": product.name,
                "price": product.price,
                "is_available": product.is_available and available,
                "units_possible": max_units,
            }
        )
    return {"checks": checks}


def tool_recent_orders(db: Session, ctx: ToolContext, limit: int = 10, status: Optional[str] = None) -> dict:
    query = db.query(Order)
    if status:
        query = query.filter(Order.status == status)
    rows = query.order_by(Order.created_at.desc()).limit(max(1, min(int(limit), 50))).all()
    return {
        "orders": [
            {
                "order_number": o.order_number,
                "customer": o.customer_name,
                "status": o.status,
                "payment_status": o.payment_status,
                "total": o.total,
                "created_at": o.created_at.isoformat(),
                "items": [f"{i.quantity}x {i.product_name}" for i in o.items],
            }
            for o in rows
        ]
    }


def tool_order_status(db: Session, ctx: ToolContext, order_number: str) -> dict:
    order = db.query(Order).filter(Order.order_number.ilike(f"%{order_number}%")).first()
    if order is None:
        raise ToolError(f"Order '{order_number}' not found")
    if ctx.role == "customer" and ctx.user:
        belongs_to_user = (
            order.created_by == ctx.user.id
            or (order.customer and order.customer.user_id == ctx.user.id)
        )
        if not belongs_to_user:
            raise ToolError(f"Order '{order_number}' not found")
    return {
        "order_number": order.order_number,
        "status": order.status,
        "payment_status": order.payment_status,
        "total": order.total,
        "placed_at": order.created_at.isoformat(),
        "items": [
            {"product": i.product_name, "quantity": i.quantity, "line_total": i.line_total} for i in order.items
        ],
    }


def tool_place_customer_order(
    db: Session, ctx: ToolContext, products: List[dict], notes: str = ""
) -> dict:
    from app.schemas.orders import OrderCreate, OrderItemIn

    if not products:
        raise ToolError("Provide the items the customer wants to order")
    lines = []
    for entry in products:
        name = entry.get("product") or entry.get("name")
        qty = int(entry.get("quantity", 1))
        product = db.query(Product).filter(Product.name.ilike(f"%{name}%")).first()
        if product is None:
            raise ToolError(f"Menu item not found: {name}")
        lines.append(OrderItemIn(product_id=product.id, quantity=max(1, min(qty, 20))))
    payload = OrderCreate(
        items=lines,
        customer_name=ctx.user.full_name if ctx.user else "Customer",
        notes=notes,
        payment_method="cash",
    )
    try:
        order = order_service.create_order(db, payload, ctx.user)
    except order_service.AvailabilityError as exc:
        raise ToolError(str(exc))
    return {
        "order_number": order.order_number,
        "status": order.status,
        "total": order.total,
        "message": "Order placed. It will be confirmed by the canteen team.",
    }


def tool_financials(db: Session, ctx: ToolContext, days: int = 30) -> dict:
    days = max(1, min(int(days), 365))
    end = date.today()
    start = end - timedelta(days=days - 1)
    summary = finance_service.financial_summary(db, start, end)
    summary["expense_categories"] = finance_service.expense_breakdown(db, start, end)
    summary["wastage"] = finance_service.wastage_summary(db, start, end)
    return summary


def tool_wastage(db: Session, ctx: ToolContext, days: int = 7) -> dict:
    days = max(1, min(int(days), 90))
    end = date.today()
    return finance_service.wastage_summary(db, end - timedelta(days=days - 1), end)


def tool_suppliers(db: Session, ctx: ToolContext) -> dict:
    rows = db.query(Supplier).filter(Supplier.is_active.is_(True)).all()
    return {
        "suppliers": [
            {
                "id": s.id,
                "name": s.name,
                "lead_time_days": s.lead_time_days,
                "rating": s.rating,
                "products": [p.ingredient.name if p.ingredient else "" for p in s.products],
            }
            for s in rows
        ]
    }


def tool_recommendations(db: Session, ctx: ToolContext, status: str = "open") -> dict:
    query = db.query(AIRecommendation)
    if status:
        query = query.filter(AIRecommendation.status == status)
    rows = query.order_by(AIRecommendation.created_at.desc()).limit(20).all()
    return {
        "recommendations": [
            {
                "id": r.id,
                "agent": r.agent,
                "title": r.title,
                "problem": r.problem,
                "action": r.suggested_action,
                "priority": r.priority,
                "confidence": r.confidence,
                "status": r.status,
            }
            for r in rows
        ]
    }


def tool_menu_search(db: Session, ctx: ToolContext, query: str) -> dict:
    rows = (
        db.query(Product)
        .filter(Product.is_active.is_(True), Product.name.ilike(f"%{query}%"))
        .limit(10)
        .all()
    )
    return {
        "matches": [
            {"product": p.name, "price": p.price, "description": p.description, "available": p.is_available}
            for p in rows
        ]
    }


TOOLS: Dict[str, Tool] = {
    "get_sales_summary": Tool(
        "get_sales_summary",
        "Revenue, costs and profit totals for the last N days.",
        {"type": "object", "properties": {"days": {"type": "integer", "default": 30}}},
        tool_sales_summary,
        scopes=("assistant", "workflow"),
        financial=True,
        allowed_roles=("admin", "manager"),
    ),
    "get_product_sales": Tool(
        "get_product_sales",
        "Best-selling products ranked by units for a period.",
        {
            "type": "object",
            "properties": {"days": {"type": "integer", "default": 7}, "limit": {"type": "integer", "default": 10}},
        },
        tool_product_sales,
        scopes=("assistant", "workflow"),
        financial=False,
        allowed_roles=("admin", "manager"),
    ),
    "get_demand_forecast": Tool(
        "get_demand_forecast",
        "Predict upcoming demand per menu item using sales history.",
        {
            "type": "object",
            "properties": {
                "product_name": {"type": "string"},
                "days_ahead": {"type": "integer", "default": 1},
            },
        },
        tool_forecast,
        scopes=("assistant", "workflow"),
        financial=False,
        allowed_roles=("admin", "manager", "staff"),
    ),
    "get_inventory_status": Tool(
        "get_inventory_status",
        "Current ingredient stock levels, optionally only low-stock items.",
        {"type": "object", "properties": {"low_only": {"type": "boolean", "default": False}}},
        tool_inventory_status,
        scopes=("assistant", "workflow"),
        financial=False,
        allowed_roles=("admin", "manager", "staff"),
    ),
    "get_expiring_ingredients": Tool(
        "get_expiring_ingredients",
        "Ingredients approaching their expiry date.",
        {"type": "object", "properties": {"days": {"type": "integer", "default": 5}}},
        tool_expiring,
        scopes=("assistant", "workflow"),
        financial=False,
        allowed_roles=("admin", "manager", "staff"),
    ),
    "compare_suppliers": Tool(
        "compare_suppliers",
        "Rank active suppliers for an ingredient by price, lead time and rating.",
        {
            "type": "object",
            "properties": {
                "ingredient": {"type": "string"},
                "quantity": {"type": "number"},
            },
            "required": ["ingredient", "quantity"],
        },
        tool_compare_suppliers,
        scopes=("assistant", "workflow"),
        financial=False,
        allowed_roles=("admin", "manager", "staff"),
    ),
    "get_pending_purchases": Tool(
        "get_pending_purchases",
        "List purchase orders awaiting approval or delivery.",
        {"type": "object", "properties": {}},
        tool_pending_purchases,
        scopes=("assistant", "workflow"),
        financial=True,
        allowed_roles=("admin", "manager"),
    ),
    "create_purchase_order": Tool(
        "create_purchase_order",
        "Create a purchase order. It is always placed in pending-approval state for the owner.",
        {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "ingredient": {"type": "string"},
                            "ingredient_id": {"type": "integer"},
                            "quantity": {"type": "number"},
                            "unit_price": {"type": "number"},
                        },
                    },
                },
                "supplier_id": {"type": "integer"},
                "notes": {"type": "string"},
            },
            "required": ["items"],
        },
        tool_create_purchase_order,
        scopes=("workflow", "assistant"),
        financial=True,
        allowed_roles=("admin", "manager"),
    ),
    "get_menu": Tool(
        "get_menu",
        "Menu items with prices and live availability.",
        {"type": "object", "properties": {"category": {"type": "string"}}},
        tool_menu,
        scopes=("assistant", "workflow", "customer"),
        financial=False,
        allowed_roles=("admin", "manager", "staff", "customer"),
    ),
    "check_availability": Tool(
        "check_availability",
        "Check whether specific menu items can be prepared from current stock.",
        {
            "type": "object",
            "properties": {"products": {"type": "array", "items": {"type": "string"}}},
            "required": ["products"],
        },
        tool_check_availability,
        scopes=("assistant", "workflow", "customer"),
        financial=False,
        allowed_roles=("admin", "manager", "staff", "customer"),
    ),
    "get_recent_orders": Tool(
        "get_recent_orders",
        "Recent orders with status and totals.",
        {
            "type": "object",
            "properties": {"limit": {"type": "integer", "default": 10}, "status": {"type": "string"}},
        },
        tool_recent_orders,
        scopes=("assistant", "workflow"),
        financial=False,
        allowed_roles=("admin", "manager", "staff"),
    ),
    "get_order_status": Tool(
        "get_order_status",
        "Look up the status of an order by its order number.",
        {
            "type": "object",
            "properties": {"order_number": {"type": "string"}},
            "required": ["order_number"],
        },
        tool_order_status,
        scopes=("assistant", "workflow", "customer"),
        financial=False,
        allowed_roles=("admin", "manager", "staff", "customer"),
    ),
    "place_order": Tool(
        "place_order",
        "Place a customer order for menu items.",
        {
            "type": "object",
            "properties": {
                "products": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "product": {"type": "string"},
                            "quantity": {"type": "integer"},
                        },
                    },
                },
                "notes": {"type": "string"},
            },
            "required": ["products"],
        },
        tool_place_customer_order,
        scopes=("customer",),
        financial=True,
        allowed_roles=("admin", "manager", "staff", "customer"),
    ),
    "get_financials": Tool(
        "get_financials",
        "Financial summary including revenue, expenses and wastage.",
        {"type": "object", "properties": {"days": {"type": "integer", "default": 30}}},
        tool_financials,
        scopes=("assistant", "workflow"),
        financial=True,
        allowed_roles=("admin", "manager"),
    ),
    "get_wastage": Tool(
        "get_wastage",
        "Wastage quantity and value for the last N days.",
        {"type": "object", "properties": {"days": {"type": "integer", "default": 7}}},
        tool_wastage,
        scopes=("assistant", "workflow"),
        financial=True,
        allowed_roles=("admin", "manager"),
    ),
    "get_suppliers": Tool(
        "get_suppliers",
        "List active suppliers and the ingredients they supply.",
        {"type": "object", "properties": {}},
        tool_suppliers,
        scopes=("assistant", "workflow"),
        financial=False,
        allowed_roles=("admin", "manager", "staff"),
    ),
    "get_recommendations": Tool(
        "get_recommendations",
        "Current AI recommendations and their status.",
        {"type": "object", "properties": {"status": {"type": "string", "default": "open"}}},
        tool_recommendations,
        scopes=("assistant", "workflow"),
        financial=False,
        allowed_roles=("admin", "manager", "staff"),
    ),
    "search_menu": Tool(
        "search_menu",
        "Search the menu by name.",
        {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        tool_menu_search,
        scopes=("assistant", "workflow", "customer"),
        financial=False,
        allowed_roles=("admin", "manager", "staff", "customer"),
    ),
}


def tools_for(channel: str, role: Optional[str] = None) -> List[Tool]:
    results = [tool for tool in TOOLS.values() if channel in tool.scopes]
    if role:
        results = [tool for tool in results if role == "admin" or role in tool.allowed_roles]
    return results


def tool_schemas(channel: str, role: Optional[str] = None) -> List[dict]:
    return [
        {"name": t.name, "description": t.description, "parameters": t.parameters}
        for t in tools_for(channel, role)
    ]


def execute_tool(db: Session, name: str, arguments: Dict[str, Any], ctx: ToolContext) -> dict:
    tool = TOOLS.get(name)
    if tool is None:
        raise ToolError(f"Unknown tool '{name}'")
    if ctx.channel not in tool.scopes:
        raise ToolError(f"Tool '{name}' is not available in this channel")
    if ctx.role != "admin" and ctx.role not in tool.allowed_roles:
        raise ToolError(f"Tool '{name}' is not permitted for role '{ctx.role}'")
    if tool.financial and ctx.channel == "customer":
        raise ToolError("Financial tools are not available to customers")
    if tool.financial and ctx.role not in ("admin", "manager") and tool.name != "place_order":
        raise ToolError(f"Financial tool '{name}' requires management permissions")
    try:
        return tool.handler(db, ctx, **arguments)
    except TypeError as exc:
        raise ToolError(f"Invalid arguments for {name}: {exc}")
