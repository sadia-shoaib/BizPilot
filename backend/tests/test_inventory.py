"""Inventory: stock levels, alerts, movements and adjustments."""
from __future__ import annotations

from .helpers import ingredient_by_name, ingredients


def test_inventory_listing_and_low_filter(client, tokens):
    staff = tokens["staff"]
    rows = ingredients(client, staff)
    assert len(rows) >= 20
    low = client.get("/api/inventory", headers=staff, params={"low_only": True}).json()
    assert original_low(low)


def original_low(rows):
    return all(row["current_stock"] <= row["min_stock"] for row in rows)


def test_stock_alerts(client, tokens):
    body = client.get("/api/inventory/alerts", headers=tokens["staff"]).json()
    assert "low_stock" in body and "expiring" in body
    assert body["total_stock_value"] >= 0
    for row in body["low_stock"]:
        assert row["shortfall"] >= 0


def test_ingredient_create_update_and_initial_movement(client, tokens, unique):
    manager = tokens["manager"]
    name = unique("Test Spice")
    created = client.post(
        "/api/inventory",
        headers=manager,
        json={"name": name, "unit": "kg", "current_stock": 3.5, "min_stock": 1, "cost_per_unit": 120},
    )
    assert created.status_code == 201, created.text
    ingredient = created.json()
    assert ingredient["current_stock"] == 3.5

    duplicate = client.post(
        "/api/inventory",
        headers=manager,
        json={"name": name, "unit": "kg"},
    )
    assert duplicate.status_code == 409

    updated = client.patch(
        f"/api/inventory/{ingredient['id']}", headers=manager, json={"min_stock": 2, "storage_location": "Dry Store"}
    )
    assert updated.status_code == 200
    assert updated.json()["min_stock"] == 2

    movements = client.get(
        "/api/inventory/movements", headers=manager, params={"ingredient_id": ingredient["id"]}
    ).json()
    assert len(movements) == 1
    assert movements[0]["movement_type"] == "initial"
    assert movements[0]["stock_after"] == 3.5


def test_stock_adjustments(client, tokens, unique):
    staff = tokens["staff"]
    ingredient = client.post(
        "/api/inventory",
        headers=tokens["manager"],
        json={"name": unique("Adjust Item"), "unit": "kg", "current_stock": 5, "cost_per_unit": 10},
    ).json()

    added = client.post(
        f"/api/inventory/{ingredient['id']}/adjust",
        headers=staff,
        json={"quantity": 2, "reason": "Delivery counted twice"},
    )
    assert added.status_code == 200, added.text
    assert added.json()["movement_type"] == "adjustment"
    assert added.json()["stock_after"] == 7

    wasted = client.post(
        f"/api/inventory/{ingredient['id']}/adjust",
        headers=staff,
        json={"quantity": -1.5, "reason": "Spoiled"},
    )
    assert wasted.status_code == 200
    assert wasted.json()["movement_type"] == "waste"
    assert wasted.json()["stock_after"] == 5.5

    zero = client.post(
        f"/api/inventory/{ingredient['id']}/adjust", headers=staff, json={"quantity": 0}
    )
    assert zero.status_code == 400

    overdrawn = client.post(
        f"/api/inventory/{ingredient['id']}/adjust", headers=staff, json={"quantity": -1000}
    )
    assert overdrawn.status_code == 400

    denied = client.post(
        f"/api/inventory/{ingredient['id']}/adjust",
        headers=tokens["customer"],
        json={"quantity": 1},
    )
    assert denied.status_code == 403


def test_movements_can_be_filtered(client, tokens):
    chicken = ingredient_by_name(client, tokens["staff"], "Chicken")
    rows = client.get(
        "/api/inventory/movements",
        headers=tokens["staff"],
        params={"ingredient_id": chicken["id"], "limit": 5},
    ).json()
    assert len(rows) <= 5
    assert all(row["ingredient_id"] == chicken["id"] for row in rows)
    waste = client.get(
        "/api/inventory/movements", headers=tokens["staff"], params={"movement_type": "waste", "limit": 20}
    ).json()
    assert all(row["movement_type"] == "waste" for row in waste)
