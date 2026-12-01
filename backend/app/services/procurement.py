"""Purchase order lifecycle, supplier comparison and receiving."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.base import POStatus, Priority
from app.models.catalog import Ingredient
from app.models.finance import Expense
from app.models.intelligence import ApprovalRequest
from app.models.procurement import (
    PurchaseOrder,
    PurchaseOrderItem,
    Supplier,
    SupplierProduct,
)
from app.models.user import User
from app.services import inventory as inventory_service
from app.services.audit import log_action, notify_role
from app.utils.common import generate_reference, money


class ProcurementError(ValueError):
    pass


def _next_po_number(db: Session) -> str:
    return generate_reference("PO")


def find_duplicate_po(db: Session, supplier_id: int, ingredient_ids: List[int]) -> Optional[PurchaseOrder]:
    """Prevent duplicate open purchase orders for the same supplier/items."""
    open_orders = (
        db.query(PurchaseOrder)
        .filter(
            PurchaseOrder.supplier_id == supplier_id,
            PurchaseOrder.status.in_(
                [POStatus.DRAFT.value, POStatus.PENDING_APPROVAL.value, POStatus.APPROVED.value]
            ),
        )
        .order_by(PurchaseOrder.created_at.desc())
        .limit(10)
        .all()
    )
    wanted = set(ingredient_ids)
    for order in open_orders:
        existing = {item.ingredient_id for item in order.items}
        if existing & wanted:
            return order
    return None


def create_purchase_order(
    db: Session,
    supplier_id: int,
    items: List[dict],
    user: Optional[User] = None,
    notes: str = "",
    tax_rate: float = 0.0,
    created_by_agent: Optional[str] = None,
    auto_submit: bool = True,
    allow_duplicate: bool = False,
) -> PurchaseOrder:
    supplier = db.get(Supplier, supplier_id)
    if supplier is None or not supplier.is_active:
        raise ProcurementError("Supplier not found or inactive")
    if not items:
        raise ProcurementError("Purchase order requires at least one item")

    ingredient_ids = [i["ingredient_id"] for i in items]
    if not allow_duplicate:
        duplicate = find_duplicate_po(db, supplier_id, ingredient_ids)
        if duplicate:
            raise ProcurementError(
                f"An open purchase order already exists for these items ({duplicate.po_number})"
            )

    order = PurchaseOrder(
        po_number=_next_po_number(db),
        supplier_id=supplier_id,
        status=POStatus.PENDING_APPROVAL.value if auto_submit else POStatus.DRAFT.value,
        requested_by=user.id if user else None,
        notes=notes,
        expected_delivery=datetime.utcnow() + timedelta(days=supplier.lead_time_days),
        created_by_agent=created_by_agent,
    )
    subtotal = 0.0
    for item in items:
        ingredient = db.get(Ingredient, item["ingredient_id"])
        if ingredient is None:
            raise ProcurementError(f"Unknown ingredient {item['ingredient_id']}")
        qty = float(item["quantity"])
        price = float(item["unit_price"])
        line_total = money(qty * price)
        subtotal += line_total
        order.items.append(
            PurchaseOrderItem(
                ingredient_id=ingredient.id,
                ordered_quantity=round(qty, 3),
                unit_price=price,
                line_total=line_total,
            )
        )
    order.subtotal = money(subtotal)
    order.tax_amount = money(subtotal * tax_rate)
    order.total = money(order.subtotal + order.tax_amount)
    db.add(order)
    db.flush()

    if auto_submit:
        approval = ApprovalRequest(
            request_type="purchase_order",
            reference_id=order.id,
            title=f"Purchase order {order.po_number} · {supplier.name}",
            summary=(
                f"{len(items)} item(s), total {order.total:.2f}. "
                f"Expected delivery in {supplier.lead_time_days} day(s)."
            ),
            payload={
                "po_number": order.po_number,
                "supplier": supplier.name,
                "total": order.total,
                "items": [
                    {
                        "ingredient": i.ingredient.name if i.ingredient else i.ingredient_id,
                        "quantity": i.ordered_quantity,
                        "unit_price": i.unit_price,
                        "line_total": i.line_total,
                    }
                    for i in order.items
                ],
            },
            requested_by_agent=created_by_agent or "Operations Manager Agent",
        )
        db.add(approval)
        notify_role(
            db,
            "admin",
            "Purchase approval required",
            f"{order.po_number} for {supplier.name} ({order.total:.2f}) is awaiting your approval.",
            severity="warning",
            link="/dashboard#/procurement",
        )

    log_action(db, user, "purchase_order.created", "purchase_order", order.id, order.po_number)
    db.flush()
    return order


def approve_purchase_order(
    db: Session, order: PurchaseOrder, user: User, comment: Optional[str] = None
) -> PurchaseOrder:
    if order.status != POStatus.PENDING_APPROVAL.value:
        raise ProcurementError("Only orders pending approval can be approved")
    order.status = POStatus.APPROVED.value
    order.approved_by = user.id
    order.approved_at = datetime.utcnow()
    approval = (
        db.query(ApprovalRequest)
        .filter(
            ApprovalRequest.request_type == "purchase_order",
            ApprovalRequest.reference_id == order.id,
            ApprovalRequest.status == "pending",
        )
        .first()
    )
    if approval:
        approval.status = "approved"
        approval.reviewed_by = user.id
        approval.reviewed_at = datetime.utcnow()
        approval.review_comment = comment or ""
    notify_role(
        db,
        "manager",
        "Purchase approved",
        f"{order.po_number} was approved and is ready to be ordered.",
        severity="success",
        link="/dashboard#/procurement",
    )
    log_action(db, user, "purchase_order.approved", "purchase_order", order.id, comment or "")
    db.flush()
    return order


def reject_purchase_order(
    db: Session, order: PurchaseOrder, user: User, comment: Optional[str] = None
) -> PurchaseOrder:
    if order.status != POStatus.PENDING_APPROVAL.value:
        raise ProcurementError("Only orders pending approval can be rejected")
    order.status = POStatus.CANCELLED.value
    approval = (
        db.query(ApprovalRequest)
        .filter(
            ApprovalRequest.request_type == "purchase_order",
            ApprovalRequest.reference_id == order.id,
            ApprovalRequest.status == "pending",
        )
        .first()
    )
    if approval:
        approval.status = "rejected"
        approval.reviewed_by = user.id
        approval.reviewed_at = datetime.utcnow()
        approval.review_comment = comment or ""
    log_action(db, user, "purchase_order.rejected", "purchase_order", order.id, comment or "")
    db.flush()
    return order


def mark_ordered(db: Session, order: PurchaseOrder, user: User) -> PurchaseOrder:
    if order.status != POStatus.APPROVED.value:
        raise ProcurementError("Only approved orders can be marked as ordered")
    order.status = POStatus.ORDERED.value
    log_action(db, user, "purchase_order.ordered", "purchase_order", order.id)
    db.flush()
    return order


def receive_purchase_order(
    db: Session,
    order: PurchaseOrder,
    user: User,
    received: Optional[dict[int, float]] = None,
) -> PurchaseOrder:
    if order.status not in {POStatus.ORDERED.value, POStatus.APPROVED.value}:
        raise ProcurementError("Only ordered or approved purchase orders can be received")
    if order.received_at is not None:
        raise ProcurementError("This purchase order has already been received")

    total_received_value = 0.0
    for item in order.items:
        qty = float(received.get(item.id, item.ordered_quantity) if received else item.ordered_quantity)
        if qty < 0 or qty > item.ordered_quantity:
            raise ProcurementError(f"Invalid received quantity for {item.ingredient.name}")
        if qty == 0:
            continue
        ingredient = db.get(Ingredient, item.ingredient_id)
        if ingredient is None:
            continue
        inventory_service.apply_movement(
            db,
            ingredient,
            "purchase",
            qty,
            reason=f"Received {order.po_number}",
            reference_type="purchase_order",
            reference_id=order.id,
            created_by=user.id,
            unit_cost=item.unit_price,
        )
        item.received_quantity = qty
        total_received_value += qty * item.unit_price
        # keep latest purchase price as the ingredient's reference cost
        ingredient.cost_per_unit = item.unit_price

    order.status = POStatus.RECEIVED.value
    order.received_at = datetime.utcnow()
    if total_received_value > 0:
        db.add(
            Expense(
                category="Procurement",
                description=f"Stock received against {order.po_number}",
                amount=money(total_received_value),
                expense_date=order.received_at.date(),
                supplier_id=order.supplier_id,
                purchase_order_id=order.id,
                created_by=user.id,
            )
        )
    notify_role(
        db,
        "manager",
        "Purchase order received",
        f"{order.po_number}: inventory updated with received stock.",
        severity="success",
        link="/dashboard#/procurement",
    )
    log_action(db, user, "purchase_order.received", "purchase_order", order.id)
    db.flush()
    return order


def compare_suppliers(db: Session, ingredient_id: int, quantity: float) -> dict:
    ingredient = db.get(Ingredient, ingredient_id)
    if ingredient is None:
        raise ProcurementError("Ingredient not found")

    rows = (
        db.query(SupplierProduct)
        .join(Supplier, SupplierProduct.supplier_id == Supplier.id)
        .filter(
            SupplierProduct.ingredient_id == ingredient_id,
            SupplierProduct.in_stock.is_(True),
            Supplier.is_active.is_(True),
        )
        .all()
    )
    if not rows:
        return {
            "ingredient_id": ingredient_id,
            "ingredient_name": ingredient.name,
            "quantity": quantity,
            "options": [],
            "recommended_supplier_id": None,
            "reasoning": "No active supplier currently lists this ingredient.",
        }

    options = []
    min_price = min(row.unit_price for row in rows)
    min_lead = min(row.lead_time_days for row in rows)
    for row in rows:
        supplier = row.supplier
        qty = max(quantity, row.min_order_quantity)
        price_score = min_price / row.unit_price if row.unit_price else 0
        lead_score = min_lead / max(row.lead_time_days, 1)
        rating_score = supplier.rating / 5.0
        score = price_score * 0.6 + lead_score * 0.25 + rating_score * 0.15
        options.append(
            {
                "supplier_id": supplier.id,
                "supplier_name": supplier.name,
                "unit_price": row.unit_price,
                "order_quantity": round(qty, 3),
                "estimated_cost": money(qty * row.unit_price),
                "lead_time_days": row.lead_time_days,
                "rating": supplier.rating,
                "min_order_quantity": row.min_order_quantity,
                "score": round(score, 4),
            }
        )
    options.sort(key=lambda o: o["score"], reverse=True)
    best = options[0]
    reasoning = (
        f"{best['supplier_name']} ranks first: unit price {best['unit_price']:.2f}, "
        f"{best['lead_time_days']}-day lead time, rating {best['rating']:.1f}/5 "
        f"(weighted score {best['score']:.2f}). Estimated cost for {best['order_quantity']:g} "
        f"{ingredient.unit}: {best['estimated_cost']:.2f}."
    )
    return {
        "ingredient_id": ingredient_id,
        "ingredient_name": ingredient.name,
        "quantity": quantity,
        "options": options,
        "recommended_supplier_id": best["supplier_id"],
        "reasoning": reasoning,
    }
