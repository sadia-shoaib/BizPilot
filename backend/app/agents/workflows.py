"""Multi-agent workflow engine.

Uses LangGraph when installed (``StateGraph``), otherwise a small sequential engine
that executes the same node functions. Three end-to-end workflows are implemented;
every node performs real database work and is logged to the agent activity feed.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, TypedDict

from sqlalchemy.orm import Session

from app.agents.demand_agent import DemandAgent
from app.agents.inventory_agent import InventoryAgent
from app.agents.operations_agent import OperationsAgent
from app.agents.procurement_agent import ProcurementAgent
from app.models.base import OrderStatus, WorkflowStatus
from app.models.catalog import Product
from app.models.intelligence import WorkflowExecution
from app.models.user import User
from app.services import insights, orders as order_service
from app.services import finance as finance_service
from app.utils.common import money

logger = logging.getLogger("bizpilot.workflows")

try:  # LangGraph is optional at runtime but used when present.
    from langgraph.graph import END, StateGraph  # type: ignore

    LANGGRAPH_AVAILABLE = True
except Exception:  # pragma: no cover
    END = None
    StateGraph = None
    LANGGRAPH_AVAILABLE = False


class WorkflowError(RuntimeError):
    pass


class DemandProcurementState(TypedDict, total=False):
    workflow_id: int
    days_ahead: int
    product_ids: List[int]
    forecast: List[dict]
    requirements: List[dict]
    demand_summary: str
    shortages: List[dict]
    purchase_orders: List[dict]
    comparisons: List[dict]
    summary: str
    events: List[dict]
    stage: str


def _event(agent: str, message: str) -> dict:
    return {"agent": agent, "message": message, "at": datetime.utcnow().isoformat()}


def _create_execution(db: Session, workflow_name: str, trigger: str, user: Optional[User]) -> WorkflowExecution:
    execution = WorkflowExecution(
        workflow_name=workflow_name,
        trigger=trigger,
        status=WorkflowStatus.RUNNING.value,
        started_at=datetime.utcnow(),
        state={},
        created_by=user.id if user else None,
    )
    db.add(execution)
    db.flush()
    return execution


def _finish_execution(db: Session, execution: WorkflowExecution, state: dict, status: str, error: Optional[str] = None) -> None:
    execution.state = state
    execution.status = status
    execution.finished_at = datetime.utcnow()
    execution.error = error
    db.flush()


# ---------------------------------------------------------------------------
# Workflow 1: Demand -> Procurement
# ---------------------------------------------------------------------------
def _run_demand_to_procurement(
    db: Session, execution: WorkflowExecution, user: Optional[User], days_ahead: int, product_ids: Optional[List[int]]
) -> dict:
    wid = execution.id
    demand_agent = DemandAgent(db)
    inventory_agent = InventoryAgent(db)
    procurement_agent = ProcurementAgent(db)
    operations_agent = OperationsAgent(db)

    def demand_node(state: DemandProcurementState) -> dict:
        result = demand_agent.forecast(state.get("days_ahead", 1), state.get("product_ids"), workflow_id=wid)
        requirements = demand_agent.projected_requirements(result["forecasts"])
        return {
            "forecast": [
                {
                    "product_id": f["product_id"],
                    "product_name": f["product_name"],
                    "predicted_quantity": f["predicted_quantity"],
                    "confidence": f["confidence"],
                    "model_name": f["model_name"],
                }
                for f in result["forecasts"]
            ],
            "requirements": [
                {"ingredient_id": key, "required": value} for key, value in requirements.items()
            ],
            "demand_summary": result["summary"],
            "events": state.get("events", []) + [_event(demand_agent.name, result["summary"])],
        }

    def inventory_node(state: DemandProcurementState) -> dict:
        scan = inventory_agent.scan(workflow_id=wid)
        requirements = {r["ingredient_id"]: r["required"] for r in state.get("requirements", [])}
        shortages = inventory_agent.check_shortages(requirements, workflow_id=wid)
        return {
            "shortages": shortages,
            "events": state.get("events", [])
            + [
                _event(
                    inventory_agent.name,
                    f"Checked stock against forecast: {len(shortages)} shortage(s); "
                    f"stock value {scan['stock_value']:.0f}.",
                )
            ],
        }

    def procurement_node(state: DemandProcurementState) -> dict:
        result = procurement_agent.source_shortages(state.get("shortages", []), workflow_id=wid)
        return {
            "purchase_orders": result["purchase_orders"],
            "comparisons": [
                {
                    "ingredient": c["ingredient_name"],
                    "recommended_supplier_id": c["recommended_supplier_id"],
                    "reasoning": c["reasoning"],
                    "options": c["options"][:3],
                }
                for c in result["comparisons"]
            ],
            "events": state.get("events", [])
            + [
                _event(
                    procurement_agent.name,
                    f"Prepared {len(result['purchase_orders'])} purchase order(s) for owner approval.",
                )
            ],
        }

    def finalize_node(state: DemandProcurementState) -> dict:
        purchase_orders = state.get("purchase_orders", [])
        if purchase_orders:
            total = sum(po["total"] for po in purchase_orders)
            summary = (
                f"{state.get('demand_summary', '')} Forecast created shortages in "
                f"{len(state.get('shortages', []))} ingredient(s). The Procurement Agent prepared "
                f"{len(purchase_orders)} purchase order(s) worth {money(total):.0f}; owner approval is required."
            )
            stage = "awaiting_approval"
        else:
            summary = (
                f"{state.get('demand_summary', '')} Current inventory covers the forecast demand, "
                f"so no purchase order was raised."
            )
            stage = "no_action"
        operations_agent.log(
            summary,
            event_type="summary",
            detail={"stage": stage},
            workflow_id=wid,
        )
        insights.analyze_demand(db)
        insights.analyze_inventory(db)
        return {
            "summary": summary,
            "stage": stage,
            "events": state.get("events", []) + [_event(operations_agent.name, summary)],
        }

    def route_after_inventory(state: DemandProcurementState) -> str:
        return "procure" if state.get("shortages") else "skip"

    initial: DemandProcurementState = {
        "workflow_id": wid,
        "days_ahead": days_ahead,
        "product_ids": product_ids or [],
        "events": [_event(OperationsAgent.name, "Demand-to-procurement workflow started.")],
    }
    operations_agent.log(
        "Started demand-to-procurement workflow; delegating forecasting to the Demand Agent.",
        event_type="task_started",
        workflow_id=wid,
    )

    if LANGGRAPH_AVAILABLE:
        graph = StateGraph(DemandProcurementState)
        graph.add_node("demand", demand_node)
        graph.add_node("inventory", inventory_node)
        graph.add_node("procurement", procurement_node)
        graph.add_node("finalize", finalize_node)
        graph.set_entry_point("demand")
        graph.add_edge("demand", "inventory")
        graph.add_conditional_edges("inventory", route_after_inventory, {"procure": "procurement", "skip": "finalize"})
        graph.add_edge("procurement", "finalize")
        graph.add_edge("finalize", END)
        compiled = graph.compile()
        final_state = compiled.invoke(initial)
    else:
        final_state = dict(initial)
        final_state.update(demand_node(final_state))
        final_state.update(inventory_node(final_state))
        if route_after_inventory(final_state) == "procure":
            final_state.update(procurement_node(final_state))
        final_state.update(finalize_node(final_state))

    _finish_execution(
        db,
        execution,
        final_state,
        WorkflowStatus.AWAITING_APPROVAL.value
        if final_state.get("stage") == "awaiting_approval"
        else WorkflowStatus.COMPLETED.value,
    )
    return final_state


# ---------------------------------------------------------------------------
# Workflow 2: Food waste prevention
# ---------------------------------------------------------------------------
def _run_waste_prevention(db: Session, execution: WorkflowExecution, user: Optional[User]) -> dict:
    wid = execution.id
    demand_agent = DemandAgent(db)
    inventory_agent = InventoryAgent(db)
    operations_agent = OperationsAgent(db)

    operations_agent.log(
        "Started food-waste prevention workflow: analysing recent sales and prep quantities.",
        event_type="task_started",
        workflow_id=wid,
    )
    now = datetime.utcnow()
    units = finance_service.top_products(db, (now - timedelta(days=14)).date(), now.date(), limit=20)
    demand_agent.log(
        f"Reviewed 14 days of sales across {len(units)} products.",
        event_type="analysis",
        tool="get_product_sales",
        detail={"top_products": units[:5]},
        workflow_id=wid,
    )
    slow_recs = insights.analyze_slow_movers(db)
    for rec in slow_recs:
        demand_agent.log(
            f"Slow-moving item flagged: {rec.title}",
            event_type="recommendation",
            detail={"recommendation_id": rec.id},
            workflow_id=wid,
        )
    forecast = demand_agent.forecast(days_ahead=1, workflow_id=wid)
    expiry_recs = insights.analyze_expiry(db)
    waste_rec = insights.analyze_wastage(db)
    waste = finance_service.wastage_summary(db, date.today() - timedelta(days=7), date.today())
    inventory_agent.log(
        f"Monitored wastage over 7 days: {waste['value']:.0f} value, {waste['quantity']:g} units.",
        event_type="analysis",
        tool="get_wastage",
        detail=waste,
        workflow_id=wid,
    )
    recommendations = [r for r in (slow_recs + expiry_recs + ([waste_rec] if waste_rec else [])) if r]
    summary = (
        f"Waste prevention review complete. {len(slow_recs)} slow-moving item(s) flagged, "
        f"{len(expiry_recs)} expiry risk(s) and 7-day wastage of {waste['value']:.0f}. "
        f"Preparation guidance generated for {len(forecast['forecasts'])} menu items."
    )
    operations_agent.log(summary, event_type="summary", workflow_id=wid)
    state = {
        "workflow_id": wid,
        "stage": "completed",
        "top_products": units,
        "slow_movers": [
            {"title": r.title, "problem": r.problem, "recommendation_id": r.id} for r in slow_recs
        ],
        "forecast": [
            {"product": f["product_name"], "predicted": f["predicted_quantity"]} for f in forecast["forecasts"]
        ],
        "wastage": waste,
        "recommendation_ids": [r.id for r in recommendations],
        "summary": summary,
        "events": [_event(operations_agent.name, summary)],
    }
    _finish_execution(db, execution, state, WorkflowStatus.COMPLETED.value)
    return state


# ---------------------------------------------------------------------------
# Workflow 3: Customer order -> inventory update
# ---------------------------------------------------------------------------
def _run_order_to_inventory(
    db: Session, execution: WorkflowExecution, user: Optional[User], items: Optional[List[dict]]
) -> dict:
    wid = execution.id
    from app.agents.customer_agent import CustomerAgent
    from app.schemas.orders import OrderCreate, OrderItemIn

    customer_agent = CustomerAgent(db)
    inventory_agent = InventoryAgent(db)
    operations_agent = OperationsAgent(db)

    operations_agent.log(
        "Started customer-order-to-inventory workflow.",
        event_type="task_started",
        workflow_id=wid,
    )
    if not items:
        best = finance_service.top_products(db, date.today() - timedelta(days=7), date.today(), limit=1)
        if best:
            items = [{"product_id": best[0]["product_id"], "quantity": 2}]
        else:
            product = db.query(Product).filter(Product.is_active.is_(True)).first()
            if product is None:
                raise WorkflowError("No active products available for the order workflow")
            items = [{"product_id": product.id, "quantity": 1}]

    lines = [OrderItemIn(product_id=int(i["product_id"]), quantity=int(i.get("quantity", 1))) for i in items]
    customer_agent.log(
        "Validating order availability with the Inventory Agent.",
        event_type="analysis",
        tool="check_availability",
        workflow_id=wid,
    )
    payload = OrderCreate(
        items=lines,
        customer_name="Workflow demo customer",
        notes="Created by order-to-inventory workflow",
        payment_method="cash",
    )
    try:
        order = order_service.create_order(db, payload, user)
    except order_service.AvailabilityError as exc:
        customer_agent.log(
            f"Order rejected: {exc}",
            event_type="error",
            status="error",
            tool="check_availability",
            workflow_id=wid,
        )
        raise WorkflowError(str(exc))
    customer_agent.log(
        f"Order {order.order_number} created for {order.customer_name} ({order.total:.0f}).",
        event_type="action",
        tool="place_order",
        detail={"order_number": order.order_number},
        workflow_id=wid,
    )

    for status in (OrderStatus.CONFIRMED, OrderStatus.PREPARING, OrderStatus.READY, OrderStatus.COMPLETED):
        order_service.update_status(db, order, status.value, user)
        customer_agent.log(
            f"Order {order.order_number} moved to {status.value}.",
            event_type="status",
            workflow_id=wid,
        )
    low = inventory_agent.scan(workflow_id=wid)
    today = finance_service.financial_summary(db, date.today(), date.today())
    operations_agent.log(
        f"Order {order.order_number} completed: ingredients deducted and sales analytics updated. "
        f"Today's revenue is now {today['revenue']:.0f} across {today['orders']} order(s).",
        event_type="summary",
        detail={"order_number": order.order_number, "revenue_today": today["revenue"]},
        workflow_id=wid,
    )
    state = {
        "workflow_id": wid,
        "stage": "completed",
        "order_number": order.order_number,
        "order_total": order.total,
        "items": [
            {"product": i.product_name, "quantity": i.quantity, "line_total": i.line_total} for i in order.items
        ],
        "inventory_after": low,
        "today": today,
        "summary": f"Order {order.order_number} completed end-to-end with inventory deduction.",
        "events": [
            _event(operations_agent.name, f"Order {order.order_number} completed with inventory deduction.")
        ],
    }
    _finish_execution(db, execution, state, WorkflowStatus.COMPLETED.value)
    return state


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
WORKFLOWS = {
    "demand_to_procurement": "Forecast demand, detect shortages, compare suppliers and raise approval requests.",
    "waste_prevention": "Analyse sales, flag slow movers and expiry risks, and recommend prep adjustments.",
    "order_to_inventory": "Place a real order, complete it and deduct ingredients from inventory.",
}


def run_workflow(
    db: Session,
    workflow: str,
    user: Optional[User] = None,
    trigger: str = "manual",
    days_ahead: int = 1,
    product_ids: Optional[List[int]] = None,
    items: Optional[List[dict]] = None,
) -> WorkflowExecution:
    if workflow not in WORKFLOWS:
        raise WorkflowError(f"Unknown workflow '{workflow}'. Available: {', '.join(WORKFLOWS)}")
    execution = _create_execution(db, workflow, trigger, user)
    try:
        if workflow == "demand_to_procurement":
            _run_demand_to_procurement(db, execution, user, days_ahead, product_ids)
        elif workflow == "waste_prevention":
            _run_waste_prevention(db, execution, user)
        else:
            _run_order_to_inventory(db, execution, user, items)
        db.commit()
    except Exception as exc:
        db.rollback()
        failed = db.get(WorkflowExecution, execution.id)
        if failed is not None:
            failed.status = WorkflowStatus.FAILED.value
            failed.error = str(exc)[:900]
            failed.finished_at = datetime.utcnow()
            db.commit()
        logger.exception("Workflow %s failed", workflow)
        raise WorkflowError(str(exc))
    return db.get(WorkflowExecution, execution.id)


def sync_after_po_decision(db: Session, purchase_order, approved: bool) -> None:
    """Close any workflow that was waiting on this purchase order."""
    executions = (
        db.query(WorkflowExecution)
        .filter(WorkflowExecution.status == WorkflowStatus.AWAITING_APPROVAL.value)
        .order_by(WorkflowExecution.started_at.desc())
        .limit(25)
        .all()
    )
    for execution in executions:
        state = execution.state or {}
        po_numbers = {po.get("po_number") for po in state.get("purchase_orders", [])}
        if purchase_order.po_number not in po_numbers:
            continue
        state["stage"] = "approved" if approved else "rejected_by_owner"
        state["approval_result"] = approved
        execution.state = state
        execution.status = WorkflowStatus.COMPLETED.value
        execution.finished_at = datetime.utcnow()
        db.flush()
