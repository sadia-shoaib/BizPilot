"""Procurement and purchase order approval endpoints."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.agents.workflows import sync_after_po_decision
from app.database import get_db
from app.models.base import POStatus
from app.models.intelligence import ApprovalRequest
from app.models.procurement import PurchaseOrder
from app.models.user import User
from app.schemas.common import Message
from app.schemas.procurement import (
    ApproveRequest,
    POStatusUpdate,
    PurchaseOrderIn,
    PurchaseOrderOut,
    ReceiveItems,
)
from app.security import get_current_user, require_roles
from app.services import procurement as procurement_service
from app.services.audit import log_action

router = APIRouter(prefix="/procurement", tags=["Procurement"])


def serialize_po(po: PurchaseOrder) -> dict:
    return {
        "id": po.id,
        "po_number": po.po_number,
        "supplier_id": po.supplier_id,
        "supplier": (
            {
                "id": po.supplier.id,
                "name": po.supplier.name,
                "lead_time_days": po.supplier.lead_time_days,
                "rating": po.supplier.rating,
            }
            if po.supplier
            else None
        ),
        "status": po.status,
        "subtotal": po.subtotal,
        "tax_amount": po.tax_amount,
        "total": po.total,
        "notes": po.notes,
        "created_at": po.created_at,
        "approved_at": po.approved_at,
        "received_at": po.received_at,
        "expected_delivery": po.expected_delivery,
        "created_by_agent": po.created_by_agent,
        "items": [
            {
                "id": item.id,
                "ingredient_id": item.ingredient_id,
                "ordered_quantity": item.ordered_quantity,
                "received_quantity": item.received_quantity,
                "unit_price": item.unit_price,
                "line_total": item.line_total,
                "ingredient_name": item.ingredient.name if item.ingredient else None,
                "unit": item.ingredient.unit if item.ingredient else None,
            }
            for item in po.items
        ],
    }


@router.get("/orders", response_model=list[PurchaseOrderOut])
def list_purchase_orders(
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    query = db.query(PurchaseOrder)
    if status:
        query = query.filter(PurchaseOrder.status == status)
    return [serialize_po(po) for po in query.order_by(PurchaseOrder.created_at.desc()).all()]


@router.get("/approvals")
def pending_approvals(db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "manager"))):
    rows = (
        db.query(ApprovalRequest)
        .filter(ApprovalRequest.status == "pending")
        .order_by(ApprovalRequest.created_at.desc())
        .all()
    )
    return [
        {
            "id": row.id,
            "request_type": row.request_type,
            "reference_id": row.reference_id,
            "title": row.title,
            "summary": row.summary,
            "payload": row.payload,
            "status": row.status,
            "requested_by_agent": row.requested_by_agent,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


@router.post("/orders", response_model=PurchaseOrderOut, status_code=201)
def create_purchase_order(
    payload: PurchaseOrderIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    try:
        po = procurement_service.create_purchase_order(
            db,
            supplier_id=payload.supplier_id,
            items=[
                {
                    "ingredient_id": item.ingredient_id,
                    "quantity": item.ordered_quantity,
                    "unit_price": item.unit_price,
                }
                for item in payload.items
            ],
            user=user,
            notes=payload.notes,
            tax_rate=payload.tax_rate,
        )
    except procurement_service.ProcurementError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc))
    db.commit()
    db.refresh(po)
    return serialize_po(po)


@router.get("/orders/{po_id}", response_model=PurchaseOrderOut)
def get_purchase_order(po_id: int, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    po = db.get(PurchaseOrder, po_id)
    if po is None:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    return serialize_po(po)


@router.post("/orders/{po_id}/approve", response_model=PurchaseOrderOut)
def approve_purchase_order(
    po_id: int,
    payload: ApproveRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
):
    po = db.get(PurchaseOrder, po_id)
    if po is None:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    try:
        procurement_service.approve_purchase_order(db, po, user, payload.comment)
    except procurement_service.ProcurementError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    sync_after_po_decision(db, po, approved=True)
    db.commit()
    db.refresh(po)
    return serialize_po(po)


@router.post("/orders/{po_id}/reject", response_model=PurchaseOrderOut)
def reject_purchase_order(
    po_id: int,
    payload: ApproveRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
):
    po = db.get(PurchaseOrder, po_id)
    if po is None:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    try:
        procurement_service.reject_purchase_order(db, po, user, payload.comment)
    except procurement_service.ProcurementError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    sync_after_po_decision(db, po, approved=False)
    db.commit()
    db.refresh(po)
    return serialize_po(po)


@router.post("/orders/{po_id}/order", response_model=PurchaseOrderOut)
def mark_ordered(
    po_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    po = db.get(PurchaseOrder, po_id)
    if po is None:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    try:
        procurement_service.mark_ordered(db, po, user)
    except procurement_service.ProcurementError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    db.refresh(po)
    return serialize_po(po)


@router.post("/orders/{po_id}/receive", response_model=PurchaseOrderOut)
def receive_purchase_order(
    po_id: int,
    payload: Optional[ReceiveItems] = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    po = db.get(PurchaseOrder, po_id)
    if po is None:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    received = {item.item_id: item.received_quantity for item in payload.items} if payload else None
    try:
        procurement_service.receive_purchase_order(db, po, user, received)
    except procurement_service.ProcurementError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    db.refresh(po)
    return serialize_po(po)


@router.patch("/orders/{po_id}/status", response_model=PurchaseOrderOut)
def update_status(
    po_id: int,
    payload: POStatusUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
):
    po = db.get(PurchaseOrder, po_id)
    if po is None:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    try:
        POStatus(payload.status)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid purchase order status")
    po.status = payload.status
    log_action(db, user, "purchase_order.status", "purchase_order", po.id, payload.status)
    db.commit()
    db.refresh(po)
    return serialize_po(po)


@router.get("/compare")
def compare_suppliers(
    ingredient_id: int,
    quantity: float = Query(gt=0),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    try:
        return procurement_service.compare_suppliers(db, ingredient_id, quantity)
    except procurement_service.ProcurementError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
