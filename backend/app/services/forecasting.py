"""Demand forecasting with scikit-learn and a transparent statistical fallback."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from app.models.base import OrderStatus
from app.models.catalog import Product
from app.models.intelligence import DemandForecast
from app.models.sales import Order, OrderItem


def product_daily_sales(db: Session, days: int = 45) -> Dict[int, Dict[date, float]]:
    """Aggregate completed-order quantities per product per day."""
    start = datetime.utcnow().date() - timedelta(days=days - 1)
    rows = (
        db.query(Order.created_at, OrderItem.product_id, OrderItem.quantity)
        .join(OrderItem, OrderItem.order_id == Order.id)
        .filter(Order.status == OrderStatus.COMPLETED.value, Order.created_at >= start)
        .all()
    )
    series: Dict[int, Dict[date, float]] = {}
    for created_at, product_id, quantity in rows:
        day = created_at.date() if isinstance(created_at, datetime) else created_at
        series.setdefault(product_id, {})
        series[product_id][day] = series[product_id].get(day, 0.0) + quantity
    return series


def business_daily_sales(db: Session, days: int = 45) -> Dict[date, dict]:
    start = datetime.utcnow().date() - timedelta(days=days - 1)
    rows = (
        db.query(Order.created_at, Order.total, OrderItem.quantity)
        .outerjoin(OrderItem, OrderItem.order_id == Order.id)
        .filter(Order.status == OrderStatus.COMPLETED.value, Order.created_at >= start)
        .all()
    )
    daily: Dict[date, dict] = {}
    for created_at, total, qty in rows:
        day = created_at.date() if isinstance(created_at, datetime) else created_at
        entry = daily.setdefault(day, {"revenue": 0.0, "items": 0, "order_ids": set()})
        entry["items"] += qty or 0
    # revenue needs order-level totals, recompute cleanly
    order_rows = (
        db.query(Order.created_at, Order.total)
        .filter(Order.status == OrderStatus.COMPLETED.value, Order.created_at >= start)
        .all()
    )
    for created_at, total in order_rows:
        day = created_at.date() if isinstance(created_at, datetime) else created_at
        entry = daily.setdefault(day, {"revenue": 0.0, "items": 0, "order_ids": set()})
        entry["revenue"] += total or 0
        entry["orders"] = entry.get("orders", 0) + 1
    for entry in daily.values():
        entry.pop("order_ids", None)
    return daily


def _series_list(series: Dict[date, float], days: int) -> List[tuple[date, float]]:
    today = datetime.utcnow().date()
    return [(today - timedelta(days=days - 1 - i), series.get(today - timedelta(days=days - 1 - i), 0.0)) for i in range(days)]


def forecast_product(
    db: Session,
    product: Product,
    target_date: Optional[date] = None,
    history_days: int = 45,
    cached_series: Optional[Dict[int, Dict[date, float]]] = None,
) -> dict:
    target_date = target_date or (datetime.utcnow().date() + timedelta(days=1))
    series = cached_series if cached_series is not None else product_daily_sales(db, history_days)
    points = _series_list(series.get(product.id, {}), history_days)
    values = [v for _, v in points]
    total = sum(values)
    mean = total / max(len(values), 1)

    predicted = None
    model_name = "seasonal-average"
    confidence = 0.35
    spread = max(mean * 0.3, 2.0)
    explanation = ""

    if len(values) >= 14 and total > 0:
        try:
            import numpy as np
            from sklearn.linear_model import Ridge

            rows, targets = [], []
            for idx, (day, value) in enumerate(points):
                dow = day.weekday()
                rows.append(
                    [
                        idx / max(len(points) - 1, 1),  # normalized trend
                        *[1.0 if dow == d else 0.0 for d in range(1, 7)],  # Monday=0 is baseline
                        1.0 if dow >= 5 else 0.0,
                    ]
                )
                targets.append(value)
            model = Ridge(alpha=1.0)
            model.fit(np.array(rows), np.array(targets))
            dow = target_date.weekday()
            feature = [
                1.0 + 1.0 / max(len(points) - 1, 1),
                *[1.0 if dow == d else 0.0 for d in range(1, 7)],
                1.0 if dow >= 5 else 0.0,
            ]
            predicted = float(model.predict(np.array([feature]))[0])
            residuals = np.array(targets) - model.predict(np.array(rows))
            mae = float(np.mean(np.abs(residuals)))
            spread = max(mae * 1.4, 1.5)
            confidence = max(0.35, min(0.9, 1.0 - (mae / mean if mean else 1.0)))
            model_name = "ridge-regression"
            weekday_name = target_date.strftime("%A")
            recent = sum(values[-7:])
            prior = sum(values[-14:-7]) if len(values) >= 14 else recent
            trend = "up" if recent > prior * 1.05 else "down" if recent < prior * 0.95 else "flat"
            explanation = (
                f"{product.name} averages {mean:.1f} units/day. Recent 7-day volume is "
                f"trending {trend} versus the previous week. {weekday_name} is modelled with "
                f"day-of-week seasonality (training MAE ~{mae:.1f} units)."
            )
        except Exception:  # pragma: no cover - scikit-learn unavailable
            predicted = None

    if predicted is None:
        same_weekday = [v for d, v in points if d.weekday() == target_date.weekday()]
        base = sum(same_weekday) / len(same_weekday) if same_weekday else mean
        predicted = base
        spread = max(base * 0.35, 2.0)
        confidence = 0.4 if total else 0.2
        explanation = (
            f"Limited history: using a seasonal average of {base:.1f} units for "
            f"{target_date.strftime('%A')}s."
        )

    predicted = max(0.0, round(predicted))
    return {
        "product_id": product.id,
        "product_name": product.name,
        "forecast_date": target_date,
        "predicted_quantity": float(predicted),
        "lower_bound": float(max(0, round(predicted - spread))),
        "upper_bound": float(round(predicted + spread)),
        "confidence": round(confidence, 3),
        "model_name": model_name,
        "explanation": explanation,
        "history_mean": round(mean, 2),
        "history_days": history_days,
    }


def generate_forecasts(
    db: Session, days_ahead: int = 1, product_ids: Optional[Iterable[int]] = None, history_days: int = 45
) -> List[dict]:
    query = db.query(Product).filter(Product.is_active.is_(True))
    if product_ids:
        query = query.filter(Product.id.in_(list(product_ids)))
    products = query.all()
    cached = product_daily_sales(db, history_days)
    today = datetime.utcnow().date()
    results = []
    # refresh actuals on older forecasts for evaluation dashboards
    pending = (
        db.query(DemandForecast)
        .filter(DemandForecast.forecast_date <= today, DemandForecast.actual_quantity.is_(None))
        .all()
    )
    for forecast in pending:
        actual = cached.get(forecast.product_id, {}).get(forecast.forecast_date, 0.0)
        forecast.actual_quantity = actual

    for offset in range(1, days_ahead + 1):
        target = today + timedelta(days=offset)
        for product in products:
            payload = forecast_product(db, product, target_date=target, history_days=history_days, cached_series=cached)
            existing = (
                db.query(DemandForecast)
                .filter(
                    DemandForecast.product_id == product.id,
                    DemandForecast.forecast_date == target,
                )
                .first()
            )
            if existing:
                existing.predicted_quantity = payload["predicted_quantity"]
                existing.lower_bound = payload["lower_bound"]
                existing.upper_bound = payload["upper_bound"]
                existing.confidence = payload["confidence"]
                existing.model_name = payload["model_name"]
                existing.generated_at = datetime.utcnow()
            else:
                db.add(
                    DemandForecast(
                        product_id=product.id,
                        forecast_date=target,
                        predicted_quantity=payload["predicted_quantity"],
                        lower_bound=payload["lower_bound"],
                        upper_bound=payload["upper_bound"],
                        confidence=payload["confidence"],
                        model_name=payload["model_name"],
                    )
                )
            results.append(payload)
    db.flush()
    return results


def latest_forecasts(db: Session, forecast_date: Optional[date] = None) -> List[dict]:
    target = forecast_date or (datetime.utcnow().date() + timedelta(days=1))
    rows = (
        db.query(DemandForecast, Product)
        .join(Product, DemandForecast.product_id == Product.id)
        .filter(DemandForecast.forecast_date == target)
        .order_by(DemandForecast.predicted_quantity.desc())
        .all()
    )
    return [
        {
            "id": f.id,
            "product_id": product.id,
            "product_name": product.name,
            "category": product.category.name if product.category else "Uncategorised",
            "forecast_date": f.forecast_date,
            "predicted_quantity": f.predicted_quantity,
            "lower_bound": f.lower_bound,
            "upper_bound": f.upper_bound,
            "confidence": f.confidence,
            "model_name": f.model_name,
            "actual_quantity": f.actual_quantity,
        }
        for f, product in rows
    ]
