"""Authentication endpoints."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.base import RoleName
from app.models.sales import Customer
from app.models.user import AccountRequest, Role, User
from app.schemas.auth import LoginRequest, RegisterRequest, RegistrationResponse, TokenResponse, UserOut
from app.schemas.common import Message
from app.security import create_access_token, get_current_user, hash_password, verify_password
from app.services.audit import log_action
from app.utils.common import SlidingWindowLimiter

router = APIRouter(prefix="/auth", tags=["Authentication"])
login_limiter = SlidingWindowLimiter(settings.login_rate_limit_per_minute)


def _client_key(request: Request, email: str = "") -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    ip = forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "unknown")
    return f"{ip}:{email.lower()}"


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    allowed, retry_after = login_limiter.allow(_client_key(request, payload.email))
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many login attempts. Try again in {retry_after}s.",
            headers={"Retry-After": str(retry_after)},
        )
    user = db.query(User).filter(User.email == payload.email.lower()).first()
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    if not user.is_active:
        pending = (
            db.query(AccountRequest)
            .filter(AccountRequest.user_id == user.id, AccountRequest.status == "pending")
            .first()
        )
        detail = (
            "Your account request is awaiting owner approval. You will be able to sign in once it is approved."
            if pending
            else "This account is deactivated"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)
    user.last_login_at = datetime.utcnow()
    log_action(db, user, "auth.login", "user", user.id)
    db.commit()
    db.refresh(user)
    return TokenResponse(access_token=create_access_token(user), user=UserOut.model_validate(user))


@router.post("/register", response_model=RegistrationResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    email = payload.email.lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists")
    role_name = RoleName.STAFF if payload.role == "staff" else RoleName.CUSTOMER
    role = db.query(Role).filter(Role.name == role_name.value).first()
    if role is None:
        raise HTTPException(status_code=500, detail=f"{role_name.value.title()} role is not configured")
    needs_approval = role_name == RoleName.STAFF
    user = User(
        email=email,
        full_name=payload.full_name,
        hashed_password=hash_password(payload.password),
        role_id=role.id,
        phone=payload.phone,
        is_active=not needs_approval,
    )
    db.add(user)
    db.flush()
    if needs_approval:
        db.add(
            AccountRequest(
                user_id=user.id,
                full_name=payload.full_name,
                email=email,
                phone=payload.phone,
            )
        )
        log_action(db, user, "auth.register_pending", "user", user.id)
    else:
        db.add(Customer(user_id=user.id, name=payload.full_name, email=email, phone=payload.phone))
        user.last_login_at = datetime.utcnow()
        log_action(db, user, "auth.register", "user", user.id)
    db.commit()
    db.refresh(user)
    if needs_approval:
        return RegistrationResponse(
            status="pending",
            message="Your request was sent to the owner for approval. You will be able to sign in once it is approved.",
            user=UserOut.model_validate(user),
        )
    return RegistrationResponse(
        status="active",
        message="Your customer account is ready.",
        user=UserOut.model_validate(user),
        access_token=create_access_token(user),
    )


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.post("/logout", response_model=Message)
def logout(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    log_action(db, user, "auth.logout", "user", user.id)
    db.commit()
    return Message(detail="Signed out. Discard the token on the client.")
