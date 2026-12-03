"""Authorized tool registry: scopes, financial guards and no raw SQL."""
from __future__ import annotations

import pytest

from app.models.user import User
from app.tools.registry import TOOLS, ToolContext, ToolError, execute_tool, tools_for


def _context(db, channel, role="admin", user=None):
    if user is None:
        user = db.query(User).filter(User.role_name == role).first()
    if user is None:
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


def test_tool_role_authorization_staff_vs_manager(db):
    staff_ctx = _context(db, "assistant", role="staff")
    with pytest.raises(ToolError, match="not permitted for role 'staff'"):
        execute_tool(db, "create_purchase_order", {"items": []}, staff_ctx)
    with pytest.raises(ToolError, match="not permitted for role 'staff'"):
        execute_tool(db, "get_financials", {}, staff_ctx)

    inv = execute_tool(db, "get_inventory_status", {}, staff_ctx)
    assert "items" in inv
    fc = execute_tool(db, "get_demand_forecast", {}, staff_ctx)
    assert "forecasts" in fc

    mgr_ctx = _context(db, "assistant", role="manager")
    fin = execute_tool(db, "get_financials", {}, mgr_ctx)
    assert "revenue" in fin


def test_tools_for_role_filtering():
    staff_tools = {t.name for t in tools_for("assistant", role="staff")}
    mgr_tools = {t.name for t in tools_for("assistant", role="manager")}

    assert "get_inventory_status" in staff_tools
    assert "get_demand_forecast" in staff_tools
    assert "compare_suppliers" in staff_tools
    assert "get_financials" not in staff_tools
    assert "create_purchase_order" not in staff_tools
    assert "get_sales_summary" not in staff_tools

    assert "get_financials" in mgr_tools
    assert "create_purchase_order" in mgr_tools
    assert "compare_suppliers" in mgr_tools


def test_customer_order_status_idor_protection(db):
    from app.models.sales import Order
    order = db.query(Order).first()
    assert order is not None

    cust_user = db.query(User).filter(User.email == "customer@bizpilot.app").first()
    assert cust_user is not None

    # This order does not belong to cust_user -> customer cannot see it
    cust_ctx = _context(db, "customer", role="customer", user=cust_user)
    with pytest.raises(ToolError, match="not found"):
        execute_tool(db, "get_order_status", {"order_number": order.order_number}, cust_ctx)

    # Admin/staff can look up any order
    admin_ctx = _context(db, "assistant", role="admin")
    found = execute_tool(db, "get_order_status", {"order_number": order.order_number}, admin_ctx)
    assert found["order_number"] == order.order_number

    # When order belongs to customer, customer can look it up
    order.created_by = cust_user.id
    db.commit()
    cust_found = execute_tool(db, "get_order_status", {"order_number": order.order_number}, cust_ctx)
    assert cust_found["order_number"] == order.order_number
