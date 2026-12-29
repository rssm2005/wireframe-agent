"""
Tests for real LLM provider/model attribution, fallback telemetry,
and centralized AI execution tracing across all callers.
"""

import json
import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import config
from agents.business_naming import enrich_chart_titles_with_llm
from agents.cds_multi_model import ChartRecommendationItem, ChartRecommendationService
from agents.cds_understanding import CDSDataUnderstandingEngine
from agents.classifier import (
    Additivity,
    ClassificationSummary,
    ClassifiedField,
    ClassifiedModel,
    ClassifiedRole,
    DimensionCategory,
)
from agents.filter_recommender import recommend_input_filters
from agents.kpi_recommender import recommend_kpis
from clients import llm_client


def _setup_legacy_chain(monkeypatch):
    llm_client.reset_provider_health()
    monkeypatch.setattr(config, "PRIMARY_PROVIDER", "gemini")
    monkeypatch.setattr(config, "PRIMARY_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(config, "SECONDARY_PROVIDER", "gemini")
    monkeypatch.setattr(config, "SECONDARY_MODEL", "gemini-3.1-flash-lite")
    monkeypatch.setattr(config, "THIRD_PROVIDER", "groq")
    monkeypatch.setattr(config, "THIRD_MODEL", "llama-3.3-70b-versatile")
    monkeypatch.setattr(config, "FOURTH_PROVIDER", None)
    monkeypatch.setattr(config, "FOURTH_MODEL", None)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr(config, "GEMINI_API_KEY_2", "")
    monkeypatch.setattr(config, "GROQ_API_KEY", "test-groq-key")


def _sample_model() -> ClassifiedModel:
    rev = ClassifiedField(
        technical_name="NetAmountInEUR",
        label="Net Revenue",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="currency",
        additivity=Additivity.ADDITIVE,
        aggregation="SUM",
        unit="EUR",
        currency_field="TransactionCurrency",
        kpi_suitable=True,
    )
    org = ClassifiedField(
        technical_name="SalesOrganization",
        label="Sales Organization",
        data_type="string",
        role=ClassifiedRole.DIMENSION,
        dimension_category=DimensionCategory.ORGANIZATION,
    )
    return ClassifiedModel(
        model_id="ZI_ATTR_TEST",
        space_id="SAP_100",
        display_name="Attribution Test",
        source_type="s4hana_cds",
        entity_name="ZI_ATTR_TEST",
        fields=[rev, org],
        measures=[rev],
        dimensions=[org],
        time_dimensions=[],
        kpi_suitable_measures=[rev],
        summary=ClassificationSummary(
            total_fields=2,
            measure_count=1,
            kpi_suitable_measure_count=1,
            hidden_measure_count=0,
            dimension_count=1,
            time_dimension_count=0,
            hierarchy_count=0,
            has_time=False,
        ),
    )


def test_gemini_primary_success_attribution(monkeypatch):
    _setup_legacy_chain(monkeypatch)
    with patch.object(llm_client, "_route_provider", return_value='{"ok": true}'):
        res = llm_client.generate_recommendation_with_meta("sys", "usr")
    assert res.success is True
    assert res.provider == "gemini"
    assert res.model == "gemini-3.5-flash-lite"
    assert res.fallback_used is False
    assert res.attempts == 1
    assert res.error_category is None


def test_gemini_failure_then_gemini_lite_success(monkeypatch):
    _setup_legacy_chain(monkeypatch)

    def fake_route(provider, model, sys_p, user_p, api_key=None):
        if model == "gemini-3.5-flash-lite":
            raise RuntimeError("404 Not Found")
        return '{"ok": "lite"}'

    with patch.object(llm_client, "_route_provider", side_effect=fake_route):
        res = llm_client.generate_recommendation_with_meta("sys", "usr")
    assert res.success is True
    assert res.provider == "gemini"
    assert res.model == "gemini-3.1-flash-lite"
    assert res.fallback_used is True
    assert res.attempts == 2


def test_gemini_failure_then_groq_success(monkeypatch):
    _setup_legacy_chain(monkeypatch)

    def fake_route(provider, model, sys_p, user_p, api_key=None):
        if provider == "gemini":
            raise RuntimeError("404")
        return '{"ok": "groq"}'

    with patch.object(llm_client, "_route_provider", side_effect=fake_route):
        res = llm_client.generate_recommendation_with_meta("sys", "usr")
    assert res.success is True
    assert res.provider == "groq"
    assert res.model == "llama-3.3-70b-versatile"
    assert res.fallback_used is True


def test_all_providers_failing_and_backward_compat(monkeypatch):
    _setup_legacy_chain(monkeypatch)

    def always_fail(provider, model, sys_p, user_p, api_key=None):
        raise RuntimeError("404")

    with patch.object(llm_client, "_route_provider", side_effect=always_fail):
        res = llm_client.generate_recommendation_with_meta("sys", "usr")
        legacy_text = llm_client.generate_recommendation("sys", "usr")
    assert res.success is False
    assert res.provider is None
    assert res.model is None
    assert res.error_category == "model_or_endpoint_not_found"
    assert legacy_text is None


def test_callers_record_groq_attribution_not_hardcoded_gemini(monkeypatch):
    _setup_legacy_chain(monkeypatch)
    model = _sample_model()
    und = CDSDataUnderstandingEngine().analyze(model, [{"NetAmountInEUR": 100.0, "SalesOrganization": "US01"}])

    def fake_groq_only(provider, model_name, sys_p, user_p, api_key=None):
        if provider == "gemini":
            raise RuntimeError("404")
        combined = f"{sys_p}\n{user_p}"
        if '"kpis"' in combined:
            return json.dumps({
                "kpis": [{
                    "kpi_name": "Total Net Revenue",
                    "source_measure": "NetAmountInEUR",
                    "source_measures": ["NetAmountInEUR"],
                    "business_explanation": "Revenue",
                    "formula": None,
                    "aggregation": "SUM",
                    "suitable_dimensions": ["SalesOrganization"],
                    "recommended_chart": "bar_column",
                    "reason_for_selection": "Primary",
                }]
            })
        if '"filters"' in combined:
            return json.dumps({
                "filters": [{
                    "technicalFieldName": "SalesOrganization",
                    "displayLabel": "Sales Organization",
                    "description": "Filter by sales org",
                    "filterCategory": "organization",
                    "controlType": "multi_select_dropdown",
                    "selectionMode": "multi",
                    "score": 90,
                    "rationale": "Org",
                }]
            })
        return json.dumps({
            "charts": [{
                "chart_id": "c1",
                "analytical_question": "How does revenue vary by sales org?",
                "businessTitle": "Revenue by Sales Organization",
                "businessDescription": "Compares net revenue across sales organizations.",
                "chart_type": "bar_column",
                "measure": "NetAmountInEUR",
                "dimensions": ["SalesOrganization"],
                "aggregation": "SUM",
                "score": 90,
            }]
        })

    with patch.object(llm_client, "_route_provider", side_effect=fake_groq_only):
        kpi_resp = recommend_kpis(model, 1, 2)
        flt_resp = recommend_input_filters(model, und, 3)
        svc = ChartRecommendationService()
        svc.recommend(model, und, max_charts=2)
        ch = ChartRecommendationItem(
            chart_id="c1",
            source_model_id=model.model_id,
            source_model_name=model.display_name,
            chart_type="bar_column",
            sac_display_name="Bar / Column",
            measure="NetAmountInEUR",
            dimensions=["SalesOrganization"],
            title="NetAmountInEUR by SalesOrganization",
            business_purpose="Test",
        )
        title_trace = enrich_chart_titles_with_llm([ch], model)

    assert kpi_resp.generation_source == "groq"
    assert kpi_resp.provider == "groq"
    assert kpi_resp.model == "llama-3.3-70b-versatile"
    assert kpi_resp.execution_trace is not None
    assert kpi_resp.execution_trace.status == "success"

    assert flt_resp.generation_source == "groq"
    assert flt_resp.provider == "groq"
    assert flt_resp.execution_trace is not None
    assert flt_resp.execution_trace.fallback_used is True

    assert len(svc.last_execution_traces) >= 1
    assert any(t.component_name == "chart_recommendations" for t in svc.last_execution_traces)

    assert title_trace is not None
    assert title_trace.provider == "groq"
    assert title_trace.model == "llama-3.3-70b-versatile"
    assert title_trace.status == "success"


def test_deterministic_fallback_attribution(monkeypatch):
    _setup_legacy_chain(monkeypatch)
    model = _sample_model()
    und = CDSDataUnderstandingEngine().analyze(model, [{"NetAmountInEUR": 100.0, "SalesOrganization": "US01"}])

    with patch.object(llm_client, "_route_provider", side_effect=RuntimeError("404")):
        kpi_resp = recommend_kpis(model, 1, 2)
        flt_resp = recommend_input_filters(model, und, 3)

    assert kpi_resp.generation_source == "metadata_fallback"
    assert kpi_resp.provider is None
    assert kpi_resp.execution_trace is not None
    assert kpi_resp.execution_trace.status == "fallback"

    assert flt_resp.generation_source == "metadata_fallback"
    assert flt_resp.provider is None
    assert flt_resp.execution_trace is not None
    assert flt_resp.execution_trace.status == "fallback"
