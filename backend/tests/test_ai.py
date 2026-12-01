"""AI assistant chat in clearly-labelled demo mode."""
from __future__ import annotations


def test_ai_status_reports_demo_mode(client, tokens):
    response = client.get("/api/ai/status", headers=tokens["manager"])
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "demo"
    assert body["provider"] == "demo"
    assert body["available_tools"]["customer"] > 0
    assert "demo" in body["note"].lower()


def test_manager_chat_uses_grounded_tools(client, tokens):
    response = client.post(
        "/api/ai/chat",
        headers=tokens["manager"],
        json={"message": "Which ingredients are low on stock right now?", "history": []},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "demo"
    assert body["reply"].strip()
    assert isinstance(body["tools_used"], list)


def test_customer_chat_answers_menu_questions(client, tokens):
    response = client.post(
        "/api/ai/chat",
        headers=tokens["customer"],
        json={"message": "What is available on the menu today?", "history": []},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "demo"
    assert body["reply"].strip()


def test_chat_validates_message(client, tokens):
    response = client.post("/api/ai/chat", headers=tokens["manager"], json={"message": ""})
    assert response.status_code == 422
