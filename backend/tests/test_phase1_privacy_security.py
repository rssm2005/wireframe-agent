"""Phase 1 — P0 Privacy, Secret Hygiene, Outbound Guard, Routing, Auth & CORS Tests."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from adapters.base import ExtractedModelMetadata, RawFieldMetadata
from agents.cds_data_service import CDSDataPreviewService, LlmDataSharingPolicy
from agents.cds_understanding import CDSDataUnderstandingEngine
from agents.classifier import classify_model
from agents.filter_recommender import recommend_input_filters
from agents.kpi_recommender import recommend_kpis
from agents.llm_dashboard_designer import LLMDashboardDesigner
from clients import llm_client
from pipeline import planner


def _build_sample_classified_model():
    extracted = ExtractedModelMetadata(
        model_id="C_TEST_SALES",
        space_id="SAP_100",
        display_name="Test Sales Analytical View",
        description="Generic test CDS view",
        source_type="s4hana_cds",
        is_sample=True,
        entity_name="C_TEST_SALES",
        fields=[
            RawFieldMetadata(
                technical_name="Customer",
                label="Customer",
                data_type="string",
                edm_type="Edm.String",
                is_key=True,
                annotations={"Analytics.Dimension": True, "Common.SemanticObject": "Customer"},
            ),
            RawFieldMetadata(
                technical_name="CalendarYearMonth",
                label="Calendar Year/Month",
                data_type="string",
                edm_type="Edm.String",
                annotations={"Analytics.Dimension": True, "Common.IsCalendarYearMonth": True},
            ),
            RawFieldMetadata(
                technical_name="NetAmount",
                label="Net Amount",
                data_type="decimal",
                edm_type="Edm.Decimal",
                aggregation="SUM",
                currency_field="TransactionCurrency",
                annotations={"Analytics.Measure": True, "sap:aggregation-role": "measure"},
            ),
            RawFieldMetadata(
                technical_name="TransactionCurrency",
                label="Transaction Currency",
                data_type="string",
                edm_type="Edm.String",
                annotations={"Common.IsCurrency": True},
            ),
        ],
    )
    return classify_model(extracted)


# ---------------------------------------------------------------------------
# A. Sentinel privacy test across v1 recommenders & v2 planner
# ---------------------------------------------------------------------------
def test_sentinel_never_reaches_external_llm_prompts(monkeypatch):
    sentinel = "SECRET_CUSTOMER_9999"
    actual_rows = [
        {
            "Customer": sentinel,
            "CalendarYearMonth": "202601",
            "NetAmount": 12345.67,
            "TransactionCurrency": "USD",
            "__lineage": "actual",
        }
    ]
    model = _build_sample_classified_model()
    understanding = CDSDataUnderstandingEngine().analyze(model, actual_rows, lineage_scope="actual_only")

    captured_prompts = []

    def _fake_llm(system_prompt: str, user_prompt: str, deadline_monotonic=None):
        llm_client.assert_no_business_records(system_prompt, user_prompt)
        captured_prompts.append((system_prompt, user_prompt))
        return llm_client.LLMGenerationResult(
            generated_text=json.dumps({"kpis": [], "charts": [], "filters": []}),
            provider="mock",
            model="mock-model",
            success=True,
            attempts=1,
        )

    monkeypatch.setattr("agents.kpi_recommender.generate_recommendation_with_meta", _fake_llm)
    monkeypatch.setattr("agents.filter_recommender.generate_recommendation_with_meta", _fake_llm)
    monkeypatch.setattr("pipeline.planner.generate_recommendation_with_meta", _fake_llm)
    monkeypatch.setattr("agents.llm_dashboard_designer.generate_recommendation", lambda s, u: (llm_client.assert_no_business_records(s, u) or captured_prompts.append((s, u)) or "{}"))

    # Trigger v1 KPI, filter, designer, and v2 planner paths
    recommend_kpis(model)
    recommend_input_filters(model, understanding)
    LLMDashboardDesigner().design([model], {model.model_id: understanding}, [], "")
    bp = planner.blueprint(model, actual_rows)

    assert bp["sampleRowsSent"] == 0
    for sys_p, usr_p in captured_prompts:
        assert sentinel not in sys_p
        assert sentinel not in usr_p


# ---------------------------------------------------------------------------
# B. Forced privacy test: LLM_SEND_SAMPLE_ROWS=true still sends 0 rows
# ---------------------------------------------------------------------------
def test_v2_planner_ignores_llm_send_sample_rows_true(monkeypatch):
    monkeypatch.setenv("LLM_SEND_SAMPLE_ROWS", "true")
    model = _build_sample_classified_model()
    sentinel = "SECRET_CUSTOMER_9999"
    rows = [{"Customer": sentinel, "CalendarYearMonth": "202601", "NetAmount": 999.0}]

    seen = {}

    def _fake_llm(system_prompt: str, user_prompt: str, deadline_monotonic=None):
        seen["system"] = system_prompt
        seen["user"] = user_prompt
        return llm_client.LLMGenerationResult(
            generated_text=json.dumps({"title": "Test", "kpis": [], "charts": [], "filters": []}),
            provider="mock",
            model="mock-model",
            success=True,
            attempts=1,
        )

    monkeypatch.setattr(planner, "generate_recommendation_with_meta", _fake_llm)
    # Bypass disk cache so call_llm is always invoked
    monkeypatch.setattr(planner, "CACHE", Path("/nonexistent_cache_dir_for_test"))

    bp = planner.blueprint(model, rows)
    assert bp["sampleRowsSent"] == 0
    if "user" in seen:
        assert sentinel not in seen["user"]
        assert '"sample_rows"' not in seen["user"]


# ---------------------------------------------------------------------------
# C. Request override test: allow_raw_rows_to_llm=true is coerced to False
# ---------------------------------------------------------------------------
def test_privacy_policy_always_enforces_false_for_raw_rows():
    policy = LlmDataSharingPolicy(allow_raw_rows_to_llm=True, admin_approved_for_llm=True)
    assert policy.allow_raw_rows_to_llm is False
    assert policy.admin_approved_for_llm is False

    model = _build_sample_classified_model()
    svc = CDSDataPreviewService()
    report = svc.apply_privacy_policy(
        rows=[{"Customer": "SECRET_CUSTOMER_9999", "NetAmount": 500.0}],
        classified_model=model,
        policy=policy,
    )
    assert report["llm_rows_exposed"] == 0
    assert report["sanitized_rows_preview"] == []
    assert report["policy"]["allow_raw_rows_to_llm"] is False
    assert report["policy"]["admin_approved_for_llm"] is False


# ---------------------------------------------------------------------------
# D. Outbound privacy guard tests
# ---------------------------------------------------------------------------
def test_outbound_privacy_guard_blocks_row_collections_and_allows_metadata():
    bad_payload = json.dumps({"sample_rows": [{"Customer": "SECRET_CUSTOMER_9999"}]})
    with pytest.raises(llm_client.LLMPrivacyViolationError):
        llm_client.assert_no_business_records("system", bad_payload)

    bad_actual = json.dumps({"actual_rows": [{"NetAmount": 100}]})
    with pytest.raises(llm_client.LLMPrivacyViolationError):
        llm_client.assert_no_business_records("system", bad_actual)

    # Legitimate metadata & aggregate statistics must pass
    good_payload = json.dumps({
        "model_id": "C_TEST_SALES",
        "data_rows_included": 0,
        "measures": [{"technical_name": "NetAmount", "label": "Net Amount"}],
        "dimensions": [{"technical_name": "Customer", "cardinality": 12}],
    })
    llm_client.assert_no_business_records("system", good_payload)


# ---------------------------------------------------------------------------
# E. Configuration test: .env.example must never be loaded at runtime
# ---------------------------------------------------------------------------
def test_config_does_not_load_keys_from_env_example(tmp_path, monkeypatch):
    # Clear env vars in current process
    for k in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(k, raising=False)

    fake_backend = tmp_path / "backend"
    fake_backend.mkdir()
    fake_example = fake_backend / ".env.example"
    fake_example.write_text(
        "GEMINI_API_KEY=DUMMY_KEY_DO_NOT_LOAD\n"
        "GROQ_API_KEY=DUMMY_GROQ_DO_NOT_LOAD\n"
        "OPENROUTER_API_KEY=DUMMY_OR_DO_NOT_LOAD\n",
        encoding="utf-8",
    )

    config_src = (BACKEND_DIR / "config.py").read_text(encoding="utf-8")
    fake_config_path = fake_backend / "config.py"
    fake_config_path.write_text(config_src, encoding="utf-8")

    spec = importlib.util.spec_from_file_location("isolated_config_test", fake_config_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)

    assert mod.GEMINI_API_KEY is None
    assert mod.GROQ_API_KEY is None
    assert mod.OPENROUTER_API_KEY is None
    assert mod.LLM_SEND_SAMPLE_ROWS is False


# ---------------------------------------------------------------------------
# F. Provider routing test: v2 planner routes through clients.llm_client
# ---------------------------------------------------------------------------
def test_v2_planner_routes_through_central_llm_client(monkeypatch):
    mock_fn = MagicMock(
        return_value=llm_client.LLMGenerationResult(
            generated_text=json.dumps({"title": "Routed", "kpis": [], "charts": [], "filters": []}),
            provider="gemini",
            model="gemini-2.5-flash",
            success=True,
            attempts=1,
        )
    )
    monkeypatch.setattr(planner, "generate_recommendation_with_meta", mock_fn)
    parsed, model_name, errors = planner.call_llm('{"view":"C_TEST","data_rows_included":0}')

    mock_fn.assert_called_once()
    assert parsed["title"] == "Routed"
    assert model_name == "gemini-2.5-flash"
    assert errors == []


# ---------------------------------------------------------------------------
# G. Authentication & CORS tests
# ---------------------------------------------------------------------------
def test_api_auth_middleware_enforces_token(monkeypatch):
    import config
    import main

    monkeypatch.setattr(config, "API_AUTH_TOKEN", "test-secret-token-value")
    client = TestClient(main.app)

    # /health stays public
    assert client.get("/health").status_code == 200

    # Protected API route rejects missing & invalid tokens
    assert client.get("/api/v1/cds/status").status_code == 401
    assert client.get("/api/v1/cds/status", headers={"Authorization": "Bearer wrong-token"}).status_code == 401

    # Valid Bearer or X-API-Key token succeeds
    assert client.get("/api/v1/cds/status", headers={"Authorization": "Bearer test-secret-token-value"}).status_code == 200
    assert client.get("/api/v1/cds/status", headers={"X-API-Key": "test-secret-token-value"}).status_code == 200


def test_cors_allows_only_configured_origins():
    import config
    import main

    assert "*" not in config.ALLOWED_ORIGINS
    client = TestClient(main.app)

    allowed = client.options(
        "/api/v1/cds/status",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"

    disallowed = client.options(
        "/api/v1/cds/status",
        headers={
            "Origin": "https://evil.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert disallowed.headers.get("access-control-allow-origin") is None
