"""Order, POS and payment schemas."""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class OrderItemIn(BaseModel):
    product_id: int
    quantity: int = Field(ge=1, le=100)


class OrderCreate(BaseModel):
    items: List[OrderItemIn] = Field(min_length=1)
    customer_name: Optional[str] = Field(default="Walk-in customer", max_length=120)
    order_type: str = "dine_in"
    payment_method: str = "cash"
    discount: float = Field(default=0, ge=0)
    notes: Optional[str] = ""
    customer_id: Optional[int] = None


class OrderItemOut(ORMModel):
    id: int
    product_id: int
    product_name: str
    quantity: int
    unit_price: float
    line_total: float


class PaymentOut(ORMModel):
    id: int
    amount: float
    method: str
    status: str
    created_at: datetime


class OrderOut(ORMModel):
    id: int
    order_number: str
    customer_id: Optional[int] = None
    customer_name: str
    status: str
    payment_status: str
    order_type: str
    subtotal: float
    discount: float
    tax: float
    total: float
    notes: str = ""
    created_at: datetime
    completed_at: Optional[datetime] = None
    cancelled_reason: Optional[str] = None
    items: List[OrderItemOut] = []
    payments: List[PaymentOut] = []


class OrderStatusUpdate(BaseModel):
    status: str
    reason: Optional[str] = None


class FeedbackIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str = ""
    order_id: Optional[int] = None
