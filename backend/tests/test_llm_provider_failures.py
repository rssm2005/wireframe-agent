"""Mocked tests for LLM provider fallback, error classification, chart parsing, and deadlines."""

import json
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import config
from agents.cds_multi_model import ChartRecommendationService
from agents.cds_understanding import CDSDataUnderstandingEngine
from agents.classifier import (
    Additivity,
    ClassificationSummary,
    ClassifiedField,
    ClassifiedModel,
    ClassifiedRole,
    DimensionCategory,
)
from clients import llm_client


def _http_err(status_code: int, message: str = "") -> requests.HTTPError:
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = {}
    return requests.HTTPError(message or f"HTTP {status_code}", response=resp)


def _setup_chain(monkeypatch):
    llm_client.reset_provider_health()
    monkeypatch.setattr(config, "PRIMARY_PROVIDER", "gemini")
    monkeypatch.setattr(config, "PRIMARY_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(config, "SECONDARY_PROVIDER", "gemini")
    monkeypatch.setattr(config, "SECONDARY_MODEL", "gemini-3.1-flash-lite")
    monkeypatch.setattr(config, "THIRD_PROVIDER", "groq")
    monkeypatch.setattr(config, "THIRD_MODEL", "llama-3.3-70b-versatile")
    monkeypatch.setattr(config, "FOURTH_PROVIDER", None)
    monkeypatch.setattr(config, "FOURTH_MODEL", None)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-gem-key")
    monkeypatch.setattr(config, "GEMINI_API_KEY_2", None)
    monkeypatch.setattr(config, "GROQ_API_KEY", "test-groq-key")
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
    monkeypatch.setattr(llm_client, "TRANSIENT_BACKOFF_SECONDS", 0.0)
    monkeypatch.setattr(llm_client, "TRANSIENT_RETRY_LIMIT", 1)


def _sample_chart_model() -> ClassifiedModel:
    m1 = ClassifiedField(
        technical_name="NetAmount", label="Net Amount", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE,
        aggregation="SUM", unit="EUR", kpi_suitable=True,
    )
    d1 = ClassifiedField(
        technical_name="YearMonth", label="Year-Month", data_type="string",
        role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.TIME,
    )
    return ClassifiedModel(
        model_id="ZI_CHART_TEST", space_id="SAP_100", display_name="Chart Test",
        source_type="s4hana_cds", entity_name="ZI_CHART_TEST",
        fields=[m1, d1], measures=[m1], dimensions=[d1], time_dimensions=[d1],
        kpi_suitable_measures=[m1],
        summary=ClassificationSummary(
            total_fields=2, measure_count=1, kpi_suitable_measure_count=1,
            hidden_measure_count=0, dimension_count=1, time_dimension_count=1,
            hierarchy_count=0, has_time=True,
        ),
    )


def test_gemini_primary_503_falls_back_to_secondary(monkeypatch):
    _setup_chain(monkeypatch)
    calls = []

    def fake_route(provider, model, sys_p, user_p, api_key=None):
        calls.append((provider, model))
        if model == "gemini-3.5-flash-lite":
            raise _http_err(503, "503 Service Unavailable")
        return '{"ok": "secondary"}'

    with patch.object(llm_client, "_route_provider", side_effect=fake_route):
        res = llm_client.generate_recommendation_with_meta("s", "u")

    assert res.success is True
    assert res.provider == "gemini"
    assert res.model == "gemini-3.1-flash-lite"
    assert res.fallback_used is True
    assert res.retried is False
    assert calls.count(("gemini", "gemini-3.5-flash-lite")) == 2


def test_gemini_failures_fall_back_to_groq(monkeypatch):
    _setup_chain(monkeypatch)

    def fake_route(provider, model, sys_p, user_p, api_key=None):
        if provider == "gemini":
            raise _http_err(503 if "lite" not in model else 404)
        return '{"ok": "groq"}'

    with patch.object(llm_client, "_route_provider", side_effect=fake_route):
        res = llm_client.generate_recommendation_with_meta("s", "u")

    assert res.success is True
    assert res.provider == "groq"
    assert res.model == "llama-3.3-70b-versatile"
    assert res.fallback_used is True


def test_permanent_404_skips_retries_and_opens_circuit(monkeypatch):
    _setup_chain(monkeypatch)
    calls = []

    def fake_route(provider, model, sys_p, user_p, api_key=None):
        calls.append(model)
        raise _http_err(404, "404 Not Found")

    with patch.object(llm_client, "_route_provider", side_effect=fake_route):
        res = llm_client.generate_recommendation_with_meta("s", "u")

    assert res.success is False
    assert res.error_category == "model_or_endpoint_not_found"
    assert res.circuit_opened is True
    assert calls.count("gemini-3.5-flash-lite") == 1
    assert calls.count("gemini-3.1-flash-lite") == 1
    assert calls.count("llama-3.3-70b-versatile") == 1


def test_401_auth_failure_skips_retries(monkeypatch):
    _setup_chain(monkeypatch)
    calls = []

    def fake_route(provider, model, sys_p, user_p, api_key=None):
        calls.append(model)
        raise _http_err(401, "401 Unauthorized")

    with patch.object(llm_client, "_route_provider", side_effect=fake_route):
        res = llm_client.generate_recommendation_with_meta("s", "u")

    assert res.success is False
    assert res.error_category == "auth_error"
    assert res.provider is None
    assert res.model is None
    assert len(calls) == 3  # no retries wasted on 401


def test_all_providers_unavailable_records_provider_specific_summary(monkeypatch):
    _setup_chain(monkeypatch)

    def fake_route(provider, model, sys_p, user_p, api_key=None):
        if model == "gemini-3.5-flash-lite":
            raise _http_err(503)
        raise _http_err(404)

    with patch.object(llm_client, "_route_provider", side_effect=fake_route):
        res = llm_client.generate_recommendation_with_meta("s", "u")

    assert res.success is False
    assert res.error_summary is not None
    assert "gemini/gemini-3.5-flash-lite" in res.error_summary
    assert "gemini/gemini-3.1-flash-lite" in res.error_summary
    assert "groq/llama-3.3-70b-versatile" in res.error_summary


def test_chart_service_parses_groq_response_and_attributes_correctly(monkeypatch):
    _setup_chain(monkeypatch)
    model = _sample_chart_model()
    und = CDSDataUnderstandingEngine().analyze(model, [{"YearMonth": "202601", "NetAmount": 500.0}])
    payload = json.dumps({
        "charts": [{
            "chart_id": "c1",
            "analytical_question": "How is net revenue trending?",
            "businessTitle": "Monthly Net Revenue Trend",
            "chart_type": "line",
            "measure": "NetAmount",
            "dimensions": ["YearMonth"],
            "aggregation": "SUM",
            "story_layer": "primary",
            "score": 95,
        }]
    })
    res_obj = llm_client.LLMGenerationResult(
        generated_text=payload,
        provider="groq",
        model="llama-3.3-70b-versatile",
        success=True,
        attempts=3,
        fallback_used=True,
    )
    svc = ChartRecommendationService()
    deadline = time.monotonic() + 30.0
    with patch("agents.cds_multi_model.generate_recommendation_with_meta", return_value=res_obj) as spy:
        recs = svc.recommend(model, und, max_charts=5, deadline_monotonic=deadline)

    assert len(recs) == 1
    assert recs[0].title == "Monthly Net Revenue Trend"
    assert spy.call_args.kwargs.get("deadline_monotonic") == deadline
    assert svc.last_execution_traces[0].provider == "groq"
    assert svc.last_execution_traces[0].model == "llama-3.3-70b-versatile"
    assert svc.last_execution_traces[0].status == "success"
