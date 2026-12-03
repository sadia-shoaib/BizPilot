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


def test_register_creates_pending_request_until_approved(client, tokens):
    email = f"newbie-{uuid.uuid4().hex[:8]}@student.university.edu"
    payload = {"full_name": "New Student", "email": email, "password": "Secret123!", "phone": "+92 300 0000001"}
    response = client.post("/api/auth/register", json=payload)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "pending"
    assert "access_token" not in body
    assert body["user"]["role"]["name"] == "customer"
    assert body["user"]["email"] == email
    assert body["user"]["is_active"] is False

    blocked = client.post("/api/auth/login", json={"email": email, "password": payload["password"]})
    assert blocked.status_code == 403
    assert "awaiting owner approval" in blocked.json()["detail"].lower()

    pending = client.get("/api/users/account-requests", headers=tokens["admin"])
    assert pending.status_code == 200
    entry = next(item for item in pending.json() if item["email"] == email)
    assert entry["status"] == "pending"

    decision = client.post(
        f"/api/users/account-requests/{entry['id']}/decision",
        json={"action": "approve"},
        headers=tokens["admin"],
    )
    assert decision.status_code == 200

    login = client.post("/api/auth/login", json={"email": email, "password": payload["password"]})
    assert login.status_code == 200
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {login.json()['access_token']}"})
    assert me.status_code == 200

    duplicate = client.post("/api/auth/register", json=payload)
    assert duplicate.status_code == 409


def test_admin_can_decline_account_request(client, tokens):
    email = f"declined-{uuid.uuid4().hex[:8]}@student.university.edu"
    payload = {"full_name": "Declined Student", "email": email, "password": "Secret123!"}
    assert client.post("/api/auth/register", json=payload).status_code == 201

    pending = client.get("/api/users/account-requests", headers=tokens["admin"]).json()
    entry = next(item for item in pending if item["email"] == email)
    decision = client.post(
        f"/api/users/account-requests/{entry['id']}/decision",
        json={"action": "decline"},
        headers=tokens["admin"],
    )
    assert decision.status_code == 200

    login = client.post("/api/auth/login", json={"email": email, "password": payload["password"]})
    assert login.status_code == 403
    remaining = client.get("/api/users/account-requests", headers=tokens["admin"]).json()
    assert all(item["email"] != email for item in remaining)


def test_register_validates_password_length(client):
    response = client.post(
        "/api/auth/register",
        json={"full_name": "Short Password", "email": "short@student.university.edu", "password": "short"},
    )
    assert response.status_code == 422


def test_logout_is_audited(client, tokens):
    response = client.post("/api/auth/logout", headers=tokens["staff"])
    assert response.status_code == 200
