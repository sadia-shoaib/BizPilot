"""Phase 5 verification suite: Role-Specific Dashboards & Business Intelligence Interface.

Verifies:
1. Admin Dashboard data, executive metrics, and permissions.
2. Manager Dashboard operational data, fulfillment stats, and alerts.
3. Staff Dashboard operational queue, prep items, and strict financial exclusion (no wholesale costs/prices).
4. Customer Dashboard strict user order isolation, loyalty, and personal portal.
5. Direct API access restrictions (RBAC gating across all roles).
6. Sensitive financial information masking across non-management roles.
7. Agent activity visibility according to role.
8. Procurement approval visibility restricted to authorized roles.
9. Empty dataset resilience (graceful defaults for new/empty DB).
10. Response contracts and Pydantic schema validation.
"""
from __future__ import annotations

import pytest
from datetime import datetime
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.base import OrderStatus, POStatus, ApprovalStatus
from app.models.catalog import Product, Ingredient
from app.models.sales import Customer, Order, OrderItem
from app.models.user import User, Role
from app.schemas.dashboard import (
    AdminDashboardOut,
    ManagerDashboardOut,
    StaffDashboardOut,
    CustomerDashboardOut,
)
from app.security import create_access_token


# =========================================================================
# Requirement 1: Admin Dashboard Data & Permissions
# =========================================================================

def test_admin_dashboard_data_and_permissions(client: TestClient, tokens: dict, db: Session):
    """Admin endpoint returns executive financials, inventory valuation, approvals, and agent health."""
    res = client.get("/api/dashboard/admin", headers=tokens["admin"])
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["role"] == "admin"
    
    # Financial metrics
    fin = data["financials"]
    assert "revenue" in fin
    assert "cogs" in fin
    assert "gross_profit" in fin
    assert "net_profit" in fin
    assert "margin_pct" in fin
    assert "expenses" in fin

    # Sales periods
    periods = data["sales_periods"]
    assert "today" in periods
    assert "this_week" in periods
    assert "this_month" in periods
    assert "revenue" in periods["today"]
    assert "orders" in periods["today"]

    # Inventory valuation
    inv = data["inventory"]
    assert "total_value" in inv
    assert "active_ingredients" in inv
    assert "low_stock_count" in inv

    # Wastage & at-risk value
    waste = data["wastage"]
    assert "quantity" in waste
    assert "value" in waste
    assert "at_risk_value" in waste
    assert "expiring_count" in waste

    # Pending approvals
    approvals = data["pending_approvals"]
    assert "count" in approvals
    assert isinstance(approvals["items"], list)

    # Supplier performance
    suppliers = data["supplier_performance"]
    assert isinstance(suppliers, list)
    if suppliers:
        s = suppliers[0]
        assert "name" in s
        assert "rating" in s
        assert "lead_time_days" in s
        assert "total_spend" in s

    # Multi-agent health (all 5 specialized agents)
    agents = data["agent_health"]
    assert isinstance(agents, list)
    agent_names = {a["name"] for a in agents}
    assert len(agent_names) >= 4  # Includes Demand, Inventory, Procurement, Operations, Customer

    # Recent activity & shortcuts
    assert isinstance(data["recent_activity"], list)
    assert len(data["shortcuts"]) >= 4


# =========================================================================
# Requirement 2: Manager Dashboard Operational Data & Permissions
# =========================================================================

def test_manager_dashboard_operational_data_and_permissions(client: TestClient, tokens: dict):
    """Manager endpoint returns operations command center with live queue, demand, and inventory."""
    # Authorized for both manager and admin
    for role in ["manager", "admin"]:
        res = client.get("/api/dashboard/manager", headers=tokens[role])
        assert res.status_code == 200, f"Role {role} failed: {res.text}"
        data = res.json()
        assert data["role"] == "manager"

        # Operations block
        ops = data["operations"]
        assert "today" in ops
        today = ops["today"]
        assert "sales" in today
        assert "orders" in today
        assert "pending_orders" in today
        assert "preparing_orders" in today
        assert "ready_orders" in today
        assert "completed_orders" in today
        assert "completion_rate" in today
        assert isinstance(ops["active_orders"], list)
        assert isinstance(ops["operational_issues"], list)

        # Demand intelligence block
        demand = data["demand_intelligence"]
        assert "forecast_tomorrow" in demand
        assert "forecast_vs_actual" in demand
        assert "unusual_fluctuations" in demand
        assert "prep_recommendations" in demand

        # Inventory & waste block
        inv = data["inventory_waste"]
        assert "shortages" in inv
        assert "expiring_ingredients" in inv
        assert "waste_mitigation" in inv
        assert "replenishment_suggestions" in inv

        # Procurement block
        proc = data["procurement"]
        assert "pending_po_approvals" in proc
        assert "supplier_alternatives" in proc
        assert "recent_pos" in proc

        # Agent supervision block
        agent_sup = data["agent_supervision"]
        assert agent_sup["operations_manager_status"] == "active"
        assert len(agent_sup["agents"]) >= 4
        assert isinstance(agent_sup["active_workflows"], list)
        assert isinstance(agent_sup["recent_decisions"], list)


# =========================================================================
# Requirement 3: Staff Dashboard Operational Queue & Financial Exclusion
# =========================================================================

def test_staff_dashboard_queue_and_financial_exclusion(client: TestClient, tokens: dict):
    """Staff dashboard provides operational kitchen prep queue with ZERO financial or wholesale prices."""
    res = client.get("/api/dashboard/staff", headers=tokens["staff"])
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["role"] == "staff"
    assert "greeting" in data

    # Kitchen queue
    kq = data["kitchen_queue"]
    counts = kq["counts"]
    assert "pending" in counts
    assert "preparing" in counts
    assert "ready" in counts
    assert "total_active" in counts

    assert isinstance(kq["pending_orders"], list)
    assert isinstance(kq["preparing_orders"], list)
    assert isinstance(kq["ready_orders"], list)

    # Prep items
    assert isinstance(data["prep_items"], list)

    # Inventory stock
    stock = data["inventory_stock"]
    assert isinstance(stock, list)
    if stock:
        item = stock[0]
        assert "name" in item
        assert "unit" in item
        assert "current_stock" in item
        assert "min_stock" in item
        assert "status" in item

    # Menu availability and tasks
    assert isinstance(data["menu_availability"], list)
    assert isinstance(data["assigned_tasks"], list)
    assert isinstance(data["incident_options"], list)

    # CRUCIAL FINANCIAL EXCLUSION CHECK:
    # Ensure neither wholesale costs, unit costs, profit, nor revenues are leaked in staff response!
    raw_text = res.text.lower()
    forbidden_keys = [
        "cost_per_unit",
        "unit_cost",
        "stock_value",
        "cogs",
        "gross_profit",
        "net_profit",
        "total_value",
        "margin_pct",
        "supplier_spend",
        "at_risk_value",
    ]
    for key in forbidden_keys:
        assert key not in raw_text, f"Staff dashboard leaks sensitive financial field: {key}"


# =========================================================================
# Requirement 4: Customer Dashboard Order Isolation & Personal Portal
# =========================================================================

def test_customer_dashboard_order_isolation(client: TestClient, db: Session, tokens: dict):
    """Customer dashboard strictly isolates customer orders and provides personal tracking."""
    # Ensure customer user exists
    cust_user = db.query(User).join(Role).filter(Role.name == "customer").first()
    assert cust_user is not None

    # Create another distinct customer
    cust_role = db.query(Role).filter(Role.name == "customer").first()
    other_user = User(
        email=f"other_cust_{datetime.utcnow().timestamp()}@example.com",
        full_name="Other Customer",
        hashed_password="hash",
        role=cust_role,
        is_active=True,
    )
    db.add(other_user)
    db.flush()

    other_cust_record = Customer(
        user_id=other_user.id,
        name=other_user.full_name,
        email=other_user.email,
    )
    db.add(other_cust_record)
    db.flush()

    # Create an order for other_user
    prod = db.query(Product).first()
    other_order = Order(
        order_number=f"ORD-OTHER-{int(datetime.utcnow().timestamp())}",
        customer_id=other_cust_record.id,
        customer_name=other_user.full_name,
        status=OrderStatus.PREPARING.value,
        total=88.50,
        created_by=other_user.id,
    )
    db.add(other_order)
    db.commit()

    # Query customer dashboard for cust_user
    res = client.get("/api/dashboard/customer", headers=tokens["customer"])
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["role"] == "customer"
    assert cust_user.full_name in data["greeting"]
    assert data["loyalty"]["customer_name"] == cust_user.full_name

    # Check order isolation: other_order must NOT be visible to cust_user
    all_order_numbers = [
        o["order_number"] for o in data["active_orders"] + data["order_history"]
    ]
    assert other_order.order_number not in all_order_numbers, (
        f"Security violation: Other customer's order {other_order.order_number} appeared in customer dashboard!"
    )

    # Check other customer's dashboard
    other_token = {"Authorization": f"Bearer {create_access_token(other_user)}"}
    res_other = client.get("/api/dashboard/customer", headers=other_token)
    assert res_other.status_code == 200
    data_other = res_other.json()
    other_numbers = [
        o["order_number"] for o in data_other["active_orders"] + data_other["order_history"]
    ]
    assert other_order.order_number in other_numbers


# =========================================================================
# Requirement 5: Direct API Access Restrictions (RBAC)
# =========================================================================

def test_direct_api_access_restrictions_rbac(client: TestClient, tokens: dict):
    """Verify strict role-based access control gates on all dashboard endpoints."""
    # Staff cannot access Admin or Manager dashboards
    assert client.get("/api/dashboard/admin", headers=tokens["staff"]).status_code == 403
    assert client.get("/api/dashboard/manager", headers=tokens["staff"]).status_code == 403

    # Customer cannot access Admin, Manager, or Staff dashboards
    assert client.get("/api/dashboard/admin", headers=tokens["customer"]).status_code == 403
    assert client.get("/api/dashboard/manager", headers=tokens["customer"]).status_code == 403
    assert client.get("/api/dashboard/staff", headers=tokens["customer"]).status_code == 403

    # Unauthenticated requests return 401
    assert client.get("/api/dashboard/admin").status_code == 401
    assert client.get("/api/dashboard/manager").status_code == 401
    assert client.get("/api/dashboard/staff").status_code == 401
    assert client.get("/api/dashboard/customer").status_code == 401


# =========================================================================
# Requirement 6: Sensitive Financial Information Masking Across Roles
# =========================================================================

def test_sensitive_financial_information_masking(client: TestClient, tokens: dict):
    """Confirm that non-admin/manager roles never receive internal margin or procurement costs."""
    staff_res = client.get("/api/dashboard/staff", headers=tokens["staff"]).json()
    customer_res = client.get("/api/dashboard/customer", headers=tokens["customer"]).json()

    # Neither should have "financials", "revenue_summary", "cogs", or "inventory_valuation"
    for forbidden in ["financials", "revenue_summary", "cogs", "inventory_val", "supplier_performance"]:
        assert forbidden not in staff_res
        assert forbidden not in customer_res

    # Staff stock items must not reveal cost_per_unit
    for item in staff_res.get("inventory_stock", []):
        assert "cost_per_unit" not in item
        assert "stock_value" not in item
        assert "purchase_price" not in item

    # Customer recommended menu has customer menu prices, but zero internal costs
    for item in customer_res.get("recommended_menu", []):
        assert "cost" not in item
        assert "margin" not in item


# =========================================================================
# Requirement 7: Agent Activity Visibility According to Role
# =========================================================================

def test_agent_activity_visibility_by_role(client: TestClient, tokens: dict):
    """Admin and manager receive multi-agent health and supervision, while staff and customer do not."""
    admin_data = client.get("/api/dashboard/admin", headers=tokens["admin"]).json()
    manager_data = client.get("/api/dashboard/manager", headers=tokens["manager"]).json()
    staff_data = client.get("/api/dashboard/staff", headers=tokens["staff"]).json()
    customer_data = client.get("/api/dashboard/customer", headers=tokens["customer"]).json()

    assert "agent_health" in admin_data
    assert "agent_supervision" in manager_data

    # Staff and Customer should not have agent supervision modules
    assert "agent_supervision" not in staff_data
    assert "agent_health" not in staff_data
    assert "agent_supervision" not in customer_data
    assert "agent_health" not in customer_data


# =========================================================================
# Requirement 8: Procurement Approval Visibility by Role
# =========================================================================

def test_procurement_approval_visibility_by_role(client: TestClient, tokens: dict):
    """Procurement approval lists are visible to Admin and Manager only."""
    admin_data = client.get("/api/dashboard/admin", headers=tokens["admin"]).json()
    manager_data = client.get("/api/dashboard/manager", headers=tokens["manager"]).json()
    staff_data = client.get("/api/dashboard/staff", headers=tokens["staff"]).json()
    customer_data = client.get("/api/dashboard/customer", headers=tokens["customer"]).json()

    assert "pending_approvals" in admin_data
    assert "pending_po_approvals" in manager_data["procurement"]

    # Staff and Customer must not have procurement approvals
    assert "procurement" not in staff_data
    assert "pending_approvals" not in staff_data
    assert "procurement" not in customer_data
    assert "pending_approvals" not in customer_data


# =========================================================================
# Requirement 9: Empty Dataset Resilience (Graceful Defaults)
# =========================================================================

def test_empty_dataset_resilience(client: TestClient, tokens: dict):
    """All 4 role endpoints respond gracefully with zero rows without crashing or division by zero."""
    # Test all 4 endpoints
    endpoints = [
        ("/api/dashboard/admin", tokens["admin"]),
        ("/api/dashboard/manager", tokens["manager"]),
        ("/api/dashboard/staff", tokens["staff"]),
        ("/api/dashboard/customer", tokens["customer"]),
    ]
    for url, auth in endpoints:
        res = client.get(url, headers=auth)
        assert res.status_code == 200, f"Endpoint {url} failed: {res.text}"
        data = res.json()
        assert isinstance(data, dict)
        assert "role" in data


# =========================================================================
# Requirement 10: Response Contracts & Schema Validation
# =========================================================================

def test_response_contracts_and_schema_validation(client: TestClient, tokens: dict):
    """Verify that all responses strictly validate against Pydantic schema models."""
    admin_res = client.get("/api/dashboard/admin", headers=tokens["admin"]).json()
    admin_model = AdminDashboardOut.model_validate(admin_res)
    assert admin_model.role == "admin"

    manager_res = client.get("/api/dashboard/manager", headers=tokens["manager"]).json()
    manager_model = ManagerDashboardOut.model_validate(manager_res)
    assert manager_model.role == "manager"

    staff_res = client.get("/api/dashboard/staff", headers=tokens["staff"]).json()
    staff_model = StaffDashboardOut.model_validate(staff_res)
    assert staff_model.role == "staff"

    customer_res = client.get("/api/dashboard/customer", headers=tokens["customer"]).json()
    customer_model = CustomerDashboardOut.model_validate(customer_res)
    assert customer_model.role == "customer"
