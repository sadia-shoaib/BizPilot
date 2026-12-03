"""Role-specific dashboard Pydantic response schemas."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


# ==========================================
# 1. Admin Dashboard Schemas
# ==========================================

class FinancialMetrics(BaseModel):
    revenue: float = 0.0
    cogs: float = 0.0
    gross_profit: float = 0.0
    net_profit: float = 0.0
    margin_pct: float = 0.0
    expenses: float = 0.0
    estimated_expenses: float = 0.0
    orders: int = 0
    average_order_value: float = 0.0


class PeriodSales(BaseModel):
    revenue: float = 0.0
    orders: int = 0


class SalesPeriods(BaseModel):
    today: PeriodSales
    this_week: PeriodSales
    this_month: PeriodSales


class InventoryValuation(BaseModel):
    total_value: float = 0.0
    active_ingredients: int = 0
    low_stock_count: int = 0


class WastageAtRisk(BaseModel):
    quantity: float = 0.0
    value: float = 0.0
    at_risk_value: float = 0.0
    expiring_count: int = 0


class PendingApprovalItem(BaseModel):
    id: int
    request_type: str
    title: str
    status: str
    reference_id: Optional[int] = None
    created_at: datetime
    summary: str = ""
    payload: Dict[str, Any] = {}


class PendingApprovalsSummary(BaseModel):
    count: int = 0
    items: List[PendingApprovalItem] = []


class SupplierPerformanceItem(BaseModel):
    id: int
    name: str
    rating: float = 0.0
    lead_time_days: int = 0
    active_pos: int = 0
    total_spend: float = 0.0


class AgentHealthItem(BaseModel):
    name: str
    role: str
    status: str
    tasks_completed: int = 0
    last_activity: Optional[datetime] = None
    current_task: Optional[str] = None


class RecentActivityItem(BaseModel):
    id: int
    action: str
    entity: Optional[str] = None
    entity_id: Optional[str] = None
    user_email: Optional[str] = None
    created_at: datetime


class AdminShortcut(BaseModel):
    title: str
    url: str
    icon: str
    description: str


class AdminDashboardOut(BaseModel):
    role: str = "admin"
    financials: FinancialMetrics
    sales_periods: SalesPeriods
    inventory: InventoryValuation
    wastage: WastageAtRisk
    pending_approvals: PendingApprovalsSummary
    supplier_performance: List[SupplierPerformanceItem] = []
    agent_health: List[AgentHealthItem] = []
    recent_activity: List[RecentActivityItem] = []
    shortcuts: List[AdminShortcut] = []


# ==========================================
# 2. Manager Dashboard Schemas
# ==========================================

class OperationsToday(BaseModel):
    sales: float = 0.0
    orders: int = 0
    pending_orders: int = 0
    preparing_orders: int = 0
    ready_orders: int = 0
    completed_orders: int = 0
    completion_rate: float = 0.0


class ActiveOrderSummary(BaseModel):
    id: int
    order_number: str
    customer_name: str
    status: str
    total: float
    items_count: int
    created_at: datetime


class OperationalIssue(BaseModel):
    level: str  # info, warning, danger
    type: str
    message: str


class ForecastItem(BaseModel):
    product_id: int
    product_name: str
    predicted_quantity: float
    lower_bound: float
    upper_bound: float
    confidence: float


class ForecastVsActualItem(BaseModel):
    date: str
    predicted: float
    actual: float


class UnusualFluctuation(BaseModel):
    product_id: int
    product_name: str
    message: str
    severity: str


class PrepRecommendation(BaseModel):
    product_id: int
    product_name: str
    target_prep_quantity: int
    reason: str


class InventoryShortage(BaseModel):
    ingredient_id: int
    ingredient_name: str
    unit: str
    required: float
    available: float
    shortfall: float


class ExpiringIngredient(BaseModel):
    id: int
    name: str
    current_stock: float
    unit: str
    expiry_date: Optional[date] = None
    days_until_expiry: int = 0


class WasteMitigationAction(BaseModel):
    id: Optional[int] = None
    title: str
    suggested_action: str
    expected_impact: str
    priority: str


class ReplenishmentSuggestion(BaseModel):
    ingredient_id: int
    ingredient_name: str
    current_stock: float
    min_stock: float
    suggested_order_qty: float
    unit: str


class PendingPOApproval(BaseModel):
    id: int
    po_number: str
    supplier_name: str
    total: float
    items_count: int
    created_at: datetime


class SupplierAlternative(BaseModel):
    ingredient_id: int
    ingredient_name: str
    best_supplier_name: str
    best_price: float
    score: float


class RecentPOItem(BaseModel):
    id: int
    po_number: str
    supplier_name: str
    status: str
    total: float
    created_at: datetime


class ActiveWorkflowItem(BaseModel):
    id: int
    workflow_name: str
    status: str
    trigger: str
    started_at: datetime


class RecentDecisionItem(BaseModel):
    id: int
    agent: str
    event_type: str
    message: str
    status: str
    created_at: datetime


class BlockedTaskItem(BaseModel):
    id: int
    workflow_name: str
    error: Optional[str] = None
    started_at: datetime


class ManagerOperationsBlock(BaseModel):
    today: OperationsToday
    active_orders: List[ActiveOrderSummary] = []
    operational_issues: List[OperationalIssue] = []


class ManagerDemandBlock(BaseModel):
    forecast_tomorrow: List[ForecastItem] = []
    forecast_vs_actual: List[ForecastVsActualItem] = []
    unusual_fluctuations: List[UnusualFluctuation] = []
    prep_recommendations: List[PrepRecommendation] = []


class ManagerInventoryBlock(BaseModel):
    shortages: List[InventoryShortage] = []
    expiring_ingredients: List[ExpiringIngredient] = []
    waste_mitigation: List[WasteMitigationAction] = []
    replenishment_suggestions: List[ReplenishmentSuggestion] = []


class ManagerProcurementBlock(BaseModel):
    pending_po_approvals: List[PendingPOApproval] = []
    supplier_alternatives: List[SupplierAlternative] = []
    recent_pos: List[RecentPOItem] = []


class ManagerAgentBlock(BaseModel):
    operations_manager_status: str = "active"
    agents: List[AgentHealthItem] = []
    active_workflows: List[ActiveWorkflowItem] = []
    recent_decisions: List[RecentDecisionItem] = []
    blocked_or_failed_tasks: List[BlockedTaskItem] = []


class ManagerDashboardOut(BaseModel):
    role: str = "manager"
    operations: ManagerOperationsBlock
    demand_intelligence: ManagerDemandBlock
    inventory_waste: ManagerInventoryBlock
    procurement: ManagerProcurementBlock
    agent_supervision: ManagerAgentBlock


# ==========================================
# 3. Staff Dashboard Schemas (NO FINANCIALS)
# ==========================================

class StaffOrderItem(BaseModel):
    product_name: str
    quantity: int


class StaffQueueOrder(BaseModel):
    id: int
    order_number: str
    customer_name: str
    order_type: str
    status: str
    created_at: datetime
    minutes_ago: int
    notes: Optional[str] = ""
    items: List[StaffOrderItem] = []


class KitchenQueueCounts(BaseModel):
    pending: int = 0
    preparing: int = 0
    ready: int = 0
    total_active: int = 0


class KitchenQueue(BaseModel):
    counts: KitchenQueueCounts
    pending_orders: List[StaffQueueOrder] = []
    preparing_orders: List[StaffQueueOrder] = []
    ready_orders: List[StaffQueueOrder] = []


class StaffPrepItem(BaseModel):
    product_id: int
    product_name: str
    total_quantity_waiting: int
    orders_waiting: int


class StaffStockItem(BaseModel):
    ingredient_id: int
    name: str
    unit: str
    current_stock: float
    min_stock: float
    status: str  # ok, low, critical


class StaffMenuItem(BaseModel):
    id: int
    name: str
    category: str
    is_available: bool
    can_prepare_units: float


class StaffAssignedTask(BaseModel):
    id: str
    title: str
    priority: str
    status: str
    category: str


class StaffIncidentOption(BaseModel):
    ingredient_id: int
    name: str
    unit: str


class StaffDashboardOut(BaseModel):
    role: str = "staff"
    greeting: str
    kitchen_queue: KitchenQueue
    prep_items: List[StaffPrepItem] = []
    inventory_stock: List[StaffStockItem] = []
    menu_availability: List[StaffMenuItem] = []
    assigned_tasks: List[StaffAssignedTask] = []
    incident_options: List[StaffIncidentOption] = []


# ==========================================
# 4. Customer Dashboard Schemas (STRICT USER ISOLATION)
# ==========================================

class CustomerLoyalty(BaseModel):
    customer_name: str
    points: int = 0
    tier: str = "Bronze"  # Bronze, Silver, Gold, Platinum
    orders_count: int = 0
    member_since: Optional[str] = None


class CustomerActiveOrder(BaseModel):
    id: int
    order_number: str
    status: str
    order_type: str
    total: float
    created_at: datetime
    estimated_prep_time_mins: int = 15
    progress_pct: int = 0
    items: List[StaffOrderItem] = []


class CustomerHistoryOrder(BaseModel):
    id: int
    order_number: str
    status: str
    total: float
    created_at: datetime
    items: List[StaffOrderItem] = []


class CustomerRecommendedItem(BaseModel):
    id: int
    name: str
    category: str
    price: float
    description: str = ""
    is_available: bool = True


class CustomerAssistantPrompt(BaseModel):
    suggested_questions: List[str] = []
    session_available: bool = True


class CustomerDashboardOut(BaseModel):
    role: str = "customer"
    greeting: str
    loyalty: CustomerLoyalty
    active_orders: List[CustomerActiveOrder] = []
    order_history: List[CustomerHistoryOrder] = []
    recommended_menu: List[CustomerRecommendedItem] = []
    ai_assistant_prompt: CustomerAssistantPrompt
