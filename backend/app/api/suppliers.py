"""Supplier management endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.catalog import Ingredient
from app.models.procurement import Supplier, SupplierProduct
from app.models.user import User
from app.schemas.common import Message
from app.schemas.procurement import SupplierIn, SupplierOut, SupplierProductIn
from app.security import get_current_user, require_roles
from app.services import procurement as procurement_service
from app.services.audit import log_action

router = APIRouter(prefix="/suppliers", tags=["Suppliers"])


def serialize_supplier(supplier: Supplier) -> dict:
    return {
        "id": supplier.id,
        "name": supplier.name,
        "contact_name": supplier.contact_name,
        "phone": supplier.phone,
        "email": supplier.email,
        "address": supplier.address,
        "lead_time_days": supplier.lead_time_days,
        "rating": supplier.rating,
        "is_active": supplier.is_active,
        "notes": supplier.notes,
        "products": [
            {
                "id": row.id,
                "ingredient_id": row.ingredient_id,
                "unit_price": row.unit_price,
                "min_order_quantity": row.min_order_quantity,
                "lead_time_days": row.lead_time_days,
                "in_stock": row.in_stock,
                "ingredient_name": row.ingredient.name if row.ingredient else None,
                "unit": row.ingredient.unit if row.ingredient else None,
            }
            for row in supplier.products
        ],
    }


@router.get("", response_model=list[SupplierOut])
def list_suppliers(
    include_inactive: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager", "staff")),
):
    query = db.query(Supplier)
    if not include_inactive:
        query = query.filter(Supplier.is_active.is_(True))
    return [serialize_supplier(s) for s in query.order_by(Supplier.name).all()]


@router.get("/compare")
def compare_suppliers(
    ingredient_id: int,
    quantity: float,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager", "staff")),
):
    try:
        return procurement_service.compare_suppliers(db, ingredient_id, quantity)
    except procurement_service.ProcurementError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("", response_model=SupplierOut, status_code=201)
def create_supplier(
    payload: SupplierIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    if db.query(Supplier).filter(Supplier.name == payload.name).first():
        raise HTTPException(status_code=409, detail="Supplier already exists")
    supplier = Supplier(**payload.model_dump())
    db.add(supplier)
    log_action(db, user, "supplier.created", "supplier", None, payload.name)
    db.commit()
    db.refresh(supplier)
    return serialize_supplier(supplier)


@router.patch("/{supplier_id}", response_model=SupplierOut)
def update_supplier(
    supplier_id: int,
    payload: SupplierIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise HTTPException(status_code=404, detail="Supplier not found")
    for field, value in payload.model_dump().items():
        setattr(supplier, field, value)
    log_action(db, user, "supplier.updated", "supplier", supplier.id)
    db.commit()
    db.refresh(supplier)
    return serialize_supplier(supplier)


@router.delete("/{supplier_id}", response_model=Message)
def deactivate_supplier(
    supplier_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise HTTPException(status_code=404, detail="Supplier not found")
    supplier.is_active = False
    log_action(db, user, "supplier.deactivated", "supplier", supplier.id)
    db.commit()
    return Message(detail="Supplier deactivated")


@router.post("/{supplier_id}/products", response_model=SupplierOut, status_code=201)
def add_supplier_product(
    supplier_id: int,
    payload: SupplierProductIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise HTTPException(status_code=404, detail="Supplier not found")
    if db.get(Ingredient, payload.ingredient_id) is None:
        raise HTTPException(status_code=400, detail="Ingredient not found")
    existing = (
        db.query(SupplierProduct)
        .filter(
            SupplierProduct.supplier_id == supplier_id,
            SupplierProduct.ingredient_id == payload.ingredient_id,
        )
        .first()
    )
    if existing:
        existing.unit_price = payload.unit_price
        existing.min_order_quantity = payload.min_order_quantity
        existing.lead_time_days = payload.lead_time_days
        existing.in_stock = payload.in_stock
    else:
        db.add(SupplierProduct(supplier_id=supplier_id, **payload.model_dump()))
    log_action(db, user, "supplier.product_updated", "supplier", supplier.id)
    db.commit()
    db.refresh(supplier)
    return serialize_supplier(supplier)


@router.delete("/{supplier_id}/products/{product_id}", response_model=Message)
def remove_supplier_product(
    supplier_id: int,
    product_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    row = (
        db.query(SupplierProduct)
        .filter(SupplierProduct.id == product_id, SupplierProduct.supplier_id == supplier_id)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Supplier product not found")
    db.delete(row)
    log_action(db, user, "supplier.product_removed", "supplier", supplier_id)
    db.commit()
    return Message(detail="Supplier product removed")
