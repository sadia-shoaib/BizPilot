"""Role-based access control across representative endpoints."""
from __future__ import annotations


def test_unauthenticated_requests_are_rejected(client):
    assert client.get("/api/menu/products").status_code == 401
    assert client.get("/api/dashboard/summary").status_code == 401
    assert client.get("/api/inventory").status_code == 401


def test_customers_cannot_manage_menu(client, tokens):
    response = client.post(
        "/api/menu/products", headers=tokens["customer"], json={"name": "Hacked Burger", "price": 10}
    )
    assert response.status_code == 403


def test_staff_cannot_manage_menu(client, tokens):
    response = client.post(
        "/api/menu/products", headers=tokens["staff"], json={"name": "Staff Burger", "price": 10}
    )
    assert response.status_code == 403


def test_finance_is_admin_or_manager_only(client, tokens):
    assert client.get("/api/finance/summary", headers=tokens["manager"]).status_code == 200
    assert client.get("/api/finance/summary", headers=tokens["admin"]).status_code == 200
    assert client.get("/api/finance/summary", headers=tokens["staff"]).status_code == 403
    assert client.get("/api/finance/summary", headers=tokens["customer"]).status_code == 403


def test_reports_are_admin_or_manager_only(client, tokens):
    assert client.get("/api/reports", headers=tokens["manager"]).status_code == 200
    assert client.get("/api/reports", headers=tokens["staff"]).status_code == 403


def test_dashboard_is_admin_or_manager_only(client, tokens):
    assert client.get("/api/dashboard/summary", headers=tokens["manager"]).status_code == 200
    assert client.get("/api/dashboard/summary", headers=tokens["staff"]).status_code == 403


def test_inventory_writes_require_management_roles(client, tokens):
    payload = {"min_stock": 5}
    assert client.patch("/api/inventory/1", headers=tokens["staff"], json=payload).status_code == 403
    assert client.patch("/api/inventory/1", headers=tokens["manager"], json=payload).status_code == 200


def test_procurement_creation_requires_management_roles(client, tokens):
    response = client.post("/api/procurement/orders", headers=tokens["staff"], json={})
    assert response.status_code == 403
