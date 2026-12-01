"""Supplier and procurement schemas."""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field

from app.models.base import POStatus
from app.schemas.common import ORMModel


class SupplierProductOut(ORMModel):
    id: int
    ingredient_id: int
    unit_price: float
    min_order_quantity: float
    lead_time_days: int
    in_stock: bool
    ingredient_name: Optional[str] = None
    unit: Optional[str] = None


class SupplierOut(ORMModel):
    id: int
    name: str
    contact_name: str = ""
    phone: str = ""
    email: str = ""
    address: str = ""
    lead_time_days: int
    rating: float
    is_active: bool
    notes: str = ""
    products: List[SupplierProductOut] = []


class SupplierIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    contact_name: str = ""
    phone: str = ""
    email: str = ""
    address: str = ""
    lead_time_days: int = 2
    rating: float = 4.0
    notes: str = ""


class SupplierProductIn(BaseModel):
    ingredient_id: int
    unit_price: float = Field(gt=0)
    min_order_quantity: float = 1.0
    lead_time_days: int = 2
    in_stock: bool = True


class POItemIn(BaseModel):
    ingredient_id: int
    ordered_quantity: float = Field(gt=0)
    unit_price: float = Field(ge=0)


class PurchaseOrderIn(BaseModel):
    supplier_id: int
    items: List[POItemIn] = Field(min_length=1)
    notes: str = ""
    tax_rate: float = Field(default=0.0, ge=0, le=1)


class PurchaseOrderItemOut(ORMModel):
    id: int
    ingredient_id: int
    ordered_quantity: float
    received_quantity: float
    unit_price: float
    line_total: float
    ingredient_name: Optional[str] = None
    unit: Optional[str] = None


class PurchaseOrderOut(ORMModel):
    id: int
    po_number: str
    supplier_id: int
    supplier: Optional[dict] = None
    status: str
    subtotal: float
    tax_amount: float
    total: float
    notes: str = ""
    created_at: datetime
    approved_at: Optional[datetime] = None
    received_at: Optional[datetime] = None
    expected_delivery: Optional[datetime] = None
    created_by_agent: Optional[str] = None
    items: List[PurchaseOrderItemOut] = []


class POStatusUpdate(BaseModel):
    status: str = Field(description=f"One of: {[s.value for s in POStatus]}")


class ReceiveItem(BaseModel):
    item_id: int
    received_quantity: float = Field(ge=0)


class ReceiveItems(BaseModel):
    items: List[ReceiveItem]


class ApproveRequest(BaseModel):
    comment: Optional[str] = ""


class SupplierComparison(BaseModel):
    ingredient_id: int
    ingredient_name: str
    quantity: float
    options: List[dict]
    recommended_supplier_id: Optional[int] = None
    reasoning: str = ""
