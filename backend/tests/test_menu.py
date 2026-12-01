"""Menu, category and product management."""
from __future__ import annotations


def test_public_menu_is_available_without_auth(client):
    response = client.get("/api/menu/public")
    assert response.status_code == 200
    body = response.json()
    assert body["business"]
    assert len(body["items"]) > 0
    assert {"name", "category", "price", "available"} <= set(body["items"][0])


def test_seeded_categories_and_products(client, tokens):
    categories = client.get("/api/menu/categories", headers=tokens["staff"])
    assert categories.status_code == 200
    assert len(categories.json()) >= 5
    products = client.get("/api/menu/products", headers=tokens["staff"]).json()
    assert len(products) >= 9
    assert any(p["recipe_items"] for p in products)


def test_category_lifecycle(client, tokens, unique):
    manager = tokens["manager"]
    name = unique("Category")
    created = client.post(
        "/api/menu/categories", headers=manager, json={"name": name, "icon": "sandwich"}
    )
    assert created.status_code == 201, created.text
    category = created.json()
    assert category["slug"] == name.lower().replace(" ", "-")

    duplicate = client.post("/api/menu/categories", headers=manager, json={"name": name})
    assert duplicate.status_code == 409

    empty_name = unique("Cat2")
    empty = client.post("/api/menu/categories", headers=manager, json={"name": empty_name}).json()
    deleted = client.delete(f"/api/menu/categories/{empty['id']}", headers=tokens["admin"])
    assert deleted.status_code == 200


def test_category_with_products_cannot_be_deleted(client, tokens, unique):
    manager = tokens["manager"]
    category = client.post(
        "/api/menu/categories", headers=manager, json={"name": unique("BusyCategory")}
    ).json()
    product = client.post(
        "/api/menu/products",
        headers=manager,
        json={"name": unique("BusyProduct"), "price": 99, "category_id": category["id"]},
    )
    assert product.status_code == 201
    response = client.delete(f"/api/menu/categories/{category['id']}", headers=tokens["admin"])
    assert response.status_code == 409


def test_product_create_update_and_deactivate(client, tokens, unique):
    manager = tokens["manager"]
    name = unique("Test Dish")
    created = client.post(
        "/api/menu/products",
        headers=manager,
        json={"name": name, "price": 250, "cost_price": 100, "prep_minutes": 7},
    )
    assert created.status_code == 201, created.text
    product = created.json()
    assert product["price"] == 250
    assert product["is_active"] is True

    fetched = client.get(f"/api/menu/products/{product['id']}", headers=tokens["staff"])
    assert fetched.status_code == 200
    assert fetched.json()["name"] == name

    updated = client.patch(
        f"/api/menu/products/{product['id']}", headers=manager, json={"price": 275}
    )
    assert updated.status_code == 200
    assert updated.json()["price"] == 275

    search = client.get("/api/menu/products", headers=tokens["staff"], params={"search": name})
    assert [p["id"] for p in search.json()] == [product["id"]]

    removed = client.delete(f"/api/menu/products/{product['id']}", headers=manager)
    assert removed.status_code == 200
    active = client.get("/api/menu/products", headers=tokens["staff"]).json()
    assert product["id"] not in [p["id"] for p in active]

    inactive = client.get(
        "/api/menu/products", headers=tokens["staff"], params={"include_inactive": True}
    ).json()
    assert product["id"] in [p["id"] for p in inactive]


def test_product_image_upload(client, tokens, unique, monkeypatch, tmp_path):
    from app.config import settings

    monkeypatch.setattr(settings, "frontend_dir", str(tmp_path))
    manager = tokens["manager"]
    product = client.post(
        "/api/menu/products", headers=manager, json={"name": unique("Photo Dish"), "price": 150}
    ).json()

    bad = client.post(
        f"/api/menu/products/{product['id']}/image",
        headers=manager,
        files={"file": ("notes.txt", b"not an image", "text/plain")},
    )
    assert bad.status_code == 400

    png = b"\x89PNG\r\n\x1a\n" + b"0" * 48
    upload = client.post(
        f"/api/menu/products/{product['id']}/image",
        headers=manager,
        files={"file": ("dish.png", png, "image/png")},
    )
    assert upload.status_code == 200, upload.text
    url = upload.json()["detail"]
    assert url.startswith("/assets/uploads/")
    (tmp_path / "assets" / "uploads").exists()

    refreshed = client.get(f"/api/menu/products/{product['id']}", headers=manager).json()
    assert refreshed["image_url"] == url
