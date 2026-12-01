"""Orders, POS lifecycle, payments and feedback."""
from __future__ import annotations

from app.database import SessionLocal
from app.models.sales import SalesRecord

from .helpers import product_by_name


def _create_order(client, headers, product_id, quantity=1, **extra):
    payload = {"items": [{"product_id": product_id, "quantity": quantity}], **extra}
    return client.post("/api/orders", headers=headers, json=payload)


def test_customer_order_creation_and_visibility(client, tokens):
    tea = product_by_name(client, tokens["staff"], "Tea")
    response = _create_order(client, tokens["customer"], tea["id"], quantity=2)
    assert response.status_code == 201, response.text
    order = response.json()
    assert order["status"] == "pending"
    assert order["total"] == round(tea["price"] * 2, 2)
    assert len(order["items"]) == 1
    assert order["items"][0]["quantity"] == 2

    mine = client.get("/api/orders", headers=tokens["customer"]).json()
    assert order["id"] in [row["id"] for row in mine["items"]]
    assert all(row["customer_id"] == order["customer_id"] for row in mine["items"] if row["customer_id"])

    everyone = client.get("/api/orders", headers=tokens["staff"]).json()
    assert everyone["total"] >= mine["total"]


def test_order_rejected_when_ingredients_short(client, tokens):
    biryani = product_by_name(client, tokens["staff"], "Chicken Biryani")
    response = _create_order(client, tokens["staff"], biryani["id"], quantity=100)
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "shortages" in detail
    assert detail["shortages"]
    assert any(s["ingredient"] == "Chicken" for s in detail["shortages"])


def test_order_lifecycle_records_sales(client, tokens):
    fries = product_by_name(client, tokens["staff"], "Fries")
    order = _create_order(client, tokens["staff"], fries["id"], quantity=2).json()

    for status in ("confirmed", "preparing", "ready", "completed"):
        response = client.patch(
            f"/api/orders/{order['id']}/status", headers=tokens["staff"], json={"status": status}
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"] == status

    invalid = client.patch(
        f"/api/orders/{order['id']}/status", headers=tokens["staff"], json={"status": "preparing"}
    )
    assert invalid.status_code == 400

    db = SessionLocal()
    try:
        record = db.query(SalesRecord).filter(SalesRecord.order_id == order["id"]).one()
        assert record.revenue == order["total"]
        assert record.profit >= 0
    finally:
        db.close()


def test_customers_cannot_change_order_status(client, tokens):
    tea = product_by_name(client, tokens["staff"], "Tea")
    order = _create_order(client, tokens["customer"], tea["id"]).json()
    response = client.patch(
        f"/api/orders/{order['id']}/status", headers=tokens["customer"], json={"status": "cancelled"}
    )
    assert response.status_code == 403


def test_cancellation_rules(client, tokens):
    tea = product_by_name(client, tokens["staff"], "Tea")
    first = _create_order(client, tokens["staff"], tea["id"]).json()
    staff_cancel = client.patch(
        f"/api/orders/{first['id']}/status", headers=tokens["staff"], json={"status": "cancelled"}
    )
    assert staff_cancel.status_code == 403

    second = _create_order(client, tokens["staff"], tea["id"]).json()
    manager_cancel = client.patch(
        f"/api/orders/{second['id']}/status",
        headers=tokens["manager"],
        json={"status": "cancelled", "reason": "Test cancellation"},
    )
    assert manager_cancel.status_code == 200
    assert manager_cancel.json()["status"] == "cancelled"


def test_payment_rules(client, tokens):
    tea = product_by_name(client, tokens["staff"], "Tea")
    order = _create_order(client, tokens["staff"], tea["id"]).json()

    denied = client.post(f"/api/orders/{order['id']}/pay", headers=tokens["customer"], params={"method": "cash"})
    assert denied.status_code == 403

    paid = client.post(f"/api/orders/{order['id']}/pay", headers=tokens["staff"], params={"method": "card"})
    assert paid.status_code == 200
    assert paid.json()["payment_status"] == "paid"


def test_feedback_flow(client, tokens):
    coffee = product_by_name(client, tokens["staff"], "Coffee")
    order = _create_order(client, tokens["customer"], coffee["id"]).json()
    response = client.post(
        f"/api/orders/{order['id']}/feedback",
        headers=tokens["customer"],
        json={"rating": 5, "comment": "Excellent coffee"},
    )
    assert response.status_code == 200

    invalid = client.post(
        f"/api/orders/{order['id']}/feedback",
        headers=tokens["customer"],
        json={"rating": 6, "comment": "Out of range"},
    )
    assert invalid.status_code == 422


def test_customer_cannot_read_walk_in_order(client, tokens):
    tea = product_by_name(client, tokens["staff"], "Tea")
    order = _create_order(client, tokens["staff"], tea["id"], customer_name="Walk-in guest").json()
    response = client.get(f"/api/orders/{order['id']}", headers=tokens["customer"])
    assert response.status_code == 403
    staff_view = client.get(f"/api/orders/{order['id']}", headers=tokens["staff"])
    assert staff_view.status_code == 200
