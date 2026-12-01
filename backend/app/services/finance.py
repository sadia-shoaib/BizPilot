"""Financial aggregations and dashboard analytics."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.base import MovementType, OrderStatus, POStatus
from app.models.catalog import Category, Ingredient, Product
from app.models.finance import Expense
from app.models.intelligence import ApprovalRequest, AIRecommendation
from app.models.inventory import InventoryMovement
from app.models.procurement import PurchaseOrder
from app.models.sales import Order, OrderItem, SalesRecord
from app.utils.common import daterange, money


def _range(start: Optional[date], end: Optional[date]) -> tuple[date, date]:
    end = end or date.today()
    start = start or (end - timedelta(days=29))
    if start > end:
        start, end = end, start
    return start, end


def financial_summary(db: Session, start: Optional[date] = None, end: Optional[date] = None) -> dict:
    start, end = _range(start, end)
    revenue, cogs = (
        db.query(func.coalesce(func.sum(SalesRecord.revenue), 0.0), func.coalesce(func.sum(SalesRecord.cost), 0.0))
        .filter(SalesRecord.sale_date >= start, SalesRecord.sale_date <= end)
        .one()
    )
    actual_expenses = (
        db.query(func.coalesce(func.sum(Expense.amount), 0.0))
        .filter(Expense.expense_date >= start, Expense.expense_date <= end, Expense.is_estimate.is_(False))
        .scalar()
    )
    estimated_expenses = (
        db.query(func.coalesce(func.sum(Expense.amount), 0.0))
        .filter(Expense.expense_date >= start, Expense.expense_date <= end, Expense.is_estimate.is_(True))
        .scalar()
    )
    order_count = (
        db.query(func.count(SalesRecord.id))
        .filter(SalesRecord.sale_date >= start, SalesRecord.sale_date <= end)
        .scalar()
    )
    revenue = money(revenue)
    cogs = money(cogs)
    actual_expenses = money(actual_expenses)
    estimated_expenses = money(estimated_expenses)
    gross_profit = money(revenue - cogs)
    net_profit = money(gross_profit - actual_expenses)
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "revenue": revenue,
        "cogs": cogs,
        "gross_profit": gross_profit,
        "margin_pct": round((gross_profit / revenue * 100) if revenue else 0, 1),
        "expenses": actual_expenses,
        "estimated_expenses": estimated_expenses,
        "net_profit": net_profit,
        "orders": order_count,
        "average_order_value": money(revenue / order_count) if order_count else 0.0,
        "is_estimate": False,
    }


def revenue_series(db: Session, start: date, end: date) -> List[dict]:
    rows = (
        db.query(SalesRecord.sale_date, func.sum(SalesRecord.revenue), func.sum(SalesRecord.cost), func.count(SalesRecord.id))
        .filter(SalesRecord.sale_date >= start, SalesRecord.sale_date <= end)
        .group_by(SalesRecord.sale_date)
        .all()
    )
    by_day = {row[0]: row for row in rows}
    expense_rows = (
        db.query(Expense.expense_date, func.sum(Expense.amount))
        .filter(Expense.expense_date >= start, Expense.expense_date <= end, Expense.is_estimate.is_(False))
        .group_by(Expense.expense_date)
        .all()
    )
    expenses_by_day = {row[0]: row[1] for row in expense_rows}
    series = []
    for day in daterange(start, end):
        row = by_day.get(day)
        series.append(
            {
                "date": day.isoformat(),
                "revenue": money(row[1]) if row else 0.0,
                "cost": money(row[2]) if row else 0.0,
                "profit": money((row[1] - row[2]) if row else 0.0),
                "orders": int(row[3]) if row else 0,
                "expenses": money(expenses_by_day.get(day, 0.0)),
            }
        )
    return series


def expense_breakdown(db: Session, start: Optional[date] = None, end: Optional[date] = None) -> List[dict]:
    start, end = _range(start, end)
    rows = (
        db.query(Expense.category, func.sum(Expense.amount), func.count(Expense.id))
        .filter(Expense.expense_date >= start, Expense.expense_date <= end, Expense.is_estimate.is_(False))
        .group_by(Expense.category)
        .order_by(func.sum(Expense.amount).desc())
        .all()
    )
    return [{"category": row[0], "amount": money(row[1]), "count": row[2]} for row in rows]


def top_products(db: Session, start: date, end: date, limit: int = 8) -> List[dict]:
    rows = (
        db.query(
            Product.id,
            Product.name,
            func.sum(OrderItem.quantity),
            func.sum(OrderItem.line_total),
        )
        .join(OrderItem, OrderItem.product_id == Product.id)
        .join(Order, Order.id == OrderItem.order_id)
        .filter(
            Order.status == OrderStatus.COMPLETED.value,
            Order.created_at >= datetime.combine(start, datetime.min.time()),
            Order.created_at < datetime.combine(end + timedelta(days=1), datetime.min.time()),
        )
        .group_by(Product.id, Product.name)
        .order_by(func.sum(OrderItem.quantity).desc())
        .limit(limit)
        .all()
    )
    return [
        {"product_id": row[0], "name": row[1], "quantity": int(row[2] or 0), "revenue": money(row[3] or 0)}
        for row in rows
    ]


def category_sales(db: Session, start: date, end: date) -> List[dict]:
    rows = (
        db.query(Category.name, func.sum(OrderItem.line_total), func.sum(OrderItem.quantity))
        .join(Product, Product.category_id == Category.id)
        .join(OrderItem, OrderItem.product_id == Product.id)
        .join(Order, Order.id == OrderItem.order_id)
        .filter(
            Order.status == OrderStatus.COMPLETED.value,
            Order.created_at >= datetime.combine(start, datetime.min.time()),
            Order.created_at < datetime.combine(end + timedelta(days=1), datetime.min.time()),
        )
        .group_by(Category.name)
        .order_by(func.sum(OrderItem.line_total).desc())
        .all()
    )
    return [{"category": row[0], "revenue": money(row[1] or 0), "quantity": int(row[2] or 0)} for row in rows]


def wastage_summary(db: Session, start: date, end: date) -> dict:
    rows = (
        db.query(func.coalesce(func.sum(InventoryMovement.quantity), 0.0), func.coalesce(func.sum(InventoryMovement.quantity * InventoryMovement.unit_cost), 0.0))
        .filter(
            InventoryMovement.movement_type == MovementType.WASTE.value,
            InventoryMovement.created_at >= datetime.combine(start, datetime.min.time()),
            InventoryMovement.created_at < datetime.combine(end + timedelta(days=1), datetime.min.time()),
        )
        .one()
    )
    return {"quantity": round(abs(rows[0] or 0), 2), "value": money(abs(rows[1] or 0))}


def dashboard_overview(db: Session, start: Optional[date] = None, end: Optional[date] = None) -> dict:
    end = end or date.today()
    start = start or (end - timedelta(days=29))
    summary = financial_summary(db, start, end)
    today_summary = financial_summary(db, end, end)
    inventory_value = money(
        db.query(func.coalesce(func.sum(Ingredient.current_stock * Ingredient.cost_per_unit), 0.0))
        .filter(Ingredient.is_active.is_(True))
        .scalar()
    )
    low_stock = (
        db.query(Ingredient)
        .filter(Ingredient.is_active.is_(True), Ingredient.current_stock <= Ingredient.min_stock)
        .order_by((Ingredient.current_stock - Ingredient.min_stock).asc())
        .limit(8)
        .all()
    )
    pending_approvals = (
        db.query(func.count(ApprovalRequest.id)).filter(ApprovalRequest.status == "pending").scalar()
    )
    open_recommendations = (
        db.query(AIRecommendation)
        .filter(AIRecommendation.status == "open")
        .order_by(AIRecommendation.created_at.desc())
        .limit(5)
        .all()
    )
    recent_orders = (
        db.query(Order).order_by(Order.created_at.desc()).limit(8).all()
    )
    from app.models.intelligence import DemandForecast

    tomorrow = end + timedelta(days=1)
    forecasts = (
        db.query(DemandForecast, Product.name)
        .join(Product, DemandForecast.product_id == Product.id)
        .filter(DemandForecast.forecast_date == tomorrow)
        .order_by(DemandForecast.predicted_quantity.desc())
        .limit(6)
        .all()
    )
    wastage = wastage_summary(db, start, end)
    prev_start = start - (end - start) - timedelta(days=1)
    prev_end = start - timedelta(days=1)
    prev = financial_summary(db, prev_start, prev_end)
    revenue_change = (
        round((summary["revenue"] - prev["revenue"]) / prev["revenue"] * 100, 1)
        if prev["revenue"]
        else None
    )
    return {
        "range": {"start": start.isoformat(), "end": end.isoformat()},
        "summary": summary,
        "today": {
            "revenue": today_summary["revenue"],
            "orders": today_summary["orders"],
            "profit": today_summary["gross_profit"],
        },
        "revenue_change_pct": revenue_change,
        "inventory_value": inventory_value,
        "low_stock": [
            {
                "id": i.id,
                "name": i.name,
                "unit": i.unit,
                "current_stock": i.current_stock,
                "min_stock": i.min_stock,
                "stock_value": i.stock_value,
            }
            for i in low_stock
        ],
        "low_stock_count": len(low_stock),
        "pending_approvals": pending_approvals,
        "wastage": wastage,
        "revenue_series": revenue_series(db, start, end),
        "top_products": top_products(db, start, end),
        "category_sales": category_sales(db, start, end),
        "expense_breakdown": expense_breakdown(db, start, end),
        "forecast": [
            {
                "product_id": f.product_id,
                "product_name": name,
                "predicted_quantity": f.predicted_quantity,
                "lower_bound": f.lower_bound,
                "upper_bound": f.upper_bound,
                "confidence": f.confidence,
            }
            for f, name in forecasts
        ],
        "recommendations": [
            {
                "id": r.id,
                "agent": r.agent,
                "title": r.title,
                "priority": r.priority,
                "confidence": r.confidence,
                "status": r.status,
                "created_at": r.created_at.isoformat(),
            }
            for r in open_recommendations
        ],
        "recent_orders": [
            {
                "id": o.id,
                "order_number": o.order_number,
                "customer_name": o.customer_name,
                "status": o.status,
                "payment_status": o.payment_status,
                "total": o.total,
                "created_at": o.created_at.isoformat(),
            }
            for o in recent_orders
        ],
    }


def order_status_counts(db: Session) -> Dict[str, int]:
    rows = db.query(Order.status, func.count(Order.id)).group_by(Order.status).all()
    return {status: count for status, count in rows}
