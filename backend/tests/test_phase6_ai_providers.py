"""Phase 6 tests: Multi-Provider AI Architecture, Tool Calling Safety, Specialized Agents, and Observability."""
from __future__ import annotations

import os
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.agents.customer_agent import CustomerAgent
from app.agents.demand_agent import DemandAgent
from app.agents.gcp_verifier import verify_gcp_setup
from app.agents.inventory_agent import InventoryAgent
from app.agents.llm import run_llm_agent
from app.agents.llm_supervisory import (
    LLMDynamicReplanner,
    LLMGoalPlanner,
    LLMPlanGenerator,
    LLMResultEvaluator,
)
from app.agents.operations_agent import OperationsAgent
from app.agents.procurement_agent import ProcurementAgent
from app.agents.providers import (
    GeminiDeveloperProvider,
    LLMAuthenticationError,
    LLMError,
    LLMProvider,
    LLMProviderUnavailableError,
    LLMQuotaError,
    MockProvider,
    OllamaProvider,
    ToolCall,
    VertexAIProvider,
    get_llm_provider,
)
from app.agents.workflows import run_workflow
from app.config import settings
from app.models.intelligence import AgentActivity
from app.models.user import User
from app.schemas.ai import GoalUnderstanding, PlanStep, StepEvaluation, SupervisoryPlan
from app.tools.registry import ToolContext


@pytest.fixture()
def restore_llm_config():
    orig_provider = settings.llm_provider
    orig_gemini_key = settings.gemini_api_key
    orig_vertex_project = settings.google_cloud_project
    orig_ollama_url = settings.ollama_base_url
    yield
    settings.llm_provider = orig_provider
    settings.gemini_api_key = orig_gemini_key
    settings.google_cloud_project = orig_vertex_project
    settings.ollama_base_url = orig_ollama_url


# 1. Multi-provider abstraction & factory switching
def test_provider_factory_switches_between_supported_providers():
    for name, cls in [
        ("mock", MockProvider),
        ("gemini", GeminiDeveloperProvider),
        ("vertex_ai", VertexAIProvider),
        ("ollama", OllamaProvider),
    ]:
        prov = get_llm_provider(name)
        assert isinstance(prov, LLMProvider)
        assert isinstance(prov, cls)
        assert prov.name == name


# 2. MockProvider text, structured output, tool calling, and token tracking
def test_mock_provider_capabilities_and_telemetry():
    mock = MockProvider()
    text_res = mock.generate_text("Analyze today's coffee sales velocity")
    assert text_res.provider == "mock"
    assert text_res.is_mock is True
    assert text_res.token_usage.total_tokens > 0
    assert text_res.duration_ms >= 0.0

    goal_data = mock.generate_structured("Plan 7-day inventory replenishment for coffee", schema=GoalUnderstanding)
    assert goal_data["intent"] == "demand_and_supply"
    assert goal_data["mode"] == "llm_reasoning"

    tool_res = mock.generate_with_tools(
        messages=[{"role": "user", "content": "Show low stock inventory items"}],
        tools=[{"name": "get_inventory_status", "description": "stock", "parameters": {"type": "object", "properties": {}}}],
    )
    assert len(tool_res.tool_calls) == 1
    assert tool_res.tool_calls[0].name == "get_inventory_status"
    assert mock.health_check().status == "healthy"


# 3. Gemini Developer API provider unit tests (missing key, text, structured, tool call, retry/quota)
def test_gemini_provider_missing_key_raises_auth_error():
    prov = GeminiDeveloperProvider(api_key="")
    health = prov.health_check()
    assert health.status == "unconfigured"
    assert health.authenticated is False
    with pytest.raises(LLMAuthenticationError, match="GEMINI_API_KEY"):
        prov.generate_text("Hello")


def test_gemini_provider_with_mocked_sdk_client():
    fake_usage = SimpleNamespace(prompt_token_count=12, candidates_token_count=8, total_token_count=20)
    fake_part_fc = SimpleNamespace(function_call=SimpleNamespace(name="get_inventory_status", args={"low_only": True}), text=None)
    fake_fc_resp = SimpleNamespace(
        text="",
        usage_metadata=fake_usage,
        candidates=[SimpleNamespace(content=SimpleNamespace(parts=[fake_part_fc]))],
    )
    fake_text_resp = SimpleNamespace(
        text='{"intent": "demand_and_supply", "horizon_days": 3}',
        usage_metadata=fake_usage,
        candidates=[SimpleNamespace(content=SimpleNamespace(parts=[SimpleNamespace(function_call=None, text="OK")]))],
    )

    fake_client = MagicMock()
    fake_client.models.generate_content.side_effect = [fake_text_resp, fake_fc_resp]

    prov = GeminiDeveloperProvider(api_key="fake-gemini-key", model="gemini-2.5-flash")
    prov._client = fake_client

    structured = prov.generate_structured("Parse goal", schema=GoalUnderstanding)
    assert structured["intent"] == "demand_and_supply"
    assert prov.last_usage.total_tokens == 20

    res = prov.generate_with_tools(
        messages=[{"role": "user", "content": "Check low stock"}],
        tools=[{"name": "get_inventory_status", "description": "stock", "parameters": {"type": "OBJECT", "properties": {}}}],
    )
    assert res.provider == "gemini"
    assert res.model == "gemini-2.5-flash"
    assert len(res.tool_calls) == 1
    assert res.tool_calls[0].name == "get_inventory_status"
    assert res.is_mock is False


def test_gemini_provider_rate_limit_retries_and_raises_quota_error(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _s: None)
    fake_client = MagicMock()
    fake_client.models.generate_content.side_effect = RuntimeError("429 RESOURCE_EXHAUSTED quota")
    prov = GeminiDeveloperProvider(api_key="fake-key")
    prov._client = fake_client
    with pytest.raises(LLMQuotaError, match="quota"):
        prov.generate_text("Test rate limit")
    assert fake_client.models.generate_content.call_count == 3


# 4. Vertex AI / Enterprise Agent Platform unit tests & GCP credit verifier
def test_vertex_ai_provider_missing_adc_raises_auth_error(monkeypatch):
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    with patch.object(VertexAIProvider, "_check_credentials_present", return_value=False):
        prov = VertexAIProvider(project_id="bizpilot-516417", location="global")
        health = prov.health_check()
        assert health.status == "unconfigured"
        assert "bizpilot-516417" in health.message
        with pytest.raises(LLMAuthenticationError, match="gcloud auth application-default login"):
            prov.generate_text("Test vertex")


def test_vertex_ai_provider_client_and_gcp_verifier(monkeypatch):
    fake_usage = SimpleNamespace(prompt_token_count=15, candidates_token_count=10, total_token_count=25)
    fake_resp = SimpleNamespace(text="Vertex grounded answer", usage_metadata=fake_usage)
    fake_client = MagicMock()
    fake_client.models.generate_content.return_value = fake_resp

    with patch.object(VertexAIProvider, "_check_credentials_present", return_value=True):
        with patch("google.genai.Client", return_value=fake_client) as mock_client_cls:
            prov = VertexAIProvider(project_id="bizpilot-516417", location="global", model="gemini-2.5-flash")
            res = prov.generate_text("Summarize operations")
            mock_client_cls.assert_called_once_with(vertexai=True, project="bizpilot-516417", location="global")
            assert os.environ.get("GOOGLE_GENAI_USE_ENTERPRISE") == "true"
            assert res.provider == "vertex_ai"
            assert res.text == "Vertex grounded answer"
            assert res.token_usage.total_tokens == 25

    gcp = verify_gcp_setup("bizpilot-516417")
    assert gcp["project_id"] == "bizpilot-516417"
    assert "instructions" in gcp


# 5. Ollama provider unit tests (mocked httpx) & unreachable handling
def test_ollama_provider_unreachable_handling():
    prov = OllamaProvider(base_url="http://127.0.0.1:19999", model="llama3.2")
    health = prov.health_check()
    assert health.status == "unreachable"
    assert health.authenticated is False
    with pytest.raises(LLMProviderUnavailableError, match="ollama serve"):
        prov.generate_text("Hello local model")


def test_ollama_provider_with_mocked_http():
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {
        "message": {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"function": {"name": "get_menu", "arguments": {}}}
            ],
        },
        "prompt_eval_count": 18,
        "eval_count": 9,
    }
    mock_client_cm = MagicMock()
    mock_client_cm.__enter__.return_value.post.return_value = fake_resp

    with patch("httpx.Client", return_value=mock_client_cm):
        prov = OllamaProvider(base_url="http://localhost:11434", model="llama3.2")
        res = prov.generate_with_tools(
            messages=[{"role": "user", "content": "Show menu"}],
            tools=[{"name": "get_menu", "description": "menu", "parameters": {"type": "object", "properties": {}}}],
        )
        assert res.provider == "ollama"
        assert res.model == "llama3.2"
        assert res.token_usage.total_tokens == 27
        assert len(res.tool_calls) == 1
        assert res.tool_calls[0].name == "get_menu"


# 6. No silent mock substitution on live provider failure
def test_no_silent_mock_substitution_on_live_failure(client, tokens, restore_llm_config):
    settings.llm_provider = "gemini"
    settings.gemini_api_key = ""

    resp = client.post(
        "/api/ai/chat",
        headers=tokens["manager"],
        json={"message": "Show today's revenue", "history": []},
    )
    assert resp.status_code == 503
    assert "GEMINI_API_KEY" in resp.json()["detail"]


# 7. Tool calling safety, RBAC, and SQL isolation
def test_llm_tool_calling_enforces_rbac_and_rejects_arbitrary_sql(db, restore_llm_config):
    settings.llm_provider = "mock"
    customer = db.query(User).filter(User.role_name == "customer").first()
    staff = db.query(User).filter(User.role_name == "staff").first()

    # Adversarial mock trying to invoke restricted financial tool as customer
    bad_prov_cust = MockProvider(canned_tool_calls=[ToolCall(name="get_financials", arguments={"days": 7})])
    cust_ctx = ToolContext(user=customer, role="customer", db=db, channel="customer")
    res_cust = run_llm_agent(db, cust_ctx, "Tell me business profit", [], channel="customer", provider=bad_prov_cust)
    assert "error" in res_cust["tools_used"][0]["result_preview"].lower()

    # Adversarial mock trying to invoke arbitrary SQL or unknown tool as staff
    bad_prov_sql = MockProvider(canned_tool_calls=[ToolCall(name="execute_sql", arguments={"sql": "DROP TABLE users;"})])
    staff_ctx = ToolContext(user=staff, role="staff", db=db, channel="assistant")
    res_staff = run_llm_agent(db, staff_ctx, "Run SQL", [], channel="assistant", provider=bad_prov_sql)
    assert "unknown tool" in res_staff["tools_used"][0]["result_preview"].lower()

    # CustomerAgent direct tool loop strictly blocks unauthorized tools
    cust_agent = CustomerAgent(db)
    with pytest.raises(PermissionError):
        cust_agent.execute_authorized_tool("get_financials", {}, user=customer, channel="customer")


# 8. Operations Manager Agent LLM supervisory reasoning + approval gate enforcement
def test_operations_supervisory_llm_mode_and_approval_gate(db, restore_llm_config):
    settings.llm_provider = "mock"
    ops = OperationsAgent(db)
    assert isinstance(ops.planner, LLMGoalPlanner)
    assert isinstance(ops.generator, LLMPlanGenerator)
    assert isinstance(ops.evaluator, LLMResultEvaluator)
    assert isinstance(ops.replanner, LLMDynamicReplanner)

    goal = ops.understand_goal("Prepare supply replenishment for next 7 days")
    assert goal.mode == "llm_reasoning"

    plan = ops.create_plan(goal)
    assert plan.planner_mode == "llm_reasoning"
    assert len(plan.steps) >= 2

    # Evaluator MUST enforce approval gate even under LLM mode when pending POs exist
    step = PlanStep(step_id="step_3", agent="Procurement Agent", action="source_and_optimize")
    ev = ops.evaluate_step(step, {"purchase_orders": [{"po_number": "PO-999", "status": "pending_approval", "total": 250.0}]})
    assert ev.evaluator_mode == "llm_reasoning"
    assert ev.decision == "request_approval"


# 9. Specialized agents AI integration (Demand, Inventory, Procurement, Customer)
def test_all_specialized_agents_connect_to_ai_provider(db, restore_llm_config):
    settings.llm_provider = "mock"
    manager = db.query(User).filter(User.role_name == "manager").first()
    customer = db.query(User).filter(User.role_name == "customer").first()

    # Demand Agent retains statistical forecast + adds AI narrative
    demand = DemandAgent(db)
    fc = demand.forecast_with_intelligence(days_ahead=1)
    assert fc["inventory_handoff"]["model_mode"] == "llm_reasoning"
    assert fc["ai_narrative"]

    # Inventory Agent tool loop & AI investigation
    inv = InventoryAgent(db)
    inv_res = inv.investigate_with_tools("Check low stock inventory items right now", user=manager)
    assert inv_res["mode"] == "llm_reasoning"
    assert inv_res["provider"] == "mock"
    assert any(t["tool"] == "get_inventory_status" for t in inv_res["tools_used"])

    # Procurement Agent AI trade-off analysis & tool loop
    proc = ProcurementAgent(db)
    tradeoff = proc.analyze_supplier_tradeoffs_with_ai(
        alternatives_considered=[{"ingredient": "Coffee", "selected_supplier": "Primary Wholesaler"}],
        purchase_orders=[{"po_number": "PO-101", "supplier": "Primary Wholesaler", "total": 120.0}],
        constraints_detected=[],
    )
    assert "tradeoff_rationale" in tradeoff or "analysis" in tradeoff

    # Customer Agent conversational AI with sanitization
    cust = CustomerAgent(db)
    cust_res = cust.assist_customer_with_ai(customer, "What is available on the menu today?")
    assert cust_res["mode"] == "llm_reasoning"
    assert any(t["tool"] == "get_menu" for t in cust_res["tools_used"])
    assert "wholesale_price" not in str(cust_res)


# 10. Full supervisory workflow + Agent Activity Center observability APIs
def test_end_to_end_ai_workflow_and_observability_apis(client, tokens, db, restore_llm_config):
    settings.llm_provider = "mock"
    manager = db.query(User).filter(User.role_name == "manager").first()

    execution = run_workflow(
        db,
        workflow="supervisory_goal",
        user=manager,
        goal="Prepare stock and demand plan for the next week",
    )
    db.commit()

    # Verify /api/ai/status reports active mock provider (never leaks secret keys)
    status_resp = client.get("/api/ai/status", headers=tokens["manager"])
    assert status_resp.status_code == 200
    status_body = status_resp.json()
    assert status_body["provider"] == "mock"
    assert status_body["model"] == "mock-agent-brain-v1"

    # Verify /api/ai/providers/health RBAC (staff blocked, manager allowed)
    assert client.get("/api/ai/providers/health", headers=tokens["staff"]).status_code == 403
    health_resp = client.get("/api/ai/providers/health", headers=tokens["manager"])
    assert health_resp.status_code == 200
    assert set(health_resp.json()["providers"].keys()) == {"mock", "gemini", "vertex_ai", "ollama"}

    # Verify Agent Activity Center LLM observability endpoints
    agents_resp = client.get("/api/agents", headers=tokens["manager"])
    assert agents_resp.status_code == 200
    assert agents_resp.json()["ai_provider"] == "mock"
    assert agents_resp.json()["ai_mode"] == "llm_reasoning"

    wf_llm = client.get(f"/api/agents/workflows/{execution.id}/llm", headers=tokens["manager"])
    assert wf_llm.status_code == 200
    wf_llm_body = wf_llm.json()
    assert wf_llm_body["total_tokens"] > 0
    assert len(wf_llm_body["llm_calls"]) >= 1
    first_call = wf_llm_body["llm_calls"][0]
    assert first_call["provider"] == "mock"
    assert first_call["model"] == "mock-agent-brain-v1"
    assert first_call["workflow_id"] == execution.id

    global_llm = client.get("/api/agents/llm-executions", headers=tokens["manager"])
    assert global_llm.status_code == 200
    assert len(global_llm.json()["executions"]) >= 1


# 11. Thinking configuration and privacy tests for Gemini 3.8 Flash
def test_vertex_ai_thinking_config_defaults_and_privacy():
    from google.genai import types

    prov = VertexAIProvider(project_id="bizpilot-516417", default_thinking_level="MEDIUM")
    assert prov.default_thinking_level == "MEDIUM"

    default_cfg = prov._build_thinking_config()
    assert default_cfg.thinking_level == types.ThinkingLevel.MEDIUM
    assert default_cfg.include_thoughts is False

    high_cfg = prov._build_thinking_config("HIGH")
    assert high_cfg.thinking_level == types.ThinkingLevel.HIGH
    assert high_cfg.include_thoughts is False


def test_supervisory_planning_and_replanning_use_high_thinking():
    mock_llm = MagicMock()
    mock_llm.name = "vertex_ai"
    mock_llm.model = "gemini-3.8-flash"
    mock_llm.generate_structured.return_value = {
        "plan_id": "plan_test_high",
        "steps": [
            {
                "step_id": "step_1",
                "agent": "Demand Intelligence Agent",
                "action": "forecast_demand",
                "description": "Forecast",
                "required_tools": ["forecast_product_sales"],
                "input_payload": {"days_ahead": 3},
                "expected_outcome": "Forecast done",
            }
        ],
    }

    goal = GoalUnderstanding(
        raw_goal="Replenish coffee beans",
        intent="demand_and_supply",
        horizon_days=3,
    )
    generator = LLMPlanGenerator(provider=mock_llm)
    plan = generator.generate_plan(goal, ["Demand Intelligence Agent"])
    assert plan.plan_id == "plan_test_high"
    # Verify thinking_level="HIGH" was passed
    assert mock_llm.generate_structured.call_count == 1
    call_kwargs = mock_llm.generate_structured.call_args.kwargs
    assert call_kwargs.get("thinking_level") == "HIGH"

    # Test replanner
    failed_step = PlanStep(
        step_id="step_failed",
        agent="Procurement Agent",
        action="source_and_optimize",
        description="Source item",
        required_tools=[],
        input_payload={},
        expected_outcome="Stock ordered",
    )
    eval_step = StepEvaluation(
        step_id="step_failed",
        status="blocked",
        criteria_met=False,
        discovered_constraints=["Supplier out of stock"],
        decision="replan",
        summary="Supplier failed",
    )
    replanner = LLMDynamicReplanner(provider=mock_llm)
    mock_llm.generate_structured.return_value = {
        "plan_id": "replan_test_high",
        "steps": [
            {
                "step_id": "step_alt_1",
                "agent": "Procurement Agent",
                "action": "source_and_optimize",
            }
        ],
    }
    revised = replanner.replan(plan, failed_step, eval_step, {})
    assert revised.plan_id == f"{plan.plan_id}_ai_revised"
    replanner_kwargs = mock_llm.generate_structured.call_args.kwargs
    assert replanner_kwargs.get("thinking_level") == "HIGH"


def test_vertex_ai_generate_with_tools_filters_private_thoughts():
    fake_thought_part = SimpleNamespace(thought=True, text="Private inner reasoning scratchpad", function_call=None)
    fake_text_part = SimpleNamespace(thought=False, text="Executive operational summary", function_call=None)
    fake_fc_part = SimpleNamespace(thought=False, function_call=SimpleNamespace(name="get_inventory_status", args={"low_only": True}), text=None)
    fake_resp = SimpleNamespace(
        text="Executive operational summary",
        usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=15, total_token_count=25),
        candidates=[SimpleNamespace(content=SimpleNamespace(parts=[fake_thought_part, fake_text_part, fake_fc_part]))],
    )

    fake_client = MagicMock()
    fake_client.models.generate_content.return_value = fake_resp

    prov = VertexAIProvider(project_id="bizpilot-516417")
    prov._client = fake_client

    result = prov.generate_with_tools(
        messages=[{"role": "user", "content": "Check stock"}],
        tools=[{"name": "get_inventory_status", "description": "stock", "parameters": {}}],
    )

    assert result.text == "Executive operational summary"
    assert "Private inner reasoning scratchpad" not in result.text
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].name == "get_inventory_status"


# 12. Opt-in live integration test (never runs unless RUN_LIVE_AI_TESTS=1)
@pytest.mark.live
@pytest.mark.skipif(os.environ.get("RUN_LIVE_AI_TESTS") != "1", reason="Live AI calls require RUN_LIVE_AI_TESTS=1")
def test_live_provider_smoke():
    provider_name = os.environ.get("LIVE_TEST_PROVIDER", "gemini")
    prov = get_llm_provider(provider_name)
    health = prov.health_check()
    assert health.authenticated, f"Provider not authenticated: {health.message}"
    res = prov.generate_text("Reply with the single word OK.", max_output_tokens=10)
    assert "ok" in res.text.lower()
