"""Tests verifying Gemini 3.5 Flash-Lite primary routing, circuit-breaker recovery,
response handling, chart continuation (5/5), validation, and metadata-only privacy."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import config
from adapters.base import ExtractedModelMetadata, RawFieldMetadata
from agents.cds_multi_model import ChartRecommendationService
from agents.cds_understanding import CDSDataUnderstandingEngine
from agents.classifier import classify_model
from agents.filter_recommender import recommend_input_filters
from agents.kpi_recommender import recommend_kpis
from clients import gemini_discovery, llm_client


def _make_model():
    extracted = ExtractedModelMetadata(
        model_id="ZI_SPZ_SALESANALYSISFLAT",
        space_id="SAP_100",
        display_name="Sales Analysis Flat",
        description="Sales analytics CDS view",
        source_type="s4hana_cds",
        is_sample=False,
        entity_name="ZI_SPZ_SALESANALYSISFLAT",
        fields=[
            RawFieldMetadata(
                technical_name="CalendarYearMonth",
                label="Year/Month",
                data_type="string",
                edm_type="Edm.String",
                annotations={"Analytics.Dimension": True, "Common.IsCalendarYearMonth": True},
            ),
            RawFieldMetadata(
                technical_name="SalesOrganization",
                label="Sales Organization",
                data_type="string",
                edm_type="Edm.String",
                annotations={"Analytics.Dimension": True, "Common.SemanticObject": "SalesOrganization"},
            ),
            RawFieldMetadata(
                technical_name="DistributionChannel",
                label="Distribution Channel",
                data_type="string",
                edm_type="Edm.String",
                annotations={"Analytics.Dimension": True, "Common.SemanticObject": "DistributionChannel"},
            ),
            RawFieldMetadata(
                technical_name="ProductGroup",
                label="Product Group",
                data_type="string",
                edm_type="Edm.String",
                annotations={"Analytics.Dimension": True, "Common.SemanticObject": "ProductGroup"},
            ),
            RawFieldMetadata(
                technical_name="Country",
                label="Country",
                data_type="string",
                edm_type="Edm.String",
                annotations={"Analytics.Dimension": True, "Common.SemanticObject": "Country"},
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
                technical_name="CostAmount",
                label="Cost Amount",
                data_type="decimal",
                edm_type="Edm.Decimal",
                aggregation="SUM",
                currency_field="TransactionCurrency",
                annotations={"Analytics.Measure": True, "sap:aggregation-role": "measure"},
            ),
            RawFieldMetadata(
                technical_name="OrderQuantity",
                label="Order Quantity",
                data_type="decimal",
                edm_type="Edm.Decimal",
                aggregation="SUM",
                unit_field="OrderQuantityUnit",
                annotations={"Analytics.Measure": True, "sap:aggregation-role": "measure"},
            ),
            RawFieldMetadata(
                technical_name="TransactionCurrency",
                label="Currency",
                data_type="string",
                edm_type="Edm.String",
                annotations={"Common.IsCurrency": True},
            ),
            RawFieldMetadata(
                technical_name="OrderQuantityUnit",
                label="Unit",
                data_type="string",
                edm_type="Edm.String",
                annotations={"Common.IsUnit": True},
            ),
        ],
    )
    return classify_model(extracted)


def test_gemini_35_flash_lite_is_primary_and_no_25_silent_override(monkeypatch):
    llm_client.reset_provider_health()
    assert config.GEMINI_PRIMARY_MODEL == "gemini-3.5-flash-lite"

    # Discovery must never override an explicitly pinned primary model
    models = gemini_discovery.get_top_gemini_models("fake-key-for-test", primary_model="gemini-3.5-flash-lite")
    assert models == ["gemini-3.5-flash-lite"]
    assert "gemini-2.5-flash" not in models

    # TTS-only models must be excluded
    monkeypatch.setattr(
        gemini_discovery,
        "discover_available_gemini_models",
        lambda _k: [
            {"name": "models/gemini-2.5-flash-preview-tts", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-3.5-flash-lite", "supportedGenerationMethods": ["generateContent"]},
        ],
    )
    discovered = gemini_discovery.get_top_gemini_models("fake-key-2", primary_model="", force_refresh=True)
    assert "gemini-2.5-flash-preview-tts" not in discovered
    assert discovered[0] == "gemini-3.5-flash-lite"


def test_api_key_here_placeholder_is_rejected():
    assert llm_client._is_valid_api_key("api_key_here") is False
    assert llm_client._is_valid_api_key("your_gemini_api_key") is False
    assert llm_client._is_valid_api_key("") is False
    assert llm_client._is_valid_api_key("AIzaValidLookingTestKey12345") is True


def test_kpi_chart_and_filter_use_gemini_35_flash_lite_with_zero_rows(monkeypatch):
    llm_client.reset_provider_health()
    monkeypatch.setattr(config, "GEMINI_API_KEY", "AIzaTestKeyForUnitTestOnly")
    monkeypatch.setattr(config, "GEMINI_API_KEY_2", None)
    monkeypatch.setattr(config, "GROQ_API_KEY", None)
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
    monkeypatch.setattr(config, "PRIMARY_PROVIDER", None)
    monkeypatch.setattr(config, "PRIMARY_MODEL", None)
    monkeypatch.setattr(config, "GEMINI_PRIMARY_MODEL", "gemini-3.5-flash-lite")

    called_models = []
    captured_prompts = []

    def _fake_route(provider, model, system_prompt, user_prompt, api_key=None):
        called_models.append((provider, model))
        captured_prompts.append(user_prompt)
        llm_client.assert_no_business_records(system_prompt, user_prompt)
        if "REQUIRED KPI COUNT" in user_prompt:
            return json.dumps({
                "kpis": [
                    {"kpi_id": "kpi_net", "kpi_name": "Net Revenue", "source_measure": "NetAmount", "source_measures": ["NetAmount"], "aggregation": "SUM", "suitable_dimensions": ["CalendarYearMonth", "SalesOrganization"], "recommended_chart": "line"},
                ]
            })
        if "allowed_control_types" in user_prompt:
            return json.dumps({
                "filters": [
                    {"technicalFieldName": "SalesOrganization", "displayLabel": "Sales Org", "controlType": "multi_select_dropdown", "selectionMode": "multi", "score": 90},
                ]
            })
        return json.dumps({
            "charts": [
                {"businessTitle": "Monthly Revenue Trend", "chart_type": "line", "measure": "NetAmount", "dimensions": ["CalendarYearMonth"], "aggregation": "SUM", "story_layer": "primary"},
                {"businessTitle": "Revenue by Sales Org", "chart_type": "bar_column", "measure": "NetAmount", "dimensions": ["SalesOrganization"], "aggregation": "SUM", "story_layer": "primary"},
                {"businessTitle": "Channel Share", "chart_type": "donut", "measure": "NetAmount", "dimensions": ["DistributionChannel"], "aggregation": "SUM", "story_layer": "supporting"},
                {"businessTitle": "Product Group Volume", "chart_type": "bar_column", "measure": "OrderQuantity", "dimensions": ["ProductGroup"], "aggregation": "SUM", "story_layer": "supporting"},
                {"businessTitle": "Country Cost Breakdown", "chart_type": "bar_column", "measure": "CostAmount", "dimensions": ["Country"], "aggregation": "SUM", "story_layer": "supporting"},
            ]
        })

    monkeypatch.setattr(llm_client, "_route_provider", _fake_route)

    model = _make_model()
    sentinel = "SECRET_SAP_ROW_VALUE_9999"
    rows = [{"CalendarYearMonth": "202601", "SalesOrganization": sentinel, "NetAmount": 500.0, "CostAmount": 300.0, "OrderQuantity": 10.0}]
    und = CDSDataUnderstandingEngine().analyze(model, rows, lineage_scope="actual_only")

    kpi_res = recommend_kpis(model)
    charts = ChartRecommendationService().recommend(model, und, max_charts=5)
    flt_res = recommend_input_filters(model, und, max_filters=6)

    assert all(p == "gemini" and m == "gemini-3.5-flash-lite" for p, m in called_models)
    assert kpi_res.provider == "gemini"
    assert kpi_res.model == "gemini-3.5-flash-lite"
    assert len(charts) == 5
    assert flt_res.provider == "gemini"
    assert flt_res.model == "gemini-3.5-flash-lite"
    for p in captured_prompts:
        assert sentinel not in p


def test_circuit_breaker_preserves_original_error_and_recovers(monkeypatch):
    llm_client.reset_provider_health()
    monkeypatch.setattr(config, "GEMINI_API_KEY", "AIzaTestKeyForUnitTestOnly")
    monkeypatch.setattr(config, "GEMINI_API_KEY_2", None)
    monkeypatch.setattr(config, "GROQ_API_KEY", None)
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
    monkeypatch.setattr(config, "PRIMARY_PROVIDER", None)
    monkeypatch.setattr(config, "PRIMARY_MODEL", None)
    monkeypatch.setattr(config, "GEMINI_PRIMARY_MODEL", "gemini-3.5-flash-lite")

    class _Fake403(Exception):
        def __init__(self):
            self.response = MagicMock(status_code=403)
            super().__init__("HTTP 403 Forbidden")

    monkeypatch.setattr(llm_client, "_route_provider", lambda *a, **kw: (_ for _ in ()).throw(_Fake403()))

    r1 = llm_client.generate_recommendation_with_meta("sys", '{"view":"T"}')
    assert r1.success is False
    assert r1.error_category == "forbidden"
    assert r1.http_status == 403

    # Second call sees open circuit breaker but MUST preserve original category/status (not opaque all_failed)
    r2 = llm_client.generate_recommendation_with_meta("sys", '{"view":"T"}')
    assert r2.success is False
    assert r2.error_category == "forbidden"
    assert r2.http_status == 403

    # Recovery after TTL / reset
    llm_client.reset_provider_health()
    monkeypatch.setattr(llm_client, "_route_provider", lambda *a, **kw: '{"ok": true}')
    r3 = llm_client.generate_recommendation_with_meta("sys", '{"view":"T"}')
    assert r3.success is True
    assert r3.model == "gemini-3.5-flash-lite"


def test_call_gemini_handles_fenced_json_empty_candidates_and_safety(monkeypatch):
    class _FakeResp:
        def __init__(self, body):
            self._body = body

        def raise_for_status(self):
            return None

        def json(self):
            return self._body

    # 1. Markdown-fenced JSON is cleaned cleanly
    monkeypatch.setattr(
        llm_client.requests,
        "post",
        lambda *a, **kw: _FakeResp({
            "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '```json\n{"ok":true}\n```'}]}}],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5},
        }),
    )
    txt, in_tok, out_tok = llm_client._call_gemini_with_usage("gemini-3.5-flash-lite", "sys", "usr", api_key="k")
    assert json.loads(txt) == {"ok": True}
    assert (in_tok, out_tok) == (10, 5)

    # 2. Empty candidates raises explicit ValueError
    monkeypatch.setattr(llm_client.requests, "post", lambda *a, **kw: _FakeResp({"candidates": []}))
    with pytest.raises(ValueError, match="empty candidates"):
        llm_client._call_gemini_with_usage("gemini-3.5-flash-lite", "sys", "usr", api_key="k")

    # 3. SAFETY finishReason raises explicit ValueError
    monkeypatch.setattr(
        llm_client.requests,
        "post",
        lambda *a, **kw: _FakeResp({"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]}),
    )
    with pytest.raises(ValueError, match="SAFETY"):
        llm_client._call_gemini_with_usage("gemini-3.5-flash-lite", "sys", "usr", api_key="k")


def test_chart_validation_rejects_invalid_and_continuation_reaches_5(monkeypatch):
    model = _make_model()
    rows = [{"CalendarYearMonth": "202601", "SalesOrganization": "1000", "DistributionChannel": "10", "ProductGroup": "A", "Country": "US", "NetAmount": 100.0, "CostAmount": 50.0, "OrderQuantity": 5.0}]
    und = CDSDataUnderstandingEngine().analyze(model, rows, lineage_scope="actual_only")

    calls = {"n": 0}

    def _fake_gen(system_prompt, user_prompt, deadline_monotonic=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return llm_client.LLMGenerationResult(
                generated_text=json.dumps({
                    "charts": [
                        {"businessTitle": "Monthly Trend", "chart_type": "line", "measure": "NetAmount", "dimensions": ["CalendarYearMonth"], "aggregation": "SUM"},
                        {"businessTitle": "Sales Org Ranking", "chart_type": "bar_column", "measure": "NetAmount", "dimensions": ["SalesOrganization"], "aggregation": "SUM"},
                        {"businessTitle": "Channel Share", "chart_type": "donut", "measure": "NetAmount", "dimensions": ["DistributionChannel"], "aggregation": "SUM"},
                        # Invalid candidates must be rejected:
                        {"businessTitle": "Bad Fake Measure", "chart_type": "bar_column", "measure": "NonExistentField", "dimensions": ["Country"], "aggregation": "SUM"},
                        {"businessTitle": "Bad Scatter Time", "chart_type": "scatterplot", "measure": "NetAmount", "secondary_measure": "CostAmount", "dimensions": ["CalendarYearMonth"], "aggregation": "SUM"},
                    ]
                }),
                provider="gemini",
                model="gemini-3.5-flash-lite",
                success=True,
                attempts=1,
            )
        return llm_client.LLMGenerationResult(
            generated_text=json.dumps({
                "charts": [
                    {"businessTitle": "Product Group Qty", "chart_type": "bar_column", "measure": "OrderQuantity", "dimensions": ["ProductGroup"], "aggregation": "SUM"},
                    {"businessTitle": "Country Cost", "chart_type": "bar_column", "measure": "CostAmount", "dimensions": ["Country"], "aggregation": "SUM"},
                ]
            }),
            provider="gemini",
            model="gemini-3.5-flash-lite",
            success=True,
            attempts=1,
        )

    monkeypatch.setattr("agents.cds_multi_model.generate_recommendation_with_meta", _fake_gen)
    svc = ChartRecommendationService()
    charts = svc.recommend(model, und, max_charts=5)

    assert len(charts) == 5
    assert calls["n"] == 2
    assert all(c.measure != "NonExistentField" for c in charts)
    assert svc.last_rejection_diagnostics["rejected_count"] >= 2
    assert sum(1 for c in charts if c.story_layer == "primary") == 2
    assert sum(1 for c in charts if c.story_layer == "supporting") == 3


def test_legacy_gemini_25_override_is_replaced_with_35_flash_lite(monkeypatch):
    llm_client.reset_provider_health()
    monkeypatch.setattr(config, "GEMINI_API_KEY", "AIzaTestKeyForUnitTestOnly")
    monkeypatch.setattr(config, "GEMINI_PRIMARY_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(config, "PRIMARY_PROVIDER", "gemini")
    monkeypatch.setattr(config, "PRIMARY_MODEL", "gemini-2.5-flash")
    monkeypatch.setattr(config, "SECONDARY_PROVIDER", None)
    monkeypatch.setattr(config, "SECONDARY_MODEL", None)
    monkeypatch.setattr(config, "THIRD_PROVIDER", None)
    monkeypatch.setattr(config, "THIRD_MODEL", None)
    monkeypatch.setattr(config, "FOURTH_PROVIDER", None)
    monkeypatch.setattr(config, "FOURTH_MODEL", None)
    monkeypatch.delenv("ALLOW_LEGACY_GEMINI_25", raising=False)

    seen_models = []

    def _fake_route(provider, model, system_prompt, user_prompt, api_key=None):
        seen_models.append((provider, model))
        return '{"ok": true}'

    monkeypatch.setattr(llm_client, "_route_provider", _fake_route)
    res = llm_client.generate_recommendation_with_meta("sys", '{"view":"T"}')
    assert res.success is True
    assert seen_models == [("gemini", "gemini-3.5-flash-lite")]
    assert res.model == "gemini-3.5-flash-lite"


def test_kpi_400_failure_does_not_block_chart_execution(monkeypatch):
    llm_client.reset_provider_health()
    monkeypatch.setattr(config, "GEMINI_API_KEY", "AIzaTestKeyForUnitTestOnly")
    monkeypatch.setattr(config, "GEMINI_API_KEY_2", None)
    monkeypatch.setattr(config, "GROQ_API_KEY", None)
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
    monkeypatch.setattr(config, "PRIMARY_PROVIDER", None)
    monkeypatch.setattr(config, "PRIMARY_MODEL", None)
    monkeypatch.setattr(config, "GEMINI_PRIMARY_MODEL", "gemini-3.5-flash-lite")

    class _Fake400(Exception):
        def __init__(self):
            self.response = MagicMock(status_code=400)
            super().__init__("HTTP 400 Bad Request")

    calls = {"n": 0}

    def _fake_route(provider, model, system_prompt, user_prompt, api_key=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise _Fake400()
        return json.dumps({
            "charts": [
                {"businessTitle": "Monthly Trend", "chart_type": "line", "measure": "NetAmount", "dimensions": ["CalendarYearMonth"], "aggregation": "SUM"},
            ]
        })

    monkeypatch.setattr(llm_client, "_route_provider", _fake_route)
    model = _make_model()
    rows = [{"CalendarYearMonth": "202601", "SalesOrganization": "1000", "NetAmount": 100.0}]
    und = CDSDataUnderstandingEngine().analyze(model, rows, lineage_scope="actual_only")

    kpi_res = recommend_kpis(model)
    assert kpi_res.generation_source == "metadata_fallback"
    assert kpi_res.execution_trace.error_category == "invalid_request"
    assert kpi_res.execution_trace.http_status == 400

    # Chart MUST still execute against gemini-3.5-flash-lite because 400 did NOT force-open the breaker
    svc = ChartRecommendationService()
    charts = svc.recommend(model, und, max_charts=5)
    assert len(charts) >= 1
    assert svc.last_execution_traces[0].status == "success"
    assert svc.last_execution_traces[0].model == "gemini-3.5-flash-lite"


def test_chart_reports_skipped_circuit_and_json_parse_error_separately(monkeypatch):
    model = _make_model()
    rows = [{"CalendarYearMonth": "202601", "SalesOrganization": "1000", "NetAmount": 100.0}]
    und = CDSDataUnderstandingEngine().analyze(model, rows, lineage_scope="actual_only")

    # 1. Circuit breaker skipped
    monkeypatch.setattr(
        "agents.cds_multi_model.generate_recommendation_with_meta",
        lambda *a, **kw: llm_client.LLMGenerationResult(
            generated_text=None,
            provider=None,
            model=None,
            success=False,
            attempts=0,
            skipped_due_to_circuit=True,
            error_category="forbidden",
            http_status=403,
            error_summary="HTTP 403 Forbidden",
        ),
    )
    svc = ChartRecommendationService()
    assert svc.recommend(model, und, max_charts=5) == []
    assert svc.last_execution_traces[0].status == "skipped_circuit_open"
    assert svc.last_execution_traces[0].skipped_due_to_circuit is True
    assert svc.last_execution_traces[0].attempts == 0
    assert svc.last_rejection_diagnostics["state"] == "skipped_circuit_open"
    assert svc.last_rejection_diagnostics["http_status"] == 403

    # 2. Invalid JSON reported separately from validation errors, with raw preview preserved
    monkeypatch.setattr(
        "agents.cds_multi_model.generate_recommendation_with_meta",
        lambda *a, **kw: llm_client.LLMGenerationResult(
            generated_text="{not valid json",
            provider="gemini",
            model="gemini-3.5-flash-lite",
            success=True,
            attempts=1,
        ),
    )
    assert svc.recommend(model, und, max_charts=5) == []
    assert svc.last_rejection_diagnostics["state"] == "invalid_json"
    assert svc.last_rejection_diagnostics["raw_response_preview"] == "{not valid json"


def test_legacy_gemini_38_primary_override_is_replaced_with_35_flash_lite(monkeypatch):
    llm_client.reset_provider_health()
    monkeypatch.setattr(config, "GEMINI_API_KEY", "AIzaSecretValueNeverLog")
    monkeypatch.setattr(config, "GEMINI_API_KEY_2", None)
    monkeypatch.setattr(config, "GROQ_API_KEY", "gsk_SecretValueNeverLog")
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
    monkeypatch.setattr(config, "GEMINI_PRIMARY_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(config, "GEMINI_SECONDARY_MODEL", "gemini-3.1-flash-lite")
    monkeypatch.setattr(config, "PRIMARY_PROVIDER", "gemini")
    monkeypatch.setattr(config, "PRIMARY_MODEL", "gemini-3.8-flash")
    monkeypatch.setattr(config, "SECONDARY_PROVIDER", "gemini")
    monkeypatch.setattr(config, "SECONDARY_MODEL", "gemini-3.1-flash-lite")
    monkeypatch.setattr(config, "THIRD_PROVIDER", "groq")
    monkeypatch.setattr(config, "THIRD_MODEL", "llama-3.3-70b-versatile")
    monkeypatch.setattr(config, "FOURTH_PROVIDER", None)
    monkeypatch.setattr(config, "FOURTH_MODEL", None)
    monkeypatch.delenv("ALLOW_LEGACY_MODEL_OVERRIDE", raising=False)

    summary = llm_client.log_effective_llm_chain()
    assert [(x["tier"], x["provider"], x["model"]) for x in summary] == [
        ("PRIMARY", "gemini", "gemini-3.5-flash-lite"),
        ("SECONDARY", "gemini", "gemini-3.1-flash-lite"),
        ("THIRD", "groq", "llama-3.3-70b-versatile"),
    ]
    # Ensure zero secrets appear in returned chain summary
    serialized = json.dumps(summary)
    assert "AIzaSecretValueNeverLog" not in serialized
    assert "gsk_SecretValueNeverLog" not in serialized


def test_kpi_timeout_does_not_exhaust_chart_stage_budget(monkeypatch):
    from unittest.mock import AsyncMock, patch
    from fastapi.testclient import TestClient
    import main
    from adapters.s4hana_cds_adapter import CDSExtractedPackage
    from agents.kpi_recommender import KpiRecommendationResponse, KpiValidationReport, LlmIsolationAudit

    model = _make_model()
    extracted = ExtractedModelMetadata(
        model_id=model.model_id,
        space_id=model.space_id,
        display_name=model.display_name,
        source_type="s4hana_cds",
        is_sample=False,
        entity_name=model.entity_name,
        fields=[
            RawFieldMetadata(technical_name="CalendarYearMonth", label="Year/Month", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True, "Common.IsCalendarYearMonth": True}),
            RawFieldMetadata(technical_name="SalesOrganization", label="Sales Org", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="NetAmount", label="Net Amount", data_type="decimal", edm_type="Edm.Decimal", aggregatable=True, aggregation="SUM", annotations={"Analytics.Measure": True}),
        ],
    )
    pkg = CDSExtractedPackage(metadata=extracted, cds_technical_name=model.model_id, connection_mode="live_s4hana_adt")

    seen_deadlines = {}

    def _fake_kpi(classified, tmin, tmax, ctx, deadline, **_kw):
        seen_deadlines["kpi"] = deadline - time.monotonic()
        return KpiRecommendationResponse(
            model_id=classified.model_id,
            generation_source="metadata_fallback",
            llm_status_message="timed out",
            kpis=[],
            validation=KpiValidationReport(),
            llm_isolation=LlmIsolationAudit(),
            execution_trace=llm_client.AIExecutionTraceEntry(
                component_name="kpi_recommendations",
                status="fallback",
                error_category="deadline_exceeded",
                attempts=1,
            ),
        )

    def _fake_chart(classified, und, max_charts=5, prepared_context=None, deadline_monotonic=None, **_kw):
        seen_deadlines["chart"] = deadline_monotonic - time.monotonic()
        return []

    def _fake_filter(classified, und, max_filters=6, prepared_context=None, deadline_monotonic=None, **_kw):
        seen_deadlines["filter"] = deadline_monotonic - time.monotonic()
        from agents.filter_recommender import FilterRecommendationResponse, FilterValidationReport
        return FilterRecommendationResponse(
            model_id=classified.model_id,
            generation_source="metadata_fallback",
            llm_status_message="ok",
            filters=[],
            validation=FilterValidationReport(),
            llm_isolation=LlmIsolationAudit(),
        )

    tc = TestClient(main.app)
    with patch("main.cds_extractor.extract_package_live", new=AsyncMock(return_value=pkg)), \
         patch("main.recommend_kpis", side_effect=_fake_kpi), \
         patch.object(main.cds_chart_recommender, "recommend", side_effect=_fake_chart), \
         patch("main.recommend_input_filters", side_effect=_fake_filter):
        resp = tc.post("/api/v1/cds/analyze-model", json={
            "model_id": model.model_id,
            "preloaded_actual_rows": [{"CalendarYearMonth": "202601", "SalesOrganization": "1000", "NetAmount": 100.0}],
        })

    assert resp.status_code == 200
    # Each stage MUST receive its own positive independent budget (never 0s leftover)
    assert seen_deadlines["kpi"] > 5.0
    assert seen_deadlines["chart"] > 5.0
    assert seen_deadlines["filter"] > 5.0
    per_task = resp.json()["llm_usage_summary"]["per_task"]
    assert per_task["kpi_recommendations"]["error_category"] == "deadline_exceeded"


def test_kpi_exception_does_not_cancel_chart_or_filter_and_concurrency_is_bounded(monkeypatch):
    import threading
    from unittest.mock import AsyncMock, patch
    from fastapi.testclient import TestClient
    import main
    from adapters.s4hana_cds_adapter import CDSExtractedPackage
    from agents.cds_multi_model import ChartRecommendationItem
    from agents.filter_recommender import FilterRecommendationResponse, FilterValidationReport, RecommendedInputFilter
    from agents.kpi_recommender import LlmIsolationAudit

    model = _make_model()
    extracted = ExtractedModelMetadata(
        model_id=model.model_id,
        space_id=model.space_id,
        display_name=model.display_name,
        source_type="s4hana_cds",
        is_sample=False,
        entity_name=model.entity_name,
        fields=[
            RawFieldMetadata(technical_name="CalendarYearMonth", label="Year/Month", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True, "Common.IsCalendarYearMonth": True}),
            RawFieldMetadata(technical_name="SalesOrganization", label="Sales Org", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="NetAmount", label="Net Amount", data_type="decimal", edm_type="Edm.Decimal", aggregatable=True, aggregation="SUM", annotations={"Analytics.Measure": True}),
        ],
    )
    pkg = CDSExtractedPackage(metadata=extracted, cds_technical_name=model.model_id, connection_mode="live_s4hana_adt")

    def _boom_kpi(*_a, **_kw):
        raise RuntimeError("simulated KPI crash")

    def _ok_chart(classified, und, max_charts=5, prepared_context=None, deadline_monotonic=None, **_kw):
        assert deadline_monotonic is not None and (deadline_monotonic - time.monotonic()) > 10.0
        return [
            ChartRecommendationItem(
                chart_id="ch_1",
                source_model_id=classified.model_id,
                source_model_name=classified.display_name,
                chart_type="line",
                sac_display_name="Line",
                measure="NetAmount",
                dimensions=["CalendarYearMonth"],
                title="Monthly Trend",
                business_purpose="Trend",
                story_layer="primary",
                col_span=6,
            )
        ]

    def _ok_filter(classified, und, max_filters=6, prepared_context=None, deadline_monotonic=None, **_kw):
        assert deadline_monotonic is not None and (deadline_monotonic - time.monotonic()) > 5.0
        return FilterRecommendationResponse(
            model_id=classified.model_id,
            generation_source="gemini",
            provider="gemini",
            model="gemini-3.5-flash-lite",
            llm_status_message="ok",
            filters=[
                RecommendedInputFilter(
                    filter_id="f1",
                    source_model_id=classified.model_id,
                    technicalFieldName="SalesOrganization",
                    originalBusinessLabel="Sales Org",
                    displayLabel="Sales Org",
                    description="Filter",
                )
            ],
            validation=FilterValidationReport(),
            llm_isolation=LlmIsolationAudit(),
        )

    tc = TestClient(main.app)
    with patch("main.cds_extractor.extract_package_live", new=AsyncMock(return_value=pkg)), \
         patch("main.recommend_kpis", side_effect=_boom_kpi), \
         patch.object(main.cds_chart_recommender, "recommend", side_effect=_ok_chart), \
         patch("main.recommend_input_filters", side_effect=_ok_filter):
        resp = tc.post("/api/v1/cds/analyze-model", json={
            "model_id": model.model_id,
            "preloaded_actual_rows": [{"CalendarYearMonth": "202601", "SalesOrganization": "1000", "NetAmount": 100.0}],
        })

    assert resp.status_code == 200
    body = resp.json()
    assert body["generation_source"] == "error"
    # The LLM chart survives the KPI crash; anything after it is a labelled metadata top-up.
    assert body["recommended_charts"][0]["chart_id"] == "ch_1"
    assert all(c["selectionSource"] == "deterministic_fallback" for c in body["recommended_charts"][1:])
    assert len(body["recommended_filters"]) == 1
    assert body["llm_isolation"]["data_rows_sent_to_llm"] == 0

    # Verify global Gemini concurrency limit stays <= 2
    assert llm_client.GEMINI_MAX_CONCURRENCY <= 2
    assert llm_client.get_llm_concurrency_stats()["max_concurrency"] == llm_client.GEMINI_MAX_CONCURRENCY


def test_chart_continuation_strips_fences_filters_dims_and_records_diagnostics(monkeypatch):
    model = _make_model()
    rows = [{"CalendarYearMonth": "202601", "SalesOrganization": "1000", "DistributionChannel": "10", "ProductGroup": "A", "Country": "US", "NetAmount": 100.0, "CostAmount": 50.0, "OrderQuantity": 5.0}]
    und = CDSDataUnderstandingEngine().analyze(model, rows, lineage_scope="actual_only")

    seen_prompts = []

    def _fake_gen(system_prompt, user_prompt, deadline_monotonic=None):
        seen_prompts.append(user_prompt)
        if len(seen_prompts) == 1:
            return llm_client.LLMGenerationResult(
                generated_text=json.dumps({
                    "charts": [
                        {"businessTitle": "Revenue by Sales Org", "chart_type": "bar_column", "measure": "NetAmount", "dimensions": ["SalesOrganization"], "aggregation": "SUM"},
                        {"businessTitle": "Channel Share", "chart_type": "donut", "measure": "NetAmount", "dimensions": ["DistributionChannel"], "aggregation": "SUM"},
                        {"businessTitle": "Product Group Qty", "chart_type": "bar_column", "measure": "OrderQuantity", "dimensions": ["ProductGroup"], "aggregation": "SUM"},
                    ]
                }),
                provider="gemini",
                model="gemini-3.5-flash-lite",
                success=True,
                attempts=1,
            )
        # Return markdown-fenced JSON on continuation
        fenced = (
            "```json\n"
            + json.dumps({
                "charts": [
                    {"businessTitle": "Monthly Revenue Trend", "chart_type": "line", "measure": "NetAmount", "dimensions": ["CalendarYearMonth"], "aggregation": "SUM"},
                    {"businessTitle": "Country Cost Breakdown", "chart_type": "bar_column", "measure": "CostAmount", "dimensions": ["Country"], "aggregation": "SUM"},
                ]
            })
            + "\n```"
        )
        return llm_client.LLMGenerationResult(
            generated_text=fenced,
            provider="gemini",
            model="gemini-3.5-flash-lite",
            success=True,
            attempts=1,
        )

    monkeypatch.setattr("agents.cds_multi_model.generate_recommendation_with_meta", _fake_gen)
    svc = ChartRecommendationService()
    charts = svc.recommend(model, und, max_charts=5)

    assert len(charts) == 5
    assert sum(1 for c in charts if c.story_layer == "primary") == 2
    assert sum(1 for c in charts if c.story_layer == "supporting") == 3
    diag = svc.last_rejection_diagnostics
    assert diag["continuation_attempted"] is True
    assert diag["continuation_status"] == "success"
    assert diag["continuation_candidates_count"] == 2
    assert diag["continuation_accepted_count"] == 2
    assert diag["total_candidates"] == 5
    # Continuation prompt must exclude currency/unit descriptor fields and list unused eligible dims
    assert "TransactionCurrency" not in seen_prompts[1]
    assert "OrderQuantityUnit" not in seen_prompts[1]
    assert "Preferred UNUSED eligible dimensions" in seen_prompts[1]
    assert "CalendarYearMonth" in seen_prompts[1]
    assert "Country" in seen_prompts[1]


def test_chain_deduplicates_primary_and_guarantees_gemini_31_secondary(monkeypatch):
    llm_client.reset_provider_health()
    monkeypatch.setattr(config, "GEMINI_API_KEY", "AIzaTestKey1")
    monkeypatch.setattr(config, "GEMINI_API_KEY_2", None)
    monkeypatch.setattr(config, "GROQ_API_KEY", "gsk_TestKey1")
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
    monkeypatch.setattr(config, "GEMINI_PRIMARY_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(config, "GEMINI_SECONDARY_MODEL", "gemini-3.1-flash-lite")
    # Simulate stale .env where PRIMARY and SECONDARY both collapse to gemini-3.5-flash-lite
    monkeypatch.setattr(config, "PRIMARY_PROVIDER", "gemini")
    monkeypatch.setattr(config, "PRIMARY_MODEL", "gemini-3.8-flash")
    monkeypatch.setattr(config, "SECONDARY_PROVIDER", "gemini")
    monkeypatch.setattr(config, "SECONDARY_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(config, "THIRD_PROVIDER", "groq")
    monkeypatch.setattr(config, "THIRD_MODEL", "llama-3.3-70b-versatile")
    monkeypatch.setattr(config, "FOURTH_PROVIDER", None)
    monkeypatch.setattr(config, "FOURTH_MODEL", None)

    chain = llm_client.build_effective_llm_chain()
    pairs = [(c["provider"], c["model"]) for c in chain]
    assert pairs == [
        ("gemini", "gemini-3.5-flash-lite"),
        ("gemini", "gemini-3.1-flash-lite"),
        ("groq", "llama-3.3-70b-versatile"),
    ]


def test_gemini_503_falls_back_to_31_and_groq_404_classified(monkeypatch):
    llm_client.reset_provider_health()
    monkeypatch.setattr(config, "GEMINI_API_KEY", "AIzaTestKey1")
    monkeypatch.setattr(config, "GEMINI_API_KEY_2", None)
    monkeypatch.setattr(config, "GROQ_API_KEY", "gsk_TestKey1")
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
    monkeypatch.setattr(config, "PRIMARY_PROVIDER", None)
    monkeypatch.setattr(config, "PRIMARY_MODEL", None)
    monkeypatch.setattr(config, "GEMINI_PRIMARY_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(config, "GEMINI_SECONDARY_MODEL", "gemini-3.1-flash-lite")
    monkeypatch.setattr(llm_client, "TRANSIENT_BACKOFF_SECONDS", 0.0)
    monkeypatch.setattr(llm_client, "TRANSIENT_RETRY_LIMIT", 1)

    class _FakeErr(Exception):
        def __init__(self, code):
            self.response = MagicMock(status_code=code)
            super().__init__(f"HTTP {code}")

    def _route_31_ok(provider, model, s, u, api_key=None):
        if model == "gemini-3.5-flash-lite":
            raise _FakeErr(503)
        return '{"ok": "3.1"}'

    monkeypatch.setattr(llm_client, "_route_provider", _route_31_ok)
    r1 = llm_client.generate_recommendation_with_meta("s", "u")
    assert r1.success is True
    assert r1.provider == "gemini"
    assert r1.model == "gemini-3.1-flash-lite"
    assert r1.fallback_used is True
    assert r1.error_category == "server_error"
    assert r1.http_status == 503

    llm_client.reset_provider_health()

    def _route_groq_404(provider, model, s, u, api_key=None):
        if provider == "gemini":
            raise _FakeErr(503)
        raise _FakeErr(404)

    monkeypatch.setattr(llm_client, "_route_provider", _route_groq_404)
    r2 = llm_client.generate_recommendation_with_meta("s", "u")
    assert r2.success is False
    assert r2.error_category == "model_or_endpoint_not_found"
    assert r2.http_status == 404
    assert "groq/llama-3.3-70b-versatile" in (r2.error_summary or "")


def test_insufficient_remaining_timeout_skips_http_and_populates_timing_fields(monkeypatch):
    llm_client.reset_provider_health()
    monkeypatch.setattr(config, "GEMINI_API_KEY", "AIzaTestKey1")
    monkeypatch.setattr(config, "GEMINI_API_KEY_2", None)
    monkeypatch.setattr(config, "GROQ_API_KEY", "gsk_TestKey1")
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
    monkeypatch.setattr(config, "PRIMARY_PROVIDER", None)
    monkeypatch.setattr(config, "PRIMARY_MODEL", None)
    monkeypatch.setattr(config, "MIN_LLM_REQUEST_TIMEOUT_SECONDS", 5.0)
    monkeypatch.setattr(config, "GEMINI_PRIMARY_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(config, "GEMINI_SECONDARY_MODEL", "gemini-3.1-flash-lite")

    called = {"n": 0}

    def _never_called(*_a, **_kw):
        called["n"] += 1
        return '{"ok": true}'

    monkeypatch.setattr(llm_client, "_route_provider", _never_called)
    # Only 3.3s remaining (< 5.0s minimum) -> must NOT start doomed HTTP request
    tight_deadline = time.monotonic() + 3.3
    res = llm_client.generate_recommendation_with_meta("s", "u", deadline_monotonic=tight_deadline)
    assert res.success is False
    assert res.error_category == "deadline_exceeded"
    assert called["n"] == 0
    assert res.attempts == 0
    assert res.provider_attempt_count == 0
    assert res.stage_deadline_seconds is not None
    assert res.stage_elapsed_ms >= 0.0
    assert res.remaining_budget_ms is not None
    assert res.semaphore_wait_ms >= 0.0
    assert res.provider_request_ms == 0.0
    assert res.retry_delay_ms >= 0.0


def test_five_seconds_or_more_allows_request_and_no_semaphore_leak(monkeypatch):
    import threading
    llm_client.reset_provider_health()
    monkeypatch.setattr(config, "GEMINI_API_KEY", "AIzaTestKey1")
    monkeypatch.setattr(config, "GEMINI_API_KEY_2", None)
    monkeypatch.setattr(config, "GROQ_API_KEY", None)
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
    monkeypatch.setattr(config, "PRIMARY_PROVIDER", None)
    monkeypatch.setattr(config, "PRIMARY_MODEL", None)
    monkeypatch.setattr(config, "MIN_LLM_REQUEST_TIMEOUT_SECONDS", 5.0)
    monkeypatch.setattr(config, "GEMINI_PRIMARY_MODEL", "gemini-3.5-flash-lite")

    # 1. Exactly >= 5.0s remaining allows HTTP request
    monkeypatch.setattr(llm_client, "_route_provider", lambda *a, **kw: '{"ok": true}')
    ok_res = llm_client.generate_recommendation_with_meta("s", "u", deadline_monotonic=time.monotonic() + 5.5)
    assert ok_res.success is True
    assert ok_res.provider_attempt_count == 1

    # 2. Semaphore wait that leaves < 5.0s must NOT call HTTP and must NOT leak the semaphore slot
    test_sem = threading.BoundedSemaphore(1)
    monkeypatch.setattr(llm_client, "_GEMINI_SEMAPHORE", test_sem)
    called = {"n": 0}
    monkeypatch.setattr(llm_client, "_route_provider", lambda *a, **kw: (called.__setitem__("n", called["n"] + 1) or '{"ok": true}'))

    test_sem.acquire()  # occupy the only slot
    try:
        # 5.1s budget - 5.0s min = 0.1s wait -> times out cleanly without calling HTTP
        res_wait = llm_client.generate_recommendation_with_meta("s", "u", deadline_monotonic=time.monotonic() + 5.1)
        assert res_wait.success is False
        assert called["n"] == 0
        assert res_wait.provider_attempt_count == 0
    finally:
        test_sem.release()

    # Confirm semaphore slot is completely free (no leak)
    assert test_sem.acquire(blocking=False) is True
    test_sem.release()


def test_503_skips_retry_when_budget_tight_and_falls_back_to_31_or_groq(monkeypatch):
    llm_client.reset_provider_health()
    monkeypatch.setattr(config, "GEMINI_API_KEY", "AIzaTestKey1")
    monkeypatch.setattr(config, "GEMINI_API_KEY_2", None)
    monkeypatch.setattr(config, "GROQ_API_KEY", "gsk_TestKey1")
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
    monkeypatch.setattr(config, "PRIMARY_PROVIDER", None)
    monkeypatch.setattr(config, "PRIMARY_MODEL", None)
    monkeypatch.setattr(config, "MIN_LLM_REQUEST_TIMEOUT_SECONDS", 5.0)
    monkeypatch.setattr(config, "GEMINI_PRIMARY_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(config, "GEMINI_SECONDARY_MODEL", "gemini-3.1-flash-lite")
    monkeypatch.setattr(llm_client, "TRANSIENT_BACKOFF_SECONDS", 0.0)
    monkeypatch.setattr(llm_client, "TRANSIENT_RETRY_LIMIT", 1)

    class _Fake503(Exception):
        def __init__(self):
            self.response = MagicMock(status_code=503)
            super().__init__("HTTP 503")

    calls = []

    def _route(provider, model, s, u, api_key=None):
        calls.append((provider, model))
        if provider == "gemini":
            raise _Fake503()
        return '{"ok": "groq"}'

    monkeypatch.setattr(llm_client, "_route_provider", _route)
    # 8s budget is enough for attempts, tight enough to skip duplicate 503 retry and preserve budget for fallback
    res = llm_client.generate_recommendation_with_meta("s", "u", deadline_monotonic=time.monotonic() + 8.0)
    assert res.success is True
    assert res.provider == "groq"
    assert calls.count(("gemini", "gemini-3.5-flash-lite")) == 1
    assert calls.count(("gemini", "gemini-3.1-flash-lite")) == 1
    assert res.provider_attempt_count == 3
    assert res.provider_request_ms >= 0.0
    assert res.semaphore_wait_ms >= 0.0






