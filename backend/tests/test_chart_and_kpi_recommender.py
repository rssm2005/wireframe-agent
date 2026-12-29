"""Unit tests for KPI & Chart recommendation, scoring, validation, and story-layer layout."""

import json
import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from adapters.base import ExtractedModelMetadata, RawFieldMetadata
from agents.cds_multi_model import ChartRecommendationService
from agents.cds_understanding import CDSDataUnderstandingEngine
from agents.classifier import classify_model
from agents.kpi_recommender import recommend_kpis
from agents.kpi_scoring import CustomKpiInput, KPIDefinitionValidator, KPIRecommendationScorer
from clients.llm_client import LLMGenerationResult


def _build_sales_fixture():
    extracted = ExtractedModelMetadata(
        model_id="ZI_SPZ_SALESANALYSISFLAT",
        space_id="SAP_100",
        display_name="Sales Analysis Flat",
        source_type="s4hana_cds",
        is_sample=False,
        entity_name="ZI_SPZ_SALESANALYSISFLAT",
        fields=[
            RawFieldMetadata(technical_name="BillingDocument", label="Billing Document", data_type="string", edm_type="Edm.String", is_key=True, annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="CalendarYearMonth", label="Year-Month", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True, "Common.IsCalendarYearMonth": True}),
            RawFieldMetadata(technical_name="SalesOrganization", label="Sales Organization", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="DistributionChannel", label="Distribution Channel", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="CustomerGroup", label="Customer Group", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="MaterialGroup", label="Material Group", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="NetAmount", label="Net Amount", data_type="decimal", edm_type="Edm.Decimal", aggregatable=True, annotations={"Analytics.Measure": True, "Aggregation.default": "SUM"}),
            RawFieldMetadata(technical_name="BilledQuantity", label="Billed Quantity", data_type="decimal", edm_type="Edm.Decimal", aggregatable=True, annotations={"Analytics.Measure": True, "Aggregation.default": "SUM"}),
            RawFieldMetadata(technical_name="CostAmount", label="Cost Amount", data_type="decimal", edm_type="Edm.Decimal", aggregatable=True, annotations={"Analytics.Measure": True, "Aggregation.default": "SUM"}),
        ],
    )
    classified = classify_model(extracted)
    rows = [
        {
            "BillingDocument": f"90000{i:04d}",
            "CalendarYearMonth": f"20260{(i % 6) + 1}",
            "SalesOrganization": f"10{i % 3}0",
            "DistributionChannel": f"{(i % 2) + 1}0",
            "CustomerGroup": f"CG{i % 3}",
            "MaterialGroup": f"MG{i % 4}",
            "NetAmount": 5000.0 + i * 200,
            "BilledQuantity": 10.0 + i,
            "CostAmount": 3000.0 + i * 100,
        }
        for i in range(15)
    ]
    understanding = CDSDataUnderstandingEngine().analyze(classified, rows, lineage_scope="actual_only")
    return classified, rows, understanding


def test_kpi_recommender_fallback_and_scorer():
    classified, rows, understanding = _build_sales_fixture()
    with patch(
        "agents.kpi_recommender.generate_recommendation_with_meta",
        return_value=LLMGenerationResult(success=False, error_category="all_failed"),
    ):
        kpi_resp = recommend_kpis(classified, target_min=3, target_max=5)

    assert len(kpi_resp.kpis) >= 3
    scored = KPIRecommendationScorer().score_all(kpi_resp.kpis, classified, understanding, rows)
    assert all(0 <= s.score <= 100 for s in scored)
    assert any(s.actual_value is not None for s in scored)


def test_kpi_validator_rejects_unknown_measure():
    classified, _, _ = _build_sales_fixture()
    res = KPIDefinitionValidator().validate(
        CustomKpiInput(kpi_name="Bad KPI", primary_measure="NonExistentMeasure", aggregation="SUM"),
        classified,
    )
    assert res.is_valid is False
    assert len(res.errors) >= 1


def test_chart_recommender_excludes_document_ids_and_assigns_story_layers():
    classified, _, understanding = _build_sales_fixture()
    mock_charts = json.dumps({
        "charts": [
            {"analytical_question": "Which billing docs are largest?", "businessTitle": "By Billing Document", "chart_type": "bar_column", "measure": "NetAmount", "dimensions": ["BillingDocument"], "score": 99},
            {"analytical_question": "How is revenue trending over time?", "businessTitle": "Monthly Net Sales Revenue Trend", "chart_type": "line", "measure": "NetAmount", "dimensions": ["CalendarYearMonth"], "score": 95},
            {"analytical_question": "Which sales org drives revenue?", "businessTitle": "Net Sales Revenue by Sales Organization", "chart_type": "bar_column", "measure": "NetAmount", "dimensions": ["SalesOrganization"], "score": 92},
            {"analytical_question": "What is the channel share?", "businessTitle": "Net Sales Revenue Distribution by Distribution Channel", "chart_type": "donut", "measure": "NetAmount", "dimensions": ["DistributionChannel"], "score": 89},
            {"analytical_question": "Which customer groups contribute most?", "businessTitle": "Net Sales Revenue by Customer Group", "chart_type": "stacked_bar_column", "measure": "NetAmount", "dimensions": ["CustomerGroup"], "score": 87},
            {"analytical_question": "Which product groups drive volume?", "businessTitle": "Sales Volume by Material Group", "chart_type": "bar_column", "measure": "BilledQuantity", "dimensions": ["MaterialGroup"], "score": 85},
        ]
    })

    mock_chart_res = LLMGenerationResult(
        generated_text=mock_charts,
        provider="gemini",
        model="gemini-2.5-flash",
        success=True,
        attempts=1,
        fallback_used=False,
    )
    with patch("agents.cds_multi_model.generate_recommendation_with_meta", return_value=mock_chart_res):
        recs = ChartRecommendationService().recommend(classified, understanding, max_charts=6)

    assert len(recs) == 5
    # BillingDocument must be rejected for non-table charts
    assert all("BillingDocument" not in r.dimensions for r in recs)
    # Row 1: 2 primary (col_span=6), Row 2: 3 supporting (col_span=4)
    assert [r.story_layer for r in recs] == ["primary", "primary", "supporting", "supporting", "supporting"]
    assert [r.col_span for r in recs] == [6, 6, 4, 4, 4]
