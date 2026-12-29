"""Ratios, averages and durations: one decision per measure, used by charts, KPIs and the dashboard."""

import pytest

import test_synthetic_dashboard_flow as flow
from adapters.base import RawFieldMetadata
from agents.classifier import classify_model

analyze = flow.analyze  # the fixture that runs analyze-model with a stub LLM


def _measure(name, label, agg="SUM", currency="Currency", **ann):
    return RawFieldMetadata(
        technical_name=name, label=label, data_type="decimal", aggregation=agg, currency_field=currency,
        annotations={"Analytics.Measure": True, **({"Aggregation.default": agg} if agg else {}), **ann},
    )


@pytest.fixture
def classify():
    def run(*extra):
        meta = flow._model()
        meta.fields = [*meta.fields, _measure("OpenARAmount", "Open Receivables"), _measure("CreditSalesAmount", "Credit Sales"), *extra]
        model = classify_model(meta)
        return model, {m.technical_name: m.calculation for m in model.measures}
    return run


@pytest.mark.parametrize("formula,expected", [
    ("OpenARAmount / CreditSalesAmount * 365", "SUM(OpenARAmount) / SUM(CreditSalesAmount) * 365"),
    ("$projection.OpenARAmount / $projection.CreditSalesAmount * 100", "SUM(OpenARAmount) / SUM(CreditSalesAmount) * 100"),
    ("NDIV0( NODIM( OPENARAMOUNT ) / NODIM( CREDITSALESAMOUNT ) ) * 100", "( ( SUM(OpenARAmount) ) / ( SUM(CreditSalesAmount) ) ) * 100"),
])
def test_the_formula_of_the_cds_view_is_used(classify, formula, expected):
    _, calc = classify(_measure("DaysSalesOutstanding", "DSO", None, None, **{"AnalyticsDetails.query.formula": formula}))
    assert calc["DaysSalesOutstanding"] == {"mode": "FORMULA", "formula": expected}


@pytest.mark.parametrize("field,mode", [
    (_measure("DaysSalesOutstanding", "DSO", "AVG", None), "AVG"),
    (_measure("DaysSalesOutstanding", "DSO", "SUM", None), "NONE"),
    (_measure("DaysSalesOutstanding", "DSO", None, None, **{"AnalyticsDetails.query.formula": "Unknown / Other"}), "NONE"),
    (_measure("CollectionEffectivenessIndex", "Collection Effectiveness Index", "SUM", None), "NONE"),
    (_measure("CollectionEffectivenessIndex", "Collection Effectiveness Index", "FORMULA", None), "NONE"),
    (_measure("CollectionEffectivenessIndex", "Collection Effectiveness Index", "AVG", None), "AVG"),
    (_measure("PriceVarianceAmount", "Price Variance", "SUM"), "SUM"),
])
def test_ratios_are_never_added_up(classify, field, mode):
    _, calc = classify(field)
    assert calc[field.technical_name]["mode"] == mode
    assert calc["NetAmount"] == {"mode": "SUM"}


def test_charts_without_a_calculation_are_neither_offered_nor_accepted(monkeypatch, analyze):
    meta = flow._model()
    meta.fields = [
        *meta.fields,
        _measure("OpenARAmount", "Open Receivables", currency="TransactionCurrency"),
        _measure("DaysSalesOutstanding", "DSO", None, None, **{"AnalyticsDetails.query.formula": "OpenARAmount / NetAmount * 365"}),
        _measure("CollectionEffectivenessIndex", "Collection Effectiveness Index", None, None),
    ]
    monkeypatch.setattr(flow, "_model", lambda: meta)
    rows = [{**r, "OpenARAmount": 300.0, "DaysSalesOutstanding": 40, "CollectionEffectivenessIndex": 90} for r in flow._actual_rows()]
    monkeypatch.setattr(flow, "_actual_rows", lambda: rows)
    dso = flow._chart("Monthly Payment Speed Trend", "DaysSalesOutstanding", "BillingDocumentDate", "line")
    cei = flow._chart("Collection Efficiency by Company", "CollectionEffectivenessIndex", "SalesOrganization")
    body, prompts = analyze({**flow.ONE_OF_EACH, "charts": [dso, cei, *flow.THREE_CHARTS[:2]],
                             "more_charts": [cei, flow.THREE_CHARTS[2], flow._chart(*flow.FOURTH_CHART)]})
    charts = {c["measure"]: c for c in body["recommended_charts"]}
    assert "CollectionEffectivenessIndex" not in charts
    assert charts["DaysSalesOutstanding"]["aggregation"] == "FORMULA"
    assert 4 <= len(body["recommended_charts"]) <= 5
    follow_up = next(p for p in prompts if "Already selected (" in p)
    assert "CollectionEffectivenessIndex" not in follow_up.split("Allowed measures:")[1].split("\n")[0]
    fields = {f["technical_name"]: f for f in body["classified_model"]["fields"]}
    assert fields["DaysSalesOutstanding"]["calculation"]["formula"] == "SUM(OpenARAmount) / SUM(NetAmount) * 365"
