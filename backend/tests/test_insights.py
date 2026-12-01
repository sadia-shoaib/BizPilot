"""AI insights: recommendations, actions, forecasts and accuracy."""
from __future__ import annotations


def _open_recommendations(client, tokens):
    return client.get(
        "/api/insights/recommendations", headers=tokens["manager"], params={"status": "open"}
    ).json()


def test_recommendation_triage(client, tokens):
    manager = tokens["manager"]
    open_recs = _open_recommendations(client, tokens)
    if not open_recs:
        client.post("/api/insights/refresh", headers=manager)
        open_recs = _open_recommendations(client, tokens)
    assert open_recs, "seeded dataset should contain open recommendations"

    first = open_recs[0]
    assert {"problem", "reasoning", "suggested_action", "expected_impact", "confidence"} <= set(first)

    accepted = client.post(
        f"/api/insights/recommendations/{first['id']}/action",
        headers=manager,
        json={"action": "accept", "comment": "Agreed, do it"},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "accepted"

    accepted_rows = client.get(
        "/api/insights/recommendations", headers=manager, params={"status": "accepted"}
    ).json()
    assert first["id"] in [row["id"] for row in accepted_rows]

    invalid = client.post(
        f"/api/insights/recommendations/{first['id']}/action",
        headers=manager,
        json={"action": "obliterate"},
    )
    assert invalid.status_code == 422


def test_only_managers_can_triage(client, tokens):
    open_recs = _open_recommendations(client, tokens)
    assert open_recs
    response = client.post(
        f"/api/insights/recommendations/{open_recs[-1]['id']}/action",
        headers=tokens["staff"],
        json={"action": "defer"},
    )
    assert response.status_code == 403


def test_forecasts_and_accuracy(client, tokens):
    forecasts = client.get(
        "/api/insights/forecasts", headers=tokens["manager"], params={"days_ahead": 1}
    )
    assert forecasts.status_code == 200
    rows = forecasts.json()
    assert rows
    for row in rows:
        assert row["predicted_quantity"] >= 0
        assert row["lower_bound"] <= row["upper_bound"]
        assert 0 <= row["confidence"] <= 1

    accuracy = client.get("/api/insights/accuracy", headers=tokens["manager"], params={"days": 14})
    assert accuracy.status_code == 200
    body = accuracy.json()
    assert {"days", "samples", "mae", "mape", "series"} <= set(body)
    assert body["samples"] >= 0


def test_insight_refresh(client, tokens):
    manager = tokens["manager"]
    response = client.post("/api/insights/refresh", headers=manager)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["forecasts_generated"] > 0
    assert isinstance(body["recommendations"], list)

    denied = client.post("/api/insights/refresh", headers=tokens["staff"])
    assert denied.status_code == 403
