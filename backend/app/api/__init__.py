from fastapi import APIRouter

from app.api import (
    agents,
    ai,
    auth,
    dashboard,
    finance,
    insights,
    inventory,
    menu,
    orders,
    procurement,
    reports,
    suppliers,
    system,
    users,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(menu.router)
api_router.include_router(inventory.router)
api_router.include_router(orders.router)
api_router.include_router(suppliers.router)
api_router.include_router(procurement.router)
api_router.include_router(finance.router)
api_router.include_router(insights.router)
api_router.include_router(agents.router)
api_router.include_router(ai.router)
api_router.include_router(dashboard.router)
api_router.include_router(reports.router)
api_router.include_router(system.router)
