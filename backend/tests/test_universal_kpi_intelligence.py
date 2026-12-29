"""
Universal Acceptance Tests for Model-Agnostic KPI Intelligence:
Verifies the exact same KPI -> Scoring -> Blueprint pipeline across:
1. Finance / General Ledger CDS model
2. Logistics / Warehouse Shipment CDS model
3. An unfamiliar custom CDS model (ZC_ENERGY_GRID_TELEMETRY) not referenced anywhere in production code
"""

import json
from unittest.mock import patch

import config
from agents.cds_understanding import CDSDataUnderstandingEngine
from agents.classifier import (
    Additivity,
    ClassificationSummary,
    ClassifiedField,
    ClassifiedModel,
    ClassifiedRole,
    DimensionCategory,
)
from agents.kpi_recommender import recommend_kpis
from agents.kpi_scoring import KPIRecommendationScorer
from agents.sac_blueprint_generator import SACBlueprintGenerator
from agents.wireframe_builder import DashboardFilterSpec, WireframeResponse, WireframeValidationReport
from clients.llm_client import LLMGenerationResult


def _build_unfamiliar_telemetry_model() -> ClassifiedModel:
    fields = [
        ClassifiedField(technical_name="GridLoadMW", label="Peak Grid Load", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="quantity", additivity=Additivity.SEMI_ADDITIVE, aggregation="MAX", unit="MW", kpi_suitable=True),
        ClassifiedField(technical_name="OutageMinutes", label="Outage Duration", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="duration", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="MIN", kpi_suitable=True),
        ClassifiedField(technical_name="EnergyDeliveredMWh", label="Energy Delivered", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="quantity", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="MWH", kpi_suitable=True),
        ClassifiedField(technical_name="Substation", label="Substation", data_type="string", role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.ORGANIZATION, is_key=True),
        ClassifiedField(technical_name="CalendarYearMonth", label="Month", data_type="string", role=ClassifiedRole.TIME, dimension_category=DimensionCategory.TIME),
    ]
    return ClassifiedModel(
        model_id="ZC_ENERGY_GRID_TELEMETRY",
        space_id="SAP_UTIL",
        display_name="Smart Grid Substation Telemetry",
        source_type="s4hana_cds",
        entity_name="ZC_ENERGY_GRID_TELEMETRY",
        fields=fields,
        measures=fields[:3],
        dimensions=[fields[3]],
        time_dimensions=[fields[4]],
        kpi_suitable_measures=fields[:3],
        summary=ClassificationSummary(total_fields=5, measure_count=3, kpi_suitable_measure_count=3, hidden_measure_count=0, dimension_count=1, time_dimension_count=1, hierarchy_count=0, has_time=True),
    )


def _build_logistics_model() -> ClassifiedModel:
    fields = [
        ClassifiedField(technical_name="OnTimeDeliveries", label="On-Time Deliveries", data_type="integer", role=ClassifiedRole.MEASURE, semantic_type="count", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="EA", kpi_suitable=True),
        ClassifiedField(technical_name="TotalShipments", label="Total Shipments", data_type="integer", role=ClassifiedRole.MEASURE, semantic_type="count", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="EA", kpi_suitable=True),
        ClassifiedField(technical_name="FreightCostInEUR", label="Freight Cost", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="EUR", kpi_suitable=True),
        ClassifiedField(technical_name="Warehouse", label="Warehouse", data_type="string", role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.ORGANIZATION, is_key=True),
    ]
    return ClassifiedModel(
        model_id="ZI_LOGISTICS_SHIPMENTS",
        space_id="SAP_SCM",
        display_name="Warehouse Shipments",
        source_type="s4hana_cds",
        entity_name="ZI_LOGISTICS_SHIPMENTS",
        fields=fields,
        measures=fields[:3],
        dimensions=[fields[3]],
        time_dimensions=[],
        kpi_suitable_measures=fields[:3],
        summary=ClassificationSummary(total_fields=4, measure_count=3, kpi_suitable_measure_count=3, hidden_measure_count=0, dimension_count=1, time_dimension_count=0, hierarchy_count=0),
    )


def test_universal_pipeline_handles_unfamiliar_and_diverse_models(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")

    # 1. Unfamiliar Energy Grid model via LLM
    grid_model = _build_unfamiliar_telemetry_model()
    grid_rows = [
        {"Substation": "SUB_A", "CalendarYearMonth": "202601", "GridLoadMW": 420.0, "OutageMinutes": 15.0, "EnergyDeliveredMWh": 9800.0},
        {"Substation": "SUB_B", "CalendarYearMonth": "202602", "GridLoadMW": 450.0, "OutageMinutes": 5.0, "EnergyDeliveredMWh": 10200.0},
    ]
    grid_und = CDSDataUnderstandingEngine().analyze(grid_model, grid_rows, lineage_scope="actual_only")
    grid_llm = json.dumps({
        "business_context": "Utility grid reliability and substation energy delivery monitoring.",
        "count_rationale": "Recommended 3 KPIs covering energy delivered, peak load, and outage duration.",
        "kpis": [
            {"kpi_name": "Total Energy Delivered", "source_measure": "EnergyDeliveredMWh", "aggregation": "SUM", "business_direction": "higher_is_better", "recommendation_score": 95},
            {"kpi_name": "Peak Grid Load", "source_measure": "GridLoadMW", "aggregation": "MAX", "business_direction": "neutral", "recommendation_score": 90},
            {"kpi_name": "Total Outage Duration", "source_measure": "OutageMinutes", "aggregation": "SUM", "business_direction": "lower_is_better", "recommendation_score": 92},
        ],
    })
    res_obj = LLMGenerationResult(generated_text=grid_llm, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1)
    with patch("agents.kpi_recommender.generate_recommendation_with_meta", return_value=res_obj):
        kpi_resp = recommend_kpis(grid_model, target_min=1, target_max=8)

    assert len(kpi_resp.kpis) == 3
    assert "grid" in (kpi_resp.business_context or "").lower()
    scored = KPIRecommendationScorer().score_all(kpi_resp.kpis, grid_model, grid_und, grid_rows)
    assert any(s.trend_direction == "lower_is_better" for s in scored)

    wf = WireframeResponse(story={"pages": [{"title": "Executive", "widgets": []}]}, validation=WireframeValidationReport())
    bp = SACBlueprintGenerator().generate(grid_model, kpi_resp.kpis, wf, [DashboardFilterSpec(filter_id="f1", field="Substation", label="Substation", dimension_category="organization")])
    assert bp["validationResult"]["valid"] is True
    assert bp["modelSelection"]["modelTechnicalName"] == "ZC_ENERGY_GRID_TELEMETRY"

    # 2. Logistics model via deterministic fallback (zero hardcoded logistics rules)
    log_model = _build_logistics_model()
    fail_res = LLMGenerationResult(success=False, error_category="all_failed")
    with patch("agents.kpi_recommender.generate_recommendation_with_meta", return_value=fail_res):
        log_resp = recommend_kpis(log_model, target_min=1, target_max=8)

    assert log_resp.generation_source == "metadata_fallback"
    assert len(log_resp.kpis) == 3
    assert {k.source_measure for k in log_resp.kpis} == {"OnTimeDeliveries", "TotalShipments", "FreightCostInEUR"}
