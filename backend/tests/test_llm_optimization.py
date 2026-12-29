"""Unit tests for LLM provider health, circuit breaker, selective retries, props cache, and parallel Analyze."""

import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import config
from adapters.base import ExtractedModelMetadata, RawFieldMetadata
from adapters.s4hana_cds_adapter import CDSExtractedPackage
from app.adt_client import SAPADTClient
from clients import llm_client
from main import app


def _set_override_env(monkeypatch):
    monkeypatch.setattr(config, "PRIMARY_PROVIDER", "gemini")
    monkeypatch.setattr(config, "PRIMARY_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(config, "SECONDARY_PROVIDER", "gemini")
    monkeypatch.setattr(config, "SECONDARY_MODEL", "gemini-3.1-flash-lite")
    monkeypatch.setattr(config, "THIRD_PROVIDER", "groq")
    monkeypatch.setattr(config, "THIRD_MODEL", "llama-3.3-70b-versatile")
    monkeypatch.setattr(config, "FOURTH_PROVIDER", None)
    monkeypatch.setattr(config, "FOURTH_MODEL", None)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-gem-key")
    monkeypatch.setattr(config, "GROQ_API_KEY", "test-groq-key")


def test_last_working_provider_is_promoted_on_next_call(monkeypatch):
    llm_client.reset_provider_health()
    _set_override_env(monkeypatch)
    monkeypatch.setattr(llm_client, "TRANSIENT_BACKOFF_SECONDS", 0.0)
    monkeypatch.setattr(llm_client, "TRANSIENT_RETRY_LIMIT", 0)

    calls = []

    def fake_route(provider, model, sys_p, user_p, api_key=None):
        calls.append((provider, model))
        if model == "gemini-3.5-flash-lite":
            raise RuntimeError("404 Not Found")
        if model == "gemini-3.1-flash-lite":
            return '{"ok": true}'
        return '{"ok": "groq"}'

    with patch.object(llm_client, "_route_provider", side_effect=fake_route):
        r1 = llm_client.generate_recommendation("s", "u")
        r2 = llm_client.generate_recommendation("s", "u")

    assert r1 == '{"ok": true}'
    assert r2 == '{"ok": true}'
    # First call tried 3.5-flash-lite -> 3.1-flash-lite; second call skips opened 3.5 circuit and hits 3.1-flash-lite directly
    assert calls == [
        ("gemini", "gemini-3.5-flash-lite"),
        ("gemini", "gemini-3.1-flash-lite"),
        ("gemini", "gemini-3.1-flash-lite"),
    ]


def test_circuit_breaker_opens_on_404_and_skips_retries(monkeypatch):
    llm_client.reset_provider_health()
    _set_override_env(monkeypatch)
    monkeypatch.setattr(llm_client, "TRANSIENT_BACKOFF_SECONDS", 0.0)
    monkeypatch.setattr(llm_client, "TRANSIENT_RETRY_LIMIT", 1)

    calls = []

    def fake_route(provider, model, sys_p, user_p, api_key=None):
        calls.append(model)
        if model == "gemini-3.5-flash-lite":
            raise RuntimeError("404 Not Found")
        return '{"ok": true}'

    with patch.object(llm_client, "_route_provider", side_effect=fake_route):
        llm_client.generate_recommendation("s", "u")
        # Reset _LAST_WORKING to verify circuit breaker still skips 404 model
        llm_client._LAST_WORKING["provider"] = None
        llm_client.generate_recommendation("s", "u")

    # 404 must NOT retry within a call and must be skipped on the second call
    assert calls.count("gemini-3.5-flash-lite") == 1


def test_transient_503_retries_once_before_fallback(monkeypatch):
    llm_client.reset_provider_health()
    _set_override_env(monkeypatch)
    monkeypatch.setattr(llm_client, "TRANSIENT_BACKOFF_SECONDS", 0.0)
    monkeypatch.setattr(llm_client, "TRANSIENT_RETRY_LIMIT", 1)

    calls = []

    def fake_route(provider, model, sys_p, user_p, api_key=None):
        calls.append(model)
        if model == "gemini-3.5-flash-lite" and calls.count("gemini-3.5-flash-lite") == 1:
            raise RuntimeError("503 Service Unavailable")
        return '{"ok": true}'

    with patch.object(llm_client, "_route_provider", side_effect=fake_route):
        res = llm_client.generate_recommendation("s", "u")

    assert res == '{"ok": true}'
    assert calls == ["gemini-3.5-flash-lite", "gemini-3.5-flash-lite"]


@pytest.mark.asyncio
async def test_fetch_object_properties_uses_120s_cache(monkeypatch):
    client = SAPADTClient()
    monkeypatch.setattr(client, "get_object_properties_url", lambda v: f"https://sap.example/{v}")
    ok_resp = MagicMock(
        status_code=200,
        content=b'<ddlSource xmlns:adtcore="http://www.sap.com/adt/core" adtcore:description="Sales Flat"/>',
    )
    with patch.object(client, "_request", new=AsyncMock(return_value=ok_resp)) as mock_req:
        p1 = await client.fetch_object_properties("ZI_SALES")
        p2 = await client.fetch_object_properties("ZI_SALES")

    assert p1["description"] == "Sales Flat"
    assert p2["description"] == "Sales Flat"
    assert mock_req.await_count == 1


def test_analyze_model_runs_parallel_and_returns_timings_ms():
    meta = ExtractedModelMetadata(
        model_id="ZI_SPZ_SALESANALYSISFLAT",
        space_id="SAP_100",
        display_name="Sales Analysis Flat",
        source_type="s4hana_cds",
        is_sample=False,
        entity_name="ZI_SPZ_SALESANALYSISFLAT",
        fields=[
            RawFieldMetadata(technical_name="CalendarYearMonth", label="Year-Month", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True, "Common.IsCalendarYearMonth": True}),
            RawFieldMetadata(technical_name="SalesOrganization", label="Sales Organization", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="NetAmount", label="Net Amount", data_type="decimal", edm_type="Edm.Decimal", aggregatable=True, aggregation="SUM", annotations={"Analytics.Measure": True}),
        ],
    )
    pkg = CDSExtractedPackage(metadata=meta, cds_technical_name="ZI_SPZ_SALESANALYSISFLAT", connection_mode="live_s4hana_adt")
    preloaded = [{"CalendarYearMonth": "202601", "SalesOrganization": "1010", "NetAmount": "1000.0"}]

    tc = TestClient(app)
    fb_res = llm_client.LLMGenerationResult(success=False, error_category="all_failed")
    with patch("main.cds_extractor.extract_package_live", new=AsyncMock(return_value=pkg)), \
         patch("agents.kpi_recommender.generate_recommendation_with_meta", return_value=fb_res), \
         patch("agents.cds_multi_model.generate_recommendation_with_meta", return_value=fb_res), \
         patch("agents.business_naming.generate_recommendation_with_meta", return_value=fb_res), \
         patch("agents.filter_recommender.generate_recommendation_with_meta", return_value=fb_res):
        resp = tc.post("/api/v1/cds/analyze-model", json={
            "model_id": "ZI_SPZ_SALESANALYSISFLAT",
            "preloaded_actual_rows": preloaded,
        })

    assert resp.status_code == 200
    timings = resp.json()["timings_ms"]
    for key in (
        "metadata_extraction_ms",
        "kpi_recommendation_ms",
        "data_understanding_ms",
        "chart_recommendation_ms",
        "filter_recommendation_ms",
        "total_analyze_ms",
    ):
        assert key in timings
        assert timings[key] >= 0.0
