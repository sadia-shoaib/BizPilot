"""Authorized tool registry: scopes, financial guards and no raw SQL."""
from __future__ import annotations

import pytest

from app.models.user import User
from app.tools.registry import TOOLS, ToolContext, ToolError, execute_tool, tools_for


def _context(db, channel, role="admin"):
    user = db.query(User).filter(User.email == "admin@bizpilot.app").first()
    return ToolContext(user=user, role=role, db=db, channel=channel)


def test_tool_registry_has_no_raw_sql():
    assert TOOLS
    assert "execute_sql" not in TOOLS
    assert "run_query" not in TOOLS
    for name in TOOLS:
        assert name.isidentifier()


def test_customer_channel_scopes():
    names = {tool.name for tool in tools_for("customer")}
    assert "get_menu" in names
    assert "check_availability" in names
    assert "place_order" in names
    assert "create_purchase_order" not in names
    assert "get_financials" not in names
    assert "get_sales_summary" not in names


def test_assistant_channel_includes_operational_tools():
    names = {tool.name for tool in tools_for("assistant")}
    assert {"get_inventory_status", "compare_suppliers", "create_purchase_order", "get_financials"} <= names
    assert "place_order" not in names


def test_execute_read_only_tool(db):
    ctx = _context(db, "assistant")
    result = execute_tool(db, "get_inventory_status", {}, ctx)
    assert result["items"]
    assert result["total_stock_value"] >= 0
    assert {"ingredient", "stock", "unit"} <= set(result["items"][0])


def test_customer_tool_guard_blocks_financial_tools(db):
    ctx = _context(db, "customer", role="customer")
    with pytest.raises(ToolError):
        execute_tool(db, "place_order", {"products": [{"product": "Tea", "quantity": 1}]}, ctx)
    with pytest.raises(ToolError):
        execute_tool(db, "create_purchase_order", {"items": []}, ctx)


def test_unknown_tool_is_rejected(db):
    ctx = _context(db, "assistant")
    with pytest.raises(ToolError):
        execute_tool(db, "drop_all_tables", {}, ctx)


def test_menu_tool_returns_live_availability(db):
    ctx = _context(db, "customer", role="customer")
    result = execute_tool(db, "get_menu", {}, ctx)
    assert result["count"] > 0
    row = result["menu"][0]
    assert {"product", "price", "available", "units_possible"} <= set(row)
