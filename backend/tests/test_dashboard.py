"""Executive dashboard summary and analytics."""
from __future__ import annotations


def test_dashboard_summary(client, tokens):
    response = client.get("/api/dashboard/summary", headers=tokens["manager"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"]["revenue"] > 0
    assert len(body["revenue_series"]) == 30
    assert body["inventory_value"] > 0
    assert isinstance(body["recent_orders"], list) and body["recent_orders"]
    assert isinstance(body["recommendations"], list)
    assert body["forecast"]
    for order in body["recent_orders"]:
        assert order["order_number"]


def test_dashboard_summary_custom_range(client, tokens):
    response = client.get(
        "/api/dashboard/summary",
        headers=tokens["admin"],
        params={"start": "2025-01-01", "end": "2025-01-31"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["range"]["start"] == "2025-01-01"
    assert body["range"]["end"] == "2025-01-31"


def test_dashboard_analytics(client, tokens):
    response = client.get("/api/dashboard/analytics", headers=tokens["manager"], params={"days": 30})
    assert response.status_code == 200
    body = response.json()
    assert len(body["series"]) == 30
    assert isinstance(body["top_products"], list)
    assert isinstance(body["category_sales"], list)
    assert isinstance(body["hourly_orders"], list)
    assert body["status_counts"]


def test_analytics_validates_range(client, tokens):
    assert client.get("/api/dashboard/analytics", headers=tokens["manager"], params={"days": 3}).status_code == 422
