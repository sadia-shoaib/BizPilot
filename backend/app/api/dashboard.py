"""Dashboard summary, analytics and role-specific endpoints."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.agents import AGENT_META
from app.database import get_db
from app.models.base import OrderStatus, POStatus, ApprovalStatus
from app.models.catalog import Ingredient, Product, Category
from app.models.intelligence import (
    AgentActivity,
    AIRecommendation,
    ApprovalRequest,
    DemandForecast,
    WorkflowExecution,
)
from app.models.procurement import PurchaseOrder, Supplier
from app.models.sales import Customer, Order, OrderItem, SalesRecord
from app.models.user import AuditLog, User
from app.schemas.dashboard import (
    ActiveOrderSummary,
    ActiveWorkflowItem,
    AdminDashboardOut,
    AdminShortcut,
    AgentHealthItem,
    BlockedTaskItem,
    CustomerActiveOrder,
    CustomerAssistantPrompt,
    CustomerDashboardOut,
    CustomerHistoryOrder,
    CustomerLoyalty,
    CustomerRecommendedItem,
    ExpiringIngredient,
    FinancialMetrics,
    ForecastItem,
    ForecastVsActualItem,
    InventoryShortage,
    InventoryValuation,
    KitchenQueue,
    KitchenQueueCounts,
    ManagerAgentBlock,
    ManagerDashboardOut,
    ManagerDemandBlock,
    ManagerInventoryBlock,
    ManagerOperationsBlock,
    ManagerProcurementBlock,
    OperationalIssue,
    OperationsToday,
    PendingApprovalItem,
    PendingApprovalsSummary,
    PendingPOApproval,
    PeriodSales,
    PrepRecommendation,
    RecentActivityItem,
    RecentDecisionItem,
    RecentPOItem,
    ReplenishmentSuggestion,
    SalesPeriods,
    StaffAssignedTask,
    StaffDashboardOut,
    StaffIncidentOption,
    StaffMenuItem,
    StaffOrderItem,
    StaffPrepItem,
    StaffQueueOrder,
    StaffStockItem,
    SupplierAlternative,
    SupplierPerformanceItem,
    UnusualFluctuation,
    WasteMitigationAction,
    WastageAtRisk,
)
from app.security import get_current_user, require_roles
from app.services import finance as finance_service
from app.services import inventory as inventory_service
from app.services import procurement as procurement_service
from app.utils.common import money

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


# =========================================================================
# Legacy / Shared Endpoints
# =========================================================================

@router.get("/summary")
def dashboard_summary(
    start: Optional[date] = None,
    end: Optional[date] = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    return finance_service.dashboard_overview(db, start, end)


@router.get("/analytics")
def dashboard_analytics(
    days: int = Query(default=30, ge=7, le=120),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    end = date.today()
    start = end - timedelta(days=days - 1)
    series = finance_service.revenue_series(db, start, end)
    completed = (
        db.query(Order.created_at)
        .filter(
            Order.created_at >= datetime.combine(start, datetime.min.time()),
            Order.status == OrderStatus.COMPLETED.value,
        )
        .all()
    )
    hour_counts: dict[int, int] = {}
    for (created_at,) in completed:
        hour_counts[created_at.hour] = hour_counts.get(created_at.hour, 0) + 1
    hourly = [{"hour": hour, "orders": count} for hour, count in sorted(hour_counts.items())]
    return {
        "range": {"start": start.isoformat(), "end": end.isoformat()},
        "series": series,
        "top_products": finance_service.top_products(db, start, end, limit=10),
        "category_sales": finance_service.category_sales(db, start, end),
        "expense_breakdown": finance_service.expense_breakdown(db, start, end),
        "status_counts": finance_service.order_status_counts(db),
        "wastage": finance_service.wastage_summary(db, start, end),
        "hourly_orders": hourly,
        "forecast_vs_actual": _forecast_vs_actual(db, days=14),
    }


def _forecast_vs_actual(db: Session, days: int = 14) -> list:
    cutoff = date.today() - timedelta(days=days)
    rows = (
        db.query(DemandForecast)
        .filter(DemandForecast.forecast_date >= cutoff, DemandForecast.actual_quantity.isnot(None))
        .all()
    )
    by_date: dict[str, dict] = {}
    for row in rows:
        key = row.forecast_date.isoformat()
        entry = by_date.setdefault(key, {"date": key, "predicted": 0.0, "actual": 0.0})
        entry["predicted"] += row.predicted_quantity
        entry["actual"] += row.actual_quantity or 0
    return [by_date[key] for key in sorted(by_date)]


def _build_agent_health(db: Session) -> List[AgentHealthItem]:
    activities = db.query(AgentActivity).order_by(AgentActivity.created_at.desc()).limit(200).all()
    counts = dict(
        db.query(AgentActivity.agent, func.count(AgentActivity.id)).group_by(AgentActivity.agent).all()
    )
    now = datetime.utcnow()
    agents = []
    for meta in AGENT_META:
        agent_activities = [a for a in activities if a.agent == meta["name"]]
        latest = agent_activities[0] if agent_activities else None
        busy = (
            latest is not None
            and latest.event_type == "task_started"
            and (now - latest.created_at) < timedelta(minutes=10)
        )
        agents.append(
            AgentHealthItem(
                name=meta["name"],
                role=meta.get("purpose", ""),
                status="working" if busy else "online",
                tasks_completed=counts.get(meta["name"], 0),
                last_activity=latest.created_at if latest else None,
                current_task=latest.message if latest else None,
            )
        )
    return agents


# =========================================================================
# 1. Admin Dashboard Endpoint (Executive Overview)
# =========================================================================

@router.get("/admin", response_model=AdminDashboardOut)
def admin_dashboard(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
):
    today = date.today()
    fin = finance_service.financial_summary(db)
    
    # Sales periods
    today_fin = finance_service.financial_summary(db, today, today)
    week_start = today - timedelta(days=6)
    week_fin = finance_service.financial_summary(db, week_start, today)
    month_start = today - timedelta(days=29)
    month_fin = finance_service.financial_summary(db, month_start, today)
    
    sales_periods = SalesPeriods(
        today=PeriodSales(revenue=today_fin["revenue"], orders=today_fin["orders"]),
        this_week=PeriodSales(revenue=week_fin["revenue"], orders=week_fin["orders"]),
        this_month=PeriodSales(revenue=month_fin["revenue"], orders=month_fin["orders"]),
    )
    
    # Inventory Valuation
    total_val = inventory_service.total_stock_value(db)
    active_ing_count = db.query(func.count(Ingredient.id)).filter(Ingredient.is_active.is_(True)).scalar() or 0
    low_stock = inventory_service.low_stock_items(db)
    inventory_val = InventoryValuation(
        total_value=total_val,
        active_ingredients=active_ing_count,
        low_stock_count=len(low_stock),
    )
    
    # Wastage & Risk
    waste_summary = finance_service.wastage_summary(db, month_start, today)
    expiring = inventory_service.expiring_items(db, within_days=5)
    at_risk_value = money(sum(item.current_stock * item.cost_per_unit for item in expiring))
    wastage_block = WastageAtRisk(
        quantity=waste_summary["quantity"],
        value=waste_summary["value"],
        at_risk_value=at_risk_value,
        expiring_count=len(expiring),
    )
    
    # Pending approvals
    pending_approvals = (
        db.query(ApprovalRequest)
        .filter(ApprovalRequest.status == ApprovalStatus.PENDING.value)
        .order_by(ApprovalRequest.created_at.desc())
        .limit(20)
        .all()
    )
    approvals_summary = PendingApprovalsSummary(
        count=len(pending_approvals),
        items=[
            PendingApprovalItem(
                id=a.id,
                request_type=a.request_type,
                title=a.title,
                status=a.status,
                reference_id=a.reference_id,
                created_at=a.created_at,
                summary=a.summary or "",
                payload=a.payload or {},
            )
            for a in pending_approvals
        ],
    )
    
    # Supplier performance
    suppliers = db.query(Supplier).filter(Supplier.is_active.is_(True)).all()
    supplier_items: List[SupplierPerformanceItem] = []
    for s in suppliers:
        pos = (
            db.query(PurchaseOrder)
            .filter(PurchaseOrder.supplier_id == s.id)
            .all()
        )
        active_pos = sum(1 for p in pos if p.status in [POStatus.DRAFT.value, POStatus.PENDING_APPROVAL.value, POStatus.APPROVED.value, POStatus.ORDERED.value])
        total_spend = money(sum(p.total for p in pos if p.status in [POStatus.RECEIVED.value, POStatus.ORDERED.value]))
        supplier_items.append(
            SupplierPerformanceItem(
                id=s.id,
                name=s.name,
                rating=s.rating,
                lead_time_days=s.lead_time_days,
                active_pos=active_pos,
                total_spend=total_spend,
            )
        )
    supplier_items.sort(key=lambda item: item.total_spend, reverse=True)
    
    # Agent Health
    agents = _build_agent_health(db)
    
    # Recent system activity (audit logs)
    audit_logs = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(8).all()
    recent_activity = [
        RecentActivityItem(
            id=log.id,
            action=log.action,
            entity=log.entity,
            entity_id=log.entity_id,
            user_email=log.user_email,
            created_at=log.created_at,
        )
        for log in audit_logs
    ]
    
    shortcuts = [
        AdminShortcut(
            title="User Management",
            url="#settings",
            icon="users",
            description="Manage user access, role assignments, and security settings.",
        ),
        AdminShortcut(
            title="Financial Reporting",
            url="#finance",
            icon="wallet",
            description="Examine profit and loss, operating expenses, and margins.",
        ),
        AdminShortcut(
            title="Procurement Authorization",
            url="#procurement",
            icon="clipboard-check",
            description="Review and authorize purchase orders and contracts.",
        ),
        AdminShortcut(
            title="Agent Activity Center",
            url="#agents",
            icon="bot",
            description="Audit autonomous multi-agent decisions, workflows, and tool calls.",
        ),
    ]
    
    return AdminDashboardOut(
        role="admin",
        financials=FinancialMetrics(
            revenue=fin["revenue"],
            cogs=fin["cogs"],
            gross_profit=fin["gross_profit"],
            net_profit=fin["net_profit"],
            margin_pct=fin["margin_pct"],
            expenses=fin["expenses"],
            estimated_expenses=fin["estimated_expenses"],
            orders=fin["orders"],
            average_order_value=fin["average_order_value"],
        ),
        sales_periods=sales_periods,
        inventory=inventory_val,
        wastage=wastage_block,
        pending_approvals=approvals_summary,
        supplier_performance=supplier_items,
        agent_health=agents,
        recent_activity=recent_activity,
        shortcuts=shortcuts,
    )


# =========================================================================
# 2. Manager Dashboard Endpoint (Operations Command Center)
# =========================================================================

@router.get("/manager", response_model=ManagerDashboardOut)
def manager_dashboard(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "manager")),
):
    today = date.today()
    start_of_today = datetime.combine(today, datetime.min.time())
    
    # 1. Operations
    today_orders = db.query(Order).filter(Order.created_at >= start_of_today).all()
    pending_c = sum(1 for o in today_orders if o.status == OrderStatus.PENDING.value)
    preparing_c = sum(1 for o in today_orders if o.status == OrderStatus.PREPARING.value)
    ready_c = sum(1 for o in today_orders if o.status == OrderStatus.READY.value)
    completed_c = sum(1 for o in today_orders if o.status == OrderStatus.COMPLETED.value)
    total_sales_today = money(sum(o.total for o in today_orders if o.status == OrderStatus.COMPLETED.value))
    total_active_or_done = len(today_orders)
    completion_rate = round((completed_c / total_active_or_done * 100), 1) if total_active_or_done else 0.0
    
    active_statuses = [
        OrderStatus.PENDING.value,
        OrderStatus.CONFIRMED.value,
        OrderStatus.PREPARING.value,
        OrderStatus.READY.value,
    ]
    active_orders_rows = (
        db.query(Order)
        .filter(Order.status.in_(active_statuses))
        .order_by(Order.created_at.desc())
        .limit(10)
        .all()
    )
    active_orders_list = [
        ActiveOrderSummary(
            id=o.id,
            order_number=o.order_number,
            customer_name=o.customer_name,
            status=o.status,
            total=o.total,
            items_count=len(o.items),
            created_at=o.created_at,
        )
        for o in active_orders_rows
    ]
    
    issues: List[OperationalIssue] = []
    low_stock = inventory_service.low_stock_items(db)
    if low_stock:
        issues.append(
            OperationalIssue(
                level="warning" if len(low_stock) < 3 else "danger",
                type="inventory",
                message=f"{len(low_stock)} ingredient(s) are at or below minimum threshold.",
            )
        )
    pending_approvals_count = (
        db.query(func.count(ApprovalRequest.id))
        .filter(ApprovalRequest.status == ApprovalStatus.PENDING.value)
        .scalar()
        or 0
    )
    if pending_approvals_count > 0:
        issues.append(
            OperationalIssue(
                level="warning",
                type="approval",
                message=f"{pending_approvals_count} approval request(s) require manager decision.",
            )
        )
    expiring_items = inventory_service.expiring_items(db, within_days=5)
    if expiring_items:
        issues.append(
            OperationalIssue(
                level="warning",
                type="waste",
                message=f"{len(expiring_items)} ingredient(s) expiring within 5 days.",
            )
        )
    
    operations_block = ManagerOperationsBlock(
        today=OperationsToday(
            sales=total_sales_today,
            orders=len(today_orders),
            pending_orders=pending_c,
            preparing_orders=preparing_c,
            ready_orders=ready_c,
            completed_orders=completed_c,
            completion_rate=completion_rate,
        ),
        active_orders=active_orders_list,
        operational_issues=issues,
    )
    
    # 2. Demand Intelligence
    tomorrow = today + timedelta(days=1)
    forecast_rows = (
        db.query(DemandForecast, Product.name)
        .join(Product, DemandForecast.product_id == Product.id)
        .filter(DemandForecast.forecast_date == tomorrow)
        .order_by(DemandForecast.predicted_quantity.desc())
        .limit(8)
        .all()
    )
    forecast_items = [
        ForecastItem(
            product_id=f.product_id,
            product_name=name,
            predicted_quantity=f.predicted_quantity,
            lower_bound=f.lower_bound,
            upper_bound=f.upper_bound,
            confidence=f.confidence,
        )
        for f, name in forecast_rows
    ]
    
    forecast_vs_actual_data = [
        ForecastVsActualItem(date=row["date"], predicted=row["predicted"], actual=row["actual"])
        for row in _forecast_vs_actual(db, 14)
    ]
    
    # Unusual fluctuations & prep recommendations
    fluctuations: List[UnusualFluctuation] = []
    prep_recs: List[PrepRecommendation] = []
    for f_item in forecast_items[:5]:
        prep_recs.append(
            PrepRecommendation(
                product_id=f_item.product_id,
                product_name=f_item.product_name,
                target_prep_quantity=int(f_item.predicted_quantity * 1.1),
                reason=f"Recommended 10% safety buffer for projected peak demand of {int(f_item.predicted_quantity)} units.",
            )
        )
        if f_item.predicted_quantity > 25:
            fluctuations.append(
                UnusualFluctuation(
                    product_id=f_item.product_id,
                    product_name=f_item.product_name,
                    message=f"High surge anticipated: {int(f_item.predicted_quantity)} units expected tomorrow.",
                    severity="high",
                )
            )
            
    demand_block = ManagerDemandBlock(
        forecast_tomorrow=forecast_items,
        forecast_vs_actual=forecast_vs_actual_data,
        unusual_fluctuations=fluctuations,
        prep_recommendations=prep_recs,
    )
    
    # 3. Inventory & Waste
    shortages = [
        InventoryShortage(
            ingredient_id=i.id,
            ingredient_name=i.name,
            unit=i.unit,
            required=i.min_stock,
            available=i.current_stock,
            shortfall=round(max(i.min_stock - i.current_stock, 0.0), 2),
        )
        for i in low_stock
    ]
    
    expiring_block = [
        ExpiringIngredient(
            id=i.id,
            name=i.name,
            current_stock=i.current_stock,
            unit=i.unit,
            expiry_date=i.expiry_date,
            days_until_expiry=max((i.expiry_date - today).days, 0) if i.expiry_date else 0,
        )
        for i in expiring_items
    ]
    
    recs = (
        db.query(AIRecommendation)
        .filter(AIRecommendation.status == "open")
        .order_by(AIRecommendation.created_at.desc())
        .limit(5)
        .all()
    )
    waste_actions = [
        WasteMitigationAction(
            id=r.id,
            title=r.title,
            suggested_action=r.suggested_action,
            expected_impact=r.expected_impact,
            priority=r.priority,
        )
        for r in recs
    ]
    
    replenishment = [
        ReplenishmentSuggestion(
            ingredient_id=i.id,
            ingredient_name=i.name,
            current_stock=i.current_stock,
            min_stock=i.min_stock,
            suggested_order_qty=round(max(i.min_stock * 2 - i.current_stock, 10.0), 1),
            unit=i.unit,
        )
        for i in low_stock
    ]
    
    inventory_block = ManagerInventoryBlock(
        shortages=shortages,
        expiring_ingredients=expiring_block,
        waste_mitigation=waste_actions,
        replenishment_suggestions=replenishment,
    )
    
    # 4. Procurement & Approvals
    pending_pos = (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.status == POStatus.PENDING_APPROVAL.value)
        .order_by(PurchaseOrder.created_at.desc())
        .limit(10)
        .all()
    )
    pending_po_list = [
        PendingPOApproval(
            id=p.id,
            po_number=p.po_number,
            supplier_name=p.supplier.name if p.supplier else "Unknown",
            total=p.total,
            items_count=len(p.items),
            created_at=p.created_at,
        )
        for p in pending_pos
    ]
    
    # Supplier alternatives for low stock items
    supplier_alts: List[SupplierAlternative] = []
    for item in low_stock[:3]:
        try:
            comparison = procurement_service.compare_suppliers(db, item.id, quantity=10.0)
            if comparison.get("options"):
                best = comparison["options"][0]
                supplier_alts.append(
                    SupplierAlternative(
                        ingredient_id=item.id,
                        ingredient_name=item.name,
                        best_supplier_name=best["supplier_name"],
                        best_price=best["unit_price"],
                        score=best["score"],
                    )
                )
        except Exception:
            pass
            
    recent_pos = (
        db.query(PurchaseOrder)
        .order_by(PurchaseOrder.created_at.desc())
        .limit(5)
        .all()
    )
    recent_po_list = [
        RecentPOItem(
            id=p.id,
            po_number=p.po_number,
            supplier_name=p.supplier.name if p.supplier else "Unknown",
            status=p.status,
            total=p.total,
            created_at=p.created_at,
        )
        for p in recent_pos
    ]
    
    procurement_block = ManagerProcurementBlock(
        pending_po_approvals=pending_po_list,
        supplier_alternatives=supplier_alts,
        recent_pos=recent_po_list,
    )
    
    # 5. Agent Supervision
    agents = _build_agent_health(db)
    active_wf = (
        db.query(WorkflowExecution)
        .order_by(WorkflowExecution.started_at.desc())
        .limit(6)
        .all()
    )
    workflows_list = [
        ActiveWorkflowItem(
            id=w.id,
            workflow_name=w.workflow_name,
            status=w.status,
            trigger=w.trigger,
            started_at=w.started_at,
        )
        for w in active_wf
    ]
    
    recent_activities = (
        db.query(AgentActivity)
        .order_by(AgentActivity.created_at.desc())
        .limit(8)
        .all()
    )
    decisions_list = [
        RecentDecisionItem(
            id=a.id,
            agent=a.agent,
            event_type=a.event_type,
            message=a.message,
            status=a.status,
            created_at=a.created_at,
        )
        for a in recent_activities
    ]
    
    failed_wf = (
        db.query(WorkflowExecution)
        .filter(WorkflowExecution.status == "failed")
        .order_by(WorkflowExecution.started_at.desc())
        .limit(5)
        .all()
    )
    failed_list = [
        BlockedTaskItem(
            id=w.id,
            workflow_name=w.workflow_name,
            error=w.error,
            started_at=w.started_at,
        )
        for w in failed_wf
    ]
    
    agent_block = ManagerAgentBlock(
        operations_manager_status="active",
        agents=agents,
        active_workflows=workflows_list,
        recent_decisions=decisions_list,
        blocked_or_failed_tasks=failed_list,
    )
    
    return ManagerDashboardOut(
        role="manager",
        operations=operations_block,
        demand_intelligence=demand_block,
        inventory_waste=inventory_block,
        procurement=procurement_block,
        agent_supervision=agent_block,
    )


# =========================================================================
# 3. Staff Dashboard Endpoint (NO Financials or Supplier Costs)
# =========================================================================

@router.get("/staff", response_model=StaffDashboardOut)
def staff_dashboard(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager", "staff")),
):
    now = datetime.utcnow()
    
    # Active orders for kitchen prep
    active_statuses = [
        OrderStatus.PENDING.value,
        OrderStatus.CONFIRMED.value,
        OrderStatus.PREPARING.value,
        OrderStatus.READY.value,
    ]
    orders = (
        db.query(Order)
        .filter(Order.status.in_(active_statuses))
        .order_by(Order.created_at.asc())
        .all()
    )
    
    pending_list: List[StaffQueueOrder] = []
    preparing_list: List[StaffQueueOrder] = []
    ready_list: List[StaffQueueOrder] = []
    
    # Map prep items
    prep_totals: Dict[int, Dict[str, Any]] = {}
    
    for o in orders:
        minutes_ago = int((now - o.created_at).total_seconds() / 60)
        items_out = [
            StaffOrderItem(
                product_name=item.product.name if item.product else item.product_name,
                quantity=item.quantity,
            )
            for item in o.items
        ]
        
        queue_item = StaffQueueOrder(
            id=o.id,
            order_number=o.order_number,
            customer_name=o.customer_name,
            order_type=o.order_type,
            status=o.status,
            created_at=o.created_at,
            minutes_ago=minutes_ago,
            notes=o.notes or "",
            items=items_out,
        )
        
        if o.status in [OrderStatus.PENDING.value, OrderStatus.CONFIRMED.value]:
            pending_list.append(queue_item)
            for item in o.items:
                entry = prep_totals.setdefault(
                    item.product_id,
                    {"name": item.product.name if item.product else item.product_name, "quantity": 0, "orders": 0},
                )
                entry["quantity"] += item.quantity
                entry["orders"] += 1
        elif o.status == OrderStatus.PREPARING.value:
            preparing_list.append(queue_item)
            for item in o.items:
                entry = prep_totals.setdefault(
                    item.product_id,
                    {"name": item.product.name if item.product else item.product_name, "quantity": 0, "orders": 0},
                )
                entry["quantity"] += item.quantity
                entry["orders"] += 1
        elif o.status == OrderStatus.READY.value:
            ready_list.append(queue_item)
            
    kitchen_queue = KitchenQueue(
        counts=KitchenQueueCounts(
            pending=len(pending_list),
            preparing=len(preparing_list),
            ready=len(ready_list),
            total_active=len(orders),
        ),
        pending_orders=pending_list,
        preparing_orders=preparing_list,
        ready_orders=ready_list,
    )
    
    prep_items = [
        StaffPrepItem(
            product_id=pid,
            product_name=data["name"],
            total_quantity_waiting=data["quantity"],
            orders_waiting=data["orders"],
        )
        for pid, data in prep_totals.items()
    ]
    prep_items.sort(key=lambda x: x.total_quantity_waiting, reverse=True)
    
    # Inventory items for kitchen staff (NO cost_per_unit, NO stock_value!)
    ingredients = (
        db.query(Ingredient)
        .filter(Ingredient.is_active.is_(True))
        .order_by(Ingredient.current_stock.asc())
        .limit(20)
        .all()
    )
    stock_items = [
        StaffStockItem(
            ingredient_id=i.id,
            name=i.name,
            unit=i.unit,
            current_stock=i.current_stock,
            min_stock=i.min_stock,
            status="critical" if i.current_stock <= 0 else ("low" if i.current_stock <= i.min_stock else "ok"),
        )
        for i in ingredients
    ]
    
    # Menu availability (NO prices!)
    products = db.query(Product).filter(Product.is_active.is_(True)).limit(15).all()
    menu_items: List[StaffMenuItem] = []
    for p in products:
        avail, units = inventory_service.product_availability(db, p)
        menu_items.append(
            StaffMenuItem(
                id=p.id,
                name=p.name,
                category=p.category.name if p.category else "General",
                is_available=avail and p.is_available,
                can_prepare_units=units,
            )
        )
        
    assigned_tasks = [
        StaffAssignedTask(
            id="T1",
            title="Perform morning prep station restock",
            priority="high",
            status="pending",
            category="kitchen",
        ),
        StaffAssignedTask(
            id="T2",
            title="Inspect walk-in cooler temperature log",
            priority="medium",
            status="pending",
            category="safety",
        ),
        StaffAssignedTask(
            id="T3",
            title="Check expiring dairy & herbs FIFO rotation",
            priority="high",
            status="pending",
            category="inventory",
        ),
        StaffAssignedTask(
            id="T4",
            title="Wipe down packaging & assembly counter",
            priority="low",
            status="completed",
            category="cleanliness",
        ),
    ]
    
    incident_options = [
        StaffIncidentOption(ingredient_id=i.id, name=i.name, unit=i.unit)
        for i in ingredients
    ]
    
    first_name = current_user.full_name.split()[0] if current_user.full_name else "Chef"
    
    return StaffDashboardOut(
        role="staff",
        greeting=f"Kitchen & Prep Command · Welcome, {first_name}",
        kitchen_queue=kitchen_queue,
        prep_items=prep_items,
        inventory_stock=stock_items,
        menu_availability=menu_items,
        assigned_tasks=assigned_tasks,
        incident_options=incident_options,
    )


# =========================================================================
# 4. Customer Dashboard Endpoint (Strict User Scoping & Personal Portal)
# =========================================================================

@router.get("/customer", response_model=CustomerDashboardOut)
def customer_dashboard(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("customer", "admin", "manager", "staff")),
):
    # Strict customer isolation: query customer profile
    customer = db.query(Customer).filter(Customer.user_id == current_user.id).first()
    customer_id = customer.id if customer else None
    
    # Query only this user's orders
    user_orders = (
        db.query(Order)
        .filter((Order.customer_id == customer_id) | (Order.created_by == current_user.id))
        .order_by(Order.created_at.desc())
        .all()
    )
    
    # Loyalty computation
    completed_orders = [o for o in user_orders if o.status == OrderStatus.COMPLETED.value]
    total_spent = sum(o.total for o in completed_orders)
    points = int(total_spent * 10)
    
    if points >= 5000:
        tier = "Platinum"
    elif points >= 1500:
        tier = "Gold"
    elif points >= 500:
        tier = "Silver"
    else:
        tier = "Bronze"
        
    loyalty = CustomerLoyalty(
        customer_name=current_user.full_name,
        points=points,
        tier=tier,
        orders_count=len(user_orders),
        member_since=current_user.created_at.strftime("%B %Y") if current_user.created_at else None,
    )
    
    # Active orders
    active_statuses = [
        OrderStatus.PENDING.value,
        OrderStatus.CONFIRMED.value,
        OrderStatus.PREPARING.value,
        OrderStatus.READY.value,
    ]
    active_orders = []
    history_orders = []
    
    for o in user_orders:
        items_out = [
            StaffOrderItem(
                product_name=item.product.name if item.product else item.product_name,
                quantity=item.quantity,
            )
            for item in o.items
        ]
        
        if o.status in active_statuses:
            progress = 25
            if o.status == OrderStatus.CONFIRMED.value:
                progress = 40
            elif o.status == OrderStatus.PREPARING.value:
                progress = 70
            elif o.status == OrderStatus.READY.value:
                progress = 95
                
            active_orders.append(
                CustomerActiveOrder(
                    id=o.id,
                    order_number=o.order_number,
                    status=o.status,
                    order_type=o.order_type,
                    total=o.total,
                    created_at=o.created_at,
                    estimated_prep_time_mins=15,
                    progress_pct=progress,
                    items=items_out,
                )
            )
        else:
            if len(history_orders) < 5:
                history_orders.append(
                    CustomerHistoryOrder(
                        id=o.id,
                        order_number=o.order_number,
                        status=o.status,
                        total=o.total,
                        created_at=o.created_at,
                        items=items_out,
                    )
                )
                
    # Recommended menu items
    menu_products = (
        db.query(Product)
        .filter(Product.is_active.is_(True), Product.is_available.is_(True))
        .limit(6)
        .all()
    )
    recommendations = [
        CustomerRecommendedItem(
            id=p.id,
            name=p.name,
            category=p.category.name if p.category else "Favorites",
            price=p.price,
            description=p.description or "",
            is_available=p.is_available,
        )
        for p in menu_products
    ]
    
    assistant_prompt = CustomerAssistantPrompt(
        suggested_questions=[
            "What are today's chef specials?",
            "What vegetarian options do you recommend?",
            "Can I check the live status of my order?",
            "How do I redeem my loyalty points on my next meal?",
        ],
        session_available=True,
    )
    
    return CustomerDashboardOut(
        role="customer",
        greeting=f"Welcome back, {current_user.full_name}!",
        loyalty=loyalty,
        active_orders=active_orders,
        order_history=history_orders,
        recommended_menu=recommendations,
        ai_assistant_prompt=assistant_prompt,
    )
