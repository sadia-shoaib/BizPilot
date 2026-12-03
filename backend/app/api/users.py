"""User administration (admin only)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db, utcnow
from app.models.user import AccountRequest, Role, User
from app.schemas.auth import AccountDecision, AccountRequestOut, UserCreate, UserOut, UserUpdate
from app.schemas.common import Message
from app.security import get_current_user, hash_password, require_roles
from app.services.audit import log_action

router = APIRouter(prefix="/users", tags=["Users"])


@router.get("", response_model=list[UserOut])
def list_users(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    return db.query(User).order_by(User.created_at.desc()).all()


@router.post("", response_model=UserOut, status_code=201)
def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_roles("admin")),
):
    email = payload.email.lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="Email already registered")
    role = db.query(Role).filter(Role.name == payload.role).first()
    if role is None:
        raise HTTPException(status_code=400, detail=f"Unknown role '{payload.role}'")
    user = User(
        email=email,
        full_name=payload.full_name,
        hashed_password=hash_password(payload.password),
        role_id=role.id,
        phone=payload.phone,
    )
    db.add(user)
    log_action(db, admin, "user.created", "user", user.id, payload.role)
    db.commit()
    db.refresh(user)
    return user


@router.get("/account-requests", response_model=list[AccountRequestOut])
def list_account_requests(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
):
    return (
        db.query(AccountRequest)
        .filter(AccountRequest.status == "pending")
        .order_by(AccountRequest.created_at.asc())
        .all()
    )


@router.post("/account-requests/{request_id}/decision", response_model=Message)
def decide_account_request(
    request_id: int,
    payload: AccountDecision,
    db: Session = Depends(get_db),
    admin: User = Depends(require_roles("admin")),
):
    req = db.get(AccountRequest, request_id)
    if req is None or req.status != "pending":
        raise HTTPException(status_code=404, detail="No pending request with that id")
    user = db.get(User, req.user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Requested account no longer exists")
    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="You cannot review your own account request")
    if payload.action == "approve":
        user.is_active = True
        req.status = "approved"
        log_action(db, admin, "account.approved", "user", user.id, req.email)
    else:
        user.is_active = False
        req.status = "declined"
        log_action(db, admin, "account.declined", "user", user.id, req.email)
    req.decided_by_id = admin.id
    req.decided_at = utcnow()
    db.commit()
    return Message(detail=f"Account {req.status} for {req.email}")


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    payload: UserUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_roles("admin")),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if payload.full_name is not None:
        user.full_name = payload.full_name
    if payload.phone is not None:
        user.phone = payload.phone
    if payload.is_active is not None:
        if user.id == admin.id and payload.is_active is False:
            raise HTTPException(status_code=400, detail="You cannot deactivate your own account")
        user.is_active = payload.is_active
    if payload.password:
        user.hashed_password = hash_password(payload.password)
    if payload.role:
        role = db.query(Role).filter(Role.name == payload.role).first()
        if role is None:
            raise HTTPException(status_code=400, detail=f"Unknown role '{payload.role}'")
        if user.id == admin.id and role.name != "admin":
            raise HTTPException(status_code=400, detail="You cannot demote your own admin account")
        user.role_id = role.id
    log_action(db, admin, "user.updated", "user", user.id)
    db.commit()
    db.refresh(user)
    return user


@router.delete("/{user_id}", response_model=Message)
def deactivate_user(
    user_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_roles("admin")),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="You cannot deactivate your own account")
    user.is_active = False
    log_action(db, admin, "user.deactivated", "user", user.id)
    db.commit()
    return Message(detail="User deactivated")
