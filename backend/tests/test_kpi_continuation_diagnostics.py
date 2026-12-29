"""
Regression tests for KPI metadata grounding, validation-aware continuation,
and sanitized continuation failure diagnostics.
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


def _make_collections_model():
    def _m(name, label, sem="currency", unit="EUR", agg="SUM"):
        return ClassifiedField(
            technical_name=name, label=label, data_type="decimal",
            role=ClassifiedRole.MEASURE, semantic_type=sem,
            additivity=Additivity.ADDITIVE, aggregation=agg,
            unit=unit, currency_field="Currency" if sem == "currency" else None,
            kpi_suitable=True,
        )
    measures = [
        _m("OpenARAmount", "Open AR Amount"),
        _m("OverdueARAmount", "Overdue AR Amount"),
        _m("ActualCollections", "Actual Collections"),
        _m("CollectionTarget", "Collection Target"),
        _m("CreditSalesAmount", "Credit Sales Amount"),
        _m("OverdueInvoiceCount", "Overdue Invoice Count", sem="count", unit="EA"),
    ]
    dim = ClassifiedField(
        technical_name="CustomerName", label="Customer", data_type="string",
        role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.PARTNER,
    )
    return ClassifiedModel(
        model_id="ZC_COL_COLLECTIONSQRY", space_id="SAP_100", display_name="Collections Query",
        source_type="s4hana_cds", entity_name="ZC_COL_COLLECTIONSQRY",
        fields=[*measures, dim], measures=measures, dimensions=[dim],
        time_dimensions=[], kpi_suitable_measures=measures,
        summary=ClassificationSummary(
            total_fields=7, measure_count=6, kpi_suitable_measure_count=6,
            hidden_measure_count=0, dimension_count=1, time_dimension_count=0, hierarchy_count=0,
        ),
    )


def test_continuation_recovers_from_rejected_hallucinated_measure_and_exposes_diagnostics(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    model = _make_collections_model()
    prompts = []

    first_resp = json.dumps({
        "kpis": [
            {"kpi_name": "Open AR Amount", "source_measure": "OpenARAmount", "aggregation": "SUM"},
            {"kpi_name": "Overdue AR Amount", "source_measure": "OverdueARAmount", "aggregation": "SUM"},
            {"kpi_name": "Actual Collections", "source_measure": "ActualCollections", "aggregation": "SUM"},
            {"kpi_name": "Collection Target", "source_measure": "CollectionTarget", "aggregation": "SUM"},
            # Hallucinated measure (like runtime diagnostic CreditSales90DAmount)
            {"kpi_name": "Days Sales Outstanding", "source_measure": "CreditSales90DAmount", "aggregation": "SUM"},
        ]
    })
    second_resp = json.dumps({
        "kpis": [
            {"kpi_name": "Credit Sales Amount", "source_measure": "CreditSalesAmount", "aggregation": "SUM"},
            {"kpi_name": "Overdue Invoice Count", "source_measure": "OverdueInvoiceCount", "aggregation": "COUNT"},
        ]
    })
    responses = iter([
        LLMGenerationResult(generated_text=first_resp, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1),
        LLMGenerationResult(generated_text=second_resp, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1),
    ])

    def spy(sys_p, usr_p):
        prompts.append(usr_p)
        return next(responses)

    with patch("agents.kpi_recommender.generate_recommendation_with_meta", side_effect=spy):
        resp = recommend_kpis(model, target_min=5, target_max=6)

    assert len(resp.kpis) == 6
    assert resp.recommendation_count_status == "target_met"
    assert resp.validation.pipeline_diagnostics["continuation_calls"] == 1
    assert resp.validation.pipeline_diagnostics["continuation_stop_reason"] == "target_reached"
    # Allowlist and exact rejected field reason were sent to Gemini
    assert "AUTHORITATIVE ALLOWED EXACT MEASURE NAMES" in prompts[0]
    assert "CreditSales90DAmount" in prompts[1]
    assert "ALLOWED EXACT MEASURE NAMES" in prompts[1]


def test_continuation_failure_exposes_specific_error_category(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    model = _make_collections_model()
    first_resp = json.dumps({
        "kpis": [
            {"kpi_name": "Open AR Amount", "source_measure": "OpenARAmount", "aggregation": "SUM"},
            {"kpi_name": "Overdue AR Amount", "source_measure": "OverdueARAmount", "aggregation": "SUM"},
            {"kpi_name": "Actual Collections", "source_measure": "ActualCollections", "aggregation": "SUM"},
            {"kpi_name": "Collection Target", "source_measure": "CollectionTarget", "aggregation": "SUM"},
        ]
    })
    responses = iter([
        LLMGenerationResult(generated_text=first_resp, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1),
        LLMGenerationResult(generated_text=None, provider=None, model=None, success=False, attempts=2, error_category="transient"),
    ])

    with patch("agents.kpi_recommender.generate_recommendation_with_meta", side_effect=lambda s, u: next(responses)):
        resp = recommend_kpis(model, target_min=5, target_max=6)

    assert len(resp.kpis) == 4
    assert resp.recommendation_count_status == "exhausted_partial"
    assert resp.validation.pipeline_diagnostics["continuation_stop_reason"] == "llm_call_failed:transient"
