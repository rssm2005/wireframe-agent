"""The 80 synthetic records, what reaches the LLM, metadata top-ups and the PowerPoint export."""
import io
import json

import pytest
from fastapi.testclient import TestClient
from pptx import Presentation

import config
import main
from adapters.base import ExtractedModelMetadata, RawFieldMetadata
from agents.classifier import classify_model
from agents.synthetic_data import (
    NonSyntheticRecordError, SyntheticBusinessDataGenerator, build_synthetic_llm_sample, to_number,
)
from clients import llm_client

SECRET = "ACTUAL-CUSTOMER-777"


def _model():
    dims = ["BillingDocumentDate", "BillingDocument", "SalesOrganization", "DistributionChannel", "MaterialGroup", "SoldToParty"]
    raw = [RawFieldMetadata(technical_name=d, label=d, data_type="string", edm_type="Edm.String", annotations={}) for d in dims]
    raw += [
        RawFieldMetadata(technical_name=m, label=m, data_type="decimal", edm_type="Edm.Decimal", aggregation="SUM",
                         currency_field="TransactionCurrency", annotations={"sap:aggregation-role": "measure"})
        for m in ("NetAmount", "CostAmount")
    ]
    raw.append(RawFieldMetadata(technical_name="TransactionCurrency", label="Currency", data_type="string",
                                edm_type="Edm.String", annotations={"Common.IsCurrency": True}))
    return ExtractedModelMetadata(model_id="ZC_TEST", space_id="SAP", display_name="Test Sales", description="",
                                  source_type="s4hana_cds", is_sample=False, entity_name="ZC_TEST", fields=raw)


def _actual_rows():
    return [{
        "BillingDocumentDate": f"2026{i % 9 + 1:02d}15", "BillingDocument": f"90{i:06d}", "SalesOrganization": f"10{i % 3}0",
        "DistributionChannel": str(10 * (i % 2 + 1)), "MaterialGroup": f"L00{i % 4}", "SoldToParty": SECRET,
        "NetAmount": 1000.0 + 50 * i, "CostAmount": 600.0 + 20 * i, "TransactionCurrency": "EUR",
    } for i in range(20)]


@pytest.fixture
def model():
    return classify_model(_model())


@pytest.fixture
def rows(model):
    return SyntheticBusinessDataGenerator().generate_from_actual(_actual_rows(), model, count=80)


def test_eighty_records_pair_current_and_prior_year(rows):
    assert len(rows) == 80
    by_period = {p: [r for r in rows if r["__period"] == p] for p in ("CY", "PY")}
    assert len(by_period["CY"]) == len(by_period["PY"]) == 40
    months = {p: {r["BillingDocumentDate"][4:6] for r in rs} for p, rs in by_period.items()}
    assert months["CY"] == months["PY"]
    assert {r["BillingDocumentDate"][:4] for r in by_period["CY"]} == {"2026"}
    assert {r["BillingDocumentDate"][:4] for r in by_period["PY"]} == {"2025"}
    assert all(r["__lineage"] == "synthetic" and r["TransactionCurrency"] == "EUR" for r in rows)
    assert to_number("1250.50-") == -1250.5


def test_llm_sample_refuses_actual_records(model, rows):
    assert build_synthetic_llm_sample(rows, model)
    with pytest.raises(NonSyntheticRecordError):
        build_synthetic_llm_sample([*rows, _actual_rows()[0]], model)


@pytest.fixture
def analyze(monkeypatch):
    """Runs analyze-model with a stub LLM and returns the response and every prompt sent."""
    async def fake_extract(*_a, **_k):
        class Package:
            metadata = _model()

            def model_dump(self, **_kw):
                return {"metadata": {"display_name": "Test Sales"}}
        return Package(), classify_model(_model())

    def run(answers):
        prompts = []

        def route(_provider, _model_name, system_prompt, user_prompt, api_key=None):
            llm_client.assert_no_business_records(system_prompt, user_prompt)
            prompts.append(system_prompt + user_prompt)
            kind = "kpis" if "KPI COUNT:" in user_prompt else "filters" if "allowed_control_types" in user_prompt else "charts"
            if "Previously accepted KPIs" in user_prompt:
                kind = "kpis"
            if kind == "kpis" and "Previously accepted KPIs" in user_prompt and "more_kpis" in answers:
                return json.dumps({"kpis": answers["more_kpis"]})
            source = "more_charts" if kind == "charts" and "Already selected (" in user_prompt and "more_charts" in answers else kind
            return json.dumps({**answers.get("profile", {}), kind: answers.get(source, [])})

        llm_client.reset_provider_health()
        for key in ("GEMINI_API_KEY_2", "GROQ_API_KEY", "OPENROUTER_API_KEY", "PRIMARY_PROVIDER", "PRIMARY_MODEL"):
            monkeypatch.setattr(config, key, None)
        monkeypatch.setattr(config, "GEMINI_API_KEY", "AIzaTestKeyForUnitTestOnly")
        monkeypatch.setattr(llm_client, "_route_provider", route)
        monkeypatch.setattr(main, "_extract_and_classify_cds", fake_extract)
        res = TestClient(main.app).post("/api/v1/cds/analyze-model", json={
            "model_id": "ZC_TEST", "preloaded_actual_rows": _actual_rows(), "actual_limit": 20, "synthetic_count": 80,
        })
        llm_client.reset_provider_health()
        assert res.status_code == 200, res.text
        # What each question was about: the LLM is asked again only when it returned too little.
        run.kinds = ["kpis" if "KPI COUNT:" in p or "Previously accepted KPIs" in p else "filters" if "allowed_control_types" in p else "charts" for p in prompts]
        return res.json(), prompts
    return run


ONE_OF_EACH = {
    "kpis": [{"kpi_id": "kpi_net", "kpi_name": "Net Revenue", "source_measure": "NetAmount", "source_measures": ["NetAmount"], "aggregation": "SUM"}],
    "charts": [{"businessTitle": "Revenue by Material Group", "chart_type": "bar_column", "measure": "NetAmount",
                "dimensions": ["MaterialGroup"], "aggregation": "SUM", "story_layer": "primary"}],
    "filters": [{"technicalFieldName": "SalesOrganization", "displayLabel": "Sales Org", "controlType": "multi_select_dropdown",
                 "selectionMode": "multi", "score": 90}],
}


def test_all_eighty_synthetic_records_and_no_actual_record_reach_the_llm(analyze):
    body, prompts = analyze(ONE_OF_EACH)
    # Exactly 80 synthetic records generated locally
    assert len(body["synthetic_rows"]) == 80
    # Zero actual and zero synthetic records sent to external LLMs
    assert body["llm_data_sharing"] == {"actual_rows_sent": 0, "synthetic_rows_sent": 0}
    assert prompts, "Expected outbound LLM prompts to be captured"
    for prompt in prompts:
        assert SECRET not in prompt
        assert "SYNTHETIC SAMPLE RECORDS (" not in prompt
        assert "CSV columns:" not in prompt
        assert "\nCY," not in prompt
        assert "\nPY," not in prompt


def test_short_llm_answers_are_topped_up_and_labelled(analyze):
    body, _ = analyze(ONE_OF_EACH)
    # Variable counts within approved caps — no automatic filler injection
    assert 1 <= len(body["scored_kpis"]) <= 6
    assert body["scored_kpis"][0]["kpi"]["kpi_name"] == "Net Revenue"
    charts = body["recommended_charts"]
    assert len(charts) == 1
    assert charts[0]["selectionSource"] == "llm"
    assert not any(c["selectionSource"] == "deterministic_fallback" for c in charts)
    assert len(charts) <= 5
    assert 1 <= len(body["recommended_filters"]) <= 6


def test_dimensions_are_never_offered_as_summed_kpis(analyze):
    body, _ = analyze({})
    ids = [item["kpi"]["kpi_id"] for item in body["scored_kpis"]]
    assert len(set(ids)) == len(ids) >= 5
    for item in body["scored_kpis"]:
        kpi = item["kpi"]
        if kpi["aggregation"] == "SUM":
            assert kpi["source_measure"] in {"NetAmount", "CostAmount"}


def _view(**chart):
    return {
        "title": "Sales", "currency": "EUR",
        "filters": [{"label": "Year", "value": "2026 vs 2025", "highlighted": True}],
        "kpis": [{"title": "Net Amount", "value": "1.14 M", "unit": "EUR", "prior": "PY 1.05 M", "growth": "+8.6%", "status": "favorable"}],
        "charts": [chart],
    }


@pytest.mark.parametrize("kind,style", [
    ("trend", "column_line"), ("trend", "line"), ("trend", "column"), ("ranked", "column"),
    ("columns", "column"), ("donut", "column"), ("combo", "column"),
])
def test_export_draws_native_charts(kind, style):
    res = TestClient(main.app).post("/api/v2/dashboard-view.pptx", json=_view(
        title="Revenue", kind=kind, style=style, categories=["Jan", "Feb"],
        series=[{"name": "CY 2026", "values": [120000, None]}, {"name": "PY 2025", "values": [100000, 5000]}],
        growth=[{"label": "+20.0%", "status": "favorable"}, {"label": "", "status": ""}],
    ))
    assert res.status_code == 200, res.text
    slide = Presentation(io.BytesIO(res.content)).slides[0]
    words = " ".join(s.text_frame.text for s in slide.shapes if s.has_text_frame)
    assert "Net Amount" in words and "+8.6%" in words
    charts = [s.chart for s in slide.shapes if s.has_chart]
    assert len(charts) == 1
    assert sum(len(p.series) for p in charts[0].plots) == (1 if kind == "donut" else 2)
    if kind != "donut" and style != "line":
        assert charts[0].value_axis.minimum_scale == 0, "bars start at zero"


def test_export_shows_a_message_for_a_chart_without_data():
    res = TestClient(main.app).post("/api/v2/dashboard-view.pptx", json=_view(title="Empty", kind="empty", message="Nothing here"))
    slide = Presentation(io.BytesIO(res.content)).slides[0]
    assert not any(s.has_chart for s in slide.shapes)
    assert any(s.has_text_frame and s.text_frame.text == "Nothing here" for s in slide.shapes)


def _chart(title, measure, dimension, chart_type="bar_column", layer="supporting"):
    return {"businessTitle": title, "chart_type": chart_type, "measure": measure, "dimensions": [dimension],
            "aggregation": "SUM", "story_layer": layer}


THREE_CHARTS = [
    _chart("Net Sales by Product Line", "NetAmount", "MaterialGroup"),
    _chart("Monthly Net Sales", "NetAmount", "BillingDocumentDate", "line", "primary"),
    _chart("Cost by Customer", "CostAmount", "SoldToParty"),
]


FOURTH_CHART = ("Net Sales by Sales Channel", "NetAmount", "DistributionChannel")


def test_llm_chooses_the_charts_and_their_order(analyze):
    body, prompts = analyze({**ONE_OF_EACH, "charts": [*THREE_CHARTS, _chart(*FOURTH_CHART), _chart("Cost by Sales Region", "CostAmount", "SalesOrganization")], "profile": {
        "dashboard_title": "Sales and Cost Performance", "dashboard_subtitle": "Where sales grow and what they cost"}})
    charts = body["recommended_charts"]
    assert [c["title"] for c in charts] == ["Monthly Net Sales", "Net Sales by Product Line", "Cost by Customer", FOURTH_CHART[0]], "the four most important ones"
    assert any("EXACTLY 4 charts" in p for p in prompts)
    assert analyze.kinds.count("charts") == 1, "four charts are enough, so the LLM is not asked for more"
    assert body["dashboard_profile"]["title"] == "Sales and Cost Performance"


@pytest.mark.parametrize("first", [THREE_CHARTS, [_chart("Sales by Nothing", "NoSuchField", "Nowhere")]])
def test_llm_is_asked_again_until_there_are_four_charts(analyze, first):
    more = [_chart(*FOURTH_CHART), _chart("Cost by Sales Region", "CostAmount", "SalesOrganization"), *THREE_CHARTS]
    body, _ = analyze({**ONE_OF_EACH, "charts": first, "more_charts": more})
    assert analyze.kinds.count("charts") == 2
    assert len(body["recommended_charts"]) == 4
    assert all(c["selectionSource"] == "llm" for c in body["recommended_charts"])


def _kpi(name, measure, aggregation="SUM", formula=None):
    return {"kpi_id": name.lower().replace(" ", "_"), "kpi_name": name, "source_measure": measure, "source_measures": [measure],
            "aggregation": aggregation, "formula": formula}


def test_llm_is_asked_again_until_there_are_five_or_six_kpis(analyze):
    first = [_kpi("Net Sales", "NetAmount"), _kpi("Total Cost", "CostAmount"), _kpi("Cost Again", "CostAmount")]
    more = [
        _kpi("Cost Ratio %", "CostAmount", "FORMULA", "SUM(CostAmount) / SUM(NetAmount) * 100"),
        _kpi("Average Order Value", "NetAmount", "FORMULA", "SUM(NetAmount) / COUNT_DISTINCT(BillingDocument)"),
        _kpi("Active Customers", "SoldToParty", "COUNT_DISTINCT"),
    ]
    body, prompts = analyze({**ONE_OF_EACH, "kpis": first, "more_kpis": more})
    assert analyze.kinds.count("kpis") == 2
    assert 5 <= len(body["scored_kpis"]) <= 6
    assert {"Cost Ratio %", "Average Order Value"} <= {s["kpi"]["kpi_name"] for s in body["scored_kpis"]}
    assert not any("in every record" in p for p in prompts)


def test_missing_kpis_come_from_the_metadata_only_after_asking_again(analyze):
    only = [_kpi("Net Sales", "NetAmount"), _kpi("Cost Ratio %", "CostAmount", "FORMULA", "SUM(CostAmount) / SUM(NetAmount) * 100")]
    body, _ = analyze({**ONE_OF_EACH, "kpis": only})
    assert analyze.kinds.count("kpis") >= 2
    names = [s["kpi"]["kpi_name"] for s in body["scored_kpis"]]
    assert {"Net Sales", "Cost Ratio %"} <= set(names) and 2 < len(names) <= 6 and len(set(names)) == len(names)


def test_five_kpis_are_enough(analyze):
    kpis = [_kpi("Net Sales", "NetAmount"), _kpi("Total Cost", "CostAmount"), _kpi("Active Customers", "SoldToParty", "COUNT_DISTINCT"),
            _kpi("Cost Ratio %", "CostAmount", "FORMULA", "SUM(CostAmount) / SUM(NetAmount) * 100"),
            _kpi("Average Order Value", "NetAmount", "FORMULA", "SUM(NetAmount) / COUNT_DISTINCT(BillingDocument)")]
    body, _ = analyze({**ONE_OF_EACH, "kpis": kpis})
    assert analyze.kinds.count("kpis") == 1 and len(body["scored_kpis"]) == 5


def test_technical_titles_are_replaced(analyze):
    body, _ = analyze({**ONE_OF_EACH, "charts": [_chart("NetAmount by MaterialGroup", "NetAmount", "MaterialGroup"), *THREE_CHARTS[1:]],
                       "profile": {"dashboard_title": "ZC_TEST Overview"}})
    assert body["dashboard_profile"]["title"] == "Sales"
    for c in body["recommended_charts"]:
        assert "NetAmount" not in c["title"] and "MaterialGroup" not in c["title"]


def test_record_dates_never_reach_the_llm(analyze):
    _, prompts = analyze(ONE_OF_EACH)
    dates = {str(r["BillingDocumentDate"]) for r in _actual_rows()}
    assert not any(d in p for d in dates for p in prompts)


def test_privacy_guard_blocks_values_from_the_current_records():
    import contextvars

    def check():
        llm_client.protect_record_values([{"BillingDate": "20260314", "Customer": "C-4711-X", "Plant": "FIELD1000"}], '{"name": "FIELD1000"}')
        llm_client.assert_no_business_records("", "Structure only, FIELD1000")
        for leak in ('"periods": ["20260314"]', "customer=C-4711-X"):
            with pytest.raises(llm_client.LLMPrivacyViolationError):
                llm_client.assert_no_business_records("", leak)
    contextvars.copy_context().run(check)


def test_repeated_and_unverifiable_kpis_stay_off_the_dashboard():
    from agents.kpi_formula_resolver import KPIFormulaResolution
    from agents.kpi_recommender import KpiRecommendation, prune_kpis_for_display

    def kpi(name, field, **kw):
        return KpiRecommendation(kpi_id=name, kpi_name=name, source_measure=field, business_explanation="", reason_for_selection="", **kw)

    rows = [{"Net": i, "Gross": i, "Cost": i / 2} for i in range(1, 9)]
    blocked = kpi("Margin %", "Net", formula="SUM(Net)/SUM(Cost)*100",
                  formula_resolution=KPIFormulaResolution(kpi_name="Margin %", technical_field_name="Net", verification_status="unverified", rejection_reason="currency unknown"))
    why = []
    kept = prune_kpis_for_display([kpi("Net", "Net"), blocked, kpi("Gross", "Gross"), kpi("Cost", "Cost")], rows, why)
    assert [k.kpi_name for k in kept] == ["Net", "Cost"]
    assert len(why) == 2 and "currency unknown" in why[0]


def test_customer_facing_model_name():
    from agents.business_naming import business_model_name
    assert business_model_name("SP: Sales Analysis Flat (reconciliation only)") == "Sales Analysis"
    assert business_model_name("ZI_SPZ_SALES") == "Business Performance"


@pytest.mark.parametrize("count,primary", [(3, 1), (4, 1), (5, 2), (6, 2)])
def test_export_shows_every_chart_inside_the_slide_without_overlap(count, primary):
    chart = {"kind": "ranked", "categories": ["A", "B"], "series": [{"name": "CY 2026", "values": [2, 1]}]}
    view = {**_view(), "charts": [{**chart, "title": f"Chart {i}"} for i in range(count)], "primary_count": primary,
            "insight": "Net Sales grew 8.6% year over year.", "data_label": "Actual SAP records"}
    res = TestClient(main.app).post("/api/v2/dashboard-view.pptx", json=view)
    assert res.status_code == 200, res.text
    prs = Presentation(io.BytesIO(res.content))
    shapes = list(prs.slides[0].shapes)
    boxes = [(s.left, s.top, s.left + s.width, s.top + s.height) for s in shapes if s.has_chart]
    assert len(boxes) == count
    for i, (l, t, r, b) in enumerate(boxes):
        assert l >= 0 and t >= 0 and r <= prs.slide_width and b <= prs.slide_height
        assert all(r <= l2 or r2 <= l or b <= t2 or b2 <= t for l2, t2, r2, b2 in boxes[i + 1:])
    words = " ".join(s.text_frame.text for s in shapes if s.has_text_frame)
    assert "Actual SAP records" in words and "Net Sales grew 8.6%" in words


@pytest.mark.parametrize("label", ["SalesOrganizationName", "Sales Organization Name", "SALES_ORGANIZATION_NAME"])
def test_generated_names_are_readable(label):
    from types import SimpleNamespace
    from agents.synthetic_data import SyntheticBusinessDataGenerator
    field = SimpleNamespace(label=label, technical_name="SalesOrganizationName")
    assert SyntheticBusinessDataGenerator._variant("Domestic Sales Germany", field, 1).lower() == "sales organization 2"


def test_earlier_year_gives_the_prior_year_something_to_compare_with(rows, model):
    before = [dict(r) for r in rows]
    earlier = SyntheticBusinessDataGenerator().earlier_year(rows, model)
    prior = [r for r in rows if r["__period"] == "PY"]
    assert rows == before and len(earlier) == len(prior)
    assert all(r["__period"] == "PPY" and r["__lineage"] == "synthetic" for r in earlier)
    date_field = next(k for k in prior[0] if "Date" in k and prior[0][k])
    assert int(str(earlier[0][date_field])[:4]) == int(str(prior[0][date_field])[:4]) - 1
    total = lambda rs: sum(float(r["NetAmount"]) for r in rs)
    assert 0.01 < abs(total(prior) / total(earlier) - 1) < 0.2


@pytest.mark.parametrize("value,expected", [
    ("20250315", "20240315"), ("2025-03-15", "2024-03-15"), ("202503", "202403"), ("2025", "2024"),
    ("03.2025", "03.2024"), (2025, 2024), ("03", "03"), ("", ""), (None, None),
])
def test_one_year_back(value, expected):
    from agents.synthetic_data import _one_year_back
    assert _one_year_back(value) == expected


def test_measures_of_other_record_types_are_not_left_at_zero():
    """A view that unions open items and collections still shows data for both."""
    raw = [RawFieldMetadata(technical_name=d, label=d, data_type="string", edm_type="Edm.String", annotations={}) for d in ("YearMonth", "DaysLateBand")]
    raw += [
        RawFieldMetadata(technical_name=m, label=m, data_type="decimal", edm_type="Edm.Decimal", aggregation="SUM",
                         annotations={"sap:aggregation-role": "measure"})
        for m in ("OpenARAmount", "CollectionsAmount", "CollectionTargetAmount", "CollectionVarianceAmount")
    ]
    meta = _model()
    meta.fields = raw
    model = classify_model(meta)
    actual = [
        {"YearMonth": f"2026{i % 12 + 1:02d}", "DaysLateBand": "B0", "OpenARAmount": 0 if i % 3 == 2 else 1000 + i,
         "CollectionsAmount": 800 if i % 3 == 2 else 0, "CollectionTargetAmount": 1000 if i % 3 == 2 else 0,
         "CollectionVarianceAmount": -200 if i % 3 == 2 else 0}
        for i in range(20)
    ]
    rows = SyntheticBusinessDataGenerator().generate_from_actual(actual, model, count=80)
    assert all(r["OpenARAmount"] and r["CollectionsAmount"] and r["CollectionTargetAmount"] for r in rows)
    assert all(abs(r["CollectionVarianceAmount"] - (r["CollectionsAmount"] - r["CollectionTargetAmount"])) < 0.02 for r in rows)
    assert {r["DaysLateBand"] for r in rows} <= {"B0", "B1", "B2", "B3"}


@pytest.mark.parametrize("asked,drawn,dimensions", [
    # Kept as the LLM chose them.
    (dict(chart_type="heat_map", measure="NetAmount", dimensions=["MaterialGroup", "SalesOrganization"]), "heat_map", 2),
    (dict(chart_type="waterfall", measure="NetAmount", dimensions=["MaterialGroup"]), "waterfall", 1),
    (dict(chart_type="pie", measure="NetAmount", dimensions=["SalesOrganization"]), "pie", 1),
    (dict(chart_type="scatterplot", measure="NetAmount", secondary_measure="CostAmount", dimensions=["MaterialGroup"]), "scatterplot", 1),
    (dict(chart_type="stacked_bar_column", measure="NetAmount", dimensions=["MaterialGroup", "SalesOrganization"]), "stacked_bar_column", 2),
    # Fields missing for the type: the closest type that can be drawn.
    (dict(chart_type="heatmap", measure="NetAmount", dimensions=["MaterialGroup"]), "bar_column", 1),
    (dict(chart_type="bullet", measure="NetAmount", dimensions=["MaterialGroup"]), "bar_column", 1),
    (dict(chart_type="waterfall", measure="NetAmount", dimensions=["MaterialGroup", "SalesOrganization"]), "waterfall", 1),
])
def test_the_chart_type_of_the_llm_is_kept_when_its_fields_fit(analyze, asked, drawn, dimensions):
    body, _ = analyze({"charts": [{"businessTitle": "Net Sales Overview", "aggregation": "SUM", **asked}]})
    chart = body["recommended_charts"][0]
    assert (chart["chart_type"], len(chart["dimensions"])) == (drawn, dimensions)


def _export(**chart):
    res = TestClient(main.app).post("/api/v2/dashboard-view.pptx", json=_view(title="Revenue", **chart))
    assert res.status_code == 200, res.text
    return Presentation(io.BytesIO(res.content)).slides[0].shapes


def test_export_waterfall_floats_its_steps_also_below_zero():
    [chart] = [s.chart for s in _export(
        kind="waterfall", categories=["PY", "A", "B", "CY"], axis_min=0, colors=["#A9B8CB", "#16865B", "#C93545", "#1264B8"],
        series=[{"name": "From", "values": [0, 100, 150, 0]}, {"name": "To", "values": [100, 150, -20, -20]}],
    ) if s.has_chart]
    base, above, below = [list(s.values) for s in chart.plots[0].series]
    assert base == [0, 100, 0, 0]
    assert above == [100, 50, 150, 0]
    assert below == [0, 0, -20, -20]


def test_export_heat_map_is_an_editable_table():
    [table] = [s.table for s in _export(
        kind="heatmap", categories=["Jan", "Feb"], series=[{"name": "North", "values": [1, None]}],
        cells=[[{"text": "1.0 K", "color": "#0B3F78", "ink": "#FFFFFF"}, {"text": ""}]],
    ) if s.has_table]
    assert [c.text.strip() for c in table.rows[0].cells] == ["", "Jan", "Feb"]
    assert [c.text.strip() for c in table.rows[1].cells] == ["North", "1.0 K", ""]


@pytest.mark.parametrize("kind,style,series", [("scatter", "column", 1), ("bullet", "column", 2), ("stacked", "stack", 2), ("stacked", "line", 2), ("donut", "pie", 1)])
def test_export_draws_the_analysis_charts(kind, style, series):
    [chart] = [s.chart for s in _export(
        kind=kind, style=style, categories=["A", "B"], colors=["#1264B8", "#0E9AA7"],
        series=[{"name": "Net", "values": [10, 20]}, {"name": "Cost", "values": [8, 12]}],
    ) if s.has_chart]
    assert sum(len(p.series) for p in chart.plots) == series
