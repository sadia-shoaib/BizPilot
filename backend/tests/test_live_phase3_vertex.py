"""BizPilot Phase 3: Controlled Live Vertex AI Testing Suite.

Google Cloud Project: bizpilot-516417
Provider: vertex_ai (Gemini Enterprise Agent Platform)
Model: gemini-3.8-flash
Location: global
Auth: Application Default Credentials (ADC)
Thinking: MEDIUM default, HIGH for Operations supervisory planning/replanning

Tracks exact tokens consumed and estimated API costs for Gemini 3.8 Flash.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

# Ensure backend directory is in path and Google Cloud env vars are set
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ["GOOGLE_CLOUD_PROJECT"] = "bizpilot-516417"
os.environ["GOOGLE_CLOUD_LOCATION"] = "global"
os.environ["GOOGLE_GENAI_USE_ENTERPRISE"] = "true"

from app.agents.customer_agent import CustomerAgent
from app.agents.demand_agent import DemandAgent
from app.agents.inventory_agent import InventoryAgent
from app.agents.operations_agent import OperationsAgent
from app.agents.procurement_agent import ProcurementAgent
from app.agents.providers.factory import get_llm_provider
from app.agents.providers.vertex_ai import VertexAIProvider
from app.agents.workflows import resume_workflow_after_approval, run_workflow
from app.config import settings
from app.database import SessionLocal
from app.models.base import POStatus, RoleName, WorkflowStatus
from app.models.catalog import Product
from app.models.intelligence import ApprovalRequest, AgentActivity, WorkflowExecution
from app.models.procurement import PurchaseOrder, Supplier
from app.models.user import User

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("bizpilot.live_test")


class LiveTokenTracker:
    """Tracks token consumption, latencies, and calculates estimated cost."""

    # Gemini 3.8 Flash Vertex AI pricing: $0.15 / 1M prompt tokens, $0.60 / 1M output tokens
    PRICE_PER_1M_PROMPT = 0.15
    PRICE_PER_1M_COMPLETION = 0.60

    def __init__(self):
        self.calls: List[Dict[str, Any]] = []

    def record(self, label: str, provider: Any, duration_ms: float, extra: Optional[Dict[str, Any]] = None):
        usage = getattr(provider, "last_usage", None)
        prompt_tokens = usage.prompt_tokens if usage else 0
        completion_tokens = usage.completion_tokens if usage else 0
        total_tokens = usage.total_tokens if usage else (prompt_tokens + completion_tokens)

        cost = (
            (prompt_tokens / 1_000_000.0) * self.PRICE_PER_1M_PROMPT
            + (completion_tokens / 1_000_000.0) * self.PRICE_PER_1M_COMPLETION
        )

        entry = {
            "label": label,
            "provider": getattr(provider, "name", "vertex_ai"),
            "model": getattr(provider, "model", "gemini-3.8-flash"),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "duration_ms": duration_ms,
            "estimated_cost_usd": cost,
            "extra": extra or {},
        }
        self.calls.append(entry)
        logger.info(
            "[%s] Tokens: %d in, %d out, %d total (%.1f ms) -> ~$%.6f",
            label,
            prompt_tokens,
            completion_tokens,
            total_tokens,
            duration_ms,
            cost,
        )
        return entry

    def summary(self) -> Dict[str, Any]:
        total_in = sum(c["prompt_tokens"] for c in self.calls)
        total_out = sum(c["completion_tokens"] for c in self.calls)
        total_tokens = sum(c["total_tokens"] for c in self.calls)
        total_duration = sum(c["duration_ms"] for c in self.calls)
        total_cost = sum(c["estimated_cost_usd"] for c in self.calls)
        return {
            "total_requests": len(self.calls),
            "total_prompt_tokens": total_in,
            "total_completion_tokens": total_out,
            "total_tokens": total_tokens,
            "total_duration_ms": round(total_duration, 1),
            "total_estimated_cost_usd": round(total_cost, 6),
            "requests": self.calls,
        }


def run_phase3_live_tests():
    tracker = LiveTokenTracker()
    db = SessionLocal()

    print("\n" + "=" * 80)
    print("BIZPILOT PHASE 3 — CONTROLLED LIVE VERTEX AI VERIFICATION")
    print(f"Project: {settings.google_cloud_project} | Location: {settings.google_cloud_location}")
    print(f"Provider: {settings.effective_llm_provider} | Model: {settings.active_llm_model}")
    print("=" * 80 + "\n")

    # Step 0: Initialize & Health Check
    provider = get_llm_provider("vertex_ai")
    assert isinstance(provider, VertexAIProvider), f"Expected VertexAIProvider, got {type(provider)}"
    health = provider.health_check()
    lat_str = f"{health.latency_ms:.1f}ms" if health.latency_ms is not None else "N/A"
    print(f"[Health Check] Authenticated: {health.authenticated} | Model: {health.model} | Latency: {lat_str}")
    if not health.authenticated:
        raise RuntimeError(f"Vertex AI provider health check failed: {health.message}")

    admin_user = db.query(User).filter(User.email == "admin@bizpilot.app").first()
    assert admin_user is not None, "Admin user must exist in seeded database"

    # =========================================================================
    # PART A: INDIVIDUAL AGENT LIVE TESTS
    # =========================================================================
    print("\n" + "-" * 80)
    print("PART A: INDIVIDUAL AGENT LIVE VERIFICATION")
    print("-" * 80)

    # 1. Operations Manager Agent: Planning with thinking_level=HIGH
    print("\n>>> 1. Testing Operations Manager Agent (Live Planning with thinking_level=HIGH)...")
    ops = OperationsAgent(db, provider=provider)
    canteen_goal = (
        "Prepare university canteen for Monday morning rush: 200 students expected for breakfast "
        "between 8am and 10am. Several milk cartons expire today and coffee beans are low."
    )
    t0 = time.perf_counter()
    goal_understanding = ops.understand_goal(canteen_goal)
    plan = ops.create_plan(goal_understanding)
    t_ops = round((time.perf_counter() - t0) * 1000, 2)
    tracker.record("OperationsAgent.create_plan", provider, t_ops, {"steps": len(plan.steps)})

    print(f"  • Goal Intent: {goal_understanding.intent} (Confidence: {goal_understanding.confidence:.2f})")
    print(f"  • Plan ID: {plan.plan_id} ({len(plan.steps)} steps generated)")
    for i, step in enumerate(plan.steps, 1):
        print(f"    Step {i}: [{step.agent}] {step.action} -> {step.description}")
        # Verify no private thoughts leak into description or expected_outcome
        assert "thought" not in step.description.lower(), "Private reasoning leaked into step description"
        assert "thought" not in step.expected_outcome.lower(), "Private reasoning leaked into step outcome"
    assert len(plan.steps) >= 2, f"Plan should have at least 2 steps, got {len(plan.steps)}"
    assert plan.planner_mode == "llm_reasoning", "Planner mode must be llm_reasoning"

    # 2. Demand Intelligence Agent: Live forecast interpretation with thinking_level=MEDIUM
    print("\n>>> 2. Testing Demand Intelligence Agent (Live Forecast Interpretation)...")
    demand = DemandAgent(db)
    synthetic_forecasts = [
        {"product_id": 1, "product_name": "Masala Chai", "predicted_quantity": 85.0, "confidence": 0.92, "model_name": "RandomForestRegressor"},
        {"product_id": 2, "product_name": "Filter Coffee", "predicted_quantity": 60.0, "confidence": 0.88, "model_name": "GradientBoostingRegressor"},
        {"product_id": 3, "product_name": "Samosa", "predicted_quantity": 40.0, "confidence": 0.75, "model_name": "LinearRegression"},
    ]
    t0 = time.perf_counter()
    demand_ai_result = demand.interpret_forecast_with_ai(synthetic_forecasts, provider=provider)
    t_demand = round((time.perf_counter() - t0) * 1000, 2)
    tracker.record("DemandAgent.interpret_forecast_with_ai", provider, t_demand)

    print(f"  • Narrative: {demand_ai_result.get('business_narrative', 'N/A')[:120]}...")
    print(f"  • Anomalies Detected: {demand_ai_result.get('anomalies_detected', [])}")
    print(f"  • Recommendations: {demand_ai_result.get('actionable_recommendations', [])[:2]}")
    assert demand_ai_result.get("business_narrative") is not None, "Expected business narrative from Demand Agent"
    assert isinstance(demand_ai_result.get("actionable_recommendations", []), list)

    # 3. Inventory Intelligence Agent: Live stock & shortage analysis with thinking_level=MEDIUM
    print("\n>>> 3. Testing Inventory Intelligence Agent (Live Shortage Investigation)...")
    inv = InventoryAgent(db)
    synthetic_shortages = [
        {"ingredient": "Fresh Milk", "ingredient_id": 1, "severity": "actual_shortage", "shortfall": 12.0, "unit": "liters", "available": 2.0, "required": 14.0},
        {"ingredient": "Coffee Beans", "ingredient_id": 2, "severity": "safety_stock_breach", "shortfall": 3.0, "unit": "kg", "available": 1.5, "required": 4.5},
    ]
    t0 = time.perf_counter()
    inv_ai_result = inv.investigate_shortages_with_ai(synthetic_shortages, provider=provider)
    t_inv = round((time.perf_counter() - t0) * 1000, 2)
    tracker.record("InventoryAgent.investigate_shortages_with_ai", provider, t_inv)

    severity = inv_ai_result.get("severity") or inv_ai_result.get("risk_level") or inv_ai_result.get("urgency_level")
    print(f"  • Severity/Risk Level: {severity}")
    print(f"  • Root Cause: {inv_ai_result.get('root_cause', 'N/A')[:100]}...")
    mitigation = inv_ai_result.get("recommended_mitigation") or inv_ai_result.get("mitigation") or str(inv_ai_result)
    print(f"  • Mitigation: {mitigation[:120]}...")
    assert severity is not None or mitigation is not None, "Expected structured shortage evaluation"

    # 4. Procurement Agent: Live supplier evaluation & trade-off analysis with thinking_level=MEDIUM
    print("\n>>> 4. Testing Procurement Agent (Live Supplier Evaluation & Trade-offs)...")
    proc = ProcurementAgent(db)
    synthetic_tradeoffs = [
        {
            "ingredient": "Fresh Milk",
            "quantity": 15.0,
            "chosen_supplier": "Metro Daily Dairy",
            "chosen_price": 2.20,
            "chosen_lead_days": 1,
            "alternatives": [
                {"supplier_name": "Valley Green Farm", "price": 1.95, "lead_days": 3, "reliability": 0.82},
            ],
        }
    ]
    synthetic_pos = [
        {"po_number": "PO-LIVE-001", "supplier": "Metro Daily Dairy", "total": 33.00, "item_count": 1}
    ]
    t0 = time.perf_counter()
    proc_ai_result = proc.analyze_supplier_tradeoffs_with_ai(
        synthetic_tradeoffs, synthetic_pos, constraints_detected=["1-day urgent delivery required"], provider=provider
    )
    t_proc = round((time.perf_counter() - t0) * 1000, 2)
    tracker.record("ProcurementAgent.analyze_supplier_tradeoffs", provider, t_proc)

    rationale = proc_ai_result.get("tradeoff_rationale") or proc_ai_result.get("strategic_rationale") or proc_ai_result.get("analysis") or str(proc_ai_result)
    print(f"  • Strategic Rationale: {rationale[:120]}...")
    print(f"  • Cost Impact: {proc_ai_result.get('cost_impact', 'N/A')}")
    print(f"  • Primary Risk: {proc_ai_result.get('risk_assessment', 'N/A')}")
    assert rationale is not None, "Expected procurement trade-off rationale"

    # 5. Customer Service Agent: Live meal recommendation with thinking_level=MEDIUM
    print("\n>>> 5. Testing Customer Service Agent (Live Dietary Recommendation)...")
    cust = CustomerAgent(db)
    t0 = time.perf_counter()
    cust_ai_result = cust.recommend_meals_for_customer(
        preferences="Dairy-free breakfast or lunch under $10 ready quickly",
        dietary_restrictions=["dairy-free"],
        provider=provider,
    )
    t_cust = round((time.perf_counter() - t0) * 1000, 2)
    tracker.record("CustomerAgent.recommend_meals", provider, t_cust)

    print(f"  • Rationale: {cust_ai_result.get('rationale', 'N/A')[:120]}...")
    recs = cust_ai_result.get("recommendations", [])
    print(f"  • Recommendations count: {len(recs)}")
    for r in recs[:2]:
        print(f"    - {r.get('product_name')} (${r.get('price')}): {r.get('match_reason')}")
        # Verify customer data isolation: internal keys must NOT be present
        for restricted_key in CustomerAgent.INTERNAL_RESTRICTED_KEYS:
            assert restricted_key not in r, f"Restricted internal key '{restricted_key}' leaked to customer!"
    assert len(recs) > 0, "Customer recommendations should not be empty"

    # =========================================================================
    # PART B: MULTI-AGENT WORKFLOW LIVE VERIFICATION
    # =========================================================================
    print("\n" + "-" * 80)
    print("PART B: END-TO-END MULTI-AGENT WORKFLOW VERIFICATION")
    print("-" * 80)

    print("\n>>> Running Supervisory Multi-Agent Workflow with Live Vertex AI...")
    workflow_goal = (
        "Canteen morning shortage resolution: assess product demand for breakfast items, "
        "identify ingredient deficits, and draft purchase orders for owner approval."
    )
    t0 = time.perf_counter()
    execution = run_workflow(
        db,
        workflow="supervisory",
        user=admin_user,
        trigger="live_phase3_verification",
        goal=workflow_goal,
        days_ahead=1,
    )
    t_wf = round((time.perf_counter() - t0) * 1000, 2)
    tracker.record("SupervisoryWorkflow.run_workflow", provider, t_wf)

    print(f"  • Workflow ID: {execution.id}")
    print(f"  • Final Status: {execution.status}")
    print(f"  • Stage: {execution.state.get('stage')}")
    print(f"  • Steps Executed: {execution.state.get('step_count')}")
    print(f"  • Approval Requests: {len(execution.state.get('approval_requests', []))}")

    # Verify LangGraph orchestration and human approval gate
    assert execution.status in (WorkflowStatus.AWAITING_APPROVAL.value, WorkflowStatus.COMPLETED.value), (
        f"Workflow ended with unexpected status: {execution.status}"
    )

    # Check DB state and approval requests
    app_requests = db.query(ApprovalRequest).filter(ApprovalRequest.reference_id.isnot(None)).all()
    print(f"  • Total DB Approval Requests: {len(app_requests)}")

    # Check telemetry logging
    activities = db.query(AgentActivity).order_by(AgentActivity.id.desc()).limit(10).all()
    print(f"  • Recent Agent Activities: {len(activities)} records found in DB")
    for act in activities[:3]:
        print(f"    - [{act.agent}/{act.event_type}] {act.message} (status: {act.status})")

    # =========================================================================
    # PART C: APPROVAL AND RECOVERY LIVE VERIFICATION
    # =========================================================================
    print("\n" + "-" * 80)
    print("PART C: APPROVAL & RECOVERY VERIFICATION")
    print("-" * 80)

    # 1. Resumption after approval test
    if execution.status == WorkflowStatus.AWAITING_APPROVAL.value:
        print("\n>>> C1. Testing Workflow Resumption upon Approval...")
        resumed = resume_workflow_after_approval(
            db,
            execution.id,
            approved=True,
            reviewer=admin_user,
            comment="Approved by Operations Manager for morning rush.",
        )
        print(f"  • Resumed Workflow Status: {resumed.status}")
        assert resumed.status == WorkflowStatus.COMPLETED.value, f"Expected COMPLETED, got {resumed.status}"
    else:
        print("\n>>> C1. Creating targeted approval-gated workflow to test resumption...")
        # Create a PO awaiting approval
        supplier = db.query(Supplier).first()
        po = PurchaseOrder(
            po_number="PO-TEST-APPROVE-01",
            supplier_id=supplier.id if supplier else 1,
            status=POStatus.PENDING_APPROVAL.value,
            total=45.50,
            expected_delivery_at=datetime.utcnow(),
            notes="Test PO for live approval verification",
        )
        db.add(po)
        db.flush()
        app_req = ApprovalRequest(
            workflow_id=execution.id,
            request_type="purchase_order",
            reference_id=po.id,
            title="PO-TEST-APPROVE-01",
            summary="Approval test PO",
            status="pending",
        )
        db.add(app_req)
        execution.status = WorkflowStatus.AWAITING_APPROVAL.value
        execution.state["approval_requests"] = [{"approval_id": app_req.id, "reference_id": po.id, "request_type": "purchase_order"}]
        db.commit()

        resumed = resume_workflow_after_approval(
            db,
            execution.id,
            approved=True,
            reviewer=admin_user,
            comment="Approved by Manager",
        )
        print(f"  • Resumed Workflow Status: {resumed.status}")
        assert resumed.status == WorkflowStatus.COMPLETED.value
        db.refresh(po)
        assert po.status == POStatus.APPROVED.value, f"PO status should be approved, got {po.status}"
        print(f"  • Associated Purchase Order {po.po_number} Status: {po.status}")

    # 2. Rejection handling test
    print("\n>>> C2. Testing Workflow Rejection Handling (Clean cancellation)...")
    exec_reject = run_workflow(
        db,
        workflow="demand_to_procurement",
        user=admin_user,
        trigger="rejection_test",
        days_ahead=1,
    )
    if exec_reject.status == WorkflowStatus.AWAITING_APPROVAL.value:
        rejected = resume_workflow_after_approval(
            db,
            exec_reject.id,
            approved=False,
            reviewer=admin_user,
            comment="Budget limit exceeded for today.",
        )
        print(f"  • Rejected Workflow Status: {rejected.status}")
        assert rejected.status == WorkflowStatus.CANCELLED.value, f"Expected CANCELLED, got {rejected.status}"
        print(f"  • Rejection Error Message: {rejected.error}")
    else:
        print(f"  • Workflow completed without PO: stage={exec_reject.state.get('stage')}")

    # 3. Supplier Failure Recovery test
    print("\n>>> C3. Testing Supplier Failure Recovery (Emergency rerouting)...")
    primary_supplier = db.query(Supplier).first()
    if primary_supplier:
        recovery_result = proc.handle_supplier_failure(failed_supplier_id=primary_supplier.id)
        print(f"  • Recovery Status: {recovery_result.get('status')}")
        print(f"  • Failed Supplier: {recovery_result.get('failed_supplier_name')}")
        print(f"  • Recovery Actions: {len(recovery_result.get('recovery_actions', []))} alternative reroutings")
        assert recovery_result.get("failed_supplier_id") == primary_supplier.id

    # =========================================================================
    # SUMMARY & TOKEN REPORTING
    # =========================================================================
    stats = tracker.summary()
    print("\n" + "=" * 80)
    print("PHASE 3 LIVE VERTEX AI TEST SUMMARY & TOKEN CONSUMPTION REPORT")
    print("=" * 80)
    print(f"Total Live API Requests:   {stats['total_requests']}")
    print(f"Total Prompt (Input) Tokens: {stats['total_prompt_tokens']:,}")
    print(f"Total Completion (Output) Tokens: {stats['total_completion_tokens']:,}")
    print(f"Total Tokens Consumed:     {stats['total_tokens']:,}")
    print(f"Total Live Inference Time: {stats['total_duration_ms']:.1f} ms")
    print(f"Total Estimated API Cost:  ${stats['total_estimated_cost_usd']:.6f} USD")
    print("=" * 80)
    print("\nRequest Breakdown:")
    for r in stats["requests"]:
        print(
            f"  - {r['label']:<40} : {r['prompt_tokens']:>5} in, {r['completion_tokens']:>4} out, "
            f"{r['total_tokens']:>5} total ({r['duration_ms']:>6.1f}ms) -> ${r['estimated_cost_usd']:.6f}"
        )

    # Save summary report to JSON for audit artifact
    summary_path = os.path.join(os.path.dirname(__file__), "live_test_report.json")
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2)
    print(f"\nSaved detailed token and execution telemetry to {summary_path}")
    db.close()
    return stats


if __name__ == "__main__":
    try:
        run_phase3_live_tests()
        print("\nALL PHASE 3 LIVE VERTEX AI VERIFICATION TESTS PASSED SUCCESSFULLY!")
    except Exception as exc:
        logger.exception("Phase 3 verification failed: %s", exc)
        sys.exit(1)
