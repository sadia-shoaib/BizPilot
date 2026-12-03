"""Phase 3 Comprehensive Verification Test Suite.

Validates the full autonomy, intelligence, and collaborative workflows of:
1. Demand Intelligence Agent (DemandAgent)
2. Inventory Intelligence Agent (InventoryAgent)
3. Procurement Intelligence Agent (ProcurementAgent)
4. Customer Intelligence Agent (CustomerAgent)
5. Operations Manager Supervisory Architecture (OperationsAgent)
6. All 4 integrated operational workflows (Demand-to-Procurement, Food Waste, Order Fulfillment, Supplier Recovery).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
import pytest
from sqlalchemy.orm import Session

from app.agents.customer_agent import CustomerAgent
from app.agents.demand_agent import DemandAgent
from app.agents.inventory_agent import InventoryAgent
from app.agents.operations_agent import OperationsAgent
from app.agents.procurement_agent import ProcurementAgent
from app.agents.workflows import (
    SUPERVISORY_WORKFLOWS,
    WORKFLOWS,
    resume_workflow_after_approval,
    run_workflow,
)
from app.models.base import AgentName, OrderStatus, POStatus, WorkflowStatus
from app.models.catalog import Ingredient, Product, RecipeItem
from app.models.intelligence import AgentActivity, WorkflowExecution
from app.models.procurement import PurchaseOrder, Supplier, SupplierProduct
from app.models.sales import Order, OrderItem
from app.models.user import Role, User
from app.schemas.ai import AgentMessagePayload


# ---------------------------------------------------------------------------
# Requirement 1: Demand Pattern Analysis (Trends, Seasonality, Volatility)
# ---------------------------------------------------------------------------
def test_requirement_01_demand_pattern_analysis(db: Session):
    demand = DemandAgent(db)
    patterns = demand.analyze_demand_patterns(days=14)

    assert "total_volume" in patterns or "total_units" in patterns
    assert "average_daily_volume" in patterns
    assert "day_of_week_pattern" in patterns
    assert "growth_rate_pct" in patterns
    assert "volatility" in patterns or "volatility_index" in patterns
    assert "trend" in patterns or "trend_direction" in patterns

    assert patterns.get("total_volume", 0) >= 0 or patterns.get("total_units", 0) >= 0
    assert len(patterns["day_of_week_pattern"]) == 7
    assert patterns.get("volatility", patterns.get("volatility_index", 0.0)) >= 0.0


# ---------------------------------------------------------------------------
# Requirement 2: Demand Fluctuation & Anomaly Detection (Surges / Drops)
# ---------------------------------------------------------------------------
def test_requirement_02_demand_fluctuation_and_anomalies(db: Session):
    demand = DemandAgent(db)
    res = demand.forecast_with_intelligence(days_ahead=1)

    assert "fluctuations" in res
    assert isinstance(res["fluctuations"], list)

    # Validate schema of any detected fluctuations
    for fluc in res["fluctuations"]:
        assert "product_id" in fluc or "product" in fluc
        assert fluc["type"] in ("surge", "drop", "dip")
        assert fluc.get("ratio", 1.0) > 0
        assert "predicted" in fluc or "predicted_quantity" in fluc
        assert "baseline" in fluc or "baseline_average" in fluc


# ---------------------------------------------------------------------------
# Requirement 3: Demand Forecasting with Business Implication Explanations
# ---------------------------------------------------------------------------
def test_requirement_03_demand_forecast_with_business_implications(db: Session):
    demand = DemandAgent(db)
    res = demand.forecast_with_intelligence(days_ahead=2)

    assert "forecasts" in res
    assert "summary" in res
    assert "business_implications" in res
    assert "confidence" in res

    assert len(res["forecasts"]) > 0
    assert isinstance(res["summary"], str)
    assert len(res["summary"]) > 0
    assert isinstance(res["business_implications"], list)
    assert len(res["business_implications"]) >= 1
    assert 0.0 <= res["confidence"] <= 1.0


# ---------------------------------------------------------------------------
# Requirement 4: Data Uncertainty Handling and Dynamic Safety Buffers
# ---------------------------------------------------------------------------
def test_requirement_04_data_uncertainty_and_dynamic_safety_buffers(db: Session):
    demand = DemandAgent(db)
    res = demand.forecast_with_intelligence(days_ahead=1)

    reqs = res.get("ingredient_requirements", [])
    assert len(reqs) > 0

    for ing in reqs:
        assert "base_required" in ing
        assert "buffer_quantity" in ing
        assert "total_required" in ing

        assert ing["base_required"] >= 0
        assert ing["buffer_quantity"] >= 0
        expected_total = round(ing["base_required"] + ing["buffer_quantity"], 3)
        assert abs(ing["total_required"] - expected_total) < 0.01
        assert ing["buffer_quantity"] >= 0


# ---------------------------------------------------------------------------
# Requirement 5: BOM Explosion to Ingredient Requirements
# ---------------------------------------------------------------------------
def test_requirement_05_bom_explosion_to_ingredient_requirements(db: Session):
    demand = DemandAgent(db)
    products = db.query(Product).filter(Product.is_active == True).all()  # noqa: E712
    prods_with_recipes = [p for p in products if p.recipe_items]
    assert len(prods_with_recipes) >= 1

    test_forecasts = [{"product_id": prods_with_recipes[0].id, "predicted_quantity": 10.0}]
    exploded = demand.projected_requirements(test_forecasts)

    assert isinstance(exploded, dict)
    assert len(exploded) > 0
    for r in prods_with_recipes[0].recipe_items:
        assert r.ingredient_id in exploded
        assert exploded[r.ingredient_id] == round(10.0 * r.quantity, 3)


# ---------------------------------------------------------------------------
# Requirement 6: Multi-Tier Inventory Shortage Classification
# ---------------------------------------------------------------------------
def test_requirement_06_multi_tier_inventory_shortage_classification(db: Session):
    inv = InventoryAgent(db)
    ingredients = db.query(Ingredient).limit(4).all()
    assert len(ingredients) >= 3

    # Construct controlled test requirements:
    # 1. Critical shortage: requirement far exceeds available stock
    # 2. Safety breach: remaining stock dips below min_stock
    # 3. Healthy: ample stock remaining
    ing_critical = ingredients[0]
    ing_breach = ingredients[1]
    ing_healthy = ingredients[2]

    # Ensure healthy item has ample stock well above min_stock and buffer
    orig_healthy_stock = ing_healthy.current_stock
    ing_healthy.current_stock = max(ing_healthy.min_stock * 3.0, 100.0)
    db.commit()

    try:
        req_map = {
            ing_critical.id: ing_critical.current_stock + 100.0,
            ing_breach.id: max(ing_breach.current_stock - (ing_breach.min_stock / 2.0), 1.0),
            ing_healthy.id: 0.01,
        }

        classification = inv.classify_stock_shortages(req_map, lead_time_days=2)

        assert "actual_shortages" in classification
        assert "safety_breaches" in classification
        assert "upcoming_shortages" in classification
        assert "healthy_items" in classification

        crit_ids = [item["ingredient_id"] for item in classification["actual_shortages"]]
        assert ing_critical.id in crit_ids

        breach_ids = [item["ingredient_id"] for item in classification["safety_breaches"]]
        assert ing_breach.id in breach_ids

        healthy_ids = [item["ingredient_id"] for item in classification["healthy_items"]]
        assert ing_healthy.id in healthy_ids
    finally:
        ing_healthy.current_stock = orig_healthy_stock
        db.commit()


# ---------------------------------------------------------------------------
# Requirement 7: Dynamic Safety Stock Calculations
# ---------------------------------------------------------------------------
def test_requirement_07_dynamic_safety_stock_calculations(db: Session):
    inv = InventoryAgent(db)
    ing = db.query(Ingredient).first()
    assert ing is not None

    # Small demand: safety stock bounded by min_stock
    res_small = inv.classify_stock_shortages({ing.id: 1.0}, lead_time_days=1)
    item_small = (res_small["all_shortages"] + res_small["healthy_items"])[0]
    assert item_small["dynamic_safety_stock"] >= ing.min_stock

    # Heavy demand with extended lead time: dynamic safety stock expands
    res_large = inv.classify_stock_shortages({ing.id: 200.0}, lead_time_days=4)
    item_large = (res_large["all_shortages"] + res_large["healthy_items"])[0]
    assert item_large["dynamic_safety_stock"] > ing.min_stock


# ---------------------------------------------------------------------------
# Requirement 8: Food Waste Tracking & Value-at-Risk Calculation
# ---------------------------------------------------------------------------
def test_requirement_08_food_waste_tracking_and_value_at_risk(db: Session):
    inv = InventoryAgent(db)

    # Ensure at least one ingredient has an expiry date in the near future
    test_ing = db.query(Ingredient).first()
    assert test_ing is not None
    orig_expiry = test_ing.expiry_date
    test_ing.expiry_date = date.today() + timedelta(days=3)
    db.commit()

    try:
        waste_res = inv.analyze_food_waste_and_expiry(within_days=7)
        assert "expiring_ingredients" in waste_res
        assert "total_value_at_risk" in waste_res
        assert "promotional_candidates" in waste_res

        assert waste_res["total_value_at_risk"] >= 0.0
        expiring_ids = [item["ingredient_id"] for item in waste_res["expiring_ingredients"]]
        assert test_ing.id in expiring_ids

        for cand in waste_res["promotional_candidates"]:
            assert "product_id" in cand
            assert "product_name" in cand
            assert "special_price" in cand
            assert cand["special_price"] < cand["original_price"]
    finally:
        test_ing.expiry_date = orig_expiry
        db.commit()


# ---------------------------------------------------------------------------
# Requirement 9: Multi-Criteria Supplier Ranking (Cost, Lead Time, Rating)
# ---------------------------------------------------------------------------
def test_requirement_09_multi_criteria_supplier_ranking(db: Session):
    proc = ProcurementAgent(db)

    # Find ingredient supplied by multiple vendors
    ing = (
        db.query(Ingredient)
        .join(SupplierProduct, SupplierProduct.ingredient_id == Ingredient.id)
        .first()
    )
    assert ing is not None

    comp = proc.rank_suppliers_multi_criteria(ing.id, quantity=15.0)
    options = comp.get("options", [])
    assert len(options) >= 1

    for opt in options:
        assert "composite_score" in opt
        assert "trade_off_explanation" in opt
        assert 0.0 <= opt["composite_score"] <= 1.5

    # Check descending order by composite score
    scores = [opt["composite_score"] for opt in options]
    assert scores == sorted(scores, reverse=True)


# ---------------------------------------------------------------------------
# Requirement 10: Supplier Alternative Fallback Selection
# ---------------------------------------------------------------------------
def test_requirement_10_supplier_alternative_fallback_selection(db: Session):
    proc = ProcurementAgent(db)
    sp_counts = (
        db.query(Ingredient.id)
        .join(SupplierProduct, SupplierProduct.ingredient_id == Ingredient.id)
        .group_by(Ingredient.id)
        .all()
    )
    assert len(sp_counts) > 0
    ing_id = sp_counts[0][0]
    ingredient = db.get(Ingredient, ing_id)

    shortage = {
        "ingredient_id": ingredient.id,
        "ingredient": ingredient.name,
        "suggested_order_qty": 20.0,
    }

    # Evaluate normal sourcing vs alternative fallback
    comp = proc.rank_suppliers_multi_criteria(ingredient.id, quantity=20.0)
    if len(comp.get("options", [])) >= 2:
        top_supplier = comp["options"][0]["supplier_name"]
        alt_res = proc.source_shortages([shortage], prefer_alternative=True)
        assert len(alt_res["purchase_orders"]) >= 1
        assert len(alt_res["alternatives_considered"]) >= 1


# ---------------------------------------------------------------------------
# Requirement 11: Supplier Failure Recovery Workflow
# ---------------------------------------------------------------------------
def test_requirement_11_supplier_failure_recovery_workflow(db: Session):
    proc = ProcurementAgent(db)
    supplier = db.query(Supplier).first()
    assert supplier is not None

    sp = db.query(SupplierProduct).filter(SupplierProduct.supplier_id == supplier.id).first()
    assert sp is not None

    recovery = proc.handle_supplier_failure(
        failed_supplier_id=supplier.id,
        affected_ingredient_ids=[sp.ingredient_id],
    )

    assert "recovery_actions" in recovery
    assert "status" in recovery
    assert recovery["status"] in ("recovered", "failed")
    assert recovery["failed_supplier_name"] == supplier.name


# ---------------------------------------------------------------------------
# Requirement 12: Idempotent Purchase Order Drafting
# ---------------------------------------------------------------------------
def test_requirement_12_idempotent_purchase_order_drafting(db: Session):
    proc = ProcurementAgent(db)
    sp = db.query(SupplierProduct).first()
    assert sp is not None

    ingredient = db.get(Ingredient, sp.ingredient_id)
    shortage = {
        "ingredient_id": ingredient.id,
        "ingredient": ingredient.name,
        "suggested_order_qty": 15.0,
    }

    # Step 1: Draft initial PO
    res1 = proc.source_shortages([shortage])
    assert len(res1["purchase_orders"]) >= 1
    po1 = res1["purchase_orders"][0]
    assert po1["status"] == POStatus.PENDING_APPROVAL.value

    # Step 2: Immediate retry with same shortage should reuse open PO without duplicates
    res2 = proc.source_shortages([shortage])
    assert len(res2["purchase_orders"]) >= 1
    po2 = res2["purchase_orders"][0]
    assert po2["reused"] is True
    assert po2["po_number"] == po1["po_number"]


# ---------------------------------------------------------------------------
# Requirement 13: Customer Data Isolation (Zero Cost / Supplier Leakage)
# ---------------------------------------------------------------------------
def test_requirement_13_customer_data_isolation(db: Session):
    cust = CustomerAgent(db)

    sensitive_payload = {
        "product_name": "Chicken Roll",
        "price": 220.0,
        "cost_per_unit": 95.0,
        "wholesale_price": 80.0,
        "profit_margin": 0.55,
        "supplier_id": 4,
        "supplier_name": "Metro Cash & Carry",
        "value_at_risk": 500.0,
        "internal_notes": "Expiring batch - must clear stock immediately",
        "nested_details": {
            "unit_cost": 45.0,
            "display_description": "Delicious freshly cooked chicken roll",
            "supplier": "Secret Vendor",
        },
        "item_list": [
            {"name": "Tea", "cost_per_unit": 5.0, "safe_note": "Includes sugar & cardamom"}
        ],
    }

    sanitized = cust.sanitize_customer_payload(sensitive_payload)

    # Ensure sensitive operational & financial fields were recursively stripped
    for restricted in [
        "cost_per_unit",
        "wholesale_price",
        "profit_margin",
        "supplier_id",
        "supplier_name",
        "value_at_risk",
        "internal_notes",
        "unit_cost",
        "supplier",
    ]:
        assert restricted not in sanitized
        assert restricted not in sanitized["nested_details"]
        assert restricted not in sanitized["item_list"][0]

    # Safe fields must be retained
    assert sanitized["product_name"] == "Chicken Roll"
    assert sanitized["price"] == 220.0
    assert sanitized["nested_details"]["display_description"] == "Delicious freshly cooked chicken roll"
    assert sanitized["item_list"][0]["safe_note"] == "Includes sugar & cardamom"


# ---------------------------------------------------------------------------
# Requirement 14: Customer Natural Language Menu & Availability Queries
# ---------------------------------------------------------------------------
def test_requirement_14_customer_natural_language_queries(db: Session):
    cust = CustomerAgent(db)
    res = cust.handle(user=None, message="Do you have any fast food items available right now?")

    assert isinstance(res, dict)
    assert "reply" in res or "message" in res or "status" in res
    # Ensure no internal cost leakage in conversational reply
    reply_str = str(res)
    assert "cost_per_unit" not in reply_str
    assert "wholesale_price" not in reply_str


# ---------------------------------------------------------------------------
# Requirement 15: Customer Order Intake and Preparation ETA Estimation
# ---------------------------------------------------------------------------
def test_requirement_15_customer_order_intake_and_eta(db: Session):
    cust = CustomerAgent(db)
    prods = db.query(Product).filter(Product.is_active == True).limit(2).all()  # noqa: E712
    assert len(prods) >= 1

    eta_res = cust.estimate_order_delivery(prods)
    assert "prep_minutes" in eta_res
    assert "estimated_ready_time" in eta_res
    assert "queue_depth" in eta_res
    assert "display_eta" in eta_res
    assert eta_res["prep_minutes"] >= 5

    # Check availability execution
    avail_check = cust.execute_customer_task("check_availability", {"products": [prods[0].name]})
    assert "available" in avail_check
    assert isinstance(avail_check["available"], bool)


# ---------------------------------------------------------------------------
# Requirement 16: Waste-Mitigation Promotional Specials Campaign
# ---------------------------------------------------------------------------
def test_requirement_16_waste_mitigation_promotional_specials(db: Session):
    cust = CustomerAgent(db)
    product = db.query(Product).first()
    assert product is not None

    candidates = [
        {
            "product_id": product.id,
            "product_name": product.name,
            "original_price": product.price,
            "recommended_discount_pct": 20,
            "special_price": round(product.price * 0.80, 2),
            "expiring_ingredient": "Flour",
        }
    ]

    promos = cust.promote_waste_mitigation_specials(candidates)
    assert promos["status"] == "success"
    assert len(promos["specials"]) == 1

    special = promos["specials"][0]
    assert special["product_name"] == product.name
    assert special["badge"] == "Chef's Special"
    assert special["discount_percentage"] == 20
    assert "Flour" not in special["tagline"]  # Expiration reason not exposed to customer


# ---------------------------------------------------------------------------
# Requirement 17: End-to-End Execution of All 4 Workflows
# ---------------------------------------------------------------------------
def test_requirement_17_end_to_end_four_workflows(db: Session):
    admin = db.query(User).join(Role).filter(Role.name == "admin").first()
    if admin is None:
        admin = db.query(User).first()
    assert admin is not None

    # 1. Demand to Procurement
    exec1 = run_workflow(db, workflow="demand_to_procurement", user=admin)
    assert exec1.status in (WorkflowStatus.COMPLETED.value, WorkflowStatus.AWAITING_APPROVAL.value)

    # 2. Food Waste Prevention
    exec2 = run_workflow(db, workflow="waste_prevention", user=admin)
    assert exec2.status == WorkflowStatus.COMPLETED.value

    # 3. Customer Order Fulfillment
    exec3 = run_workflow(db, workflow="order_to_inventory", user=admin)
    assert exec3.status == WorkflowStatus.COMPLETED.value

    # 4. Supplier Failure Recovery Supervisory Workflow
    exec4 = run_workflow(
        db,
        workflow="supervisory",
        user=admin,
        goal="Emergency recovery from supplier failure and shortage replenishment",
    )
    assert exec4.status in (WorkflowStatus.COMPLETED.value, WorkflowStatus.AWAITING_APPROVAL.value)


# ---------------------------------------------------------------------------
# Requirement 18: Inter-Agent Structured Messaging and Handoff Integrity
# ---------------------------------------------------------------------------
def test_requirement_18_inter_agent_structured_messaging_integrity(db: Session):
    demand = DemandAgent(db)
    inv = InventoryAgent(db)

    execution = WorkflowExecution(
        workflow_name="supervisory",
        trigger="test",
        status=WorkflowStatus.RUNNING.value,
        started_at=datetime.utcnow(),
    )
    db.add(execution)
    db.commit()
    db.refresh(execution)
    wid = execution.id

    # Demand -> Inventory handoff
    fc_res = demand.forecast_with_intelligence(days_ahead=1, workflow_id=wid)
    msg1 = demand.prepare_inventory_handoff(fc_res, workflow_id=wid)

    assert isinstance(msg1, AgentMessagePayload)
    assert msg1.sender == AgentName.DEMAND.value
    assert msg1.recipient == AgentName.INVENTORY.value
    assert msg1.message_type == "task_delegation"
    assert msg1.execution_status == "success"
    assert msg1.workflow_id == wid

    # Inventory -> Procurement handoff
    shortages = [{"ingredient_id": 1, "ingredient": "Flour", "shortfall": 10.0, "suggested_order_qty": 20.0}]
    msg2 = inv.prepare_procurement_handoff(shortages, workflow_id=wid)

    assert isinstance(msg2, AgentMessagePayload)
    assert msg2.sender == AgentName.INVENTORY.value
    assert msg2.recipient == AgentName.PROCUREMENT.value
    assert msg2.message_type == "task_delegation"
    assert msg2.workflow_id == wid

    # Inventory -> Customer waste-mitigation handoff
    waste_data = {"promotional_candidates": [{"product_name": "Chicken Roll"}]}
    msg3 = inv.prepare_waste_mitigation_handoff(waste_data, workflow_id=wid)

    assert isinstance(msg3, AgentMessagePayload)
    assert msg3.sender == AgentName.INVENTORY.value
    assert msg3.recipient == AgentName.CUSTOMER.value
    assert msg3.message_type == "task_delegation"
    assert msg3.workflow_id == wid

    # Verify activity logging occurred for structured handoffs
    acts = db.query(AgentActivity).filter(AgentActivity.workflow_id == wid).all()
    assert len(acts) >= 3
