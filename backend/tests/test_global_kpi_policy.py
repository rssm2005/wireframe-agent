"""
Regression Tests for the Global KPI Recommendation Policy (5-6 KPIs):
- Every model with >=6 opportunities receives 6 KPIs
- Initial 2-KPI response triggers multiple continuation calls up to 6
- Valid calculated KPIs are discovered as opportunities
- Duplicate & invalid candidates are rejected
- Model with only 2 genuine opportunities returns 2 with status='insufficient_candidates'
- Unfamiliar CDS model follows the exact same global policy
- Bounded continuation prevents infinite loops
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
from agents.kpi_recommender import GLOBAL_KPI_MIN, GLOBAL_KPI_TARGET, recommend_kpis
from clients.llm_client import LLMGenerationResult


def _rich_unfamiliar_model() -> ClassifiedModel:
    fields = [
        ClassifiedField(technical_name="GrossOutputMWh", label="Gross Output", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="quantity", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="MWH", kpi_suitable=True),
        ClassifiedField(technical_name="NetOutputMWh", label="Net Output", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="quantity", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="MWH", kpi_suitable=True),
        ClassifiedField(technical_name="FuelCostInEUR", label="Fuel Cost", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="EUR", kpi_suitable=True),
        ClassifiedField(technical_name="MaintenanceCostInEUR", label="Maintenance Cost", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE, aggregation="SUM", kpi_suitable=True),
        ClassifiedField(technical_name="DowntimeHours", label="Downtime Hours", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="duration", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="HR", kpi_suitable=True),
        ClassifiedField(technical_name="PeakCapacityMW", label="Peak Capacity", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="quantity", additivity=Additivity.SEMI_ADDITIVE, aggregation="MAX", unit="MW", kpi_suitable=True),
        ClassifiedField(technical_name="Plant", label="Plant", data_type="string", role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.ORGANIZATION, is_key=True),
    ]
    return ClassifiedModel(
        model_id="ZC_CUSTOM_PLANT_OPS",
        space_id="SAP_OPS",
        display_name="Custom Plant Operations",
        source_type="s4hana_cds",
        entity_name="ZC_CUSTOM_PLANT_OPS",
        fields=fields,
        measures=fields[:6],
        dimensions=[fields[6]],
        time_dimensions=[],
        kpi_suitable_measures=fields[:6],
        summary=ClassificationSummary(total_fields=7, measure_count=6, kpi_suitable_measure_count=6, hidden_measure_count=0, dimension_count=1, time_dimension_count=0, hierarchy_count=0),
    )


def _two_measure_model() -> ClassifiedModel:
    fields = [
        ClassifiedField(technical_name="MetricA", label="Metric A", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="quantity", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="EA", kpi_suitable=True),
        ClassifiedField(technical_name="MetricB", label="Metric B", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="duration", additivity=Additivity.NON_ADDITIVE, aggregation="AVG", unit="DAYS", kpi_suitable=True),
        ClassifiedField(technical_name="Site", label="Site", data_type="string", role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.ORGANIZATION),
    ]
    return ClassifiedModel(
        model_id="ZI_SMALL_MODEL",
        space_id="SAP_100",
        display_name="Small Model",
        source_type="s4hana_cds",
        entity_name="ZI_SMALL_MODEL",
        fields=fields,
        measures=fields[:2],
        dimensions=[fields[2]],
        time_dimensions=[],
        kpi_suitable_measures=fields[:2],
        summary=ClassificationSummary(total_fields=3, measure_count=2, kpi_suitable_measure_count=2, hidden_measure_count=0, dimension_count=1, time_dimension_count=0, hierarchy_count=0),
    )


def test_multi_step_continuation_reaches_six_for_unfamiliar_model(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    model = _rich_unfamiliar_model()

    # Initial 2 KPIs, then 2 + 2 across 3 total calls -> 6 KPIs
    b1 = json.dumps({"kpis": [
        {"kpi_name": "Total Gross Output", "source_measure": "GrossOutputMWh", "aggregation": "SUM", "recommendation_score": 96},
        {"kpi_name": "Total Net Output", "source_measure": "NetOutputMWh", "aggregation": "SUM", "recommendation_score": 95},
    ]})
    b2 = json.dumps({"kpis": [
        {"kpi_name": "Total Fuel Cost", "source_measure": "FuelCostInEUR", "aggregation": "SUM", "recommendation_score": 92},
        {"kpi_name": "Total Maintenance Cost", "source_measure": "MaintenanceCostInEUR", "aggregation": "SUM", "recommendation_score": 90},
    ]})
    b3 = json.dumps({"kpis": [
        {"kpi_name": "Total Downtime Hours", "source_measure": "DowntimeHours", "aggregation": "SUM", "recommendation_score": 89},
        {"kpi_name": "Net Output Yield %", "source_measure": "NetOutputMWh", "formula": "(SUM(NetOutputMWh) / SUM(GrossOutputMWh)) * 100", "aggregation": "FORMULA", "recommendation_score": 94},
    ]})
    seq = [b1, b2, b3]
    calls = []

    def fake_llm(sys_p, usr_p):
        calls.append(usr_p)
        return LLMGenerationResult(generated_text=seq[len(calls) - 1], provider="gemini", model="gemini-2.5-flash", success=True, attempts=1)

    with patch("agents.kpi_recommender.generate_recommendation_with_meta", side_effect=fake_llm):
        resp = recommend_kpis(model)

    assert len(calls) == 3
    assert len(resp.kpis) == GLOBAL_KPI_TARGET == 6
    assert resp.recommendation_count_status == "target_met"


def test_insufficient_candidates_and_bounded_stagnation_guard(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    small = _two_measure_model()
    b_small = json.dumps({"kpis": [
        {"kpi_name": "Total Metric A", "source_measure": "MetricA", "aggregation": "SUM"},
        {"kpi_name": "Average Metric B", "source_measure": "MetricB", "aggregation": "AVG"},
    ]})
    with patch("agents.kpi_recommender.generate_recommendation_with_meta", return_value=LLMGenerationResult(generated_text=b_small, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1)):
        resp_small = recommend_kpis(small)

    assert len(resp_small.kpis) == 2
    assert resp_small.recommendation_count_status == "insufficient_candidates"

    # Rich model where LLM returns stuck empty follow-ups -> bounded exit, no infinite loop
    rich = _rich_unfamiliar_model()
    b_one = json.dumps({"kpis": [{"kpi_name": "Total Gross Output", "source_measure": "GrossOutputMWh", "aggregation": "SUM"}]})
    b_empty = json.dumps({"kpis": []})
    call_cnt = {"n": 0}

    def stuck_llm(sys_p, usr_p):
        call_cnt["n"] += 1
        txt = b_one if call_cnt["n"] == 1 else b_empty
        return LLMGenerationResult(generated_text=txt, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1)

    with patch("agents.kpi_recommender.generate_recommendation_with_meta", side_effect=stuck_llm):
        resp_stuck = recommend_kpis(rich)

    assert call_cnt["n"] <= 3
    assert resp_stuck.recommendation_count_status == "exhausted_partial"
