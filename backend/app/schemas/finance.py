"""Inventory movement and finance schemas."""
from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class MovementOut(ORMModel):
    id: int
    ingredient_id: int
    movement_type: str
    quantity: float
    unit_cost: float
    stock_after: float
    reason: str
    reference_type: Optional[str] = None
    reference_id: Optional[int] = None
    created_at: datetime
    ingredient_name: Optional[str] = None


class ExpenseIn(BaseModel):
    category: str = Field(min_length=2, max_length=60)
    description: str = ""
    amount: float = Field(gt=0)
    expense_date: Optional[date] = None
    supplier_id: Optional[int] = None
    is_estimate: bool = False
    notes: str = ""


class ExpenseOut(ORMModel):
    id: int
    category: str
    description: str
    amount: float
    expense_date: date
    supplier_id: Optional[int] = None
    is_estimate: bool
    notes: str
    created_at: datetime


class ExpenseUpdate(BaseModel):
    category: Optional[str] = None
    description: Optional[str] = None
    amount: Optional[float] = Field(default=None, gt=0)
    expense_date: Optional[date] = None
    notes: Optional[str] = None
