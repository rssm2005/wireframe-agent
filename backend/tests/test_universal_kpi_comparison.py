"""
Universal KPI Comparison Engine & Regression Tests:
- Single universal numerical comparison rule across all KPIs and CDS models:
  - CY > PY -> Increase (+%), GREEN (#16865B), UP arrow
  - CY < PY -> Decrease (-%), RED (#D14352), DOWN arrow
  - CY = PY -> Unchanged (0.0%), NEUTRAL (#64748B), RIGHT arrow ('flat')
- higher_is_better / lower_is_better / neutral / unclassified NEVER override visual rules
- Missing & zero PY never fabricate percentages
- Ratio/percentage SUM rejection & blueprint propagation
"""

from agents.cds_understanding import CDSDataUnderstandingEngine
from agents.classifier import (
    Additivity,
    ClassificationSummary,
    ClassifiedField,
    ClassifiedModel,
    ClassifiedRole,
    DimensionCategory,
)
from agents.kpi_comparison_engine import evaluate_kpi_comparison
from agents.kpi_recommender import _validate_kpi_candidate
from agents.kpi_scoring import KPIRecommendationScorer
from agents.sac_blueprint_generator import SACBlueprintGenerator
from agents.wireframe_builder import WireframeResponse, WireframeValidationReport


def test_universal_numerical_rule_examples_and_equal_values():
    # Overdue AR: CY=688.8K, PY=707.7K -> -2.7%, RED, DOWN
    overdue = evaluate_kpi_comparison(
        current_value=688.8,
        previous_value=707.7,
        business_direction="lower_is_better",
        current_period="2026",
        previous_period="2025",
        trend_series=[720.0, 650.0, 688.8],
        currency="EUR",
    )
    assert round(overdue.percentageVariance, 1) == -2.7
    assert overdue.numericalDirection == "decrease"
    assert overdue.semanticColor == "#D14352"
    assert overdue.directionalIndicator == "down"
    assert overdue.trendSeries == [720.0, 650.0, 688.8]

    # Collected Amount: CY=127.4K, PY=185.1K -> -31.2%, RED, DOWN
    collected = evaluate_kpi_comparison(127.4, 185.1, business_direction="higher_is_better")
    assert round(collected.percentageVariance, 1) == -31.2
    assert collected.numericalDirection == "decrease"
    assert collected.semanticColor == "#D14352"
    assert collected.directionalIndicator == "down"

    # Open AR: CY=147.5K, PY=129.0K -> +14.3%, GREEN, UP
    open_ar = evaluate_kpi_comparison(147.5, 129.0, business_direction="lower_is_better")
    assert round(open_ar.percentageVariance, 1) == 14.3
    assert open_ar.numericalDirection == "increase"
    assert open_ar.semanticColor == "#16865B"
    assert open_ar.directionalIndicator == "up"

    # Equal values: CY == PY -> 0.0%, NEUTRAL, RIGHT ('flat')
    eq = evaluate_kpi_comparison(500.0, 500.0, business_direction="higher_is_better")
    assert eq.percentageVariance == 0.0
    assert eq.numericalDirection == "unchanged"
    assert eq.semanticColor == "#64748B"
    assert eq.directionalIndicator == "flat"

    # Neutral & unclassified do NOT override universal numerical color/arrow
    neut_up = evaluate_kpi_comparison(120.0, 100.0, business_direction="neutral")
    assert neut_up.semanticColor == "#16865B"
    assert neut_up.directionalIndicator == "up"

    uncl_dn = evaluate_kpi_comparison(80.0, 100.0, business_direction="unclassified")
    assert uncl_dn.semanticColor == "#D14352"
    assert uncl_dn.directionalIndicator == "down"


def test_zero_missing_py_and_ratio_sum_rejection():
    z = evaluate_kpi_comparison(100.0, 0.0, business_direction="higher_is_better")
    assert z.comparisonStatus == "zero_baseline"
    assert z.percentageVariance is None
    assert z.directionalIndicator == "none"

    z_pct = evaluate_kpi_comparison(100.0, 0.0, is_percentage=True)
    assert z_pct.comparisonStatus == "zero_baseline"
    assert z_pct.percentageVariance is None
    assert z_pct.directionalIndicator == "none"

    m = evaluate_kpi_comparison(100.0, None, business_direction="higher_is_better")
    assert m.comparisonStatus == "unavailable"
    assert m.percentageVariance is None
    assert m.directionalIndicator == "none"

    # Percentage/ratio measure must NOT use SUM
    pct_field = ClassifiedField(
        technical_name="OverduePercentage", label="Overdue Percentage", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="ratio", additivity=Additivity.NON_ADDITIVE,
        aggregation="AVG", unit="%", kpi_suitable=True,
    )
    dim = ClassifiedField(technical_name="SalesOrganization", label="Sales Org", data_type="string", role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.ORGANIZATION)
    model = ClassifiedModel(
        model_id="ZI_PCT_TEST", space_id="SAP_100", display_name="Pct Test", source_type="s4hana_cds", entity_name="ZI_PCT_TEST",
        fields=[pct_field, dim], measures=[pct_field], dimensions=[dim], time_dimensions=[], kpi_suitable_measures=[pct_field],
        summary=ClassificationSummary(total_fields=2, measure_count=1, kpi_suitable_measure_count=1, hidden_measure_count=0, dimension_count=1, time_dimension_count=0, hierarchy_count=0),
    )
    rec, err = _validate_kpi_candidate(
        {"kpi_name": "Overdue Percentage", "source_measure": "OverduePercentage", "aggregation": "SUM"},
        0, model, {"OverduePercentage": pct_field}, {"SalesOrganization": dim},
    )
    assert rec is None
    assert err is not None and "cannot use SUM" in err

    # Scorer attaches KPIComparisonContract
    valid_rec, _ = _validate_kpi_candidate(
        {"kpi_name": "Overdue Percentage", "source_measure": "OverduePercentage", "aggregation": "AVG", "business_direction": "lower_is_better"},
        0, model, {"OverduePercentage": pct_field}, {"SalesOrganization": dim},
    )
    rows = [{"OverduePercentage": 12.0}, {"OverduePercentage": 14.0}]
    und = CDSDataUnderstandingEngine().analyze(model, rows)
    scored = KPIRecommendationScorer().score_all([valid_rec], model, und, rows)
    assert scored[0].comparison_contract is not None


def test_across_unfamiliar_cds_models_and_blueprint_propagation():
    pct_field = ClassifiedField(
        technical_name="OnTimeRatio", label="On-Time Ratio", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="ratio", additivity=Additivity.NON_ADDITIVE,
        aggregation="AVG", unit="%", kpi_suitable=True,
    )
    dim = ClassifiedField(technical_name="Plant", label="Plant", data_type="string", role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.ORGANIZATION)
    model = ClassifiedModel(
        model_id="ZI_MFG_SCRAP", space_id="SAP_100", display_name="Manufacturing Quality", source_type="s4hana_cds", entity_name="ZI_MFG_SCRAP",
        fields=[pct_field, dim], measures=[pct_field], dimensions=[dim], time_dimensions=[], kpi_suitable_measures=[pct_field],
        summary=ClassificationSummary(total_fields=2, measure_count=1, kpi_suitable_measure_count=1, hidden_measure_count=0, dimension_count=1, time_dimension_count=0, hierarchy_count=0),
    )
    valid_rec, _ = _validate_kpi_candidate(
        {"kpi_name": "On-Time Delivery", "source_measure": "OnTimeRatio", "aggregation": "AVG", "business_direction": "higher_is_better"},
        0, model, {"OnTimeRatio": pct_field}, {"Plant": dim},
    )
    contract = evaluate_kpi_comparison(92.5, 88.0, business_direction="higher_is_better", is_percentage=True, unit="%")
    assert contract.semanticColor == "#16865B"
    assert contract.directionalIndicator == "up"
    assert round(contract.percentageVariance, 1) == 5.1

    wf = WireframeResponse(
        story={"title": "Manufacturing", "pages": [{"title": "Overview", "widgets": []}]},
        filters=[],
        validation=WireframeValidationReport(),
    )
    bp = SACBlueprintGenerator().generate(
        model=model,
        kpis=[valid_rec],
        wireframe=wf,
        filters=[],
        kpi_metadata_extras={valid_rec.kpi_id: {"comparison_contract": contract.model_dump()}},
    )
    kpi_widgets = [w for w in bp.get("widgets", []) if w.get("widgetType") == "KPI"]
    assert len(kpi_widgets) == 1
    assert kpi_widgets[0]["kpiConfig"]["comparisonContract"]["semanticColor"] == "#16865B"
    assert kpi_widgets[0]["kpiConfig"]["comparisonContract"]["directionalIndicator"] == "up"


def test_standardized_contract_fields_and_cy_vs_py_scoring_across_time_dimensions():
    # 1. Standardized snake_case + camelCase contract fields
    c = evaluate_kpi_comparison(
        current_value=147.5,
        previous_value=129.0,
        current_period="2026",
        previous_period="2025",
    )
    assert c.current_value == 147.5
    assert c.previous_value == 129.0
    assert c.absolute_variance == 18.5
    assert round(c.percentage_variance, 1) == 14.3
    assert c.numerical_direction == "increase"
    assert c.directional_indicator == "up"
    assert c.semantic_color == "#16865B"
    assert c.calculation_status == "valid"
    assert c.comparison_period == "2026"
    assert c.previous_period == "2025"

    # 2. Multi-year Year-only model (no YearMonth metadata) -> CY=2026 vs PY=2025
    rev_field = ClassifiedField(
        technical_name="NetSales", label="Net Sales", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE,
        aggregation="SUM", currency_field="Currency", unit="EUR", kpi_suitable=True,
    )
    yr_dim = ClassifiedField(
        technical_name="FiscalYear", label="Fiscal Year", data_type="string",
        role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.TIME, time_granularity="year",
    )
    yr_model = ClassifiedModel(
        model_id="ZI_FIN_REV", space_id="SAP_100", display_name="Finance Revenue", source_type="s4hana_cds", entity_name="ZI_FIN_REV",
        fields=[rev_field, yr_dim], measures=[rev_field], dimensions=[yr_dim], time_dimensions=[yr_dim], kpi_suitable_measures=[rev_field],
        summary=ClassificationSummary(total_fields=2, measure_count=1, kpi_suitable_measure_count=1, hidden_measure_count=0, dimension_count=1, time_dimension_count=1, hierarchy_count=0),
    )
    yr_rec, _ = _validate_kpi_candidate(
        {"kpi_name": "Net Sales", "source_measure": "NetSales", "aggregation": "SUM", "business_direction": "higher_is_better"},
        0, yr_model, {"NetSales": rev_field}, {"FiscalYear": yr_dim},
    )
    rows_multi_yr = [
        {"FiscalYear": "2024", "NetSales": 100.0},
        {"FiscalYear": "2025", "NetSales": 200.0},
        {"FiscalYear": "2026", "NetSales": 150.0},
    ]
    und_yr = CDSDataUnderstandingEngine().analyze(yr_model, rows_multi_yr)
    scored_yr = KPIRecommendationScorer().score_all([yr_rec], yr_model, und_yr, rows_multi_yr)
    cc_yr = scored_yr[0].comparison_contract
    assert cc_yr is not None
    assert cc_yr.comparison_period == "2026"
    assert cc_yr.previous_period == "2025"
    assert cc_yr.current_value == 150.0
    assert cc_yr.previous_value == 200.0
    assert cc_yr.percentage_variance == -25.0
    assert cc_yr.semantic_color == "#D14352"
    assert cc_yr.directional_indicator == "down"
    assert cc_yr.trendSeries == [100.0, 200.0, 150.0]

    # 3. Date-dimension-only model (no YearMonth, no FiscalYear) -> extracts CY/PY from Date
    dt_dim = ClassifiedField(
        technical_name="PostingDate", label="Posting Date", data_type="date",
        role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.TIME, time_granularity="date",
    )
    dt_model = ClassifiedModel(
        model_id="ZI_PROC_PO", space_id="SAP_100", display_name="Procurement", source_type="s4hana_cds", entity_name="ZI_PROC_PO",
        fields=[rev_field, dt_dim], measures=[rev_field], dimensions=[dt_dim], time_dimensions=[dt_dim], kpi_suitable_measures=[rev_field],
        summary=ClassificationSummary(total_fields=2, measure_count=1, kpi_suitable_measure_count=1, hidden_measure_count=0, dimension_count=1, time_dimension_count=1, hierarchy_count=0),
    )
    dt_rec, _ = _validate_kpi_candidate(
        {"kpi_name": "PO Spend", "source_measure": "NetSales", "aggregation": "SUM"},
        0, dt_model, {"NetSales": rev_field}, {"PostingDate": dt_dim},
    )
    rows_dt = [
        {"PostingDate": "2025-03-01", "NetSales": 100.0},
        {"PostingDate": "2026-03-01", "NetSales": 120.0},
    ]
    und_dt = CDSDataUnderstandingEngine().analyze(dt_model, rows_dt)
    scored_dt = KPIRecommendationScorer().score_all([dt_rec], dt_model, und_dt, rows_dt)
    cc_dt = scored_dt[0].comparison_contract
    assert cc_dt.comparison_period == "2026"
    assert cc_dt.previous_period == "2025"
    assert cc_dt.percentage_variance == 20.0
    assert cc_dt.semantic_color == "#16865B"
    assert cc_dt.directional_indicator == "up"
    assert cc_dt.trendSeries == [100.0, 120.0]

    # 4. Single-year model (missing PY) -> unavailable comparison, never fabricated
    rows_single = [{"FiscalYear": "2026", "NetSales": 150.0}]
    und_s = CDSDataUnderstandingEngine().analyze(yr_model, rows_single)
    scored_s = KPIRecommendationScorer().score_all([yr_rec], yr_model, und_s, rows_single)
    cc_s = scored_s[0].comparison_contract
    assert cc_s.calculation_status == "unavailable"
    assert cc_s.percentage_variance is None
    assert cc_s.directional_indicator == "none"


def test_large_small_values_and_missing_historical_observations():
    # Large values
    lg = evaluate_kpi_comparison(1_000_000_000.0, 800_000_000.0, trend_series=[])
    assert lg.percentage_variance == 25.0
    assert lg.semantic_color == "#16865B"
    assert lg.directional_indicator == "up"
    assert lg.trendSeries == []  # No fabricated historical points

    # Small values
    sm = evaluate_kpi_comparison(0.004, 0.005)
    assert sm.percentage_variance == -20.0
    assert sm.semantic_color == "#D14352"
    assert sm.directional_indicator == "down"


def test_arrow_follows_cy_py_not_final_sparkline_segment_slope():
    # 1. CY > PY, but final historical segment slopes downward ([100, 150, 120]) -> UP, GREEN
    c_up_opp = evaluate_kpi_comparison(147.5, 129.0, trend_series=[100.0, 150.0, 120.0])
    assert round(c_up_opp.percentage_variance, 1) == 14.3
    assert c_up_opp.directional_indicator == "up"
    assert c_up_opp.semantic_color == "#16865B"

    # 2. CY < PY, but final historical segment slopes upward ([150, 100, 130]) -> DOWN, RED
    c_dn_opp = evaluate_kpi_comparison(688.8, 707.7, trend_series=[150.0, 100.0, 130.0])
    assert round(c_dn_opp.percentage_variance, 1) == -2.7
    assert c_dn_opp.directional_indicator == "down"
    assert c_dn_opp.semantic_color == "#D14352"

    # 3. CY > PY, final segment slopes upward -> UP, GREEN
    c_up = evaluate_kpi_comparison(120.0, 100.0, trend_series=[100.0, 110.0, 120.0])
    assert c_up.directional_indicator == "up"
    assert c_up.semantic_color == "#16865B"

    # 4. CY < PY, final segment slopes downward -> DOWN, RED
    c_dn = evaluate_kpi_comparison(90.0, 100.0, trend_series=[120.0, 110.0, 90.0])
    assert c_dn.directional_indicator == "down"
    assert c_dn.semantic_color == "#D14352"

    # 5. CY == PY -> FLAT (horizontal), NEUTRAL GREY
    c_eq = evaluate_kpi_comparison(100.0, 100.0, trend_series=[95.0, 105.0, 100.0])
    assert c_eq.directional_indicator == "flat"
    assert c_eq.semantic_color == "#64748B"

    # 6. PY == 0 -> NO directional arrow, NEUTRAL
    c_zero = evaluate_kpi_comparison(100.0, 0.0, trend_series=[0.0, 100.0])
    assert c_zero.directional_indicator == "none"
    assert c_zero.semantic_color == "#64748B"

    # 7. PY missing -> NO directional arrow, NEUTRAL
    c_miss = evaluate_kpi_comparison(100.0, None, trend_series=[90.0, 100.0])
    assert c_miss.directional_indicator == "none"
    assert c_miss.semantic_color == "#64748B"
