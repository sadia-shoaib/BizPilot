"""Authentication and user schemas."""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import ORMModel


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    phone: Optional[str] = Field(default=None, max_length=32)
    role: Literal["customer", "staff"] = "customer"


class RoleOut(ORMModel):
    id: int
    name: str
    description: str = ""


class UserOut(ORMModel):
    id: int
    email: str
    full_name: str
    phone: Optional[str] = None
    is_active: bool
    role: RoleOut
    created_at: datetime
    last_login_at: Optional[datetime] = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class RegistrationResponse(BaseModel):
    status: str
    message: str
    user: UserOut
    access_token: Optional[str] = None
    token_type: str = "bearer"


class AccountRequestOut(ORMModel):
    id: int
    user_id: int
    full_name: str
    email: str
    phone: Optional[str] = None
    status: str
    created_at: datetime


class AccountDecision(BaseModel):
    action: Literal["approve", "decline"]


class UserCreate(BaseModel):
    full_name: str
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    role: str = "staff"
    phone: Optional[str] = None


class UserUpdate(BaseModel):
    full_name: Optional[str] = None
    phone: Optional[str] = None
    role: Optional[str] = None
    is_active: Optional[bool] = None
    password: Optional[str] = Field(default=None, min_length=8, max_length=128)
