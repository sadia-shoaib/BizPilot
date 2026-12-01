"""System endpoints: settings, notifications, users and reset gating."""
from __future__ import annotations


def test_settings_read_and_admin_update(client, tokens):
    read = client.get("/api/settings", headers=tokens["staff"])
    assert read.status_code == 200
    body = read.json()
    assert body["settings"]["business_name"]
    assert "currency" in body["editable_keys"]

    denied = client.put(
        "/api/settings", headers=tokens["manager"], json={"values": {"business_name": "Nope"}}
    )
    assert denied.status_code == 403

    updated = client.put(
        "/api/settings",
        headers=tokens["admin"],
        json={"values": {"business_name": "Campus Bites Canteen", "opening_hours": "08:00 - 20:00"}},
    )
    assert updated.status_code == 200
    assert updated.json()["settings"]["business_name"] == "Campus Bites Canteen"

    unknown = client.put(
        "/api/settings", headers=tokens["admin"], json={"values": {"evil_setting": "1"}}
    )
    assert unknown.status_code == 400


def test_system_info_reports_live_counts(client, tokens):
    response = client.get("/api/system/info", headers=tokens["manager"])
    assert response.status_code == 200
    body = response.json()
    assert body["demo_ai_mode"] is True
    assert body["counts"]["products"] > 0
    assert body["counts"]["ingredients"] > 0
    assert body["counts"]["agent_activities"] > 0


def test_notifications_flow(client, tokens):
    manager = tokens["manager"]
    listed = client.get("/api/notifications", headers=manager)
    assert listed.status_code == 200
    body = listed.json()
    assert body["unread"] > 0
    assert body["items"]

    first = body["items"][0]
    marked = client.post(f"/api/notifications/{first['id']}/read", headers=manager)
    assert marked.status_code == 200

    read_all = client.post("/api/notifications/read-all", headers=manager)
    assert read_all.status_code == 200
    after = client.get("/api/notifications", headers=manager, params={"unread_only": True}).json()
    assert after["unread"] == 0 and after["items"] == []


def test_user_administration(client, tokens, unique):
    admin, manager = tokens["admin"], tokens["manager"]
    email = f"employee-{unique('id')}@bizpilot.app"

    listed = client.get("/api/users", headers=manager)
    assert listed.status_code == 200
    assert len(listed.json()) >= 4

    denied = client.get("/api/users", headers=tokens["customer"])
    assert denied.status_code == 403

    created = client.post(
        "/api/users",
        headers=admin,
        json={"full_name": "Temp Employee", "email": email, "password": "TempPass123!", "role": "staff"},
    )
    assert created.status_code == 201, created.text
    user = created.json()
    assert user["role"]["name"] == "staff"

    duplicate = client.post(
        "/api/users",
        headers=admin,
        json={"full_name": "Temp Employee", "email": email, "password": "TempPass123!", "role": "staff"},
    )
    assert duplicate.status_code == 409

    bad_role = client.post(
        "/api/users",
        headers=admin,
        json={"full_name": "Bad Role", "email": f"bad-{unique('x')}@bizpilot.app", "password": "TempPass123!", "role": "wizard"},
    )
    assert bad_role.status_code == 400

    patched = client.patch(
        f"/api/users/{user['id']}", headers=admin, json={"full_name": "Promoted Worker", "role": "manager"}
    )
    assert patched.status_code == 200
    assert patched.json()["role"]["name"] == "manager"

    self_admin = client.get("/api/auth/me", headers=admin).json()
    self_deactivate = client.patch(
        f"/api/users/{self_admin['id']}", headers=admin, json={"is_active": False}
    )
    assert self_deactivate.status_code == 400

    deleted = client.delete(f"/api/users/{user['id']}", headers=admin)
    assert deleted.status_code == 200
    refreshed = next(u for u in client.get("/api/users", headers=admin).json() if u["id"] == user["id"])
    assert refreshed["is_active"] is False


def test_reset_demo_requires_owner_and_confirmation(client, tokens):
    denied = client.post(
        "/api/admin/reset-demo", headers=tokens["manager"], json={"confirm": True}
    )
    assert denied.status_code == 403

    unconfirmed = client.post(
        "/api/admin/reset-demo", headers=tokens["admin"], json={"confirm": False}
    )
    assert unconfirmed.status_code == 400

    staff_denied = client.post(
        "/api/admin/reset-demo", headers=tokens["staff"], json={"confirm": True}
    )
    assert staff_denied.status_code == 403
