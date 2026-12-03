"""Import all ORM models so SQLAlchemy metadata is complete."""

from app.models.base import (  # noqa: F401
    AgentName,
    ApprovalStatus,
    MovementType,
    OrderStatus,
    POStatus,
    PaymentMethod,
    PaymentStatus,
    Priority,
    RecommendationStatus,
    RoleName,
    WorkflowStatus,
)
from app.models.catalog import Category, Ingredient, Product, RecipeItem  # noqa: F401
from app.models.finance import Expense  # noqa: F401
from app.models.intelligence import (  # noqa: F401
    AgentActivity,
    AIRecommendation,
    ApprovalRequest,
    DemandForecast,
    WorkflowExecution,
)
from app.models.inventory import InventoryMovement  # noqa: F401
from app.models.procurement import (  # noqa: F401
    PurchaseOrder,
    PurchaseOrderItem,
    Supplier,
    SupplierProduct,
)
from app.models.sales import Customer, Order, OrderItem, Payment, SalesRecord  # noqa: F401
from app.models.system import (  # noqa: F401
    BusinessSetting,
    CustomerFeedback,
    Notification,
)
from app.models.user import AccountRequest, AuditLog, Role, User  # noqa: F401
