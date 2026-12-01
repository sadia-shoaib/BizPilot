"""Small helpers shared by API tests."""
from __future__ import annotations


def products(client, headers):
    response = client.get("/api/menu/products", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def product_by_name(client, headers, name):
    return next(item for item in products(client, headers) if item["name"] == name)


def ingredients(client, headers):
    response = client.get("/api/inventory", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def ingredient_by_name(client, headers, name):
    return next(item for item in ingredients(client, headers) if item["name"] == name)


def suppliers(client, headers):
    response = client.get("/api/suppliers", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def supplier_by_name(client, headers, name):
    return next(item for item in suppliers(client, headers) if item["name"] == name)
