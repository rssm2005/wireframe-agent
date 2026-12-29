"""
Tests for Adaptive KPI Recommendation Count & Quality (1-8 KPIs):
- Strong models (e.g., ZC_COL_COLLECTIONSQRY) receiving 6-8 KPIs with business_context & count_rationale
- Limited models receiving fewer KPIs without weak padding
- Single-measure models receiving 1 KPI
- Duplicate elimination, invalid formulas, currency/unit incompatibility, non-additive SUM rejection
- LLM failure triggering deterministic fallback
"""

import json
from unittest.mock import patch

import config
from agents.classifier import (
    Additivity,
    ClassificationSummary,
    ClassifiedField,
    ClassifiedModel,
    ClassifiedRole,
    DimensionCategory,
)
from agents.kpi_recommender import recommend_kpis
from clients.llm_client import LLMGenerationResult


def _collections_model() -> ClassifiedModel:
    fields = [
        ClassifiedField(technical_name="CollectionsAmountInEUR", label="Collections Amount", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="EUR", currency_field="CompanyCodeCurrency", kpi_suitable=True),
        ClassifiedField(technical_name="OverdueReceivablesInEUR", label="Overdue Receivables", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.SEMI_ADDITIVE, aggregation="LAST", unit="EUR", currency_field="CompanyCodeCurrency", kpi_suitable=True),
        ClassifiedField(technical_name="OpenReceivablesInEUR", label="Open Receivables", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.SEMI_ADDITIVE, aggregation="LAST", unit="EUR", currency_field="CompanyCodeCurrency", kpi_suitable=True),
        ClassifiedField(technical_name="CreditExposureInEUR", label="Credit Exposure", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.SEMI_ADDITIVE, aggregation="LAST", unit="EUR", currency_field="CompanyCodeCurrency", kpi_suitable=True),
        ClassifiedField(technical_name="DaysSalesOutstanding", label="Days Sales Outstanding", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="duration", additivity=Additivity.NON_ADDITIVE, aggregation="AVG", unit="DAYS", kpi_suitable=True),
        ClassifiedField(technical_name="DaysBeyondTerms", label="Avg Days Beyond Terms", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="duration", additivity=Additivity.NON_ADDITIVE, aggregation="AVG", unit="DAYS", kpi_suitable=True),
        ClassifiedField(technical_name="OnTimeCollectionsInEUR", label="On-Time Collections", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="EUR", currency_field="CompanyCodeCurrency", kpi_suitable=True),
        ClassifiedField(technical_name="Customer", label="Customer", data_type="string", role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.PARTNER, is_key=True),
    ]
    return ClassifiedModel(
        model_id="ZC_COL_COLLECTIONSQRY",
        space_id="SAP_FIN",
        display_name="Credit Customer Collections & Payment Days",
        source_type="s4hana_cds",
        entity_name="ZC_COL_COLLECTIONSQRY",
        fields=fields,
        measures=fields[:7],
        dimensions=[fields[7]],
        time_dimensions=[],
        kpi_suitable_measures=fields[:7],
        summary=ClassificationSummary(total_fields=8, measure_count=7, kpi_suitable_measure_count=7, hidden_measure_count=0, dimension_count=1, time_dimension_count=0, hierarchy_count=0),
    )


def _single_measure_model() -> ClassifiedModel:
    m = ClassifiedField(
        technical_name="Headcount", label="Headcount", data_type="integer",
        role=ClassifiedRole.MEASURE, semantic_type="count", additivity=Additivity.SEMI_ADDITIVE,
        aggregation="LAST", kpi_suitable=True,
    )
    d = ClassifiedField(technical_name="OrgUnit", label="Org Unit", data_type="string", role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.ORGANIZATION)
    return ClassifiedModel(
        model_id="ZI_HR_HEADCOUNT",
        space_id="SAP_HR",
        display_name="Headcount Snapshot",
        source_type="s4hana_cds",
        entity_name="ZI_HR_HEADCOUNT",
        fields=[m, d],
        measures=[m],
        dimensions=[d],
        time_dimensions=[],
        kpi_suitable_measures=[m],
        summary=ClassificationSummary(total_fields=2, measure_count=1, kpi_suitable_measure_count=1, hidden_measure_count=0, dimension_count=1, time_dimension_count=0, hierarchy_count=0),
    )


def test_strong_collections_model_gets_7_kpis_and_non_additive_sum_rejected(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    model = _collections_model()
    payload = json.dumps({
        "business_context": "Credit Customer Collections and Payment Days analytics.",
        "count_rationale": "Recommended 7 distinct KPIs covering collections, overdue exposure, DSO, and on-time rate.",
        "kpis": [
            {"kpi_name": "Total Collections", "source_measure": "CollectionsAmountInEUR", "aggregation": "SUM", "recommendation_score": 96},
            {"kpi_name": "Overdue Receivables", "source_measure": "OverdueReceivablesInEUR", "aggregation": "LAST", "recommendation_score": 95},
            {"kpi_name": "Open Receivables", "source_measure": "OpenReceivablesInEUR", "aggregation": "LAST", "recommendation_score": 93},
            {"kpi_name": "Credit Exposure", "source_measure": "CreditExposureInEUR", "aggregation": "LAST", "recommendation_score": 90},
            {"kpi_name": "Days Sales Outstanding", "source_measure": "DaysSalesOutstanding", "aggregation": "AVG", "recommendation_score": 92},
            {"kpi_name": "Invalid DSO Sum", "source_measure": "DaysSalesOutstanding", "aggregation": "SUM", "recommendation_score": 89},
            {"kpi_name": "Avg Days Beyond Terms", "source_measure": "DaysBeyondTerms", "aggregation": "AVG", "recommendation_score": 88},
            {"kpi_name": "On-Time Collection %", "source_measure": "OnTimeCollectionsInEUR", "formula": "(SUM(OnTimeCollectionsInEUR) / SUM(CollectionsAmountInEUR)) * 100", "aggregation": "FORMULA", "recommendation_score": 94},
        ],
    })
    res_obj = llm_client_res = LLMGenerationResult(generated_text=payload, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1)
    with patch("agents.kpi_recommender.generate_recommendation_with_meta", return_value=res_obj):
        resp = recommend_kpis(model, target_min=1, target_max=8)

    assert resp.generation_source == "gemini"
    assert len(resp.kpis) == 7
    assert resp.validation.rejected_count == 1
    assert any("non-additive" in r.lower() for r in resp.validation.rejected_reasons)
    assert "Collections" in (resp.business_context or "")
    assert "7 distinct KPIs" in (resp.count_rationale or "")


def test_single_measure_model_gets_one_kpi_and_fallback_works(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    model = _single_measure_model()
    fail_res = LLMGenerationResult(success=False, error_category="all_failed")

    with patch("agents.kpi_recommender.generate_recommendation_with_meta", return_value=fail_res):
        resp = recommend_kpis(model, target_min=1, target_max=8)

    assert resp.generation_source == "metadata_fallback"
    assert len(resp.kpis) == 1
    assert resp.kpis[0].source_measure == "Headcount"


def test_initial_two_kpi_response_triggers_followup_to_reach_six(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    model = _collections_model()

    batch1 = json.dumps({
        "kpis": [
            {"kpi_name": "Total Collections", "source_measure": "CollectionsAmountInEUR", "aggregation": "SUM", "recommendation_score": 96},
            {"kpi_name": "Overdue Receivables", "source_measure": "OverdueReceivablesInEUR", "aggregation": "LAST", "recommendation_score": 95},
        ]
    })
    batch2 = json.dumps({
        "kpis": [
            {"kpi_name": "Open Receivables", "source_measure": "OpenReceivablesInEUR", "aggregation": "LAST", "recommendation_score": 93},
            {"kpi_name": "Credit Exposure", "source_measure": "CreditExposureInEUR", "aggregation": "LAST", "recommendation_score": 90},
            {"kpi_name": "Days Sales Outstanding", "source_measure": "DaysSalesOutstanding", "aggregation": "AVG", "recommendation_score": 92},
            {"kpi_name": "On-Time Collection %", "source_measure": "OnTimeCollectionsInEUR", "formula": "(SUM(OnTimeCollectionsInEUR) / SUM(CollectionsAmountInEUR)) * 100", "aggregation": "FORMULA", "recommendation_score": 94},
        ]
    })
    calls = []

    def fake_llm(sys_p, usr_p):
        calls.append(usr_p)
        txt = batch1 if len(calls) == 1 else batch2
        return LLMGenerationResult(generated_text=txt, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1)

    with patch("agents.kpi_recommender.generate_recommendation_with_meta", side_effect=fake_llm):
        resp = recommend_kpis(model, target_min=5, target_max=6)

    assert len(calls) == 2
    assert len(resp.kpis) == 6
    assert resp.generation_source == "gemini"


def test_continuation_rejects_invalid_formulas_and_duplicates_and_caps_at_six(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    model = _collections_model()

    # 1. Two valid + invalid formulas, follow-up returns invalid/duplicate -> returns only 2
    b1 = json.dumps({
        "kpis": [
            {"kpi_name": "Total Collections", "source_measure": "CollectionsAmountInEUR", "aggregation": "SUM", "recommendation_score": 96},
            {"kpi_name": "Overdue Receivables", "source_measure": "OverdueReceivablesInEUR", "aggregation": "LAST", "recommendation_score": 95},
            {"kpi_name": "Bad Formula", "source_measure": "CollectionsAmountInEUR", "formula": "SUM(MissingMeasure) / 2", "aggregation": "FORMULA"},
        ]
    })
    b2_invalid_dup = json.dumps({
        "kpis": [
            {"kpi_name": "Total Collections", "source_measure": "CollectionsAmountInEUR", "aggregation": "SUM"},
            {"kpi_name": "Bad Syntax", "source_measure": "OpenReceivablesInEUR", "formula": "SUM(OpenReceivablesInEUR) / (", "aggregation": "FORMULA"},
        ]
    })
    seq = [b1, b2_invalid_dup]
    with patch("agents.kpi_recommender.generate_recommendation_with_meta", side_effect=lambda *a, **kw: LLMGenerationResult(generated_text=seq.pop(0), provider="gemini", model="gemini-2.5-flash", success=True, attempts=1)):
        resp_two = recommend_kpis(model, target_min=5, target_max=6)
    assert len(resp_two.kpis) == 2

    # 2. Seven valid distinct candidates -> returns top 6
    seven = json.dumps({
        "kpis": [
            {"kpi_name": "Total Collections", "source_measure": "CollectionsAmountInEUR", "aggregation": "SUM", "recommendation_score": 96},
            {"kpi_name": "Overdue Receivables", "source_measure": "OverdueReceivablesInEUR", "aggregation": "LAST", "recommendation_score": 95},
            {"kpi_name": "Open Receivables", "source_measure": "OpenReceivablesInEUR", "aggregation": "LAST", "recommendation_score": 94},
            {"kpi_name": "Credit Exposure", "source_measure": "CreditExposureInEUR", "aggregation": "LAST", "recommendation_score": 93},
            {"kpi_name": "Days Sales Outstanding", "source_measure": "DaysSalesOutstanding", "aggregation": "AVG", "recommendation_score": 92},
            {"kpi_name": "Avg Days Beyond Terms", "source_measure": "DaysBeyondTerms", "aggregation": "AVG", "recommendation_score": 91},
            {"kpi_name": "On-Time Collections", "source_measure": "OnTimeCollectionsInEUR", "aggregation": "SUM", "recommendation_score": 90},
        ]
    })
    with patch("agents.kpi_recommender.generate_recommendation_with_meta", return_value=LLMGenerationResult(generated_text=seven, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1)):
        resp_six = recommend_kpis(model, target_min=5, target_max=6)
    assert len(resp_six.kpis) == 6
