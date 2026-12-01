"""Financial endpoints."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.finance import Expense
from app.models.user import User
from app.schemas.common import Message
from app.schemas.finance import ExpenseIn, ExpenseOut, ExpenseUpdate
from app.security import require_roles
from app.services import finance as finance_service
from app.services.audit import log_action

router = APIRouter(prefix="/finance", tags=["Finance"])


def _resolve_range(start: Optional[date], end: Optional[date], days: int) -> tuple[date, date]:
    end = end or date.today()
    start = start or (end - timedelta(days=days - 1))
    return start, end


@router.get("/summary")
def summary(
    start: Optional[date] = None,
    end: Optional[date] = None,
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    start, end = _resolve_range(start, end, days)
    result = finance_service.financial_summary(db, start, end)
    result["expense_breakdown"] = finance_service.expense_breakdown(db, start, end)
    result["wastage"] = finance_service.wastage_summary(db, start, end)
    return result


@router.get("/series")
def series(
    start: Optional[date] = None,
    end: Optional[date] = None,
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    start, end = _resolve_range(start, end, days)
    return {
        "series": finance_service.revenue_series(db, start, end),
        "expense_breakdown": finance_service.expense_breakdown(db, start, end),
        "category_sales": finance_service.category_sales(db, start, end),
        "top_products": finance_service.top_products(db, start, end),
    }


@router.get("/expenses", response_model=list[ExpenseOut])
def list_expenses(
    start: Optional[date] = None,
    end: Optional[date] = None,
    category: Optional[str] = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    query = db.query(Expense)
    if start:
        query = query.filter(Expense.expense_date >= start)
    if end:
        query = query.filter(Expense.expense_date <= end)
    if category:
        query = query.filter(Expense.category == category)
    return query.order_by(Expense.expense_date.desc()).limit(300).all()


@router.post("/expenses", response_model=ExpenseOut, status_code=201)
def create_expense(
    payload: ExpenseIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    expense = Expense(
        category=payload.category,
        description=payload.description,
        amount=payload.amount,
        expense_date=payload.expense_date or date.today(),
        supplier_id=payload.supplier_id,
        is_estimate=payload.is_estimate,
        notes=payload.notes,
        created_by=user.id,
    )
    db.add(expense)
    log_action(db, user, "expense.created", "expense", None, f"{payload.category} {payload.amount}")
    db.commit()
    db.refresh(expense)
    return expense


@router.patch("/expenses/{expense_id}", response_model=ExpenseOut)
def update_expense(
    expense_id: int,
    payload: ExpenseUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    expense = db.get(Expense, expense_id)
    if expense is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(expense, field, value)
    log_action(db, user, "expense.updated", "expense", expense.id)
    db.commit()
    db.refresh(expense)
    return expense


@router.delete("/expenses/{expense_id}", response_model=Message)
def delete_expense(
    expense_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
):
    expense = db.get(Expense, expense_id)
    if expense is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    db.delete(expense)
    log_action(db, user, "expense.deleted", "expense", expense_id)
    db.commit()
    return Message(detail="Expense deleted")
