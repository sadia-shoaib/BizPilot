"""AI insights, recommendations and forecast endpoints."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.intelligence import AIRecommendation, DemandForecast
from app.models.user import User
from app.schemas.ai import ForecastOut, RecommendationAction, RecommendationOut
from app.security import get_current_user, require_roles
from app.services import forecasting, insights
from app.services.audit import log_action, notify

router = APIRouter(prefix="/insights", tags=["AI Insights"])


@router.get("/recommendations", response_model=list[RecommendationOut])
def list_recommendations(
    status: Optional[str] = "open",
    priority: Optional[str] = None,
    limit: int = Query(default=100, ge=1, le=300),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager", "staff")),
):
    query = db.query(AIRecommendation)
    if status and status != "all":
        query = query.filter(AIRecommendation.status == status)
    if priority:
        query = query.filter(AIRecommendation.priority == priority)
    return query.order_by(AIRecommendation.created_at.desc()).limit(limit).all()


@router.post("/recommendations/{recommendation_id}/action", response_model=RecommendationOut)
def act_on_recommendation(
    recommendation_id: int,
    payload: RecommendationAction,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    rec = db.get(AIRecommendation, recommendation_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Recommendation not found")
    target = {"accept": "accepted", "reject": "rejected", "defer": "deferred"}[payload.action]
    rec.status = target
    rec.acted_by = user.id
    rec.acted_at = datetime.utcnow()
    log_action(db, user, f"recommendation.{target}", "recommendation", rec.id, payload.comment or "")
    notify(
        db,
        f"Recommendation {target}",
        f"{rec.title} was marked as {target} by {user.full_name}.",
        severity="info",
        link="/dashboard#/insights",
    )
    db.commit()
    db.refresh(rec)
    return rec


@router.get("/forecasts", response_model=list[ForecastOut])
def list_forecasts(
    forecast_date: Optional[date] = None,
    days_ahead: int = Query(default=1, ge=1, le=14),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager", "staff")),
):
    target = forecast_date or (date.today() + timedelta(days=days_ahead))
    rows = (
        db.query(DemandForecast)
        .filter(DemandForecast.forecast_date == target)
        .order_by(DemandForecast.predicted_quantity.desc())
        .all()
    )
    return [
        {
            "id": row.id,
            "product_id": row.product_id,
            "forecast_date": row.forecast_date,
            "predicted_quantity": row.predicted_quantity,
            "lower_bound": row.lower_bound,
            "upper_bound": row.upper_bound,
            "confidence": row.confidence,
            "model_name": row.model_name,
            "generated_at": row.generated_at,
            "actual_quantity": row.actual_quantity,
        }
        for row in rows
    ]


@router.get("/accuracy")
def forecast_accuracy(
    days: int = Query(default=14, ge=1, le=90),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    cutoff = date.today() - timedelta(days=days)
    rows = (
        db.query(DemandForecast)
        .filter(DemandForecast.forecast_date >= cutoff, DemandForecast.actual_quantity.isnot(None))
        .all()
    )
    if not rows:
        return {"days": days, "samples": 0, "mae": None, "mape": None, "series": []}
    errors = [abs((row.actual_quantity or 0) - row.predicted_quantity) for row in rows]
    actuals = [row.actual_quantity or 0 for row in rows]
    mae = sum(errors) / len(errors)
    nonzero = [a for a in actuals if a > 0]
    mape = (
        sum(
            abs((row.actual_quantity or 0) - row.predicted_quantity) / row.actual_quantity * 100
            for row in rows
            if (row.actual_quantity or 0) > 0
        )
        / len(nonzero)
        if nonzero
        else None
    )
    by_date = {}
    for row in rows:
        by_date.setdefault(row.forecast_date.isoformat(), {"predicted": 0.0, "actual": 0.0})
        by_date[row.forecast_date.isoformat()]["predicted"] += row.predicted_quantity
        by_date[row.forecast_date.isoformat()]["actual"] += row.actual_quantity or 0
    return {
        "days": days,
        "samples": len(rows),
        "mae": round(mae, 2),
        "mape": round(mape, 2) if mape is not None else None,
        "series": [{"date": key, **value} for key, value in sorted(by_date.items())],
    }


@router.post("/refresh")
def refresh_insights(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    forecasts = forecasting.generate_forecasts(db, days_ahead=3)
    recommendations = insights.generate_all(db)
    log_action(db, user, "insights.refreshed", "recommendation", None, f"{len(recommendations)} new")
    db.commit()
    return {
        "forecasts_generated": len(forecasts),
        "recommendations_created": len(recommendations),
        "recommendations": [
            {"id": r.id, "title": r.title, "priority": r.priority, "agent": r.agent}
            for r in recommendations
        ],
    }
