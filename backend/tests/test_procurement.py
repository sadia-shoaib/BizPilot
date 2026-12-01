"""Purchase order lifecycle, approval gating and duplicate prevention."""
from __future__ import annotations

from app.database import SessionLocal
from app.models.finance import Expense

from .helpers import ingredient_by_name, supplier_by_name


def _new_po_payload(supplier_id, ingredient_id, quantity=5, unit_price=950):
    return {
        "supplier_id": supplier_id,
        "items": [{"ingredient_id": ingredient_id, "ordered_quantity": quantity, "unit_price": unit_price}],
        "notes": "Automated test purchase order",
    }


def test_pending_approvals_visible_to_managers(client, tokens):
    response = client.get("/api/procurement/approvals", headers=tokens["manager"])
    assert response.status_code == 200
    approvals = response.json()
    assert approvals
    assert approvals[0]["status"] == "pending"


def test_purchase_order_full_lifecycle(client, tokens):
    manager, admin = tokens["manager"], tokens["admin"]
    supplier = supplier_by_name(client, manager, "CheapMart Trading")
    chocolate = ingredient_by_name(client, manager, "Chocolate")
    stock_before = chocolate["current_stock"]

    denied = client.post(
        "/api/procurement/orders",
        headers=tokens["staff"],
        json=_new_po_payload(supplier["id"], chocolate["id"]),
    )
    assert denied.status_code == 403

    created = client.post(
        "/api/procurement/orders",
        headers=manager,
        json=_new_po_payload(supplier["id"], chocolate["id"]),
    )
    assert created.status_code == 201, created.text
    po = created.json()
    assert po["status"] == "pending_approval"
    assert po["total"] == 4750.0
    assert po["items"][0]["ordered_quantity"] == 5

    duplicate = client.post(
        "/api/procurement/orders",
        headers=manager,
        json=_new_po_payload(supplier["id"], chocolate["id"]),
    )
    assert duplicate.status_code == 409
    assert "already exists" in duplicate.json()["detail"]

    manager_approve = client.post(
        f"/api/procurement/orders/{po['id']}/approve", headers=manager, json={"comment": "try"}
    )
    assert manager_approve.status_code == 403

    approved = client.post(
        f"/api/procurement/orders/{po['id']}/approve", headers=admin, json={"comment": "Looks fine"}
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"

    again = client.post(
        f"/api/procurement/orders/{po['id']}/approve", headers=admin, json={}
    )
    assert again.status_code == 400

    ordered = client.post(f"/api/procurement/orders/{po['id']}/order", headers=manager)
    assert ordered.status_code == 200
    assert ordered.json()["status"] == "ordered"

    received = client.post(f"/api/procurement/orders/{po['id']}/receive", headers=manager)
    assert received.status_code == 200, received.text
    assert received.json()["status"] == "received"
    assert received.json()["items"][0]["received_quantity"] == 5

    twice = client.post(f"/api/procurement/orders/{po['id']}/receive", headers=manager)
    assert twice.status_code == 400

    refreshed = ingredient_by_name(client, manager, "Chocolate")
    assert refreshed["current_stock"] == round(stock_before + 5, 4)

    fresh = SessionLocal()
    try:
        expense = fresh.query(Expense).filter(Expense.purchase_order_id == po["id"]).one()
        assert expense.amount == 4750.0
        assert expense.category == "Procurement"
    finally:
        fresh.close()


def test_purchase_order_validation(client, tokens):
    manager = tokens["manager"]
    chocolate = ingredient_by_name(client, manager, "Chocolate")

    unknown_supplier = client.post(
        "/api/procurement/orders",
        headers=manager,
        json=_new_po_payload(999999, chocolate["id"]),
    )
    assert unknown_supplier.status_code == 409

    invalid_quantity = client.post(
        "/api/procurement/orders",
        headers=manager,
        json={
            "supplier_id": 1,
            "items": [{"ingredient_id": chocolate["id"], "ordered_quantity": 0, "unit_price": 10}],
        },
    )
    assert invalid_quantity.status_code == 422


def test_status_patch_validates_values(client, tokens):
    manager = tokens["manager"]
    orders = client.get("/api/procurement/orders", headers=manager).json()
    po_id = orders[0]["id"]
    response = client.patch(
        f"/api/procurement/orders/{po_id}/status", headers=tokens["admin"], json={"status": "nonsense"}
    )
    assert response.status_code == 400
