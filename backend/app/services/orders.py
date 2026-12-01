"""Order lifecycle: creation, status transitions and sales recording."""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from sqlalchemy.orm import Session

from app.models.base import OrderStatus, PaymentStatus
from app.models.catalog import Ingredient, Product
from app.models.sales import Customer, Order, OrderItem, Payment, SalesRecord
from app.models.user import User
from app.schemas.orders import OrderCreate
from app.services import inventory as inventory_service
from app.services.audit import log_action, notify_role
from app.utils.common import generate_reference, money

ALLOWED_TRANSITIONS = {
    OrderStatus.PENDING.value: {OrderStatus.CONFIRMED.value, OrderStatus.CANCELLED.value},
    OrderStatus.CONFIRMED.value: {OrderStatus.PREPARING.value, OrderStatus.CANCELLED.value},
    OrderStatus.PREPARING.value: {OrderStatus.READY.value, OrderStatus.CANCELLED.value},
    OrderStatus.READY.value: {OrderStatus.COMPLETED.value, OrderStatus.CANCELLED.value},
    OrderStatus.COMPLETED.value: set(),
    OrderStatus.CANCELLED.value: set(),
}


class OrderError(ValueError):
    pass


class AvailabilityError(OrderError):
    def __init__(self, shortages: List[dict]):
        self.shortages = shortages
        names = ", ".join(f"{s['ingredient']} (short {s['shortfall']:g} {s['unit']})" for s in shortages)
        super().__init__(f"Insufficient ingredients: {names}")


def create_order(db: Session, payload: OrderCreate, user: User) -> Order:
    if not payload.items:
        raise OrderError("Order must contain at least one item")

    merged: dict[int, int] = {}
    for line in payload.items:
        merged[line.product_id] = merged.get(line.product_id, 0) + line.quantity

    products = db.query(Product).filter(Product.id.in_(merged.keys())).all()
    product_map = {p.id: p for p in products}
    missing = set(merged) - set(product_map)
    if missing:
        raise OrderError(f"Unknown product ids: {sorted(missing)}")

    for product in products:
        if not product.is_active:
            raise OrderError(f"{product.name} is no longer on the menu")
        if not product.is_available:
            raise OrderError(f"{product.name} is currently unavailable")

    shortages = inventory_service.check_availability(db, list(merged.items()))
    if shortages:
        raise AvailabilityError(shortages)

    subtotal = money(sum(product_map[pid].price * qty for pid, qty in merged.items()))
    discount = money(min(payload.discount or 0, subtotal * 0.5))
    total = money(subtotal - discount)

    customer_name = payload.customer_name or (user.full_name if user.role_name == "customer" else "Walk-in customer")
    customer_id = payload.customer_id
    if customer_id is None and user.role_name == "customer":
        customer = db.query(Customer).filter(Customer.user_id == user.id).first()
        if customer is None:
            customer = Customer(user_id=user.id, name=user.full_name, email=user.email, phone=user.phone)
            db.add(customer)
            db.flush()
        customer_id = customer.id
        customer_name = customer.name

    order = Order(
        order_number=generate_reference("ORD"),
        customer_id=customer_id,
        customer_name=customer_name,
        status=OrderStatus.PENDING.value,
        payment_status=PaymentStatus.UNPAID.value,
        order_type=payload.order_type or "dine_in",
        subtotal=subtotal,
        discount=discount,
        tax=0.0,
        total=total,
        notes=payload.notes or "",
        created_by=user.id,
    )
    db.add(order)
    db.flush()

    for pid, qty in merged.items():
        product = product_map[pid]
        db.add(
            OrderItem(
                order_id=order.id,
                product_id=pid,
                product_name=product.name,
                quantity=qty,
                unit_price=product.price,
                line_total=money(product.price * qty),
            )
        )

    if total > 0:
        db.add(
            Payment(
                order_id=order.id,
                amount=total,
                method=payload.payment_method or "cash",
                status="paid",
            )
        )
        order.payment_status = PaymentStatus.PAID.value

    db.flush()
    log_action(db, user, "order.created", "order", order.id, f"{order.order_number} total={total}")
    return order


def _notify_new_low_stock(db: Session, ingredient_ids: List[int]) -> None:
    for ingredient_id in ingredient_ids:
        ingredient = db.get(Ingredient, ingredient_id)
        if ingredient and ingredient.current_stock <= ingredient.min_stock:
            notify_role(
                db,
                "manager",
                "Low stock detected",
                f"{ingredient.name} is down to {ingredient.current_stock:g} {ingredient.unit} "
                f"(minimum {ingredient.min_stock:g}).",
                severity="warning",
                link="/dashboard#/inventory",
            )


def update_status(
    db: Session, order: Order, new_status: str, user: User, reason: Optional[str] = None
) -> Order:
    try:
        target = OrderStatus(new_status)
    except ValueError:
        raise OrderError(f"Unknown order status: {new_status}")
    if target.value not in ALLOWED_TRANSITIONS.get(order.status, set()):
        raise OrderError(f"Cannot move order from {order.status} to {target.value}")

    pre_deduction = {}
    if target == OrderStatus.COMPLETED:
        for item in order.items:
            for recipe in item.product.recipe_items:
                pre_deduction[recipe.ingredient_id] = recipe.ingredient.current_stock

    order.status = target.value
    if target == OrderStatus.CANCELLED:
        order.cancelled_reason = reason or "Cancelled by staff"
    if target == OrderStatus.COMPLETED:
        order.completed_at = datetime.utcnow()
        cost = inventory_service.deduct_for_order(db, order, user.id)
        db.add(
            SalesRecord(
                order_id=order.id,
                sale_date=order.created_at.date(),
                revenue=money(order.total),
                cost=cost,
                profit=money(order.total - cost),
                item_count=sum(item.quantity for item in order.items),
            )
        )
        crossed = [
            ingredient_id
            for ingredient_id, before in pre_deduction.items()
            if (ing := db.get(Ingredient, ingredient_id))
            and before > ing.min_stock
            and ing.current_stock <= ing.min_stock
        ]
        if crossed:
            _notify_new_low_stock(db, crossed)

    log_action(db, user, f"order.{target.value}", "order", order.id, f"{order.order_number}")
    db.flush()
    return order


def mark_paid(db: Session, order: Order, user: User, method: str = "cash") -> Order:
    if order.payment_status == PaymentStatus.PAID.value:
        return order
    db.add(Payment(order_id=order.id, amount=order.total, method=method, status="paid"))
    order.payment_status = PaymentStatus.PAID.value
    log_action(db, user, "order.paid", "order", order.id)
    db.flush()
    return order


def order_summary(order: Order) -> dict:
    return {
        "id": order.id,
        "order_number": order.order_number,
        "customer_name": order.customer_name,
        "status": order.status,
        "payment_status": order.payment_status,
        "total": order.total,
        "created_at": order.created_at.isoformat() if order.created_at else None,
        "items": [
            {"product_name": i.product_name, "quantity": i.quantity, "line_total": i.line_total}
            for i in order.items
        ],
    }
