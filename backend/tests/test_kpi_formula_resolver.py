"""Unit tests for the model-agnostic KPI Formula Resolution Engine."""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agents.calculated_measures import FormulaEngine
from agents.classifier import (
    Additivity,
    ClassificationSummary,
    ClassifiedField,
    ClassifiedModel,
    ClassifiedRole,
)
from agents.kpi_formula_resolver import resolve_kpi_formula


def _make_model(fields):
    measures = [f for f in fields if f.role == ClassifiedRole.MEASURE]
    return ClassifiedModel(
        model_id="ZI_GENERIC_TEST",
        space_id="SAP_100",
        display_name="Generic Test Model",
        source_type="s4hana_cds",
        entity_name="ZI_GENERIC_TEST",
        fields=fields,
        measures=measures,
        kpi_suitable_measures=measures,
        dimensions=[],
        time_dimensions=[],
        summary=ClassificationSummary(
            total_fields=len(fields),
            measure_count=len(measures),
            kpi_suitable_measure_count=len(measures),
            hidden_measure_count=0,
            dimension_count=0,
            time_dimension_count=0,
            hierarchy_count=0,
        ),
    )


def test_valid_sum_and_distinct_count():
    m = ClassifiedField(
        technical_name="OpenAmountEUR", label="Open Amount", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency",
        additivity=Additivity.ADDITIVE, aggregation="SUM", unit="EUR",
    )
    doc = ClassifiedField(
        technical_name="InvoiceID", label="Invoice ID", data_type="string",
        role=ClassifiedRole.DIMENSION,
    )
    model = _make_model([m, doc])
    res_sum = resolve_kpi_formula("Open Amount", "OpenAmountEUR", model, aggregation="SUM")
    assert res_sum.verification_status == "verified"
    assert res_sum.calculation_method == "direct_sum"
    assert res_sum.formula == "SUM(OpenAmountEUR)"

    res_cnt = resolve_kpi_formula("Invoice Count", "InvoiceID", model, aggregation="COUNT_DISTINCT")
    assert res_cnt.verification_status == "verified"
    assert res_cnt.calculation_method == "distinct_count"


def test_missing_dependency_is_rejected():
    m = ClassifiedField(
        technical_name="ActualAmt", label="Actual Amount", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", unit="EUR",
    )
    model = _make_model([m])
    res = resolve_kpi_formula(
        "Achievement %", "ActualAmt", model,
        formula="SUM(ActualAmt) / SUM(NonExistentTarget) * 100",
    )
    assert res.verification_status == "invalid"
    assert "NonExistentTarget" in (res.rejection_reason or "")


def test_incompatible_currencies_rejected():
    a = ClassifiedField(
        technical_name="GrossMarginEUR", label="Gross Margin", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", unit="EUR",
    )
    b = ClassifiedField(
        technical_name="NetSalesUSD", label="Net Sales", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", unit="USD",
    )
    model = _make_model([a, b])
    res = resolve_kpi_formula(
        "Gross Margin %", "GrossMarginEUR", model,
        formula="SUM(GrossMarginEUR) / SUM(NetSalesUSD) * 100",
    )
    assert res.verification_status == "invalid"
    assert res.currency_compatible is False


def test_zero_denominator_handled_by_formula_engine():
    exec_res = FormulaEngine.compute_weighted_ratio_pct(
        [{"Num": 100, "Den": 0}], "Num", "Den"
    )
    assert exec_res.value is None
    assert exec_res.status == "division_by_zero"


def test_weighted_percentage_and_non_additive_guard():
    pct = ClassifiedField(
        technical_name="OnTimePct", label="On-Time %", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="ratio",
        additivity=Additivity.NON_ADDITIVE, unit="%",
    )
    wt = ClassifiedField(
        technical_name="TotalInvoices", label="Total Invoices", data_type="integer",
        role=ClassifiedRole.MEASURE, semantic_type="count",
        additivity=Additivity.ADDITIVE,
    )
    model = _make_model([pct, wt])

    # Without weight field or numerator/denominator -> unverified (never averages percentages)
    unv = resolve_kpi_formula("On-Time %", "OnTimePct", model, aggregation="AVG", unit="%")
    assert unv.verification_status == "unverified"

    # With explicit weight field -> verified weighted average
    wres = resolve_kpi_formula("On-Time %", "OnTimePct", model, weight_field="TotalInvoices", unit="%")
    assert wres.verification_status == "verified"
    assert wres.calculation_method == "weighted_average"
    assert wres.weight_field == "TotalInvoices"


def test_collections_vs_target_auto_resolves_compatible_ratio():
    actual = ClassifiedField(
        technical_name="ActualCollectedEUR", label="Actual Collected", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency",
        additivity=Additivity.ADDITIVE, unit="EUR",
    )
    target = ClassifiedField(
        technical_name="TargetCollectionEUR", label="Target Collection", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency",
        additivity=Additivity.ADDITIVE, unit="EUR",
    )
    ratio_stub = ClassifiedField(
        technical_name="CollectionsVsTargetPct", label="Collections vs Target %", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="ratio",
        additivity=Additivity.NON_ADDITIVE, unit="%",
    )
    model = _make_model([actual, target, ratio_stub])
    res = resolve_kpi_formula("Collections vs Target %", "CollectionsVsTargetPct", model, aggregation="AVG", unit="%")
    assert res.verification_status == "verified"
    assert res.calculation_method == "percentage_ratio"
    assert res.numerator_field == "ActualCollectedEUR"
    assert res.denominator_field == "TargetCollectionEUR"
    assert res.formula == "(SUM(ActualCollectedEUR) / SUM(TargetCollectionEUR)) * 100"


def test_dso_never_assumes_90_day_period():
    rec = ClassifiedField(
        technical_name="OpenARBalanceEUR", label="Open AR Balance", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", unit="EUR",
    )
    sales = ClassifiedField(
        technical_name="CreditSalesEUR", label="Credit Sales", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", unit="EUR",
    )
    dso = ClassifiedField(
        technical_name="DaysSalesOutstanding", label="DSO", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="duration",
        additivity=Additivity.NON_ADDITIVE,
    )
    # Without period-days field or explicit caller period -> MUST stay unverified
    model_no_period = _make_model([rec, sales, dso])
    res_unv = resolve_kpi_formula("Days Sales Outstanding", "DaysSalesOutstanding", model_no_period)
    assert res_unv.verification_status == "unverified"
    assert "90-day" in (res_unv.rejection_reason or "")

    # With explicit caller-supplied reporting period (e.g., 30 days) -> verified with 30, not 90
    res_30 = resolve_kpi_formula(
        "Days Sales Outstanding", "DaysSalesOutstanding", model_no_period, reporting_period_days=30
    )
    assert res_30.verification_status == "verified"
    assert res_30.calculation_method == "time_dependent_ratio"
    assert "* 30" in (res_30.formula or "")

    # With explicit CDS period-days metadata field -> verified using MAX(period_field)
    period_fld = ClassifiedField(
        technical_name="ReportingPeriodDays", label="Days in Period", data_type="integer",
        role=ClassifiedRole.MEASURE, semantic_type="duration",
    )
    model_with_period = _make_model([rec, sales, dso, period_fld])
    res_meta = resolve_kpi_formula("Days Sales Outstanding", "DaysSalesOutstanding", model_with_period)
    assert res_meta.verification_status == "verified"
    assert res_meta.period_days_field == "ReportingPeriodDays"
    assert "MAX(ReportingPeriodDays)" in (res_meta.formula or "")


def test_sanitized_context_preserves_unknown_agg_and_strips_param_values():
    from agents.cds_metadata_context import build_sanitized_cds_context

    m_unknown = ClassifiedField(
        technical_name="CustomMetric", label="Custom Metric", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="numeric",
        additivity=Additivity.UNDETERMINED, aggregation=None,
        unit="EUR", currency_field="Currency", unit_field=None,
        kpi_caveats=["Check currency before summing"],
    )
    m_nonadd = ClassifiedField(
        technical_name="CustomRate", label="Custom Rate", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="ratio",
        additivity=Additivity.NON_ADDITIVE, aggregation=None,
    )
    model = _make_model([m_unknown, m_nonadd])
    ctx = build_sanitized_cds_context(
        model,
        model_parameters=[{"name": "P_CompanyCode", "data_type": "Edm.String", "default_value": "SECRET_CORP_99"}],
    )
    by_name = {m["technical_name"]: m for m in ctx["measures"]}
    assert by_name["CustomMetric"]["aggregation"] == "UNKNOWN"
    assert by_name["CustomMetric"]["data_type"] == "decimal"
    assert by_name["CustomMetric"]["currency_field"] == "Currency"
    assert by_name["CustomMetric"]["kpi_caveats"] == ["Check currency before summing"]
    assert by_name["CustomRate"]["aggregation"] == "NON_ADDITIVE_UNSPECIFIED"
    assert ctx["model_parameters"] == [{"name": "P_CompanyCode", "data_type": "Edm.String"}]
    assert "SECRET_CORP_99" not in str(ctx)
