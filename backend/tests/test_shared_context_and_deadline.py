"""
Regression tests for:
1. Centralized sanitized CDS metadata context reuse & isolation (0 business rows)
2. Continuation token & attempt accumulation onto AIExecutionTraceEntry
3. Shared analysis-level monotonic deadline (deadline_exceeded without starting HTTP requests)
"""

import json
import time
from unittest.mock import patch

import config
from agents.cds_metadata_context import build_sanitized_cds_context, clone_sanitized_context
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
from agents.filter_recommender import recommend_input_filters
from agents.kpi_recommender import recommend_kpis
from clients.llm_client import LLMGenerationResult, generate_recommendation_with_meta


def _fixture_model():
    m1 = ClassifiedField(
        technical_name="OpenARAmount", label="Open AR", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE,
        aggregation="SUM", unit="EUR", currency_field="Currency", kpi_suitable=True,
    )
    m2 = ClassifiedField(
        technical_name="OverdueARAmount", label="Overdue AR", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE,
        aggregation="SUM", unit="EUR", currency_field="Currency", kpi_suitable=True,
    )
    d1 = ClassifiedField(
        technical_name="CustomerName", label="Customer", data_type="string",
        role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.PARTNER,
    )
    return ClassifiedModel(
        model_id="ZI_SHARED_CTX", space_id="SAP_100", display_name="Shared Context Test",
        source_type="s4hana_cds", entity_name="ZI_SHARED_CTX",
        fields=[m1, m2, d1], measures=[m1, m2], dimensions=[d1], time_dimensions=[],
        kpi_suitable_measures=[m1, m2],
        summary=ClassificationSummary(
            total_fields=3, measure_count=2, kpi_suitable_measure_count=2,
            hidden_measure_count=0, dimension_count=1, time_dimension_count=0, hierarchy_count=0,
        ),
    )


def test_shared_context_is_isolated_and_excludes_business_rows():
    model = _fixture_model()
    ctx = build_sanitized_cds_context(model)
    assert ctx["data_rows_included"] == 0
    assert len(ctx["measures"]) == 2
    assert len(ctx["dimensions"]) == 1
    clone = clone_sanitized_context(ctx)
    clone["measures"].append({"technical_name": "MUTATED"})
    assert len(ctx["measures"]) == 2


def test_shared_deadline_expires_without_starting_http_request(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(config, "PRIMARY_PROVIDER", "gemini")
    monkeypatch.setattr(config, "PRIMARY_MODEL", "gemini-2.5-flash")
    expired_deadline = time.monotonic() - 1.0
    res = generate_recommendation_with_meta("sys", "usr", deadline_monotonic=expired_deadline)
    assert res.success is False
    assert res.error_category == "deadline_exceeded"
    assert res.attempts == 0


def test_kpi_continuation_accumulates_tokens_and_attempts(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    model = _fixture_model()
    ctx = build_sanitized_cds_context(model)
    deadline = time.monotonic() + 30.0

    r1 = json.dumps({"kpis": [{"kpi_name": "Open AR", "source_measure": "OpenARAmount", "aggregation": "SUM"}]})
    r2 = json.dumps({"kpis": [{"kpi_name": "Overdue AR", "source_measure": "OverdueARAmount", "aggregation": "SUM"}]})
    seq = iter([
        LLMGenerationResult(generated_text=r1, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1, input_tokens=100, output_tokens=40, latency_ms=50.0),
        LLMGenerationResult(generated_text=r2, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1, input_tokens=60, output_tokens=30, latency_ms=40.0),
    ])
    seen_deadlines = []

    def spy(sys_p, usr_p, deadline_monotonic=None):
        seen_deadlines.append(deadline_monotonic)
        return next(seq)

    with patch("agents.kpi_recommender.generate_recommendation_with_meta", side_effect=spy):
        resp = recommend_kpis(model, target_min=2, target_max=2, prepared_context=ctx, deadline_monotonic=deadline)

    assert len(resp.kpis) == 2
    assert resp.execution_trace.attempts == 2
    assert resp.execution_trace.input_tokens == 160
    assert resp.execution_trace.output_tokens == 70
    assert all(d == deadline for d in seen_deadlines)


def test_filter_and_chart_accept_shared_context_and_deadline():
    model = _fixture_model()
    ctx = build_sanitized_cds_context(model)
    rows = [{"OpenARAmount": 100.0, "OverdueARAmount": 20.0, "CustomerName": "Acme"}]
    und = CDSDataUnderstandingEngine().analyze(model, rows, lineage_scope="actual_only")
    deadline = time.monotonic() + 30.0

    with patch("agents.filter_recommender.generate_recommendation_with_meta", return_value=LLMGenerationResult(success=False, error_category="deadline_exceeded")) as f_mock, \
         patch("agents.cds_multi_model.generate_recommendation_with_meta", return_value=LLMGenerationResult(success=False, error_category="deadline_exceeded")) as c_mock:
        recommend_input_filters(model, und, 6, prepared_context=ctx, deadline_monotonic=deadline)
        ChartRecommendationService().recommend(model, und, max_charts=5, prepared_context=ctx, deadline_monotonic=deadline)

    assert f_mock.call_args.kwargs.get("deadline_monotonic") == deadline
    assert c_mock.call_args.kwargs.get("deadline_monotonic") == deadline
