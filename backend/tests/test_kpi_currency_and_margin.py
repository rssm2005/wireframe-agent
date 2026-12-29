"""Regression tests for CDS semantic currency extraction, GrossMarginInEUR additivity,
compatible ratio formulas, incompatible currency rejection, missing currency unverified
guard, and division-by-zero protection."""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from adapters.s4hana_cds_adapter import CDSConsumptionViewAdapter
from agents.calculated_measures import FormulaEngine
from agents.classifier import Additivity, classify_model
from agents.kpi_formula_resolver import resolve_kpi_formula
from app.cds_parser import parse_cds_ddl


SAMPLE_SALES_DDL = """
@EndUserText.label: 'Sales Analysis Flat'
@Analytics.query: true
define view ZI_SPZ_SALESANALYSISFLAT as select from I_SalesBase {
  @EndUserText.label: 'Display Currency'
  @Semantics.currencyCode: true
  DisplayCurrency,

  @EndUserText.label: 'Net Amount in EUR'
  @Aggregation.default: #SUM
  @Semantics.amount.currencyCode: 'DisplayCurrency'
  NetAmountInEUR,

  @EndUserText.label: 'Cost Amount in EUR'
  @Aggregation.default: #SUM
  @Semantics.amount.currencyCode: 'DisplayCurrency'
  CostAmountInEUR,

  @EndUserText.label: 'Gross Margin in EUR'
  @Aggregation.default: #SUM
  @Semantics.amount.currencyCode: 'DisplayCurrency'
  GrossMarginInEUR
}
"""


def _classify_from_ddl(ddl: str):
    parsed = parse_cds_ddl(ddl)
    extracted = CDSConsumptionViewAdapter()._adt_parsed_to_extracted(parsed)
    return classify_model(extracted)


def test_gross_margin_in_eur_classified_as_additive_currency():
    model = _classify_from_ddl(SAMPLE_SALES_DDL)
    gm = next(m for m in model.measures if m.technical_name == "GrossMarginInEUR")
    assert gm.aggregation == "SUM"
    assert gm.additivity == Additivity.ADDITIVE
    assert gm.semantic_type == "currency"
    assert gm.currency_field == "DisplayCurrency"

    dc = next(d for d in model.dimensions if d.technical_name == "DisplayCurrency")
    assert dc.annotations.get("Semantics.currencyCode") is True
    assert dc.annotations.get("Common.IsCurrency") is True


def test_shared_currency_reference_allows_ratio_formulas():
    model = _classify_from_ddl(SAMPLE_SALES_DDL)
    gm_pct = resolve_kpi_formula(
        "Gross Margin Percentage",
        "GrossMarginInEUR",
        model,
        formula="(SUM(GrossMarginInEUR) / SUM(NetAmountInEUR)) * 100",
        format_hint="percent",
        unit="%",
    )
    assert gm_pct.verification_status in ("verified", "warning")
    assert gm_pct.currency_compatible is True

    cos_ratio = resolve_kpi_formula(
        "Cost of Sales Ratio",
        "CostAmountInEUR",
        model,
        formula="(SUM(CostAmountInEUR) / SUM(NetAmountInEUR)) * 100",
        format_hint="percent",
        unit="%",
    )
    assert cos_ratio.verification_status in ("verified", "warning")
    assert cos_ratio.currency_compatible is True

    # Verify post-aggregation math
    rows = [
        {"NetAmountInEUR": 1000.0, "CostAmountInEUR": 600.0, "GrossMarginInEUR": 400.0},
        {"NetAmountInEUR": 2000.0, "CostAmountInEUR": 1000.0, "GrossMarginInEUR": 1000.0},
    ]
    res_gm = FormulaEngine.evaluate_formula(
        rows,
        primary_measure="GrossMarginInEUR",
        aggregation="FORMULA",
        formula="(SUM(GrossMarginInEUR) / SUM(NetAmountInEUR)) * 100",
    )
    assert res_gm.status == "ok"
    assert round(res_gm.value, 2) == 46.67

    res_cos = FormulaEngine.evaluate_formula(
        rows,
        primary_measure="CostAmountInEUR",
        aggregation="FORMULA",
        formula="(SUM(CostAmountInEUR) / SUM(NetAmountInEUR)) * 100",
    )
    assert res_cos.status == "ok"
    assert round(res_cos.value, 2) == 53.33


def test_incompatible_currency_references_are_rejected():
    ddl = """
    define view Z_INCOMPAT_CURR as select from I_Base {
      @Semantics.currencyCode: true
      CurrA,
      @Semantics.currencyCode: true
      CurrB,
      @Aggregation.default: #SUM
      @Semantics.amount.currencyCode: 'CurrA'
      GrossMarginInEUR,
      @Aggregation.default: #SUM
      @Semantics.amount.currencyCode: 'CurrB'
      NetAmountInEUR
    }
    """
    model = _classify_from_ddl(ddl)
    compat = FormulaEngine.validate_measure_compatibility(
        "(SUM(GrossMarginInEUR) / SUM(NetAmountInEUR)) * 100",
        model,
    )
    assert compat["validationStatus"] == "invalid"
    assert any("Incompatible currency" in e for e in compat["validationErrors"])


def test_missing_currency_annotation_stays_unverified_even_with_eur_suffix():
    ddl = """
    define view Z_MISSING_CURR as select from I_Base {
      @Aggregation.default: #SUM
      GrossMarginInEUR,
      @Aggregation.default: #SUM
      NetAmountInEUR
    }
    """
    model = _classify_from_ddl(ddl)
    compat = FormulaEngine.validate_measure_compatibility(
        "(SUM(GrossMarginInEUR) / SUM(NetAmountInEUR)) * 100",
        model,
    )
    assert compat["validationStatus"] == "unverified"


def test_division_by_zero_is_protected():
    rows = [{"NetAmountInEUR": 0.0, "GrossMarginInEUR": 0.0}]
    res = FormulaEngine.evaluate_formula(
        rows,
        primary_measure="GrossMarginInEUR",
        aggregation="FORMULA",
        formula="(SUM(GrossMarginInEUR) / SUM(NetAmountInEUR)) * 100",
    )
    assert res.value is None
    assert res.status == "division_by_zero"


def test_percentage_and_non_currency_measures_skip_currency_validation():
    from agents.calculated_measures import is_currency_field_metadata
    from agents.classifier import ClassifiedField, ClassifiedRole

    pct_field = ClassifiedField(
        technical_name="ReturnRatePct",
        label="Return Rate %",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="ratio",
        unit="%",
        currency_field="DisplayCurrency",  # even if erroneously tagged on CDS
    )
    qty_field = ClassifiedField(
        technical_name="OrderQuantity",
        label="Order Quantity",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="quantity",
        unit="EA",
    )
    dur_field = ClassifiedField(
        technical_name="DeliveryDays",
        label="Delivery Days",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="duration",
        unit="days",
    )
    assert is_currency_field_metadata(pct_field) is False
    assert is_currency_field_metadata(qty_field) is False
    assert is_currency_field_metadata(dur_field) is False


def test_return_rate_percentage_with_shared_currency_calculates_correctly():
    ddl = """
    define view Z_RETURNS_TEST as select from I_SalesBase {
      @Semantics.currencyCode: true
      DisplayCurrency,
      @Aggregation.default: #SUM
      @Semantics.amount.currencyCode: 'DisplayCurrency'
      ReturnAmountInEUR,
      @Aggregation.default: #SUM
      @Semantics.amount.currencyCode: 'DisplayCurrency'
      NetAmountInEUR
    }
    """
    model = _classify_from_ddl(ddl)
    res_meta = resolve_kpi_formula(
        "Return Rate Percentage",
        "ReturnAmountInEUR",
        model,
        formula="(SUM(ReturnAmountInEUR) / SUM(NetAmountInEUR)) * 100",
        format_hint="percent",
        unit="%",
    )
    assert res_meta.verification_status in ("verified", "warning")
    assert res_meta.currency_compatible is True
    assert res_meta.output_unit == "%"

    val = FormulaEngine.evaluate_formula(
        [{"ReturnAmountInEUR": 50.0, "NetAmountInEUR": 1000.0}],
        primary_measure="ReturnAmountInEUR",
        aggregation="FORMULA",
        formula="(SUM(ReturnAmountInEUR) / SUM(NetAmountInEUR)) * 100",
    )
    assert val.status == "ok"
    assert round(val.value, 2) == 5.0
