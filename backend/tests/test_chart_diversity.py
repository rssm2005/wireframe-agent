"""Tests for chart diversity scoring, family balancing, strict validation, and limited metadata."""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from adapters.base import ExtractedModelMetadata, RawFieldMetadata
from agents.cds_multi_model import ChartRecommendationItem, ChartRecommendationService
from agents.cds_understanding import CDSDataUnderstandingEngine
from agents.classifier import classify_model
from clients.llm_client import LLMGenerationResult


def _rich_model():
    return classify_model(
        ExtractedModelMetadata(
            model_id="ZI_DIVERSITY_TEST",
            space_id="SAP_100",
            display_name="Sales Diversity Test",
            source_type="s4hana_cds",
            is_sample=False,
            entity_name="ZI_DIVERSITY_TEST",
            fields=[
                RawFieldMetadata(technical_name="CalendarYearMonth", label="Year/Month", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True, "Common.IsCalendarYearMonth": True}),
                RawFieldMetadata(technical_name="SalesOrganization", label="Sales Org", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True, "Common.SemanticObject": "SalesOrganization"}),
                RawFieldMetadata(technical_name="DistributionChannel", label="Channel", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True, "Common.SemanticObject": "DistributionChannel"}),
                RawFieldMetadata(technical_name="ProductGroup", label="Product Group", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True, "Common.SemanticObject": "ProductGroup"}),
                RawFieldMetadata(technical_name="Country", label="Country", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True, "Common.SemanticObject": "Country"}),
                RawFieldMetadata(technical_name="NetAmount", label="Net Amount", data_type="decimal", edm_type="Edm.Decimal", aggregation="SUM", currency_field="TransactionCurrency", annotations={"Analytics.Measure": True, "sap:aggregation-role": "measure"}),
                RawFieldMetadata(technical_name="CostAmount", label="Cost Amount", data_type="decimal", edm_type="Edm.Decimal", aggregation="SUM", currency_field="TransactionCurrency", annotations={"Analytics.Measure": True, "sap:aggregation-role": "measure"}),
                RawFieldMetadata(technical_name="OrderQuantity", label="Order Quantity", data_type="decimal", edm_type="Edm.Decimal", aggregation="SUM", unit_field="Unit", annotations={"Analytics.Measure": True, "sap:aggregation-role": "measure"}),
                RawFieldMetadata(technical_name="TransactionCurrency", label="Currency", data_type="string", edm_type="Edm.String", annotations={"Common.IsCurrency": True}),
                RawFieldMetadata(technical_name="Unit", label="Unit", data_type="string", edm_type="Edm.String", annotations={"Common.IsUnit": True}),
            ],
        )
    )


def _limited_model():
    return classify_model(
        ExtractedModelMetadata(
            model_id="ZI_LIMITED_TEST",
            space_id="SAP_100",
            display_name="Limited Test",
            source_type="s4hana_cds",
            is_sample=False,
            entity_name="ZI_LIMITED_TEST",
            fields=[
                RawFieldMetadata(technical_name="Country", label="Country", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True, "Common.SemanticObject": "Country"}),
                RawFieldMetadata(technical_name="NetAmount", label="Net Amount", data_type="decimal", edm_type="Edm.Decimal", aggregation="SUM", annotations={"Analytics.Measure": True, "sap:aggregation-role": "measure"}),
            ],
        )
    )


def test_five_diverse_chart_types_score_high(monkeypatch):
    model = _rich_model()
    rows = [{"CalendarYearMonth": "202601", "SalesOrganization": "1000", "DistributionChannel": "10", "ProductGroup": "A", "Country": "US", "NetAmount": 100.0, "CostAmount": 60.0, "OrderQuantity": 5.0}]
    und = CDSDataUnderstandingEngine().analyze(model, rows, lineage_scope="actual_only")

    payload = {
        "charts": [
            {"businessTitle": "Monthly Revenue Trend", "chart_type": "line", "measure": "NetAmount", "dimensions": ["CalendarYearMonth"], "aggregation": "SUM"},
            {"businessTitle": "Revenue by Sales Org", "chart_type": "bar_column", "measure": "NetAmount", "dimensions": ["SalesOrganization"], "aggregation": "SUM"},
            {"businessTitle": "Channel Share", "chart_type": "donut", "measure": "NetAmount", "dimensions": ["DistributionChannel"], "aggregation": "SUM"},
            {"businessTitle": "Revenue vs Cost Trend", "chart_type": "combination_column_line", "measure": "NetAmount", "secondary_measure": "CostAmount", "dimensions": ["ProductGroup"], "aggregation": "SUM"},
            {"businessTitle": "Country x Channel Revenue", "chart_type": "heat_map", "measure": "NetAmount", "dimensions": ["Country", "DistributionChannel"], "aggregation": "SUM"},
        ]
    }
    monkeypatch.setattr(
        "agents.cds_multi_model.generate_recommendation_with_meta",
        lambda *a, **kw: LLMGenerationResult(generated_text=json.dumps(payload), provider="gemini", model="gemini-3.5-flash-lite", success=True, attempts=1),
    )

    svc = ChartRecommendationService()
    charts = svc.recommend(model, und, max_charts=5)
    assert len(charts) == 5
    div = svc.last_rejection_diagnostics["diversity"]
    assert div["unique_types"] == 5
    assert div["unique_families"] == 5
    assert div["score"] == 100.0
    assert sum(1 for c in charts if c.story_layer == "primary") == 2
    assert sum(1 for c in charts if c.story_layer == "supporting") == 3


def test_duplicate_chart_types_are_penalized_in_favor_of_diversity(monkeypatch):
    model = _rich_model()
    rows = [{"CalendarYearMonth": "202601", "SalesOrganization": "1000", "DistributionChannel": "10", "ProductGroup": "A", "Country": "US", "NetAmount": 100.0, "CostAmount": 60.0, "OrderQuantity": 5.0}]
    und = CDSDataUnderstandingEngine().analyze(model, rows, lineage_scope="actual_only")

    # Mix of 4 repeated bar_column plus diverse alternatives — selector should prefer diversity
    payload = {
        "charts": [
            {"businessTitle": "Org Revenue", "chart_type": "bar_column", "measure": "NetAmount", "dimensions": ["SalesOrganization"], "aggregation": "SUM", "score": 95},
            {"businessTitle": "Country Revenue", "chart_type": "bar_column", "measure": "NetAmount", "dimensions": ["Country"], "aggregation": "SUM", "score": 94},
            {"businessTitle": "Product Revenue", "chart_type": "bar_column", "measure": "NetAmount", "dimensions": ["ProductGroup"], "aggregation": "SUM", "score": 93},
            {"businessTitle": "Monthly Trend", "chart_type": "line", "measure": "NetAmount", "dimensions": ["CalendarYearMonth"], "aggregation": "SUM", "score": 90},
            {"businessTitle": "Channel Share", "chart_type": "donut", "measure": "NetAmount", "dimensions": ["DistributionChannel"], "aggregation": "SUM", "score": 88},
            {"businessTitle": "Revenue vs Cost", "chart_type": "combination_column_line", "measure": "NetAmount", "secondary_measure": "CostAmount", "dimensions": ["ProductGroup"], "aggregation": "SUM", "score": 87},
            {"businessTitle": "Cost vs Revenue Scatter", "chart_type": "scatterplot", "measure": "NetAmount", "secondary_measure": "CostAmount", "dimensions": ["Country"], "aggregation": "SUM", "score": 86},
        ]
    }
    monkeypatch.setattr(
        "agents.cds_multi_model.generate_recommendation_with_meta",
        lambda *a, **kw: LLMGenerationResult(generated_text=json.dumps(payload), provider="gemini", model="gemini-3.5-flash-lite", success=True, attempts=1),
    )

    svc = ChartRecommendationService()
    charts = svc.recommend(model, und, max_charts=5)
    assert len(charts) == 5
    types = [c.chart_type for c in charts]
    assert types.count("bar_column") <= 2
    assert svc.last_rejection_diagnostics["diversity"]["unique_families"] >= 4


def test_diversity_score_penalizes_repeated_types_and_duplicate_pairs():
    def _item(cid, ctype, m, dims):
        return ChartRecommendationItem(
            chart_id=cid,
            source_model_id="M",
            source_model_name="M",
            chart_type=ctype,
            sac_display_name=ctype,
            measure=m,
            dimensions=dims,
            title=cid,
            business_purpose=cid,
        )

    all_bars = [_item(f"c{i}", "bar_column", "NetAmount", ["Country"]) for i in range(5)]
    res = ChartRecommendationService.compute_chart_diversity_score(all_bars)
    assert res["score"] < 30.0
    assert res["duplicate_pairs"] == 4
    assert res["family_counts"]["comparison"] == 5


def test_unsupported_chart_type_rejected_and_limited_metadata_does_not_fabricate(monkeypatch):
    model = _limited_model()
    rows = [{"Country": "US", "NetAmount": 100.0}]
    und = CDSDataUnderstandingEngine().analyze(model, rows, lineage_scope="actual_only")

    payload = {
        "charts": [
            {"businessTitle": "Country Revenue", "chart_type": "bar_column", "measure": "NetAmount", "dimensions": ["Country"], "aggregation": "SUM"},
            {"businessTitle": "Unsupported 3D Chart", "chart_type": "custom_3d_globe", "measure": "NetAmount", "dimensions": ["Country"], "aggregation": "SUM"},
        ]
    }
    monkeypatch.setattr(
        "agents.cds_multi_model.generate_recommendation_with_meta",
        lambda *a, **kw: LLMGenerationResult(generated_text=json.dumps(payload), provider="gemini", model="gemini-3.5-flash-lite", success=True, attempts=1),
    )

    svc = ChartRecommendationService()
    charts = svc.recommend(model, und, max_charts=5)
    assert len(charts) == 1
    assert charts[0].chart_type == "bar_column"
    assert any("unsupported_chart_type" in r["reason"] for r in svc.last_rejection_diagnostics["rejected_reasons"])


def test_only_three_available_types_and_duplicate_signatures_rejected(monkeypatch):
    model = _rich_model()
    rows = [{"CalendarYearMonth": "202601", "SalesOrganization": "1000", "DistributionChannel": "10", "ProductGroup": "A", "Country": "US", "NetAmount": 100.0, "CostAmount": 60.0, "OrderQuantity": 5.0}]
    und = CDSDataUnderstandingEngine().analyze(model, rows, lineage_scope="actual_only")

    payload = {
        "charts": [
            {"businessTitle": "Monthly Trend", "chart_type": "line", "measure": "NetAmount", "dimensions": ["CalendarYearMonth"], "aggregation": "SUM"},
            {"businessTitle": "Org Revenue", "chart_type": "bar_column", "measure": "NetAmount", "dimensions": ["SalesOrganization"], "aggregation": "SUM"},
            {"businessTitle": "Duplicate Org Revenue", "chart_type": "bar_column", "measure": "NetAmount", "dimensions": ["SalesOrganization"], "aggregation": "SUM"},
            {"businessTitle": "Country Revenue", "chart_type": "bar_column", "measure": "NetAmount", "dimensions": ["Country"], "aggregation": "SUM"},
            {"businessTitle": "Channel Share", "chart_type": "donut", "measure": "NetAmount", "dimensions": ["DistributionChannel"], "aggregation": "SUM"},
            {"businessTitle": "Product Trend", "chart_type": "line", "measure": "OrderQuantity", "dimensions": ["CalendarYearMonth"], "aggregation": "SUM"},
            {"businessTitle": "Invalid Fake", "chart_type": "scatter_3d", "measure": "MissingMeasure", "dimensions": ["Country"], "aggregation": "SUM"},
        ]
    }
    monkeypatch.setattr(
        "agents.cds_multi_model.generate_recommendation_with_meta",
        lambda *a, **kw: LLMGenerationResult(generated_text=json.dumps(payload), provider="gemini", model="gemini-3.5-flash-lite", success=True, attempts=1),
    )

    svc = ChartRecommendationService()
    charts = svc.recommend(model, und, max_charts=5)
    assert len(charts) == 5
    types = [c.chart_type for c in charts]
    assert types.count("bar_column") <= 2
    assert types.count("line") <= 2
    assert sum(1 for c in charts if c.story_layer == "primary") == 2
    assert sum(1 for c in charts if c.story_layer == "supporting") == 3
    reasons = [r["reason"] for r in svc.last_rejection_diagnostics["rejected_reasons"]]
    assert any("duplicate_signature" in r for r in reasons)
    assert any("invalid_field_reference" in r for r in reasons)

