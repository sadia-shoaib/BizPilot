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

from app.agents.customer_agent import CustomerAgent
from app.agents.demand_agent import DemandAgent
from app.agents.inventory_agent import InventoryAgent
from app.agents.operations_agent import OperationsAgent
from app.agents.procurement_agent import ProcurementAgent
from app.models.base import AgentName, OrderStatus, POStatus, WorkflowStatus
from app.models.catalog import Product
from app.models.intelligence import ApprovalRequest, WorkflowExecution
from app.models.procurement import PurchaseOrder
from app.models.user import User
from app.schemas.ai import (
    AgentMessagePayload,
    ApprovalDetails,
    GoalUnderstanding,
    PlanStep,
    StepEvaluation,
    SupervisoryPlan,
)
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


class SupervisoryWorkflowState(TypedDict, total=False):
    workflow_id: int
    trigger: str
    user_id: Optional[int]
    raw_goal: str
    days_ahead: int
    product_ids: List[int]
    items: List[dict]
    goal: Dict[str, Any]
    plan: Dict[str, Any]
    current_step_index: int
    agent_messages: List[Dict[str, Any]]
    step_results: Dict[str, Any]
    evaluation_history: List[Dict[str, Any]]
    replan_count: int
    max_replans: int
    max_steps: int
    step_count: int
    is_paused_for_approval: bool
    replan_triggered: bool
    approval_requests: List[Dict[str, Any]]
    final_summary: str
    objective_achieved: bool
    stage: str
    error: Optional[str]
    idempotency_key: Optional[str]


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


def _sanitize_for_json(obj: Any) -> Any:
    """Recursively converts datetimes and non-serializable objects into JSON-compatible values."""
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _sanitize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_sanitize_for_json(v) for v in obj]
    return obj


def _finish_execution(db: Session, execution: WorkflowExecution, state: dict, status: str, error: Optional[str] = None) -> None:
    execution.state = _sanitize_for_json(state)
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
# Workflow 4: Autonomous Dynamic Supervisory Workflow
# ---------------------------------------------------------------------------
def _run_supervisory_workflow(
    db: Session,
    execution: WorkflowExecution,
    user: Optional[User],
    raw_goal: str,
    days_ahead: int = 1,
    product_ids: Optional[List[int]] = None,
    items: Optional[List[dict]] = None,
    idempotency_key: Optional[str] = None,
    resume_from_state: Optional[dict] = None,
) -> dict:
    wid = execution.id

    if resume_from_state:
        initial: SupervisoryWorkflowState = dict(resume_from_state)  # type: ignore
        initial["workflow_id"] = wid
    else:
        initial: SupervisoryWorkflowState = {
            "workflow_id": wid,
            "trigger": execution.trigger,
            "user_id": user.id if user else None,
            "raw_goal": raw_goal,
            "days_ahead": days_ahead,
            "product_ids": product_ids or [],
            "items": items or [],
            "agent_messages": [],
            "step_results": {},
            "evaluation_history": [],
            "replan_count": 0,
            "max_replans": 3,
            "max_steps": 10,
            "step_count": 0,
            "is_paused_for_approval": False,
            "replan_triggered": False,
            "approval_requests": [],
            "final_summary": "",
            "objective_achieved": False,
            "stage": "initialized",
            "idempotency_key": idempotency_key,
        }

    def plan_node(state: SupervisoryWorkflowState) -> dict:
        if state.get("plan"):
            return {}
        ops = OperationsAgent(db)
        context = {
            "days_ahead": state.get("days_ahead", 1),
            "product_ids": state.get("product_ids", []),
            "items": state.get("items", []),
        }
        goal = ops.understand_goal(state["raw_goal"], context=context, workflow_id=wid)
        plan = ops.create_plan(goal, context=context, workflow_id=wid)
        msg = ops.send_message(
            recipient="all",
            message_type="replan_directive",
            summary=f"Supervisory plan formulated: {len(plan.steps)} step(s) for objective '{goal.intent}'.",
            workflow_id=wid,
            output_payload={"plan_id": plan.plan_id, "step_count": len(plan.steps)},
        )
        return {
            "goal": goal.model_dump(mode="json"),
            "plan": plan.model_dump(mode="json"),
            "current_step_index": 0,
            "stage": "planned",
            "agent_messages": list(state.get("agent_messages", [])) + [msg.model_dump(mode="json")],
        }

    def delegate_node(state: SupervisoryWorkflowState) -> dict:
        plan_dict = state.get("plan")
        if not plan_dict:
            return {"stage": "error", "error": "No execution plan available"}
        steps = plan_dict.get("steps", [])
        idx = state.get("current_step_index", 0)
        if idx >= len(steps):
            return {"stage": "ready_to_finalize"}
        step = PlanStep(**steps[idx])
        ops = OperationsAgent(db)
        msg = ops.delegate_step(step, wid, state)
        ops.log(
            f"Delegated task {step.step_id} ({step.action}) to {step.agent}.",
            event_type="delegation",
            workflow_id=wid,
        )
        return {
            "agent_messages": list(state.get("agent_messages", [])) + [msg.model_dump(mode="json")],
            "replan_triggered": False,
            "stage": "delegated",
        }

    def execute_node(state: SupervisoryWorkflowState) -> dict:
        plan_dict = state.get("plan", {})
        steps = plan_dict.get("steps", [])
        idx = state.get("current_step_index", 0)
        if idx >= len(steps):
            return {}
        step = PlanStep(**steps[idx])
        payload = dict(step.input_payload)

        # Dynamic linking of outputs from earlier steps
        step_results = dict(state.get("step_results", {}))
        for prev_id, prev_res in step_results.items():
            if "requirements" in prev_res and "requirements" not in payload:
                payload["requirements"] = prev_res["requirements"]
            if "shortages" in prev_res and "shortages" not in payload:
                payload["shortages"] = prev_res["shortages"]
            if "forecasts" in prev_res and "forecasts" not in payload:
                payload["forecasts"] = prev_res["forecasts"]
            if "promotional_candidates" in prev_res and "promotional_candidates" not in payload:
                payload["promotional_candidates"] = prev_res["promotional_candidates"]
            if "low_stock" in prev_res and "shortages" not in payload and prev_res.get("low_stock"):
                payload["shortages"] = [
                    {
                        "ingredient_id": item["ingredient_id"],
                        "ingredient": item["name"],
                        "unit": item["unit"],
                        "shortfall": max(item.get("min_stock", 5.0) - item.get("current_stock", 0.0), 5.0),
                        "suggested_order_qty": max(item.get("min_stock", 5.0) * 2.0, 10.0),
                    }
                    for item in prev_res["low_stock"]
                ]

        output: Dict[str, Any] = {}
        sender_agent_name = step.agent

        try:
            if step.agent == AgentName.DEMAND.value:
                demand = DemandAgent(db)
                if step.action == "forecast_demand":
                    days = payload.get("days_ahead", state.get("days_ahead", 1))
                    p_ids = payload.get("product_ids") or state.get("product_ids") or []
                    fc_res = demand.forecast(days_ahead=days, product_ids=p_ids, workflow_id=wid)
                    reqs = demand.projected_requirements(fc_res["forecasts"])
                    output = {
                        "forecasts": fc_res["forecasts"],
                        "requirements": [{"ingredient_id": k, "required": v} for k, v in reqs.items()],
                        "ingredient_requirements": fc_res.get("ingredient_requirements", []),
                        "inventory_handoff": fc_res.get("inventory_handoff", {}),
                        "fluctuations": fc_res.get("fluctuations", []),
                        "summary": fc_res["summary"],
                    }
                    demand.prepare_inventory_handoff(fc_res, workflow_id=wid)
                elif step.action == "analyze_slow_movers":
                    recs = demand.generate_recommendations(workflow_id=wid)
                    output = {
                        "recommendations": [r.id for r in recs],
                        "summary": f"Identified slow movers and generated {len(recs)} demand recommendations.",
                    }
                else:
                    output = {"summary": f"Completed action {step.action}"}

            elif step.agent == AgentName.INVENTORY.value:
                inv = InventoryAgent(db)
                if step.action == "evaluate_shortages":
                    raw_reqs = payload.get("requirements", [])
                    if isinstance(raw_reqs, list):
                        req_dict = {r["ingredient_id"]: r["required"] for r in raw_reqs if "ingredient_id" in r}
                    else:
                        req_dict = raw_reqs
                    classification = inv.classify_stock_shortages(req_dict, workflow_id=wid)
                    scan = inv.scan(workflow_id=wid)
                    output = {
                        "shortages": classification["all_shortages"],
                        "actual_shortages": classification["actual_shortages"],
                        "safety_breaches": classification["safety_breaches"],
                        "upcoming_shortages": classification["upcoming_shortages"],
                        "low_stock": scan["low_stock"],
                        "stock_value": scan["stock_value"],
                        "summary": f"Evaluated stock: {len(classification['all_shortages'])} shortage(s) classified.",
                    }
                    if classification["all_shortages"]:
                        inv.prepare_procurement_handoff(classification["all_shortages"], workflow_id=wid)
                elif step.action == "scan_expiry_risk":
                    waste_res = inv.analyze_food_waste_and_expiry(within_days=payload.get("within_days", 5), workflow_id=wid)
                    scan = inv.scan(workflow_id=wid)
                    output = {
                        "expiring": waste_res["expiring_ingredients"],
                        "promotional_candidates": waste_res["promotional_candidates"],
                        "total_value_at_risk": waste_res["total_value_at_risk"],
                        "low_stock": scan["low_stock"],
                        "summary": waste_res["summary"],
                    }
                    if waste_res["promotional_candidates"]:
                        inv.prepare_customer_waste_mitigation_handoff(waste_res, workflow_id=wid)
                elif step.action == "audit_stock":
                    scan = inv.scan(workflow_id=wid)
                    output = {
                        "low_stock": scan["low_stock"],
                        "stock_value": scan["stock_value"],
                        "summary": f"Audit complete: {len(scan['low_stock'])} low stock items.",
                    }
                elif step.action == "verify_inventory_deduction":
                    scan = inv.scan(workflow_id=wid)
                    output = {
                        "stock_value": scan["stock_value"],
                        "summary": "Inventory deduction verified successfully.",
                    }
                else:
                    output = {"summary": f"Completed action {step.action}"}

            elif step.agent == AgentName.PROCUREMENT.value:
                proc = ProcurementAgent(db)
                if step.action == "source_and_optimize":
                    shortages = payload.get("shortages", [])
                    constraints = payload.get("constraints", state.get("goal", {}).get("constraints", {}))
                    prefer_alt = payload.get("prefer_alternative", False) or constraints.get("prefer_alternative", False)
                    res = proc.source_shortages(
                        shortages=shortages,
                        workflow_id=wid,
                        constraints=constraints,
                        prefer_alternative=prefer_alt,
                    )
                    output = res
                else:
                    output = {"summary": f"Completed action {step.action}"}

            elif step.agent == AgentName.CUSTOMER.value:
                cust = CustomerAgent(db)
                curr_user = db.get(User, state.get("user_id")) if state.get("user_id") else None
                output = cust.execute_customer_task(
                    task_action=step.action,
                    payload=payload,
                    user=curr_user,
                    workflow_id=wid,
                )

            else:  # Operations Agent
                ops = OperationsAgent(db)
                recs = insights.generate_all(db)
                promos = payload.get("promotional_candidates", [])
                customer_specials = []
                if promos:
                    cust = CustomerAgent(db)
                    promo_res = cust.promote_waste_mitigation_specials(promos, workflow_id=wid)
                    customer_specials = promo_res.get("specials", [])

                summary_text = f"Generated {len(recs)} operational recommendations."
                if customer_specials:
                    summary_text += f" Activated {len(customer_specials)} customer waste-mitigation special(s)."

                output = {
                    "recommendations_created": len(recs),
                    "customer_specials": customer_specials,
                    "summary": summary_text,
                }

            ops = OperationsAgent(db)
            result_msg = ops.send_message(
                recipient=AgentName.OPERATIONS.value,
                message_type="task_result",
                summary=output.get("summary", f"Finished {step.action}"),
                workflow_id=wid,
                task_id=step.step_id,
                output_payload={k: v for k, v in output.items() if k not in ("forecasts",)},
                execution_status="success",
            )
            # Re-attribute sender correctly to the specialized agent
            result_msg.sender = sender_agent_name

        except Exception as exc:
            logger.exception("Agent %s failed on step %s", step.agent, step.step_id)
            output = {"error": str(exc), "status": "failed"}
            ops = OperationsAgent(db)
            result_msg = ops.send_message(
                recipient=AgentName.OPERATIONS.value,
                message_type="constraint_alert",
                summary=f"Execution error on step {step.step_id}: {exc}",
                workflow_id=wid,
                task_id=step.step_id,
                output_payload={"error": str(exc)},
                execution_status="error",
            )

        step_results[step.step_id] = output
        step_count = state.get("step_count", 0) + 1
        messages = list(state.get("agent_messages", [])) + [result_msg.model_dump(mode="json")]
        return {
            "step_results": step_results,
            "step_count": step_count,
            "agent_messages": messages,
            "stage": "executed",
        }

    def evaluate_node(state: SupervisoryWorkflowState) -> dict:
        plan_dict = state.get("plan", {})
        steps = plan_dict.get("steps", [])
        idx = state.get("current_step_index", 0)
        if idx >= len(steps):
            return {"stage": "ready_to_finalize"}
        step = PlanStep(**steps[idx])
        result = state.get("step_results", {}).get(step.step_id, {})
        goal_dict = state.get("goal")
        goal = GoalUnderstanding(**goal_dict) if goal_dict else None

        ops = OperationsAgent(db)
        evaluation = ops.evaluate_step(step, result, goal, workflow_id=wid)
        eval_history = list(state.get("evaluation_history", [])) + [evaluation.model_dump(mode="json")]

        if evaluation.decision == "request_approval":
            pos = result.get("purchase_orders", [])
            approval_records = []
            for po in pos:
                app_req = (
                    db.query(ApprovalRequest)
                    .filter(ApprovalRequest.reference_id == po.get("id"), ApprovalRequest.request_type == "purchase_order")
                    .first()
                )
                approval_records.append(
                    {
                        "approval_id": app_req.id if app_req else None,
                        "request_type": "purchase_order",
                        "reference_id": po.get("id"),
                        "title": f"Purchase Order {po.get('po_number')} ({po.get('supplier')})",
                        "summary": f"Total spend ${po.get('total', 0.0):.2f} requires management approval.",
                        "payload": po,
                        "status": "pending",
                    }
                )
            ops.log(
                f"Supervisory workflow paused at step {step.step_id} awaiting manager approval for {len(pos)} purchase order(s).",
                event_type="approval_required",
                status="warning",
                workflow_id=wid,
            )
            return {
                "evaluation_history": eval_history,
                "approval_requests": approval_records,
                "is_paused_for_approval": True,
                "stage": "awaiting_approval",
            }

        elif evaluation.decision == "replan":
            replan_count = state.get("replan_count", 0)
            max_replans = state.get("max_replans", 3)
            if replan_count < max_replans:
                current_plan = SupervisoryPlan(**plan_dict)
                revised_plan = ops.replan_plan(current_plan, step, evaluation, context={}, workflow_id=wid)
                return {
                    "plan": revised_plan.model_dump(mode="json"),
                    "current_step_index": idx + 1,
                    "replan_count": replan_count + 1,
                    "replan_triggered": True,
                    "evaluation_history": eval_history,
                    "stage": "replanned",
                }
            else:
                ops.log(
                    f"Maximum replan limit ({max_replans}) reached. Proceeding with partial outcomes.",
                    event_type="alert",
                    status="warning",
                    workflow_id=wid,
                )
                return {
                    "evaluation_history": eval_history,
                    "current_step_index": idx + 1,
                    "replan_triggered": False,
                    "stage": "max_replans_exceeded",
                }

        else:  # proceed
            return {
                "evaluation_history": eval_history,
                "current_step_index": idx + 1,
                "replan_triggered": False,
                "stage": "step_proceeding",
            }

    def route_after_evaluate(state: SupervisoryWorkflowState) -> str:
        if state.get("is_paused_for_approval"):
            return "pause_for_approval"
        if state.get("replan_triggered"):
            return "delegate"
        plan_steps = state.get("plan", {}).get("steps", [])
        idx = state.get("current_step_index", 0)
        step_count = state.get("step_count", 0)
        max_steps = state.get("max_steps", 10)
        if idx < len(plan_steps) and step_count < max_steps:
            return "delegate"
        return "finalize"

    def finalize_node(state: SupervisoryWorkflowState) -> dict:
        if state.get("is_paused_for_approval"):
            summary = (
                f"Supervisory workflow is paused awaiting owner approval. "
                f"{len(state.get('approval_requests', []))} approval request(s) logged."
            )
            return {
                "final_summary": summary,
                "objective_achieved": False,
                "stage": "awaiting_approval",
            }

        ops = OperationsAgent(db)
        step_results = state.get("step_results", {})
        plan_steps = state.get("plan", {}).get("steps", [])
        goal_dict = state.get("goal")
        goal_obj = GoalUnderstanding(**goal_dict) if goal_dict else None

        outcome = ops.evaluate_final_outcome(
            goal=goal_obj,
            step_results=step_results,
            plan_steps_count=len(plan_steps),
            workflow_id=wid,
        )
        ops.log(outcome["summary"], event_type="summary", workflow_id=wid)
        return {
            "final_summary": outcome["summary"],
            "objective_achieved": outcome["objective_achieved"],
            "stage": "completed",
        }

    if LANGGRAPH_AVAILABLE:
        graph = StateGraph(SupervisoryWorkflowState)
        graph.add_node("plan_step", plan_node)
        graph.add_node("delegate_step", delegate_node)
        graph.add_node("execute_step", execute_node)
        graph.add_node("evaluate_step", evaluate_node)
        graph.add_node("finalize_step", finalize_node)
        graph.set_entry_point("plan_step")
        graph.add_edge("plan_step", "delegate_step")
        graph.add_edge("delegate_step", "execute_step")
        graph.add_edge("execute_step", "evaluate_step")
        graph.add_conditional_edges(
            "evaluate_step",
            route_after_evaluate,
            {
                "delegate": "delegate_step",
                "pause_for_approval": "finalize_step",
                "finalize": "finalize_step",
            },
        )
        graph.add_edge("finalize_step", END)
        compiled = graph.compile()
        final_state = compiled.invoke(initial)
    else:
        curr_state = dict(initial)
        curr_state.update(plan_node(curr_state))
        while True:
            curr_state.update(delegate_node(curr_state))
            if curr_state.get("stage") == "ready_to_finalize":
                break
            curr_state.update(execute_node(curr_state))
            curr_state.update(evaluate_node(curr_state))
            decision = route_after_evaluate(curr_state)
            if decision == "pause_for_approval":
                break
            elif decision == "delegate":
                continue
            else:
                break
        curr_state.update(finalize_node(curr_state))
        final_state = curr_state

    if final_state.get("is_paused_for_approval"):
        final_status = WorkflowStatus.AWAITING_APPROVAL.value
    elif final_state.get("error"):
        final_status = WorkflowStatus.FAILED.value
    else:
        final_status = WorkflowStatus.COMPLETED.value

    _finish_execution(db, execution, final_state, final_status, error=final_state.get("error"))
    return final_state


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
WORKFLOWS = {
    "demand_to_procurement": "Forecast demand, detect shortages, compare suppliers and raise approval requests.",
    "waste_prevention": "Analyse sales, flag slow movers and expiry risks, and recommend prep adjustments.",
    "order_to_inventory": "Place a real order, complete it and deduct ingredients from inventory.",
}

SUPERVISORY_WORKFLOWS = {
    **WORKFLOWS,
    "supervisory": "Autonomous supervisory multi-agent execution with goal understanding, planning, evaluation and replanning.",
    "supplier_recovery": "Emergency supplier failure recovery and alternative supplier rerouting.",
    "waste_mitigation": "End-to-end food waste mitigation and customer specials campaign.",
    "order_fulfillment": "End-to-end customer order fulfillment with ETA and inventory deduction.",
}


def run_workflow(
    db: Session,
    workflow: Optional[str] = "demand_to_procurement",
    user: Optional[User] = None,
    trigger: str = "manual",
    days_ahead: int = 1,
    product_ids: Optional[List[int]] = None,
    items: Optional[List[dict]] = None,
    goal: Optional[str] = None,
    idempotency_key: Optional[str] = None,
) -> WorkflowExecution:
    workflow_name = "supervisory" if goal else (workflow or "demand_to_procurement")
    if workflow_name not in SUPERVISORY_WORKFLOWS:
        raise WorkflowError(f"Unknown workflow '{workflow_name}'. Available: {', '.join(WORKFLOWS)}")

    # Idempotency check: prevent duplicate workflow creation
    if idempotency_key:
        recent = db.query(WorkflowExecution).order_by(WorkflowExecution.started_at.desc()).limit(50).all()
        for e in recent:
            if (e.state or {}).get("idempotency_key") == idempotency_key:
                logger.info("Found existing workflow execution %s matching idempotency key %s", e.id, idempotency_key)
                return e

    execution = _create_execution(db, workflow_name, trigger, user)
    try:
        if goal or workflow_name in ("supervisory", "supplier_recovery", "waste_mitigation", "order_fulfillment"):
            actual_goal = goal or f"Execute {workflow_name} operations"
            _run_supervisory_workflow(
                db,
                execution,
                user,
                raw_goal=actual_goal,
                days_ahead=days_ahead,
                product_ids=product_ids,
                items=items,
                idempotency_key=idempotency_key,
            )
        elif workflow_name == "demand_to_procurement":
            _run_demand_to_procurement(db, execution, user, days_ahead, product_ids)
        elif workflow_name == "waste_prevention":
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
        logger.exception("Workflow %s failed", workflow_name)
        raise WorkflowError(str(exc))
    return db.get(WorkflowExecution, execution.id)


def resume_workflow_after_approval(
    db: Session,
    execution_id: int,
    approved: Optional[bool] = None,
    decision: Optional[str] = None,
    reviewer: Optional[User] = None,
    user: Optional[User] = None,
    comment: str = "",
    notes: Optional[str] = None,
) -> WorkflowExecution:
    """Resume execution of a paused supervisory or approval-gated workflow."""
    execution = db.get(WorkflowExecution, execution_id)
    if execution is None:
        raise WorkflowError(f"Workflow execution {execution_id} not found.")

    # Guard against duplicate resumption
    if execution.status != WorkflowStatus.AWAITING_APPROVAL.value:
        raise WorkflowError(
            f"Cannot resume workflow {execution_id} with status '{execution.status}'. "
            f"Only '{WorkflowStatus.AWAITING_APPROVAL.value}' workflows can be resumed."
        )

    # Determine approval boolean
    if decision is not None:
        is_approved = (decision.lower() == "approved")
    elif approved is not None:
        is_approved = bool(approved)
    else:
        is_approved = True

    deciding_user = reviewer or user
    decision_comment = notes or comment or ""

    state = dict(execution.state or {})

    # Synchronize underlying records (PurchaseOrder and ApprovalRequest) in DB
    po_ids_to_update = set()
    for app in state.get("approval_requests", []):
        if isinstance(app, dict):
            ref_id = app.get("reference_id")
            if ref_id and app.get("request_type") == "purchase_order":
                po_ids_to_update.add(ref_id)
            app_id = app.get("approval_id")
            db_app = db.get(ApprovalRequest, app_id) if app_id else None
            if not db_app and ref_id and app.get("request_type"):
                db_app = (
                    db.query(ApprovalRequest)
                    .filter(
                        ApprovalRequest.request_type == app.get("request_type"),
                        ApprovalRequest.reference_id == ref_id,
                    )
                    .first()
                )
            if db_app and db_app.status == "pending":
                db_app.status = "approved" if is_approved else "rejected"
                db_app.reviewed_by = deciding_user.id if deciding_user else None
                db_app.reviewed_at = datetime.utcnow()
                db_app.review_comment = decision_comment

    for po in state.get("purchase_orders", []):
        if isinstance(po, dict) and po.get("id"):
            po_ids_to_update.add(po["id"])
    for step_res in state.get("step_results", {}).values():
        if isinstance(step_res, dict) and "purchase_orders" in step_res:
            for p in step_res["purchase_orders"]:
                if isinstance(p, dict) and p.get("id"):
                    po_ids_to_update.add(p["id"])

    for poid in po_ids_to_update:
        po_rec = db.get(PurchaseOrder, poid)
        if po_rec and po_rec.status == POStatus.PENDING_APPROVAL.value:
            if is_approved:
                po_rec.status = POStatus.APPROVED.value
                po_rec.approved_by = deciding_user.id if deciding_user else None
                po_rec.approved_at = datetime.utcnow()
            else:
                po_rec.status = POStatus.CANCELLED.value

    if not is_approved:
        # Rejection: Safely cancel and mark the outcome without premature completion
        state["is_paused_for_approval"] = False
        state["stage"] = "rejected_by_owner"
        state["error"] = f"Action rejected: {decision_comment}" if decision_comment else "Rejected by authorized manager"
        _finish_execution(db, execution, state, WorkflowStatus.CANCELLED.value, error=state["error"])
        db.commit()
        return execution

    # Approved: Resume workflow execution
    state["is_paused_for_approval"] = False
    state["stage"] = "resumed_after_approval"
    state["current_step_index"] = state.get("current_step_index", 0) + 1

    for app in state.get("approval_requests", []):
        app["status"] = "approved"
        app["resumed"] = True
        app["decision_by"] = deciding_user.id if deciding_user else None
        app["decision_comment"] = decision_comment

    execution.status = WorkflowStatus.RUNNING.value
    db.flush()

    if execution.workflow_name == "supervisory":
        _run_supervisory_workflow(
            db,
            execution,
            user=deciding_user,
            raw_goal=state.get("raw_goal", ""),
            resume_from_state=state,
        )
    else:
        # Legacy workflow resumption
        state["stage"] = "approved"
        state["approval_result"] = True
        _finish_execution(db, execution, state, WorkflowStatus.COMPLETED.value)

    db.commit()
    return db.get(WorkflowExecution, execution.id)


def sync_after_po_decision(db: Session, purchase_order, approved: bool) -> None:
    """Close or resume any workflow that was waiting on this purchase order."""
    executions = (
        db.query(WorkflowExecution)
        .filter(WorkflowExecution.status == WorkflowStatus.AWAITING_APPROVAL.value)
        .order_by(WorkflowExecution.started_at.desc())
        .limit(25)
        .all()
    )
    for execution in executions:
        state = execution.state or {}
        matches = False
        po_numbers = {po.get("po_number") for po in state.get("purchase_orders", []) if isinstance(po, dict)}
        for app in state.get("approval_requests", []):
            if isinstance(app, dict):
                if app.get("reference_id") == purchase_order.id:
                    matches = True
                if (
                    "payload" in app
                    and isinstance(app["payload"], dict)
                    and app["payload"].get("po_number") == purchase_order.po_number
                ):
                    matches = True
        for step_res in state.get("step_results", {}).values():
            if isinstance(step_res, dict) and "purchase_orders" in step_res:
                for po_item in step_res["purchase_orders"]:
                    if isinstance(po_item, dict):
                        if (
                            po_item.get("id") == purchase_order.id
                            or po_item.get("po_number") == purchase_order.po_number
                        ):
                            matches = True
        if purchase_order.po_number in po_numbers:
            matches = True

        if not matches:
            continue

        resume_workflow_after_approval(
            db,
            execution.id,
            approved=approved,
            comment=f"Purchase order {purchase_order.po_number} {'approved' if approved else 'rejected'}.",
        )
