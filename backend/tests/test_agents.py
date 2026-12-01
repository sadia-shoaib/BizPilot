"""Agent Activity Center and end-to-end workflow execution."""
from __future__ import annotations

AGENT_NAMES = {
    "Demand Intelligence Agent",
    "Inventory Intelligence Agent",
    "Procurement Agent",
    "Customer Service Agent",
    "Operations Manager Agent",
}


def test_agent_directory(client, tokens):
    response = client.get("/api/agents", headers=tokens["manager"])
    assert response.status_code == 200
    body = response.json()
    agents = body["agents"]
    assert {agent["name"] for agent in agents} == AGENT_NAMES
    for agent in agents:
        assert agent["status"] in {"online", "working"}
        assert agent["purpose"]
        assert agent["tools"]


def test_activity_feed_and_filters(client, tokens):
    response = client.get("/api/agents/activity", headers=tokens["manager"], params={"limit": 15})
    assert response.status_code == 200
    events = response.json()
    assert events
    for event in events:
        assert event["agent"] and event["message"] and event["created_at"]

    filtered = client.get(
        "/api/agents/activity",
        headers=tokens["manager"],
        params={"agent": "Procurement Agent", "limit": 50},
    ).json()
    assert filtered
    assert all(event["agent"] == "Procurement Agent" for event in filtered)


def test_workflow_catalogue(client, tokens):
    response = client.get("/api/agents/workflows", headers=tokens["manager"])
    assert response.status_code == 200
    body = response.json()
    assert set(body["definitions"]) == {
        "demand_to_procurement",
        "waste_prevention",
        "order_to_inventory",
    }
    assert isinstance(body["executions"], list)


def test_workflow_run_requires_management(client, tokens):
    response = client.post(
        "/api/agents/run", headers=tokens["staff"], json={"workflow": "waste_prevention"}
    )
    assert response.status_code == 403


def test_unknown_workflow_is_rejected(client, tokens):
    response = client.post(
        "/api/agents/run", headers=tokens["manager"], json={"workflow": "sky_netting"}
    )
    assert response.status_code == 400


def test_demand_to_procurement_workflow(client, tokens):
    response = client.post(
        "/api/agents/run",
        headers=tokens["manager"],
        json={"workflow": "demand_to_procurement", "days_ahead": 1},
    )
    assert response.status_code == 200, response.text
    execution = response.json()
    assert execution["workflow_name"] == "demand_to_procurement"
    assert execution["status"] in {"awaiting_approval", "completed"}
    assert execution["state"]["stage"] in {"awaiting_approval", "no_action"}
    assert execution["state"]["forecast"]

    detail = client.get(f"/api/agents/workflows/{execution['id']}", headers=tokens["manager"])
    assert detail.status_code == 200

    if execution["status"] == "awaiting_approval":
        assert execution["state"]["purchase_orders"]
        for po in execution["state"]["purchase_orders"]:
            assert po["status"] == "pending_approval"


def test_order_to_inventory_workflow(client, tokens):
    manager = tokens["manager"]
    products = client.get("/api/menu/products", headers=manager).json()
    tea = next(p for p in products if p["name"] == "Tea")

    response = client.post(
        "/api/agents/run",
        headers=manager,
        json={"workflow": "order_to_inventory", "items": [{"product_id": tea["id"], "quantity": 1}]},
    )
    assert response.status_code == 200, response.text
    execution = response.json()
    assert execution["status"] == "completed"
    order_number = execution["state"]["order_number"]
    assert order_number.startswith("ORD")

    found = client.get("/api/orders", headers=manager, params={"search": order_number}).json()
    assert found["total"] == 1
    assert found["items"][0]["status"] == "completed"


def test_daily_briefing(client, tokens):
    response = client.post("/api/agents/briefing", headers=tokens["admin"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["briefing"]
    assert {"low_stock", "expiring", "recommendations_created"} <= set(body)

    denied = client.post("/api/agents/briefing", headers=tokens["customer"])
    assert denied.status_code == 403
