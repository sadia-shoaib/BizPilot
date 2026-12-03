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


def test_customer_forbidden_on_internal_endpoints(client, tokens):
    forbidden_urls = [
        "/api/inventory",
        "/api/inventory/alerts",
        "/api/inventory/movements",
        "/api/suppliers",
        "/api/procurement/orders",
        "/api/insights/recommendations",
        "/api/insights/forecasts",
        "/api/insights/accuracy",
        "/api/agents",
        "/api/agents/activity",
        "/api/agents/workflows",
        "/api/settings",
        "/api/system/info",
    ]
    for url in forbidden_urls:
        response = client.get(url, headers=tokens["customer"])
        assert response.status_code == 403, f"Expected 403 for customer on {url}, got {response.status_code}"


def test_staff_permissions_and_restrictions(client, tokens):
    # Staff allowed endpoints
    allowed_urls = [
        "/api/inventory",
        "/api/inventory/alerts",
        "/api/insights/recommendations",
        "/api/agents",
        "/api/settings",
        "/api/suppliers",
    ]
    for url in allowed_urls:
        response = client.get(url, headers=tokens["staff"])
        assert response.status_code == 200, f"Expected 200 for staff on {url}, got {response.status_code}"

    # Staff restricted endpoints (management only)
    restricted_urls = [
        "/api/procurement/orders",
        "/api/insights/accuracy",
        "/api/agents/workflows",
        "/api/finance/summary",
    ]
    for url in restricted_urls:
        response = client.get(url, headers=tokens["staff"])
        assert response.status_code == 403, f"Expected 403 for staff on {url}, got {response.status_code}"


def test_customer_menu_data_masking(client, tokens):
    cust_res = client.get("/api/menu/products", headers=tokens["customer"])
    assert cust_res.status_code == 200
    cust_items = cust_res.json()
    assert len(cust_items) > 0
    for item in cust_items:
        assert item["cost_price"] == 0.0, f"Customer should see masked cost_price 0.0, got {item['cost_price']}"
        assert item["recipe_items"] == [], f"Customer should not see recipe items, got {item['recipe_items']}"

    mgr_res = client.get("/api/menu/products", headers=tokens["manager"])
    assert mgr_res.status_code == 200
    mgr_items = mgr_res.json()
    assert any(item["cost_price"] > 0 for item in mgr_items), "Manager should see real cost_price"


def test_customer_cannot_spoof_order_customer_id(client, tokens):
    # Retrieve a product
    menu_res = client.get("/api/menu/products", headers=tokens["customer"]).json()
    tea_id = menu_res[0]["id"]

    spoofed_payload = {
        "items": [{"product_id": tea_id, "quantity": 1}],
        "customer_id": 9999,
        "customer_name": "Spoofed Admin",
    }
    response = client.post("/api/orders", headers=tokens["customer"], json=spoofed_payload)
    assert response.status_code == 201
    order = response.json()
    # Verified customer is bound to actual user
    assert order["customer_name"] != "Spoofed Admin"
    assert order["customer_id"] != 9999

