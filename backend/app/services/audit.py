"""Audit logging and in-app notifications."""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.models.system import Notification
from app.models.user import AuditLog, User


def log_action(
    db: Session,
    user: Optional[User],
    action: str,
    entity: Optional[str] = None,
    entity_id: Optional[object] = None,
    detail: Optional[str] = None,
) -> None:
    db.add(
        AuditLog(
            user_id=user.id if user else None,
            user_email=user.email if user else "system",
            action=action,
            entity=entity,
            entity_id=str(entity_id) if entity_id is not None else None,
            detail=detail,
        )
    )


def notify(
    db: Session,
    title: str,
    message: str,
    severity: str = "info",
    link: Optional[str] = None,
    user_id: Optional[int] = None,
) -> Notification:
    item = Notification(
        user_id=user_id, title=title, message=message, severity=severity, link=link
    )
    db.add(item)
    return item


def notify_role(db: Session, role_name: str, title: str, message: str, severity: str = "info", link: Optional[str] = None) -> int:
    """Notify every active user holding a given role."""
    from app.models.user import Role, User as UserModel

    users = (
        db.query(UserModel)
        .join(Role, UserModel.role_id == Role.id)
        .filter(Role.name == role_name, UserModel.is_active.is_(True))
        .all()
    )
    for user in users:
        notify(db, title, message, severity=severity, link=link, user_id=user.id)
    return len(users)
