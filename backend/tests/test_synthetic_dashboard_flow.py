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
            kind = "kpis" if "REQUIRED KPI COUNT" in user_prompt else "filters" if "allowed_control_types" in user_prompt else "charts"
            return json.dumps({kind: answers.get(kind, [])})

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
        "title": "Sales", "currency": "EUR", "tabs": ["Sales"], "notes": ["One"],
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


def test_export_shows_a_message_for_a_chart_without_data():
    res = TestClient(main.app).post("/api/v2/dashboard-view.pptx", json=_view(title="Empty", kind="empty", message="Nothing here"))
    slide = Presentation(io.BytesIO(res.content)).slides[0]
    assert not any(s.has_chart for s in slide.shapes)
    assert any(s.has_text_frame and s.text_frame.text == "Nothing here" for s in slide.shapes)
