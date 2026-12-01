"""Order and POS endpoints."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.base import OrderStatus
from app.models.sales import Customer, Order, OrderItem
from app.models.system import CustomerFeedback
from app.models.user import User
from app.schemas.common import Message
from app.schemas.orders import FeedbackIn, OrderCreate, OrderOut, OrderStatusUpdate
from app.security import get_current_user
from app.services import orders as order_service
from app.services.audit import log_action
from app.utils.common import sentiment_from_rating

router = APIRouter(prefix="/orders", tags=["Orders"])


def _can_access(user: User, order: Order) -> bool:
    if user.role_name == "customer":
        customer = order.customer
        return customer is not None and customer.user_id == user.id
    return True


@router.get("")
def list_orders(
    status: Optional[str] = None,
    search: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = db.query(Order)
    if user.role_name == "customer":
        customer = db.query(Customer).filter(Customer.user_id == user.id).first()
        if customer is None:
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
        query = query.filter(Order.customer_id == customer.id)
    if status:
        query = query.filter(Order.status == status)
    if search:
        query = query.filter(
            or_(Order.order_number.ilike(f"%{search}%"), Order.customer_name.ilike(f"%{search}%"))
        )
    total = query.count()
    rows = (
        query.order_by(Order.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return {
        "items": [OrderOut.model_validate(row).model_dump() for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("", response_model=OrderOut, status_code=201)
def create_order(
    payload: OrderCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        order = order_service.create_order(db, payload, user)
    except order_service.AvailabilityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail={"message": str(exc), "shortages": exc.shortages})
    except order_service.OrderError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    db.refresh(order)
    return order


@router.get("/{order_id}", response_model=OrderOut)
def get_order(order_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    if not _can_access(user, order):
        raise HTTPException(status_code=403, detail="You do not have access to this order")
    return order


@router.patch("/{order_id}/status", response_model=OrderOut)
def update_order_status(
    order_id: int,
    payload: OrderStatusUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    if user.role_name == "customer":
        raise HTTPException(status_code=403, detail="Customers cannot change order status")
    if payload.status == OrderStatus.CANCELLED.value and user.role_name == "staff":
        raise HTTPException(status_code=403, detail="Only a manager or admin can cancel orders")
    try:
        order_service.update_status(db, order, payload.status, user, payload.reason)
    except order_service.OrderError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    db.refresh(order)
    return order


@router.post("/{order_id}/pay", response_model=OrderOut)
def pay_order(
    order_id: int,
    method: str = Query(default="cash"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if user.role_name == "customer":
        raise HTTPException(status_code=403, detail="Only staff can record payments")
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    order_service.mark_paid(db, order, user, method)
    db.commit()
    db.refresh(order)
    return order


@router.post("/{order_id}/feedback", response_model=Message)
def submit_feedback(
    order_id: int,
    payload: FeedbackIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    if not _can_access(user, order):
        raise HTTPException(status_code=403, detail="You do not have access to this order")
    feedback = CustomerFeedback(
        customer_id=order.customer_id,
        order_id=order.id,
        rating=payload.rating,
        comment=payload.comment,
        sentiment=sentiment_from_rating(payload.rating, payload.comment),
    )
    db.add(feedback)
    log_action(db, user, "order.feedback", "order", order.id, f"rating={payload.rating}")
    db.commit()
    return Message(detail="Thanks for the feedback!")
