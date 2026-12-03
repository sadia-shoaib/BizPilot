"""Shared model helpers and status enums."""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from sqlalchemy import DateTime, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, utcnow  # re-exported for model modules

__all__ = [
    "Base",
    "utcnow",
    "TimestampMixin",
    "RoleName",
    "OrderStatus",
    "PaymentStatus",
    "PaymentMethod",
    "POStatus",
    "MovementType",
    "RecommendationStatus",
    "WorkflowStatus",
    "ApprovalStatus",
    "Priority",
    "AgentName",
    "FeedbackSentiment",
]


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )


class RoleName(str, Enum):
    ADMIN = "admin"
    MANAGER = "manager"
    STAFF = "staff"
    CUSTOMER = "customer"


class OrderStatus(str, Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    PREPARING = "preparing"
    READY = "ready"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class PaymentStatus(str, Enum):
    UNPAID = "unpaid"
    PAID = "paid"
    REFUNDED = "refunded"


class PaymentMethod(str, Enum):
    CASH = "cash"
    CARD = "card"
    WALLET = "wallet"
    ONLINE = "online"


class POStatus(str, Enum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    ORDERED = "ordered"
    RECEIVED = "received"
    CANCELLED = "cancelled"


class MovementType(str, Enum):
    PURCHASE = "purchase"
    SALE = "sale"
    WASTE = "waste"
    ADJUSTMENT = "adjustment"
    INITIAL = "initial"


class RecommendationStatus(str, Enum):
    OPEN = "open"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    DEFERRED = "deferred"


class WorkflowStatus(str, Enum):
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Priority(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class AgentName(str, Enum):
    DEMAND = "Demand Intelligence Agent"
    INVENTORY = "Inventory Intelligence Agent"
    PROCUREMENT = "Procurement Agent"
    CUSTOMER = "Customer Service Agent"
    OPERATIONS = "Operations Manager Agent"


class FeedbackSentiment(str, Enum):
    POSITIVE = "positive"
    NEUTRAL = "neutral"
    NEGATIVE = "negative"
