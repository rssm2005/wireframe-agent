"""
Tests for the Metadata-Driven AI KPI Selection System (Phases 1-8):
1. Gemini selects 6 diverse KPIs
2. Duplicate KPI candidates are rejected
3. Different currency variants are handled intelligently
4. Different CDS business domains produce different recommendations
5. Invalid formulas are rejected
6. Missing metadata is handled safely (no padding weak KPIs)
7. Gemini failure triggers deterministic fallback
8. Provider attribution remains accurate
9. Privacy isolation remains intact
"""

import json
import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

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
from clients import llm_client


def _make_sales_model() -> ClassifiedModel:
    fields = [
        ClassifiedField(technical_name="NetAmountInEUR", label="Net Sales", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="EUR", currency_field="TransactionCurrency", kpi_suitable=True),
        ClassifiedField(technical_name="NetAmountInUSD", label="Net Sales USD", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="USD", currency_field="GlobalCurrency", kpi_suitable=True),
        ClassifiedField(technical_name="GrossMarginInEUR", label="Gross Margin", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="EUR", currency_field="TransactionCurrency", kpi_suitable=True),
        ClassifiedField(technical_name="BilledQuantity", label="Billed Quantity", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="quantity", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="EA", unit_field="SalesUnit", kpi_suitable=True),
        ClassifiedField(technical_name="ReturnQuantity", label="Return Quantity", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="quantity", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="EA", unit_field="SalesUnit", kpi_suitable=True),
        ClassifiedField(technical_name="CostAmountInEUR", label="Cost Amount", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="EUR", currency_field="TransactionCurrency", kpi_suitable=True),
        ClassifiedField(technical_name="SalesOrganization", label="Sales Organization", data_type="string", role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.ORGANIZATION),
        ClassifiedField(technical_name="MaterialGroup", label="Material Group", data_type="string", role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.PRODUCT),
    ]
    return ClassifiedModel(
        model_id="ZI_SALES_ANALYTICS",
        space_id="SAP_100",
        display_name="Sales Analytics",
        source_type="s4hana_cds",
        entity_name="ZI_SALES_ANALYTICS",
        fields=fields,
        measures=fields[:6],
        dimensions=fields[6:],
        time_dimensions=[],
        kpi_suitable_measures=fields[:6],
        summary=ClassificationSummary(total_fields=8, measure_count=6, kpi_suitable_measure_count=6, hidden_measure_count=0, dimension_count=2, time_dimension_count=0, hierarchy_count=0),
    )


def _make_procurement_model() -> ClassifiedModel:
    fields = [
        ClassifiedField(technical_name="NetOrderValueInEUR", label="Purchase Order Value", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="EUR", currency_field="DocumentCurrency", kpi_suitable=True),
        ClassifiedField(technical_name="OrderQuantity", label="Order Quantity", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="quantity", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="EA", unit_field="OrderUnit", kpi_suitable=True),
        ClassifiedField(technical_name="Supplier", label="Supplier", data_type="string", role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.PARTNER),
    ]
    return ClassifiedModel(
        model_id="ZI_PURCHASE_ORDERS",
        space_id="SAP_100",
        display_name="Procurement Spend",
        source_type="s4hana_cds",
        entity_name="ZI_PURCHASE_ORDERS",
        fields=fields,
        measures=fields[:2],
        dimensions=fields[2:],
        time_dimensions=[],
        kpi_suitable_measures=fields[:2],
        summary=ClassificationSummary(total_fields=3, measure_count=2, kpi_suitable_measure_count=2, hidden_measure_count=0, dimension_count=1, time_dimension_count=0, hierarchy_count=0),
    )


def test_gemini_selects_six_diverse_kpis(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    model = _make_sales_model()
    payload = json.dumps({
        "kpis": [
            {"kpi_id": "kpi_rev", "kpi_name": "Total Net Sales", "source_measure": "NetAmountInEUR", "business_category": "Revenue", "recommendation_score": 96, "aggregation": "SUM"},
            {"kpi_id": "kpi_gm", "kpi_name": "Total Gross Margin", "source_measure": "GrossMarginInEUR", "business_category": "Profitability", "recommendation_score": 94, "aggregation": "SUM"},
            {"kpi_id": "kpi_gmp", "kpi_name": "Gross Margin %", "source_measure": "GrossMarginInEUR", "formula": "(SUM(GrossMarginInEUR) / SUM(NetAmountInEUR)) * 100", "business_category": "Profitability", "recommendation_score": 92, "aggregation": "FORMULA"},
            {"kpi_id": "kpi_qty", "kpi_name": "Total Billed Quantity", "source_measure": "BilledQuantity", "business_category": "Volume", "recommendation_score": 89, "aggregation": "SUM"},
            {"kpi_id": "kpi_ret", "kpi_name": "Return Rate %", "source_measure": "ReturnQuantity", "formula": "(SUM(ReturnQuantity) / SUM(BilledQuantity)) * 100", "business_category": "Quality", "recommendation_score": 88, "aggregation": "FORMULA"},
            {"kpi_id": "kpi_cost", "kpi_name": "Total Cost", "source_measure": "CostAmountInEUR", "business_category": "Cost", "recommendation_score": 85, "aggregation": "SUM"},
        ]
    })
    res_obj = llm_client.LLMGenerationResult(generated_text=payload, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1)
    with patch("agents.kpi_recommender.generate_recommendation_with_meta", return_value=res_obj):
        resp = recommend_kpis(model, target_min=5, target_max=6)

    assert resp.generation_source == "gemini"
    assert resp.provider == "gemini"
    assert resp.model == "gemini-2.5-flash"
    assert len(resp.kpis) == 6
    assert len({k.business_category for k in resp.kpis}) >= 4


def test_duplicate_and_redundant_currency_variants_rejected(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    model = _make_sales_model()
    payload = json.dumps({
        "kpis": [
            {"kpi_name": "Net Sales EUR", "source_measure": "NetAmountInEUR", "aggregation": "SUM", "recommendation_score": 95, "reason_for_selection": "Primary EUR"},
            {"kpi_name": "Net Sales Duplicate", "source_measure": "NetAmountInEUR", "aggregation": "SUM", "recommendation_score": 90, "reason_for_selection": "Dup"},
            {"kpi_name": "Net Sales USD", "source_measure": "NetAmountInUSD", "aggregation": "SUM", "recommendation_score": 88, "reason_for_selection": "USD variant"},
            {"kpi_name": "Net Sales Global USD", "source_measure": "NetAmountInUSD", "aggregation": "SUM", "recommendation_score": 87, "reason_for_selection": "Needed so both currency views are compared for FX."},
        ]
    })
    res_obj = llm_client.LLMGenerationResult(generated_text=payload, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1)
    with patch("agents.kpi_recommender.generate_recommendation_with_meta", return_value=res_obj):
        resp = recommend_kpis(model, target_min=1, target_max=6)

    names = [k.kpi_name for k in resp.kpis]
    assert "Net Sales EUR" in names
    assert "Net Sales Duplicate" not in names
    assert "Net Sales USD" not in names
    # Explicitly justified currency variant is retained
    assert "Net Sales Global USD" in names


def test_invalid_formulas_rejected_and_missing_metadata_not_padded(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    model = _make_sales_model()
    payload = json.dumps({
        "kpis": [
            {"kpi_name": "Bad Mixed Currency", "source_measure": "NetAmountInEUR", "formula": "SUM(NetAmountInEUR) + SUM(NetAmountInUSD)", "aggregation": "FORMULA"},
            {"kpi_name": "Bad Syntax", "source_measure": "NetAmountInEUR", "formula": "SUM(NetAmountInEUR) / (", "aggregation": "FORMULA"},
            {"kpi_name": "Valid Net Sales", "source_measure": "NetAmountInEUR", "aggregation": "SUM"},
        ]
    })
    res_obj = llm_client.LLMGenerationResult(generated_text=payload, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1)
    with patch("agents.kpi_recommender.generate_recommendation_with_meta", return_value=res_obj):
        resp = recommend_kpis(model, target_min=5, target_max=6)

    # Should NOT pad weak/extra KPIs when Gemini intentionally returned fewer valid ones
    assert len(resp.kpis) == 1
    assert resp.kpis[0].kpi_name == "Valid Net Sales"
    assert resp.validation.rejected_count == 2


def test_different_domains_fallback_attribution_and_privacy(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    proc_model = _make_procurement_model()
    fail_res = llm_client.LLMGenerationResult(success=False, error_category="all_failed")

    with patch("agents.kpi_recommender.generate_recommendation_with_meta", return_value=fail_res):
        fb_resp = recommend_kpis(proc_model, target_min=1, target_max=6)

    assert fb_resp.generation_source == "metadata_fallback"
    assert fb_resp.provider is None
    assert fb_resp.llm_isolation.data_rows_sent_to_llm == 0
    assert fb_resp.llm_isolation.prompt_contains_sample_records is False
    # Direct and derived KPIs use real measures; any other field may only be counted.
    assert all(
        k.source_measure in {"NetOrderValueInEUR", "OrderQuantity"} or k.aggregation == "COUNT_DISTINCT"
        for k in fb_resp.kpis
    )

    groq_payload = json.dumps({
        "kpis": [{"kpi_name": "Total PO Spend", "source_measure": "NetOrderValueInEUR", "aggregation": "SUM", "business_category": "Spend"}]
    })
    groq_res = llm_client.LLMGenerationResult(generated_text=groq_payload, provider="groq", model="llama-3.3-70b-versatile", success=True, attempts=2, fallback_used=True)
    with patch("agents.kpi_recommender.generate_recommendation_with_meta", return_value=groq_res):
        groq_resp = recommend_kpis(proc_model, target_min=1, target_max=6)

    assert groq_resp.generation_source == "groq"
    assert groq_resp.provider == "groq"
    assert groq_resp.model == "llama-3.3-70b-versatile"


def test_distinct_metrics_same_currency_are_not_merged(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    model = _make_sales_model()
    payload = json.dumps({
        "kpis": [
            {"kpi_name": "Net Sales", "source_measure": "NetAmountInEUR", "aggregation": "SUM", "recommendation_score": 96},
            {"kpi_name": "Gross Margin", "source_measure": "GrossMarginInEUR", "aggregation": "SUM", "recommendation_score": 94},
            {"kpi_name": "Total Cost", "source_measure": "CostAmountInEUR", "aggregation": "SUM", "recommendation_score": 90},
        ]
    })
    res_obj = llm_client.LLMGenerationResult(generated_text=payload, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1)
    with patch("agents.kpi_recommender.generate_recommendation_with_meta", return_value=res_obj):
        resp = recommend_kpis(model, target_min=1, target_max=6)

    names = {k.kpi_name for k in resp.kpis}
    assert names == {"Net Sales", "Gross Margin", "Total Cost"}


def test_duplicates_do_not_consume_target_kpi_count(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    model = _make_sales_model()
    payload = json.dumps({
        "kpis": [
            {"kpi_name": "Net Sales EUR", "source_measure": "NetAmountInEUR", "aggregation": "SUM", "recommendation_score": 96},
            {"kpi_name": "Net Sales USD", "source_measure": "NetAmountInUSD", "aggregation": "SUM", "recommendation_score": 92, "reason_for_selection": "Duplicate currency view"},
            {"kpi_name": "Gross Margin", "source_measure": "GrossMarginInEUR", "aggregation": "SUM", "recommendation_score": 90},
            {"kpi_name": "Billed Quantity", "source_measure": "BilledQuantity", "aggregation": "SUM", "recommendation_score": 88},
            {"kpi_name": "Return Quantity", "source_measure": "ReturnQuantity", "aggregation": "SUM", "recommendation_score": 86},
            {"kpi_name": "Total Cost", "source_measure": "CostAmountInEUR", "aggregation": "SUM", "recommendation_score": 84},
        ]
    })
    res_obj = llm_client.LLMGenerationResult(generated_text=payload, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1)
    with patch("agents.kpi_recommender.generate_recommendation_with_meta", return_value=res_obj):
        resp = recommend_kpis(model, target_min=5, target_max=5)

    assert len(resp.kpis) == 5
    names = {k.kpi_name for k in resp.kpis}
    assert "Net Sales USD" not in names
    assert "Total Cost" in names
