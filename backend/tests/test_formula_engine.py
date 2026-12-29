"""
Unit tests for the SAC-style Calculated Measures & Safe Formula Engine.
Covers currency vs percentage disambiguation, weighted ratios, contribution %,
YoY growth, division-by-zero, null/missing values, negative values, and
metadata-driven formula derivation.
"""

from agents.calculated_measures import (
    FormulaEngine,
    derive_calculated_measures,
    is_currency_field_metadata,
    is_percentage_field_metadata,
)
from agents.classifier import (
    Additivity,
    ClassificationSummary,
    ClassifiedField,
    ClassifiedModel,
    ClassifiedRole,
    DimensionCategory,
    _classify_measure_semantic_type,
)
from agents.kpi_recommender import _format_hint_for_measure
from agents.kpi_scoring import CustomKpiInput, KPIDefinitionValidator
from adapters.base import RawFieldMetadata


def _make_sales_model() -> ClassifiedModel:
    net_amt = ClassifiedField(
        technical_name="NetAmountInEUR",
        label="Net Sales Revenue",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="currency",
        additivity=Additivity.ADDITIVE,
        aggregation="SUM",
        unit="EUR",
        currency_field="TransactionCurrency",
        kpi_suitable=True,
    )
    gross_margin = ClassifiedField(
        technical_name="GrossMarginInEUR",
        label="Gross Margin",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="currency",
        additivity=Additivity.ADDITIVE,
        aggregation="SUM",
        unit="EUR",
        currency_field="TransactionCurrency",
        kpi_suitable=True,
    )
    billed_qty = ClassifiedField(
        technical_name="BilledQuantity",
        label="Billed Quantity",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="quantity",
        additivity=Additivity.ADDITIVE,
        aggregation="SUM",
        unit="EA",
        unit_field="SalesUnit",
        kpi_suitable=True,
    )
    return_qty = ClassifiedField(
        technical_name="ReturnQuantity",
        label="Return Quantity",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="quantity",
        additivity=Additivity.ADDITIVE,
        aggregation="SUM",
        unit="EA",
        unit_field="SalesUnit",
        kpi_suitable=True,
    )
    billing_doc = ClassifiedField(
        technical_name="BillingDocument",
        label="Billing Document",
        data_type="string",
        role=ClassifiedRole.DIMENSION,
        dimension_category=DimensionCategory.DOCUMENT,
        is_key=True,
    )
    return ClassifiedModel(
        model_id="ZI_SALES_TEST",
        space_id="SAP_100",
        display_name="Sales Analysis",
        source_type="s4hana_cds",
        entity_name="ZI_SALES_TEST",
        fields=[net_amt, gross_margin, billed_qty, return_qty, billing_doc],
        measures=[net_amt, gross_margin, billed_qty, return_qty],
        dimensions=[billing_doc],
        time_dimensions=[],
        kpi_suitable_measures=[net_amt, gross_margin, billed_qty, return_qty],
        summary=ClassificationSummary(
            total_fields=5,
            measure_count=4,
            kpi_suitable_measure_count=4,
            hidden_measure_count=0,
            dimension_count=1,
            time_dimension_count=0,
            hierarchy_count=0,
            has_time=False,
        ),
    )


def test_gross_margin_in_eur_never_misclassified_as_percentage():
    raw_calculated = RawFieldMetadata(
        technical_name="GrossMarginInEUR",
        label="Gross Margin",
        data_type="decimal",
        annotations={"AnalyticsDetails.calculatedMeasure": True},
    )
    sem_type, _ = _classify_measure_semantic_type(raw_calculated)
    assert sem_type == "currency"

    cf = ClassifiedField(
        technical_name="GrossMarginInEUR",
        label="Gross Margin",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type=sem_type,
        additivity=Additivity.ADDITIVE,
        aggregation="SUM",
    )
    assert is_currency_field_metadata(cf) is True
    assert is_percentage_field_metadata(cf) is False
    assert _format_hint_for_measure(cf, is_pct_formula=False) == "currency"


def test_weighted_gross_margin_pct_vs_unweighted_average():
    # Row 1: 100 revenue, 50 margin (50% row margin)
    # Row 2: 900 revenue, 150 margin (16.67% row margin)
    # Unweighted avg = 33.33%; Weighted = (200 / 1000) * 100 = 20.0%
    rows = [
        {"NetAmountInEUR": 100.0, "GrossMarginInEUR": 50.0},
        {"NetAmountInEUR": 900.0, "GrossMarginInEUR": 150.0},
    ]
    res = FormulaEngine.compute_weighted_ratio_pct(rows, "GrossMarginInEUR", "NetAmountInEUR")
    assert res.status == "ok"
    assert res.value == 20.0


def test_revenue_contribution_pct():
    all_rows = [
        {"SalesOrg": "US01", "NetAmountInEUR": 300.0},
        {"SalesOrg": "DE01", "NetAmountInEUR": 700.0},
    ]
    us_rows = [all_rows[0]]
    res = FormulaEngine.compute_contribution_pct(us_rows, all_rows, "NetAmountInEUR")
    assert res.status == "ok"
    assert res.value == 30.0


def test_yoy_growth_pct_including_negative_and_zero_denominator():
    res_pos = FormulaEngine.compute_yoy_growth_pct(150.0, 100.0)
    assert res_pos.status == "ok"
    assert res_pos.value == 50.0

    res_neg = FormulaEngine.compute_yoy_growth_pct(-50.0, -100.0)
    assert res_neg.status == "ok"
    assert res_neg.value == 50.0

    res_zero = FormulaEngine.compute_yoy_growth_pct(100.0, 0.0)
    assert res_zero.status == "division_by_zero"
    assert res_zero.value is None


def test_division_by_zero_and_missing_null_values():
    zero_den_rows = [
        {"GrossMarginInEUR": 100.0, "NetAmountInEUR": 0.0},
    ]
    res_div0 = FormulaEngine.compute_weighted_ratio_pct(zero_den_rows, "GrossMarginInEUR", "NetAmountInEUR")
    assert res_div0.status == "division_by_zero"
    assert res_div0.value is None

    partial_null_rows = [
        {"GrossMarginInEUR": None, "NetAmountInEUR": 200.0},
        {"GrossMarginInEUR": 50.0, "NetAmountInEUR": None},
        {"GrossMarginInEUR": 50.0, "NetAmountInEUR": 300.0},
    ]
    res_partial = FormulaEngine.compute_weighted_ratio_pct(partial_null_rows, "GrossMarginInEUR", "NetAmountInEUR")
    assert res_partial.status == "ok"
    assert res_partial.value == 20.0
    assert res_partial.null_count == 2

    all_null_rows = [
        {"GrossMarginInEUR": None, "NetAmountInEUR": None},
        {"GrossMarginInEUR": "", "NetAmountInEUR": "null"},
    ]
    res_missing = FormulaEngine.compute_weighted_ratio_pct(all_null_rows, "GrossMarginInEUR", "NetAmountInEUR")
    assert res_missing.status == "missing_data"
    assert res_missing.value is None


def test_negative_values_and_derived_measures():
    rows = [
        {"NetAmountInEUR": 500.0, "GrossMarginInEUR": -50.0, "BillingDocument": "D1"},
        {"NetAmountInEUR": 500.0, "GrossMarginInEUR": -50.0, "BillingDocument": "D2"},
    ]
    res = FormulaEngine.compute_weighted_ratio_pct(rows, "GrossMarginInEUR", "NetAmountInEUR")
    assert res.status == "ok"
    assert res.value == -10.0

    model = _make_sales_model()
    derived = derive_calculated_measures(model)
    names = {d.name for d in derived}
    assert "Gross Margin %" in names
    assert "Return Rate %" in names
    assert "Average Transaction Value" in names

    validator = KPIDefinitionValidator()
    gm_def = next(d for d in derived if d.name == "Gross Margin %")
    val_res = validator.validate(
        CustomKpiInput(
            kpi_name=gm_def.name,
            primary_measure="GrossMarginInEUR",
            secondary_measure="NetAmountInEUR",
            aggregation="FORMULA",
            formula=gm_def.formula,
            format_hint="percent",
            unit="%",
        ),
        model,
        actual_records=rows,
    )
    assert val_res.is_valid is True
    assert val_res.calculation_status == "ok"
    assert val_res.calculated_actual_value == -10.0
    assert val_res.calculated_measure is not None
    assert val_res.calculated_measure.is_percentage is True
