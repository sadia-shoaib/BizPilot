"""Evidence-backed recommendation generation shared by agents and APIs."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.base import AgentName, MovementType, OrderStatus, Priority
from app.models.catalog import Ingredient, Product
from app.models.intelligence import AIRecommendation
from app.models.inventory import InventoryMovement
from app.models.sales import Order, OrderItem
from app.services import forecasting, inventory as inventory_service, procurement as procurement_service
from app.utils.common import money


def _dedupe(db: Session, recommendation_type: str, title: str, hours: int = 20) -> bool:
    cutoff = datetime.utcnow() - timedelta(hours=hours)
    existing = (
        db.query(AIRecommendation)
        .filter(
            AIRecommendation.recommendation_type == recommendation_type,
            AIRecommendation.title == title,
            AIRecommendation.status == "open",
            AIRecommendation.created_at >= cutoff,
        )
        .first()
    )
    return existing is not None


def create_recommendation(
    db: Session,
    *,
    agent: str,
    recommendation_type: str,
    title: str,
    problem: str,
    evidence: dict,
    reasoning: str,
    suggested_action: str,
    expected_impact: str,
    confidence: float,
    priority: str = Priority.MEDIUM.value,
    dedupe: bool = True,
) -> Optional[AIRecommendation]:
    if dedupe and _dedupe(db, recommendation_type, title):
        return None
    rec = AIRecommendation(
        agent=agent,
        recommendation_type=recommendation_type,
        title=title,
        problem=problem,
        evidence=evidence,
        reasoning=reasoning,
        suggested_action=suggested_action,
        expected_impact=expected_impact,
        confidence=round(confidence, 3),
        priority=priority,
    )
    db.add(rec)
    db.flush()
    return rec


def _units_by_product(db: Session, start: datetime, end: datetime) -> dict[int, float]:
    rows = (
        db.query(OrderItem.product_id, func.sum(OrderItem.quantity))
        .join(Order, Order.id == OrderItem.order_id)
        .filter(
            Order.status == OrderStatus.COMPLETED.value,
            Order.created_at >= start,
            Order.created_at < end,
        )
        .group_by(OrderItem.product_id)
        .all()
    )
    return {row[0]: float(row[1] or 0) for row in rows}


def analyze_demand(db: Session) -> List[AIRecommendation]:
    """Flag items whose tomorrow forecast materially exceeds the recent norm."""
    results = []
    series = forecasting.product_daily_sales(db, 45)
    tomorrow = date.today() + timedelta(days=1)
    products = db.query(Product).filter(Product.is_active.is_(True)).all()
    for product in products:
        payload = forecasting.forecast_product(db, product, target_date=tomorrow, cached_series=series)
        recent = series.get(product.id, {})
        recent_avg = sum(recent.values()) / max(len(recent), 1)
        if payload["predicted_quantity"] < 10 or recent_avg <= 0:
            continue
        delta_pct = (payload["predicted_quantity"] - recent_avg) / recent_avg * 100
        if delta_pct < 18:
            continue
        results.append(
            create_recommendation(
                db,
                agent=AgentName.DEMAND.value,
                recommendation_type="demand_spike",
                title=f"Increase {product.name} preparation for tomorrow",
                problem=(
                    f"Predicted demand for {product.name} is {payload['predicted_quantity']:.0f} units tomorrow, "
                    f"{delta_pct:.0f}% above the {recent_avg:.0f}-unit daily average."
                ),
                evidence={
                    "product_id": product.id,
                    "predicted": payload["predicted_quantity"],
                    "range": [payload["lower_bound"], payload["upper_bound"]],
                    "recent_daily_average": round(recent_avg, 1),
                    "change_pct": round(delta_pct, 1),
                    "model": payload["model_name"],
                    "confidence": payload["confidence"],
                },
                reasoning=payload["explanation"],
                suggested_action=(
                    f"Prepare ~{payload['upper_bound']:.0f} units of {product.name} and verify ingredient coverage "
                    f"before the lunch peak."
                ),
                expected_impact=(
                    f"Reduces stock-out risk during peak hours; potential revenue protected "
                    f"₹{money(payload['predicted_quantity'] * product.price):,.0f}."
                ),
                confidence=payload["confidence"],
                priority=Priority.HIGH.value if delta_pct >= 30 else Priority.MEDIUM.value,
            )
        )
    return [r for r in results if r is not None]


def analyze_inventory(db: Session) -> List[AIRecommendation]:
    results = []
    for ingredient in inventory_service.low_stock_items(db):
        shortfall = max(ingredient.min_stock - ingredient.current_stock, ingredient.min_stock * 0.5)
        results.append(
            create_recommendation(
                db,
                agent=AgentName.INVENTORY.value,
                recommendation_type="low_stock",
                title=f"Restock {ingredient.name} before it runs out",
                problem=(
                    f"{ingredient.name} is at {ingredient.current_stock:g} {ingredient.unit}, "
                    f"below the {ingredient.min_stock:g} {ingredient.unit} safety threshold."
                ),
                evidence={
                    "ingredient_id": ingredient.id,
                    "current_stock": ingredient.current_stock,
                    "min_stock": ingredient.min_stock,
                    "unit": ingredient.unit,
                    "stock_value": ingredient.stock_value,
                },
                reasoning=(
                    "Stock has crossed the reorder point. Remaining stock covers fewer than the expected "
                    "number of service cycles, and any demand spike would create a stock-out."
                ),
                suggested_action=f"Raise a purchase request for at least {shortfall:g} {ingredient.unit}.",
                expected_impact="Prevents menu items from becoming unavailable during peak hours.",
                confidence=0.9,
                priority=(
                    Priority.CRITICAL.value
                    if ingredient.current_stock <= ingredient.min_stock * 0.5
                    else Priority.HIGH.value
                ),
            )
        )
    return [r for r in results if r is not None]


def analyze_expiry(db: Session) -> List[AIRecommendation]:
    results = []
    today = date.today()
    for ingredient in inventory_service.expiring_items(db, within_days=5):
        days_left = (ingredient.expiry_date - today).days
        results.append(
            create_recommendation(
                db,
                agent=AgentName.INVENTORY.value,
                recommendation_type="expiry_risk",
                title=f"Use or discount {ingredient.name} within {max(days_left, 0)} day(s)",
                problem=(
                    f"{ingredient.name} expires on {ingredient.expiry_date.isoformat()} "
                    f"with {ingredient.current_stock:g} {ingredient.unit} still in stock "
                    f"(value ₹{ingredient.stock_value:,.0f})."
                ),
                evidence={
                    "ingredient_id": ingredient.id,
                    "expiry_date": ingredient.expiry_date.isoformat(),
                    "days_left": days_left,
                    "current_stock": ingredient.current_stock,
                    "stock_value": ingredient.stock_value,
                },
                reasoning="Perishable stock near expiry is the primary driver of wastage loss.",
                suggested_action="Prioritise items using this ingredient tomorrow or run a combo promotion.",
                expected_impact=f"Avoids up to ₹{ingredient.stock_value:,.0f} in write-offs.",
                confidence=0.85,
                priority=Priority.CRITICAL.value if days_left <= 2 else Priority.HIGH.value,
            )
        )
    return [r for r in results if r is not None]


def analyze_slow_movers(db: Session) -> List[AIRecommendation]:
    now = datetime.utcnow()
    last_week = _units_by_product(db, now - timedelta(days=7), now)
    prior_week = _units_by_product(db, now - timedelta(days=14), now - timedelta(days=7))
    results = []
    products = {p.id: p for p in db.query(Product).filter(Product.is_active.is_(True)).all()}
    for product_id, recent in last_week.items():
        prior = prior_week.get(product_id, 0)
        if prior < 15 or recent >= prior * 0.8:
            continue
        product = products.get(product_id)
        if product is None:
            continue
        drop = (prior - recent) / prior * 100
        results.append(
            create_recommendation(
                db,
                agent=AgentName.DEMAND.value,
                recommendation_type="slow_mover",
                title=f"Reduce tomorrow's prep for {product.name}",
                problem=f"{product.name} sales dropped {drop:.0f}% this week ({prior:.0f} → {recent:.0f} units).",
                evidence={
                    "product_id": product.id,
                    "units_last_7_days": recent,
                    "units_prior_7_days": prior,
                    "drop_pct": round(drop, 1),
                },
                reasoning="A sustained decline suggests over-preparation, which converts directly into wastage.",
                suggested_action=f"Cut preparation quantity for {product.name} by roughly {drop:.0f}%.",
                expected_impact=f"Estimated waste reduction of ₹{money((prior - recent) * product.cost_price):,.0f} per week.",
                confidence=0.7,
                priority=Priority.MEDIUM.value,
            )
        )
    return [r for r in results if r is not None]


def analyze_supplier_pricing(db: Session) -> List[AIRecommendation]:
    results = []
    for ingredient in db.query(Ingredient).filter(Ingredient.is_active.is_(True)).all():
        try:
            comparison = procurement_service.compare_suppliers(db, ingredient.id, max(ingredient.min_stock, 1))
        except procurement_service.ProcurementError:
            continue
        options = comparison["options"]
        if not options:
            continue
        best = options[0]
        if ingredient.cost_per_unit <= 0:
            continue
        saving_pct = (ingredient.cost_per_unit - best["unit_price"]) / ingredient.cost_per_unit * 100
        if saving_pct < 10:
            continue
        results.append(
            create_recommendation(
                db,
                agent=AgentName.PROCUREMENT.value,
                recommendation_type="supplier_saving",
                title=f"{best['supplier_name']} is cheaper for {ingredient.name}",
                problem=(
                    f"Current reference cost for {ingredient.name} is ₹{ingredient.cost_per_unit:.2f}/{ingredient.unit}, "
                    f"while {best['supplier_name']} quotes ₹{best['unit_price']:.2f} "
                    f"({saving_pct:.0f}% lower)."
                ),
                evidence={
                    "ingredient_id": ingredient.id,
                    "current_cost": ingredient.cost_per_unit,
                    "best_supplier_id": best["supplier_id"],
                    "best_unit_price": best["unit_price"],
                    "lead_time_days": best["lead_time_days"],
                    "saving_pct": round(saving_pct, 1),
                    "options": options[:3],
                },
                reasoning=comparison["reasoning"],
                suggested_action=f"Switch the next {ingredient.name} purchase to {best['supplier_name']}.",
                expected_impact=(
                    f"Saves ~₹{money((ingredient.cost_per_unit - best['unit_price']) * max(ingredient.min_stock, 1)):,.0f} "
                    f"per replenishment cycle."
                ),
                confidence=0.75,
                priority=Priority.MEDIUM.value,
            )
        )
    return [r for r in results if r is not None]


def analyze_wastage(db: Session) -> List[AIRecommendation]:
    now = datetime.utcnow()
    def waste_value(start: datetime, end: datetime) -> float:
        return money(
            db.query(func.coalesce(func.sum(InventoryMovement.quantity * InventoryMovement.unit_cost), 0.0))
            .filter(
                InventoryMovement.movement_type == MovementType.WASTE.value,
                InventoryMovement.created_at >= start,
                InventoryMovement.created_at < end,
            )
            .scalar()
        )

    recent = waste_value(now - timedelta(days=7), now)
    prior = waste_value(now - timedelta(days=14), now - timedelta(days=7))
    if recent <= 50 or recent < prior * 1.25:
        return []
    rec = create_recommendation(
        db,
        agent=AgentName.OPERATIONS.value,
        recommendation_type="wastage_trend",
        title="Food wastage is trending upward this week",
        problem=f"Wastage value rose from ₹{prior:,.0f} to ₹{recent:,.0f} week-over-week.",
        evidence={"wastage_this_week": recent, "wastage_prior_week": prior},
        reasoning=(
            "Higher wastage with flat demand usually points to over-preparation or poor rotation of "
            "perishable ingredients."
        ),
        suggested_action="Review prep quantities for the 3 slowest products and run an expiry-first rotation.",
        expected_impact=f"Could recover up to ₹{money(recent * 0.35):,.0f} per week.",
        confidence=0.65,
        priority=Priority.HIGH.value,
    )
    return [rec] if rec else []


def generate_all(db: Session) -> List[AIRecommendation]:
    results: List[AIRecommendation] = []
    for analyzer in (
        analyze_demand,
        analyze_inventory,
        analyze_expiry,
        analyze_slow_movers,
        analyze_wastage,
        analyze_supplier_pricing,
    ):
        try:
            results.extend(analyzer(db))
        except Exception:
            # one failing analyzer must not block the others
            db.rollback()
    return results
