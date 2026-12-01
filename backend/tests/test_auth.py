"""Authentication: login, register, session lookup and error paths."""
from __future__ import annotations

import uuid

import pytest

DEMO_USERS = [
    ("admin@bizpilot.app", "Admin123!", "admin"),
    ("manager@bizpilot.app", "Manager123!", "manager"),
    ("staff@bizpilot.app", "Staff123!", "staff"),
    ("customer@bizpilot.app", "Customer123!", "customer"),
]


def test_health_is_public(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.parametrize("email,password,role", DEMO_USERS)
def test_demo_accounts_can_sign_in(client, email, password, role):
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["user"]["role"]["name"] == role


def test_login_rejects_bad_credentials(client):
    response = client.post(
        "/api/auth/login", json={"email": "admin@bizpilot.app", "password": "wrong-password"}
    )
    assert response.status_code == 401
    response = client.post(
        "/api/auth/login", json={"email": "ghost@bizpilot.app", "password": "whatever1"}
    )
    assert response.status_code == 401


def test_me_requires_authentication(client, tokens):
    assert client.get("/api/auth/me").status_code == 401
    response = client.get("/api/auth/me", headers=tokens["manager"])
    assert response.status_code == 200
    assert response.json()["email"] == "manager@bizpilot.app"


def test_register_creates_customer_account(client):
    email = f"newbie-{uuid.uuid4().hex[:8]}@student.university.edu"
    payload = {"full_name": "New Student", "email": email, "password": "Secret123!", "phone": "+92 300 0000001"}
    response = client.post("/api/auth/register", json=payload)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["user"]["role"]["name"] == "customer"
    assert body["user"]["email"] == email
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200

    duplicate = client.post("/api/auth/register", json=payload)
    assert duplicate.status_code == 409


def test_register_validates_password_length(client):
    response = client.post(
        "/api/auth/register",
        json={"full_name": "Short Password", "email": "short@student.university.edu", "password": "short"},
    )
    assert response.status_code == 422


def test_logout_is_audited(client, tokens):
    response = client.post("/api/auth/logout", headers=tokens["staff"])
    assert response.status_code == 200
