"""Inventory operations: movements, stock checks and requirement math."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.base import MovementType
from app.models.catalog import Ingredient, Product, RecipeItem
from app.models.inventory import InventoryMovement
from app.utils.common import money


class StockError(ValueError):
    """Raised when an operation would leave stock in an invalid state."""


def apply_movement(
    db: Session,
    ingredient: Ingredient,
    movement_type: str,
    quantity: float,
    reason: str = "",
    reference_type: Optional[str] = None,
    reference_id: Optional[int] = None,
    created_by: Optional[int] = None,
    unit_cost: Optional[float] = None,
    allow_negative: bool = False,
) -> InventoryMovement:
    new_stock = round(ingredient.current_stock + quantity, 4)
    if new_stock < 0 and not allow_negative:
        raise StockError(
            f"Insufficient stock for {ingredient.name}: have {ingredient.current_stock:g} {ingredient.unit}, "
            f"need {abs(quantity):g} {ingredient.unit}"
        )
    ingredient.current_stock = max(new_stock, 0.0) if not allow_negative else new_stock
    movement = InventoryMovement(
        ingredient_id=ingredient.id,
        movement_type=movement_type,
        quantity=round(quantity, 4),
        unit_cost=unit_cost if unit_cost is not None else ingredient.cost_per_unit,
        stock_after=ingredient.current_stock,
        reason=reason,
        reference_type=reference_type,
        reference_id=reference_id,
        created_by=created_by,
    )
    db.add(movement)
    return movement


def recipe_requirements(db: Session, product_ids: List[int]) -> Dict[int, List[Tuple[Ingredient, float]]]:
    """Map each product to [(ingredient, qty per unit)]."""
    rows = (
        db.query(RecipeItem)
        .filter(RecipeItem.product_id.in_(product_ids))
        .all()
    )
    result: Dict[int, List[Tuple[Ingredient, float]]] = {}
    for row in rows:
        result.setdefault(row.product_id, []).append((row.ingredient, row.quantity))
    return result


def requirements_for_items(db: Session, items: List[Tuple[int, int]]) -> Dict[int, float]:
    """Total ingredient requirement for a list of (product_id, quantity)."""
    requirements: Dict[int, float] = {}
    recipes = recipe_requirements(db, [pid for pid, _ in items])
    for product_id, qty in items:
        for ingredient, per_unit in recipes.get(product_id, []):
            requirements[ingredient.id] = round(requirements.get(ingredient.id, 0.0) + per_unit * qty, 4)
    return requirements


def check_availability(db: Session, items: List[Tuple[int, int]]) -> List[dict]:
    """Return a list of shortages (empty when the order can be fulfilled)."""
    requirements = requirements_for_items(db, items)
    shortages = []
    for ingredient_id, required in requirements.items():
        ingredient = db.get(Ingredient, ingredient_id)
        if ingredient is None:
            continue
        if ingredient.current_stock < required:
            shortages.append(
                {
                    "ingredient_id": ingredient.id,
                    "ingredient": ingredient.name,
                    "unit": ingredient.unit,
                    "required": round(required, 3),
                    "available": round(ingredient.current_stock, 3),
                    "shortfall": round(required - ingredient.current_stock, 3),
                }
            )
    return shortages


def deduct_for_order(db: Session, order, user_id: Optional[int] = None) -> float:
    """Deduct every ingredient used by a completed order; returns COGS."""
    total_cost = 0.0
    items = [(item.product_id, item.quantity) for item in order.items]
    requirements = requirements_for_items(db, items)
    for ingredient_id, required in requirements.items():
        ingredient = db.get(Ingredient, ingredient_id)
        if ingredient is None or required <= 0:
            continue
        apply_movement(
            db,
            ingredient,
            MovementType.SALE.value,
            -required,
            reason=f"Order {order.order_number}",
            reference_type="order",
            reference_id=order.id,
            created_by=user_id,
        )
        total_cost += required * ingredient.cost_per_unit
    return money(total_cost)


def reverse_order_deduction(db: Session, order, user_id: Optional[int] = None) -> None:
    """Return ingredients to stock when an order is cancelled after completion."""
    items = [(item.product_id, item.quantity) for item in order.items]
    requirements = requirements_for_items(db, items)
    for ingredient_id, required in requirements.items():
        ingredient = db.get(Ingredient, ingredient_id)
        if ingredient is None or required <= 0:
            continue
        apply_movement(
            db,
            ingredient,
            MovementType.ADJUSTMENT.value,
            required,
            reason=f"Cancellation of {order.order_number}",
            reference_type="order",
            reference_id=order.id,
            created_by=user_id,
        )


def low_stock_items(db: Session) -> List[Ingredient]:
    return (
        db.query(Ingredient)
        .filter(Ingredient.is_active.is_(True), Ingredient.current_stock <= Ingredient.min_stock)
        .order_by(Ingredient.current_stock.asc())
        .all()
    )


def expiring_items(db: Session, within_days: int = 5) -> List[Ingredient]:
    cutoff = date.today() + timedelta(days=within_days)
    return (
        db.query(Ingredient)
        .filter(
            Ingredient.is_active.is_(True),
            Ingredient.expiry_date.isnot(None),
            Ingredient.expiry_date <= cutoff,
        )
        .order_by(Ingredient.expiry_date.asc())
        .all()
    )


def total_stock_value(db: Session) -> float:
    rows = db.query(Ingredient).filter(Ingredient.is_active.is_(True)).all()
    return money(sum(row.current_stock * row.cost_per_unit for row in rows))


def product_availability(db: Session, product: Product) -> Tuple[bool, float]:
    """How many units of a product can be made from current stock."""
    recipes = product.recipe_items
    if not recipes:
        return True, 999
    max_units = None
    for item in recipes:
        if item.quantity <= 0:
            continue
        possible = (item.ingredient.current_stock if item.ingredient else 0) / item.quantity
        max_units = possible if max_units is None else min(max_units, possible)
    return (max_units or 0) >= 1, float(int(max_units or 0))
