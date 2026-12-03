"""Notifications, business settings and system endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.catalog import Ingredient, Product
from app.models.intelligence import AgentActivity, AIRecommendation
from app.models.sales import Order
from app.models.system import BusinessSetting, Notification
from app.models.user import User
from app.schemas.ai import ReseedRequest, SettingsUpdate
from app.schemas.common import Message
from app.security import get_current_user, require_roles
from app.services.audit import log_action

router = APIRouter(tags=["System"])

DEFAULT_SETTINGS = {
    "business_name": "Campus Bites Canteen",
    "business_type": "University canteen",
    "currency": "PKR",
    "timezone": "Asia/Karachi",
    "opening_hours": "08:00 - 20:00",
    "address": "Student Centre, Block C, University Campus",
    "phone": "+92 300 0000000",
    "ai_auto_forecast": "true",
}


@router.get("/health")
def health():
    return {"status": "ok", "app": settings.app_name, "environment": settings.environment}


@router.get("/notifications")
def list_notifications(
    unread_only: bool = False,
    limit: int = 50,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = db.query(Notification).filter(Notification.user_id == user.id)
    if unread_only:
        query = query.filter(Notification.is_read.is_(False))
    rows = query.order_by(Notification.created_at.desc()).limit(limit).all()
    return {
        "items": [
            {
                "id": row.id,
                "title": row.title,
                "message": row.message,
                "severity": row.severity,
                "link": row.link,
                "is_read": row.is_read,
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ],
        "unread": db.query(Notification)
        .filter(Notification.user_id == user.id, Notification.is_read.is_(False))
        .count(),
    }


@router.post("/notifications/{notification_id}/read", response_model=Message)
def mark_read(
    notification_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    row = db.get(Notification, notification_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Notification not found")
    row.is_read = True
    db.commit()
    return Message(detail="Notification marked as read")


@router.post("/notifications/read-all", response_model=Message)
def mark_all_read(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    db.query(Notification).filter(
        Notification.user_id == user.id, Notification.is_read.is_(False)
    ).update({Notification.is_read: True})
    db.commit()
    return Message(detail="All notifications marked as read")


@router.get("/settings")
def get_settings(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager", "staff")),
):
    rows = db.query(BusinessSetting).all()
    values = {row.key: row.value for row in rows}
    merged = {**DEFAULT_SETTINGS, **values}
    return {"settings": merged, "editable_keys": list(DEFAULT_SETTINGS)}


@router.put("/settings")
def update_settings(
    payload: SettingsUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
):
    allowed = set(DEFAULT_SETTINGS)
    for key, value in payload.values.items():
        if key not in allowed:
            raise HTTPException(status_code=400, detail=f"Unknown setting '{key}'")
        row = db.get(BusinessSetting, key)
        if row is None:
            db.add(BusinessSetting(key=key, value=str(value)))
        else:
            row.value = str(value)
    log_action(db, user, "settings.updated", "settings", None, ", ".join(payload.values))
    db.commit()
    return get_settings(db, user)


@router.get("/system/info")
def system_info(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager", "staff")),
):
    business = db.get(BusinessSetting, "business_name")
    return {
        "app": settings.app_name,
        "environment": settings.environment,
        "demo_ai_mode": settings.demo_mode,
        "llm_provider": settings.effective_llm_provider,
        "llm_model": settings.active_llm_model,
        "business_name": business.value if business else DEFAULT_SETTINGS["business_name"],
        "counts": {
            "products": db.query(Product).filter(Product.is_active.is_(True)).count(),
            "ingredients": db.query(Ingredient).filter(Ingredient.is_active.is_(True)).count(),
            "orders": db.query(Order).count(),
            "recommendations_open": db.query(AIRecommendation)
            .filter(AIRecommendation.status == "open")
            .count(),
            "agent_activities": db.query(AgentActivity).count(),
        },
    }


@router.post("/admin/reset-demo")
def reset_demo(
    payload: ReseedRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
):
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="Set confirm=true to wipe and reseed demo data")
    from app.seed import reset_demo_data

    summary = reset_demo_data()
    log_action(db, user, "admin.reset_demo", "system", None)
    db.commit()
    return {"detail": "Demo data reset", **summary}
