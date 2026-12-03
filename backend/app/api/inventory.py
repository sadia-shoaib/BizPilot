"""Ingredient inventory endpoints."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.base import MovementType
from app.models.catalog import Ingredient
from app.models.user import User
from app.schemas.catalog import IngredientIn, IngredientOut, IngredientUpdate, StockAdjustment
from app.schemas.common import Message
from app.schemas.finance import MovementOut
from app.security import get_current_user, require_roles
from app.services import inventory as inventory_service
from app.services.audit import log_action, notify_role

router = APIRouter(prefix="/inventory", tags=["Inventory"])


def _movement_dict(movement) -> dict:
    return {
        "id": movement.id,
        "ingredient_id": movement.ingredient_id,
        "movement_type": movement.movement_type,
        "quantity": movement.quantity,
        "unit_cost": movement.unit_cost,
        "stock_after": movement.stock_after,
        "reason": movement.reason,
        "reference_type": movement.reference_type,
        "reference_id": movement.reference_id,
        "created_at": movement.created_at,
        "ingredient_name": movement.ingredient.name if movement.ingredient else None,
    }


@router.get("", response_model=list[IngredientOut])
def list_inventory(
    low_only: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager", "staff")),
):
    query = db.query(Ingredient).filter(Ingredient.is_active.is_(True))
    if low_only:
        query = query.filter(Ingredient.current_stock <= Ingredient.min_stock)
    return query.order_by(Ingredient.name).all()


@router.get("/alerts")
def alerts(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager", "staff")),
):
    low = inventory_service.low_stock_items(db)
    expiring = inventory_service.expiring_items(db, within_days=5)
    return {
        "low_stock": [
            {
                "id": i.id,
                "name": i.name,
                "unit": i.unit,
                "current_stock": i.current_stock,
                "min_stock": i.min_stock,
                "shortfall": round(i.min_stock - i.current_stock, 3),
            }
            for i in low
        ],
        "expiring": [
            {
                "id": i.id,
                "name": i.name,
                "unit": i.unit,
                "current_stock": i.current_stock,
                "expiry_date": i.expiry_date.isoformat() if i.expiry_date else None,
            }
            for i in expiring
        ],
        "total_stock_value": inventory_service.total_stock_value(db),
    }


@router.get("/movements", response_model=list[MovementOut])
def movements(
    ingredient_id: Optional[int] = None,
    movement_type: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=300),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager", "staff")),
):
    from app.models.inventory import InventoryMovement

    query = db.query(InventoryMovement)
    if ingredient_id:
        query = query.filter(InventoryMovement.ingredient_id == ingredient_id)
    if movement_type:
        query = query.filter(InventoryMovement.movement_type == movement_type)
    rows = query.order_by(InventoryMovement.created_at.desc()).limit(limit).all()
    return [_movement_dict(row) for row in rows]


@router.post("", response_model=IngredientOut, status_code=201)
def create_ingredient(
    payload: IngredientIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    if db.query(Ingredient).filter(Ingredient.name == payload.name).first():
        raise HTTPException(status_code=409, detail="Ingredient already exists")
    ingredient = Ingredient(
        name=payload.name,
        unit=payload.unit,
        current_stock=0.0,
        min_stock=payload.min_stock,
        cost_per_unit=payload.cost_per_unit,
        expiry_date=payload.expiry_date,
        storage_location=payload.storage_location,
    )
    db.add(ingredient)
    db.flush()
    if payload.current_stock:
        inventory_service.apply_movement(
            db,
            ingredient,
            MovementType.INITIAL.value,
            payload.current_stock,
            reason="Initial stock",
            reference_type="ingredient",
            reference_id=ingredient.id,
            created_by=user.id,
            unit_cost=ingredient.cost_per_unit,
        )
    log_action(db, user, "ingredient.created", "ingredient", ingredient.id, ingredient.name)
    db.commit()
    db.refresh(ingredient)
    return ingredient


@router.patch("/{ingredient_id}", response_model=IngredientOut)
def update_ingredient(
    ingredient_id: int,
    payload: IngredientUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    ingredient = db.get(Ingredient, ingredient_id)
    if ingredient is None:
        raise HTTPException(status_code=404, detail="Ingredient not found")
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        setattr(ingredient, field, value)
    log_action(db, user, "ingredient.updated", "ingredient", ingredient.id)
    db.commit()
    db.refresh(ingredient)
    return ingredient


@router.post("/{ingredient_id}/adjust", response_model=MovementOut)
def adjust_stock(
    ingredient_id: int,
    payload: StockAdjustment,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager", "staff")),
):
    ingredient = db.get(Ingredient, ingredient_id)
    if ingredient is None:
        raise HTTPException(status_code=404, detail="Ingredient not found")
    if payload.quantity == 0:
        raise HTTPException(status_code=400, detail="Quantity must be non-zero")
    movement_type = MovementType.ADJUSTMENT.value if payload.quantity > 0 else MovementType.WASTE.value
    try:
        movement = inventory_service.apply_movement(
            db,
            ingredient,
            movement_type,
            payload.quantity,
            reason=payload.reason,
            reference_type="manual",
            created_by=user.id,
            unit_cost=payload.unit_cost,
        )
    except inventory_service.StockError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if ingredient.current_stock <= ingredient.min_stock:
        notify_role(
            db,
            "manager",
            "Low stock detected",
            f"{ingredient.name} is at {ingredient.current_stock:g} {ingredient.unit}.",
            severity="warning",
            link="/dashboard#/inventory",
        )
    log_action(db, user, "inventory.adjusted", "ingredient", ingredient.id, f"{payload.quantity:g}")
    db.commit()
    db.refresh(movement)
    return _movement_dict(movement)
