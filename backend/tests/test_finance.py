"""Financial summaries, expense ledger and actual-vs-estimate separation."""
from __future__ import annotations

import pytest


def test_financial_summary_shape(client, tokens):
    response = client.get("/api/finance/summary", headers=tokens["manager"], params={"days": 30})
    assert response.status_code == 200, response.text
    body = response.json()
    for key in (
        "revenue",
        "cogs",
        "gross_profit",
        "net_profit",
        "expenses",
        "estimated_expenses",
        "orders",
        "margin_pct",
        "is_estimate",
        "expense_breakdown",
        "wastage",
    ):
        assert key in body
    assert body["revenue"] > 0
    assert body["is_estimate"] is False
    assert body["wastage"]["quantity"] >= 0


def test_estimates_are_separated_from_actuals(client, tokens, unique):
    manager = tokens["manager"]
    before = client.get("/api/finance/summary", headers=manager, params={"days": 1}).json()

    created = client.post(
        "/api/finance/expenses",
        headers=manager,
        json={
            "category": "Utilities",
            "description": unique("Projected electricity"),
            "amount": 1234.56,
            "is_estimate": True,
        },
    )
    assert created.status_code == 201, created.text

    after = client.get("/api/finance/summary", headers=manager, params={"days": 1}).json()
    assert after["estimated_expenses"] == pytest.approx(before["estimated_expenses"] + 1234.56, abs=0.02)
    assert after["expenses"] == pytest.approx(before["expenses"], abs=0.01)


def test_expense_crud_and_delete_permissions(client, tokens, unique):
    manager, admin = tokens["manager"], tokens["admin"]
    created = client.post(
        "/api/finance/expenses",
        headers=manager,
        json={"category": "Maintenance", "description": unique("Fryer repair"), "amount": 500},
    )
    assert created.status_code == 201
    expense = created.json()

    updated = client.patch(
        f"/api/finance/expenses/{expense['id']}", headers=manager, json={"amount": 600}
    )
    assert updated.status_code == 200
    assert updated.json()["amount"] == 600

    manager_delete = client.delete(f"/api/finance/expenses/{expense['id']}", headers=manager)
    assert manager_delete.status_code == 403

    admin_delete = client.delete(f"/api/finance/expenses/{expense['id']}", headers=admin)
    assert admin_delete.status_code == 200

    missing = client.patch("/api/finance/expenses/999999", headers=manager, json={"amount": 1})
    assert missing.status_code == 404


def test_finance_series(client, tokens):
    response = client.get("/api/finance/series", headers=tokens["manager"], params={"days": 7})
    assert response.status_code == 200
    body = response.json()
    assert len(body["series"]) == 7
    assert all({"date", "revenue", "cost", "profit", "orders"} <= set(row) for row in body["series"])
    assert isinstance(body["expense_breakdown"], list)
    assert isinstance(body["top_products"], list)


def test_expense_listing_filters(client, tokens):
    response = client.get(
        "/api/finance/expenses", headers=tokens["manager"], params={"category": "Utilities"}
    )
    assert response.status_code == 200
    assert all(row["category"] == "Utilities" for row in response.json())
