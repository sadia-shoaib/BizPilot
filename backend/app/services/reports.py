"""Report building and export to CSV, Excel and PDF."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta
from typing import List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.base import OrderStatus
from app.models.catalog import Ingredient, Product
from app.models.finance import Expense
from app.models.intelligence import AgentActivity, AIRecommendation, WorkflowExecution
from app.models.inventory import InventoryMovement
from app.models.procurement import PurchaseOrder
from app.models.sales import Order, OrderItem, SalesRecord
from app.services import finance as finance_service
from app.services import inventory as inventory_service
from app.utils.common import money

REPORT_TYPES = ["sales", "financial", "inventory", "wastage", "procurement", "agents"]


def _bounds(start: Optional[date], end: Optional[date]) -> Tuple[date, date]:
    end = end or date.today()
    start = start or (end - timedelta(days=29))
    return (start, end) if start <= end else (end, start)


def build_report(db: Session, report_type: str, start: Optional[date] = None, end: Optional[date] = None) -> dict:
    start, end = _bounds(start, end)
    base = {
        "type": report_type,
        "title": report_type.replace("_", " ").title() + " Report",
        "business": "Campus Bites Canteen",
        "range": {"start": start.isoformat(), "end": end.isoformat()},
        "generated_at": datetime.utcnow().isoformat(),
        "generated_by": "BizPilot",
        "notes": "All figures come from recorded database transactions.",
    }

    if report_type == "sales":
        orders = (
            db.query(Order)
            .filter(
                Order.status == OrderStatus.COMPLETED.value,
                Order.created_at >= datetime.combine(start, datetime.min.time()),
                Order.created_at < datetime.combine(end + timedelta(days=1), datetime.min.time()),
            )
            .order_by(Order.created_at.desc())
            .all()
        )
        rows = [
            {
                "Order": o.order_number,
                "Date": o.created_at.strftime("%Y-%m-%d %H:%M"),
                "Customer": o.customer_name,
                "Items": sum(i.quantity for i in o.items),
                "Payment": o.payment_status,
                "Total": money(o.total),
            }
            for o in orders
        ]
        total = money(sum(o.total for o in orders))
        base.update(
            {
                "summary": [
                    {"label": "Orders", "value": len(orders)},
                    {"label": "Revenue", "value": total},
                    {"label": "Average order", "value": money(total / len(orders)) if orders else 0},
                ],
                "columns": ["Order", "Date", "Customer", "Items", "Payment", "Total"],
                "rows": rows,
            }
        )
        return base

    if report_type == "financial":
        summary = finance_service.financial_summary(db, start, end)
        expenses = (
            db.query(Expense)
            .filter(Expense.expense_date >= start, Expense.expense_date <= end)
            .order_by(Expense.expense_date.desc())
            .all()
        )
        base.update(
            {
                "summary": [
                    {"label": "Revenue", "value": summary["revenue"]},
                    {"label": "COGS", "value": summary["cogs"]},
                    {"label": "Gross profit", "value": summary["gross_profit"]},
                    {"label": "Expenses", "value": summary["expenses"]},
                    {"label": "Net profit", "value": summary["net_profit"]},
                    {"label": "Margin %", "value": summary["margin_pct"]},
                ],
                "columns": ["Date", "Category", "Description", "Amount", "Estimated"],
                "rows": [
                    {
                        "Date": e.expense_date.isoformat(),
                        "Category": e.category,
                        "Description": e.description,
                        "Amount": money(e.amount),
                        "Estimated": "yes" if e.is_estimate else "no",
                    }
                    for e in expenses
                ],
            }
        )
        return base

    if report_type == "inventory":
        ingredients = db.query(Ingredient).filter(Ingredient.is_active.is_(True)).order_by(Ingredient.name).all()
        rows = [
            {
                "Ingredient": i.name,
                "Stock": round(i.current_stock, 3),
                "Unit": i.unit,
                "Minimum": i.min_stock,
                "Unit cost": i.cost_per_unit,
                "Stock value": i.stock_value,
                "Expiry": i.expiry_date.isoformat() if i.expiry_date else "",
                "Status": "LOW" if i.current_stock <= i.min_stock else "OK",
            }
            for i in ingredients
        ]
        base.update(
            {
                "summary": [
                    {"label": "Ingredients", "value": len(ingredients)},
                    {"label": "Total stock value", "value": inventory_service.total_stock_value(db)},
                    {
                        "label": "Low stock",
                        "value": sum(1 for i in ingredients if i.current_stock <= i.min_stock),
                    },
                ],
                "columns": list(rows[0].keys()) if rows else [],
                "rows": rows,
            }
        )
        return base

    if report_type == "wastage":
        movements = (
            db.query(InventoryMovement)
            .filter(
                InventoryMovement.movement_type == "waste",
                InventoryMovement.created_at >= datetime.combine(start, datetime.min.time()),
                InventoryMovement.created_at < datetime.combine(end + timedelta(days=1), datetime.min.time()),
            )
            .order_by(InventoryMovement.created_at.desc())
            .all()
        )
        rows = [
            {
                "Date": m.created_at.strftime("%Y-%m-%d"),
                "Ingredient": m.ingredient.name if m.ingredient else m.ingredient_id,
                "Quantity": round(abs(m.quantity), 3),
                "Value": money(abs(m.quantity * m.unit_cost)),
                "Reason": m.reason,
            }
            for m in movements
        ]
        wastage = finance_service.wastage_summary(db, start, end)
        base.update(
            {
                "summary": [
                    {"label": "Waste records", "value": len(rows)},
                    {"label": "Quantity", "value": wastage["quantity"]},
                    {"label": "Value", "value": wastage["value"]},
                ],
                "columns": ["Date", "Ingredient", "Quantity", "Value", "Reason"],
                "rows": rows,
            }
        )
        return base

    if report_type == "procurement":
        orders = (
            db.query(PurchaseOrder)
            .filter(
                PurchaseOrder.created_at >= datetime.combine(start, datetime.min.time()),
                PurchaseOrder.created_at < datetime.combine(end + timedelta(days=1), datetime.min.time()),
            )
            .order_by(PurchaseOrder.created_at.desc())
            .all()
        )
        rows = [
            {
                "PO": po.po_number,
                "Supplier": po.supplier.name if po.supplier else "",
                "Status": po.status,
                "Items": len(po.items),
                "Total": money(po.total),
                "Created": po.created_at.strftime("%Y-%m-%d"),
                "Received": po.received_at.strftime("%Y-%m-%d") if po.received_at else "",
            }
            for po in orders
        ]
        base.update(
            {
                "summary": [
                    {"label": "Purchase orders", "value": len(orders)},
                    {"label": "Total value", "value": money(sum(po.total for po in orders))},
                    {
                        "label": "Awaiting approval",
                        "value": sum(1 for po in orders if po.status == "pending_approval"),
                    },
                ],
                "columns": ["PO", "Supplier", "Status", "Items", "Total", "Created", "Received"],
                "rows": rows,
            }
        )
        return base

    if report_type == "agents":
        activities = (
            db.query(AgentActivity)
            .filter(
                AgentActivity.created_at >= datetime.combine(start, datetime.min.time()),
                AgentActivity.created_at < datetime.combine(end + timedelta(days=1), datetime.min.time()),
            )
            .order_by(AgentActivity.created_at.desc())
            .limit(200)
            .all()
        )
        workflows = (
            db.query(WorkflowExecution)
            .filter(WorkflowExecution.started_at >= datetime.combine(start, datetime.min.time()))
            .order_by(WorkflowExecution.started_at.desc())
            .all()
        )
        recommendations = (
            db.query(AIRecommendation)
            .filter(AIRecommendation.created_at >= datetime.combine(start, datetime.min.time()))
            .order_by(AIRecommendation.created_at.desc())
            .all()
        )
        rows = [
            {
                "Time": a.created_at.strftime("%Y-%m-%d %H:%M"),
                "Agent": a.agent,
                "Event": a.event_type,
                "Message": a.message,
                "Status": a.status,
                "Tool": a.tool_name or "",
            }
            for a in activities
        ]
        base.update(
            {
                "summary": [
                    {"label": "Agent activities", "value": len(activities)},
                    {"label": "Workflows run", "value": len(workflows)},
                    {"label": "Recommendations", "value": len(recommendations)},
                ],
                "columns": ["Time", "Agent", "Event", "Message", "Status", "Tool"],
                "rows": rows,
                "workflows": [
                    {
                        "name": w.workflow_name,
                        "status": w.status,
                        "started": w.started_at.strftime("%Y-%m-%d %H:%M"),
                        "finished": w.finished_at.strftime("%Y-%m-%d %H:%M") if w.finished_at else "",
                    }
                    for w in workflows
                ],
                "recommendations": [
                    {
                        "title": r.title,
                        "status": r.status,
                        "priority": r.priority,
                        "confidence": r.confidence,
                    }
                    for r in recommendations
                ],
            }
        )
        return base

    raise ValueError(f"Unknown report type '{report_type}'")


def _flatten(report: dict) -> List[dict]:
    return [{column: row.get(column, "") for column in report["columns"]} for row in report["rows"]]


def export_report(report: dict, fmt: str) -> Tuple[bytes, str, str]:
    filename_base = f"bizpilot_{report['type']}_{report['range']['start']}_{report['range']['end']}"
    fmt = fmt.lower()
    if fmt == "csv":
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=report["columns"])
        writer.writeheader()
        writer.writerows(_flatten(report))
        return buffer.getvalue().encode("utf-8"), "text/csv", f"{filename_base}.csv"

    if fmt in {"xlsx", "excel"}:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = report["type"][:31]
        sheet.append([report["title"]])
        sheet["A1"].font = Font(bold=True, size=14)
        sheet.append([f"Period: {report['range']['start']} to {report['range']['end']}"])
        sheet.append([f"Business: {report['business']}"])
        sheet.append([])
        summary_row = sheet.max_row + 1
        sheet.append(["Summary", ""])
        sheet.cell(row=summary_row, column=1).font = Font(bold=True)
        for item in report.get("summary", []):
            sheet.append([item["label"], item["value"]])
        sheet.append([])
        header_row = sheet.max_row + 1
        sheet.append(report["columns"])
        for cell in sheet[header_row]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1E3A8A")
        for row in _flatten(report):
            sheet.append([row[column] for column in report["columns"]])
        for column_cells in sheet.columns:
            length = max(len(str(cell.value or "")) for cell in column_cells)
            sheet.column_dimensions[column_cells[0].column_letter].width = min(max(length + 2, 12), 48)
        stream = io.BytesIO()
        workbook.save(stream)
        return (
            stream.getvalue(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            f"{filename_base}.xlsx",
        )

    if fmt == "pdf":
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

        stream = io.BytesIO()
        doc = SimpleDocTemplate(
            stream,
            pagesize=landscape(A4),
            leftMargin=14 * mm,
            rightMargin=14 * mm,
            topMargin=14 * mm,
            bottomMargin=14 * mm,
        )
        styles = getSampleStyleSheet()
        story = [
            Paragraph(report["title"], styles["Title"]),
            Paragraph(
                f"{report['business']} · {report['range']['start']} to {report['range']['end']}",
                styles["Normal"],
            ),
            Spacer(1, 8),
        ]
        summary_text = " · ".join(f"{item['label']}: {item['value']}" for item in report.get("summary", []))
        story.append(Paragraph(summary_text, styles["Normal"]))
        story.append(Spacer(1, 10))
        data = [report["columns"]] + [
            [str(row[column]) for column in report["columns"]] for row in _flatten(report)[:400]
        ]
        table = Table(data, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#CBD5E1")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F1F5F9")]),
                ]
            )
        )
        story.append(table)
        story.append(Spacer(1, 10))
        story.append(Paragraph(f"Generated by BizPilot on {report['generated_at'][:19]} UTC.", styles["Italic"]))
        doc.build(story)
        return stream.getvalue(), "application/pdf", f"{filename_base}.pdf"

    raise ValueError(f"Unsupported export format '{fmt}'")
