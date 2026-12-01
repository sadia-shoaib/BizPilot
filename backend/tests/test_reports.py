"""Reports catalogue, JSON previews and CSV / Excel / PDF exports."""
from __future__ import annotations

import pytest

REPORT_TYPES = ["sales", "financial", "inventory", "wastage", "procurement", "agents"]


def test_report_catalogue(client, tokens):
    response = client.get("/api/reports", headers=tokens["manager"])
    assert response.status_code == 200
    body = response.json()
    assert {item["type"] for item in body["report_types"]} == set(REPORT_TYPES)
    assert set(body["formats"]) == {"json", "csv", "xlsx", "pdf"}


@pytest.mark.parametrize("report_type", REPORT_TYPES)
def test_json_report_previews(client, tokens, report_type):
    response = client.get(f"/api/reports/{report_type}", headers=tokens["manager"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["type"] == report_type
    assert body["range"]["start"] and body["range"]["end"]
    assert "summary" in body


def test_unknown_report_type(client, tokens):
    assert client.get("/api/reports/astrology", headers=tokens["manager"]).status_code == 404


def test_csv_export(client, tokens):
    response = client.get("/api/reports/sales", headers=tokens["manager"], params={"format": "csv"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    assert "Order" in response.text


def test_xlsx_export(client, tokens):
    response = client.get("/api/reports/inventory", headers=tokens["manager"], params={"format": "xlsx"})
    assert response.status_code == 200
    assert response.content[:2] == b"PK"


def test_pdf_export(client, tokens):
    response = client.get("/api/reports/financial", headers=tokens["manager"], params={"format": "pdf"})
    assert response.status_code == 200
    assert response.content[:4] == b"%PDF"


def test_exports_are_restricted(client, tokens):
    response = client.get("/api/reports/sales", headers=tokens["staff"], params={"format": "csv"})
    assert response.status_code == 403
