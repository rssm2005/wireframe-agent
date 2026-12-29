"""Unit tests for the pure-Python SAP CDS DDL parser (app/cds_parser.py)."""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.cds_parser import parse_cds_ddl, strip_comments


SAMPLE_CDS_DDL = """
@EndUserText.label: 'Sales Analysis Flat'
@Analytics.query: true
define view entity ZC_SALES_ANALYSIS
  with parameters
    @Environment.systemField: #SYSTEM_DATE
    P_KeyDate : abap.dats
  as select from ZI_SALES_CUBE( P_KeyDate : $parameters.P_KeyDate )
{
  // Key dimension
  @EndUserText.label: 'Sales Organization'
  key SalesOrganization,

  /* Block comment */
  @EndUserText.label: 'Customer'
  SoldToParty as Customer,

  @EndUserText.label: 'Billing Date'
  BillingDocumentDate,

  @Semantics.currencyCode: true
  TransactionCurrency,

  @EndUserText.label: 'Net Revenue'
  @Semantics.amount.currencyCode: 'TransactionCurrency'
  @Aggregation.default: #SUM
  NetAmount,

  @EndUserText.label: 'Billed Quantity'
  @Semantics.quantity.unitOfMeasure: 'BillingQuantityUnit'
  BilledQuantity,

  @Consumption.hidden: true
  InternalSecretFlag
}
"""


def test_strip_comments_preserves_string_literals():
    src = """
    // top comment
    @EndUserText.label: 'Keep // and /* inside */ string'
    define view Z_TEST as select from I_SRC { /* remove me */ FieldA }
    """
    cleaned = strip_comments(src)
    assert "Keep // and /* inside */ string" in cleaned
    assert "top comment" not in cleaned
    assert "remove me" not in cleaned


def test_parse_cds_ddl_extracts_view_params_dims_measures_and_hidden():
    parsed = parse_cds_ddl(SAMPLE_CDS_DDL)
    assert parsed["view"] == "ZC_SALES_ANALYSIS"
    assert parsed["label"] == "Sales Analysis Flat"
    assert parsed["isAnalyticalQuery"] is True
    assert parsed["sourceView"] == "ZI_SALES_CUBE"
    assert len(parsed["parameters"]) == 1
    assert parsed["parameters"][0]["name"] == "P_KeyDate"

    dim_names = [d["name"] for d in parsed["dimensions"]]
    assert "SalesOrganization" in dim_names
    assert "Customer" in dim_names
    assert "BillingDocumentDate" in dim_names

    meas_names = [m["name"] for m in parsed["measures"]]
    assert "NetAmount" in meas_names
    assert "BilledQuantity" in meas_names

    net_m = next(m for m in parsed["measures"] if m["name"] == "NetAmount")
    assert net_m["currencyCode"] == "TransactionCurrency"
    assert net_m["aggregation"] == "SUM"

    hidden_names = [h["name"] if isinstance(h, dict) else h for h in parsed["hiddenElements"]]
    assert "InternalSecretFlag" in hidden_names
