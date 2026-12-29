"""
Tests for LLM-Driven KPI Business Intelligence:
- Business direction (higher_is_better vs lower_is_better vs unclassified)
- Semantic color rules (Returns increase -> red #D04452; Revenue increase -> green #13865C)
- Scorer respects LLM business_direction and computes exact CY/PY variance
- Blueprint kpiConfig persists llmDecision while preserving builder/styling/layout
- Zero business rows sent to LLM
"""

import json
from unittest.mock import patch

import config
from agents.cds_multi_model import MultiDashboardGenerator, UserDashboardConfig, UserDashboardWidgetConfig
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
from clients.llm_client import LLMGenerationResult


def _make_model() -> ClassifiedModel:
    rev = ClassifiedField(
        technical_name="NetAmountInEUR", label="Net Revenue", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE,
        aggregation="SUM", unit="EUR", currency_field="TransactionCurrency", kpi_suitable=True,
    )
    ret = ClassifiedField(
        technical_name="ReturnsAmountInEUR", label="Returns Amount", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE,
        aggregation="SUM", unit="EUR", currency_field="TransactionCurrency", kpi_suitable=True,
    )
    custom_metric = ClassifiedField(
        technical_name="CustomIndex", label="Custom Index", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="numeric", additivity=Additivity.NON_ADDITIVE,
        aggregation="AVG", kpi_suitable=True,
    )
    ym = ClassifiedField(
        technical_name="CalendarYearMonth", label="Month", data_type="string",
        role=ClassifiedRole.TIME, dimension_category=DimensionCategory.TIME,
    )
    return ClassifiedModel(
        model_id="ZI_KPI_INTEL_TEST",
        space_id="SAP_100",
        display_name="KPI Intelligence Test",
        source_type="s4hana_cds",
        entity_name="ZI_KPI_INTEL_TEST",
        fields=[rev, ret, custom_metric, ym],
        measures=[rev, ret, custom_metric],
        dimensions=[],
        time_dimensions=[ym],
        kpi_suitable_measures=[rev, ret, custom_metric],
        summary=ClassificationSummary(total_fields=4, measure_count=3, kpi_suitable_measure_count=3, hidden_measure_count=0, dimension_count=0, time_dimension_count=1, hierarchy_count=0, has_time=True),
    )


def test_llm_kpi_intelligence_direction_colors_scoring_and_blueprint(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    model = _make_model()
    rows = [
        {"CalendarYearMonth": "202512", "NetAmountInEUR": 2500.0 / 1.2, "ReturnsAmountInEUR": 125.0, "CustomIndex": 10.0},
        {"CalendarYearMonth": "202601", "NetAmountInEUR": 1000.0, "ReturnsAmountInEUR": 50.0, "CustomIndex": 10.0},
        {"CalendarYearMonth": "202602", "NetAmountInEUR": 1500.0, "ReturnsAmountInEUR": 100.0, "CustomIndex": 12.0},
    ]
    und = CDSDataUnderstandingEngine().analyze(model, rows, lineage_scope="actual_only")

    llm_payload = json.dumps({
        "kpis": [
            {
                "kpi_id": "kpi_rev",
                "kpi_name": "Total Net Revenue",
                "source_measure": "NetAmountInEUR",
                "aggregation": "SUM",
                "business_direction": "higher_is_better",
                "comparison_meaningful": True,
                "comparison_metric": "Previous Period",
                "trend_representation": "arrow_with_pct",
                "semantic_color_rule": {"increase": "#13865C", "decrease": "#D04452", "neutral": "#718096"},
                "business_interpretation": "Higher revenue indicates stronger commercial demand.",
                "recommendation_score": 95,
            },
            {
                "kpi_id": "kpi_ret",
                "kpi_name": "Total Returns Amount",
                "source_measure": "ReturnsAmountInEUR",
                "aggregation": "SUM",
                "business_direction": "lower_is_better",
                "comparison_meaningful": True,
                "comparison_metric": "Previous Period",
                "trend_representation": "arrow_with_pct",
                "semantic_color_rule": {"increase": "#D04452", "decrease": "#13865C", "neutral": "#718096"},
                "business_interpretation": "Increased returns indicate deteriorating fulfillment or product quality.",
                "recommendation_score": 91,
            },
            {
                "kpi_id": "kpi_idx",
                "kpi_name": "Custom Index",
                "source_measure": "CustomIndex",
                "aggregation": "AVG",
                "business_direction": "unclassified",
                "comparison_meaningful": False,
                "trend_representation": "none",
                "business_interpretation": "",
                "recommendation_score": 78,
            },
        ]
    })

    captured_prompts = []

    def spy_llm(sys_p, usr_p):
        captured_prompts.append(f"{sys_p}\n{usr_p}")
        return LLMGenerationResult(generated_text=llm_payload, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1)

    with patch("agents.kpi_recommender.generate_recommendation_with_meta", side_effect=spy_llm):
        kpi_resp = recommend_kpis(model, target_min=3, target_max=6)

    assert kpi_resp.llm_isolation.data_rows_sent_to_llm == 0
    assert all("1500.0" not in p for p in captured_prompts)

    scored = KPIRecommendationScorer().score_all(kpi_resp.kpis, model, und, rows)
    by_id = {s.kpi.kpi_id: s for s in scored}
    assert by_id["kpi_rev"].trend_direction == "higher_is_better"
    assert by_id["kpi_rev"].actual_value == 2500.0
    assert by_id["kpi_rev"].actual_variance_pct == 20.0  # CY (2026: 2500.0) vs PY (2025: 2500/1.2)

    assert by_id["kpi_ret"].trend_direction == "lower_is_better"
    assert by_id["kpi_ret"].kpi.intelligence_decision.semantic_color_rule["increase"] == "#D04452"

    assert by_id["kpi_idx"].kpi.intelligence_decision.business_direction == "unclassified"
    assert by_id["kpi_idx"].kpi.intelligence_decision.semantic_color_rule["increase"] == "#718096"

    dash = UserDashboardConfig(
        dashboard_id="dash_intel",
        name="Intel Dashboard",
        widgets=[
            UserDashboardWidgetConfig(widget_id="kpi_ret", kind="kpi", source_model_id=model.model_id, kpi=by_id["kpi_ret"].kpi.model_dump()),
        ],
    )
    bp = MultiDashboardGenerator().generate_dashboards([dash], {model.model_id: model}, [])[0]["sac_blueprint"]
    kpi_bp = bp["widgets"][0]
    assert kpi_bp["kpiConfig"]["businessDirection"] == "lower_is_better"
    assert kpi_bp["kpiConfig"]["semanticColorRule"]["increase"] == "#D04452"
    assert kpi_bp["kpiConfig"]["llmDecision"]["comparison_metric"] == "Previous Period"
    assert {"builder", "styling", "layout", "executionContract"}.issubset(kpi_bp.keys())
