"""Dashboard summary and analytics endpoints."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.base import OrderStatus
from app.models.sales import Order
from app.models.user import User
from app.security import require_roles
from app.services import finance as finance_service

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


@router.get("/summary")
def dashboard_summary(
    start: Optional[date] = None,
    end: Optional[date] = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    return finance_service.dashboard_overview(db, start, end)


@router.get("/analytics")
def dashboard_analytics(
    days: int = Query(default=30, ge=7, le=120),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    end = date.today()
    start = end - timedelta(days=days - 1)
    series = finance_service.revenue_series(db, start, end)
    completed = (
        db.query(Order.created_at)
        .filter(
            Order.created_at >= datetime.combine(start, datetime.min.time()),
            Order.status == OrderStatus.COMPLETED.value,
        )
        .all()
    )
    hour_counts: dict[int, int] = {}
    for (created_at,) in completed:
        hour_counts[created_at.hour] = hour_counts.get(created_at.hour, 0) + 1
    hourly = [{"hour": hour, "orders": count} for hour, count in sorted(hour_counts.items())]
    return {
        "range": {"start": start.isoformat(), "end": end.isoformat()},
        "series": series,
        "top_products": finance_service.top_products(db, start, end, limit=10),
        "category_sales": finance_service.category_sales(db, start, end),
        "expense_breakdown": finance_service.expense_breakdown(db, start, end),
        "status_counts": finance_service.order_status_counts(db),
        "wastage": finance_service.wastage_summary(db, start, end),
        "hourly_orders": hourly,
        "forecast_vs_actual": _forecast_vs_actual(db, days=14),
    }


def _forecast_vs_actual(db: Session, days: int = 14) -> list:
    from app.models.intelligence import DemandForecast

    cutoff = date.today() - timedelta(days=days)
    rows = (
        db.query(DemandForecast)
        .filter(DemandForecast.forecast_date >= cutoff, DemandForecast.actual_quantity.isnot(None))
        .all()
    )
    by_date: dict[str, dict] = {}
    for row in rows:
        key = row.forecast_date.isoformat()
        entry = by_date.setdefault(key, {"date": key, "predicted": 0.0, "actual": 0.0})
        entry["predicted"] += row.predicted_quantity
        entry["actual"] += row.actual_quantity or 0
    return [by_date[key] for key in sorted(by_date)]
