"""Report generation and export endpoints."""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.security import require_roles
from app.services import reports as report_service
from app.services.audit import log_action

router = APIRouter(prefix="/reports", tags=["Reports"])


@router.get("")
def report_catalogue(_: User = Depends(require_roles("admin", "manager"))):
    return {
        "report_types": [
            {"type": "sales", "title": "Daily Sales Report", "description": "Completed orders with items and totals."},
            {"type": "financial", "title": "Financial Report", "description": "Revenue, profit and expenses."},
            {"type": "inventory", "title": "Inventory Report", "description": "Stock levels, values and status."},
            {"type": "wastage", "title": "Wastage Report", "description": "Recorded waste by ingredient."},
            {"type": "procurement", "title": "Procurement Report", "description": "Purchase orders and status."},
            {"type": "agents", "title": "AI Operations Report", "description": "Agent activity, workflows and recommendations."},
        ],
        "formats": ["json", "csv", "xlsx", "pdf"],
    }


@router.get("/{report_type}")
def get_report(
    report_type: str,
    start: Optional[date] = None,
    end: Optional[date] = None,
    format: str = Query(default="json", pattern="^(json|csv|xlsx|excel|pdf)$"),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    if report_type not in report_service.REPORT_TYPES:
        raise HTTPException(status_code=404, detail=f"Unknown report type '{report_type}'")
    report = report_service.build_report(db, report_type, start, end)
    if format == "json":
        return report
    try:
        content, media_type, filename = report_service.export_report(report, format)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    log_action(db, user, f"report.{report_type}.{format}", "report", None)
    db.commit()
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
