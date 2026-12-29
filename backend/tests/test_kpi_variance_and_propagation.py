"""
Regression tests for exact KPI variance ((CY - PY) / abs(PY) * 100),
zero/missing PY handling, currency/unit consistency, and blueprint-to-frontend
LLM intelligence propagation.
"""

from agents.calculated_measures import FormulaEngine
from agents.cds_multi_model import MultiDashboardGenerator, UserDashboardConfig, UserDashboardWidgetConfig
from agents.classifier import (
    Additivity,
    ClassificationSummary,
    ClassifiedField,
    ClassifiedModel,
    ClassifiedRole,
    DimensionCategory,
)
from agents.kpi_recommender import KpiIntelligenceDecision, KpiRecommendation
from agents.sac_blueprint_generator import SACBlueprintGenerator
from agents.wireframe_builder import DashboardFilterSpec, WireframeResponse, WireframeValidationReport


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
    org = ClassifiedField(
        technical_name="SalesOrganization", label="Sales Organization", data_type="string",
        role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.ORGANIZATION, is_key=True,
    )
    return ClassifiedModel(
        model_id="ZI_VAR_TEST",
        space_id="SAP_100",
        display_name="Variance Test",
        source_type="s4hana_cds",
        entity_name="ZI_VAR_TEST",
        fields=[rev, ret, org],
        measures=[rev, ret],
        dimensions=[org],
        time_dimensions=[],
        kpi_suitable_measures=[rev, ret],
        summary=ClassificationSummary(total_fields=3, measure_count=2, kpi_suitable_measure_count=2, hidden_measure_count=0, dimension_count=1, time_dimension_count=0, hierarchy_count=0),
    )


def test_exact_yoy_variance_and_zero_missing_py_guards():
    # Returns: CY 1107.03, PY 340.63 -> ((1107.03 - 340.63) / 340.63) * 100 = 224.9949%
    ret_var = FormulaEngine.compute_yoy_growth_pct(1107.03, 340.63)
    assert ret_var.status == "ok"
    assert round(ret_var.value, 1) == 225.0

    # Revenue: CY 495.0, PY 150.8 -> ((495.0 - 150.8) / 150.8) * 100 = 228.2493%
    rev_var = FormulaEngine.compute_yoy_growth_pct(495.0, 150.8)
    assert rev_var.status == "ok"
    assert round(rev_var.value, 1) == 228.2

    # Zero or missing PY must NOT silently return 0.0
    zero_py = FormulaEngine.compute_yoy_growth_pct(100.0, 0.0)
    assert zero_py.status == "division_by_zero"
    assert zero_py.value is None

    missing_py = FormulaEngine.compute_yoy_growth_pct(100.0, None)
    assert missing_py.status == "missing_data"
    assert missing_py.value is None


def test_llm_kpi_decision_propagates_through_both_blueprint_generators():
    model = _make_model()
    intel = KpiIntelligenceDecision(
        business_direction="lower_is_better",
        comparison_meaningful=True,
        comparison_metric="Previous Year",
        trend_representation="arrow_with_pct",
        semantic_color_rule={"increase": "#D04452", "decrease": "#13865C", "neutral": "#718096"},
        business_interpretation="Increased returns indicate higher quality/fulfillment issues.",
    )
    kpi = KpiRecommendation(
        kpi_id="kpi_ret", kpi_name="Returns Amount EUR", source_measure="ReturnsAmountInEUR",
        source_measures=["ReturnsAmountInEUR"], business_explanation="Total returns",
        aggregation="SUM", additivity="additive", unit="EUR", currency_field="TransactionCurrency",
        format_hint="currency", suitable_dimensions=["SalesOrganization"],
        recommended_chart="bar_column", reason_for_selection="Quality tracking",
        intelligence_decision=intel,
    )

    wf = WireframeResponse(story={"pages": [{"title": "Executive", "widgets": []}]}, validation=WireframeValidationReport())
    bp1 = SACBlueprintGenerator().generate(model, [kpi], wf, [DashboardFilterSpec(filter_id="f1", field="SalesOrganization", label="Sales Org", dimension_category="organization")])
    k1 = bp1["widgets"][0]["kpiConfig"]
    assert k1["businessDirection"] == "lower_is_better"
    assert k1["semanticColorRule"]["increase"] == "#D04452"
    assert k1["comparison"]["available"] is True
    assert k1["comparison"]["comparisonMeasure"] == "Previous Year"

    dash = UserDashboardConfig(
        dashboard_id="d1",
        name="Exec",
        widgets=[UserDashboardWidgetConfig(widget_id="kpi_ret", kind="kpi", source_model_id=model.model_id, kpi=kpi.model_dump())],
    )
    bp2 = MultiDashboardGenerator().generate_dashboards([dash], {model.model_id: model}, [])[0]["sac_blueprint"]
    k2 = bp2["widgets"][0]["kpiConfig"]
    assert k2["businessDirection"] == "lower_is_better"
    assert k2["llmDecision"]["business_interpretation"] == intel.business_interpretation
