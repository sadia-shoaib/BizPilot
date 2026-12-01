"""Supplier directory, catalogues and weighted comparison."""
from __future__ import annotations

from .helpers import ingredient_by_name, supplier_by_name, suppliers


def test_seeded_supplier_directory(client, tokens):
    rows = suppliers(client, tokens["staff"])
    assert len(rows) >= 4
    assert all(row["products"] for row in rows)


def test_supplier_comparison_scores_and_ranks(client, tokens):
    chicken = ingredient_by_name(client, tokens["manager"], "Chicken")
    response = client.get(
        "/api/suppliers/compare",
        headers=tokens["manager"],
        params={"ingredient_id": chicken["id"], "quantity": 10},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["options"], "seeded suppliers should quote chicken"
    scores = [option["score"] for option in body["options"]]
    assert scores == sorted(scores, reverse=True)
    for option in body["options"]:
        assert {"supplier_id", "unit_price", "lead_time_days", "rating", "estimated_cost"} <= set(option)
    assert body["recommended_supplier_id"] == body["options"][0]["supplier_id"]
    assert body["reasoning"]


def test_supplier_crud_and_catalogue(client, tokens, unique):
    manager = tokens["manager"]
    name = unique("Supplier")
    created = client.post(
        "/api/suppliers",
        headers=manager,
        json={"name": name, "contact_name": "Test Contact", "lead_time_days": 2, "rating": 4.2},
    )
    assert created.status_code == 201, created.text
    supplier = created.json()

    duplicate = client.post("/api/suppliers", headers=manager, json={"name": name})
    assert duplicate.status_code == 409

    sugar = ingredient_by_name(client, manager, "Sugar")
    priced = client.post(
        f"/api/suppliers/{supplier['id']}/products",
        headers=manager,
        json={"ingredient_id": sugar["id"], "unit_price": 111, "min_order_quantity": 5},
    )
    assert priced.status_code == 201
    row = next(p for p in priced.json()["products"] if p["ingredient_id"] == sugar["id"])
    assert row["unit_price"] == 111

    compare = client.get(
        "/api/suppliers/compare",
        headers=tokens["staff"],
        params={"ingredient_id": sugar["id"], "quantity": 6},
    ).json()
    assert supplier["id"] in [option["supplier_id"] for option in compare["options"]]

    updated = client.patch(
        f"/api/suppliers/{supplier['id']}",
        headers=manager,
        json={"name": name, "contact_name": "Updated Contact", "lead_time_days": 1, "rating": 4.9},
    )
    assert updated.status_code == 200
    assert updated.json()["contact_name"] == "Updated Contact"

    removed_product = client.delete(
        f"/api/suppliers/{supplier['id']}/products/{row['id']}", headers=manager
    )
    assert removed_product.status_code == 200

    deactivated = client.delete(f"/api/suppliers/{supplier['id']}", headers=manager)
    assert deactivated.status_code == 200
    assert supplier["id"] not in [s["id"] for s in suppliers(client, manager)]
    with_inactive = client.get(
        "/api/suppliers", headers=manager, params={"include_inactive": True}
    ).json()
    assert supplier["id"] in [s["id"] for s in with_inactive]


def test_staff_cannot_manage_suppliers(client, tokens, unique):
    response = client.post(
        "/api/suppliers", headers=tokens["staff"], json={"name": unique("Nope")}
    )
    assert response.status_code == 403


def test_compare_rejects_unknown_ingredient(client, tokens):
    response = client.get(
        "/api/suppliers/compare",
        headers=tokens["manager"],
        params={"ingredient_id": 999999, "quantity": 1},
    )
    assert response.status_code == 404
