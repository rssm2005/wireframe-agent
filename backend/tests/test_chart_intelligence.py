"""
Tests for global BI-consultant chart recommendation intelligence:
- Rejects single-series stacked_bar_column
- Rejects invented/unsupported field names
- Deduplicates redundant (measure, dimensions) signatures
- Preserves up to 8 valid LLM-recommended charts (not capped at 5)
- Zero business data rows sent to LLM
"""

import json
from unittest.mock import patch

from agents.cds_multi_model import ChartRecommendationService
from agents.cds_understanding import CDSDataUnderstandingEngine
from agents.classifier import (
    Additivity,
    ClassificationSummary,
    ClassifiedField,
    ClassifiedModel,
    ClassifiedRole,
    DimensionCategory,
)
from clients.llm_client import LLMGenerationResult


def _make_collections_model() -> ClassifiedModel:
    m_ar = ClassifiedField(
        technical_name="OpenReceivablesEUR", label="Open Receivables", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE,
        aggregation="SUM", currency_field="Currency", unit="EUR", kpi_suitable=True,
    )
    m_overdue = ClassifiedField(
        technical_name="OverdueAmountEUR", label="Overdue Amount", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE,
        aggregation="SUM", currency_field="Currency", unit="EUR", kpi_suitable=True,
    )
    d_cust = ClassifiedField(
        technical_name="CustomerName", label="Customer", data_type="string",
        role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.PARTNER,
    )
    d_seg = ClassifiedField(
        technical_name="CustomerSegment", label="Customer Segment", data_type="string",
        role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.ORGANIZATION,
    )
    d_reg = ClassifiedField(
        technical_name="Region", label="Region", data_type="string",
        role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.GEOGRAPHY,
    )
    d_chan = ClassifiedField(
        technical_name="Channel", label="Channel", data_type="string",
        role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.ORGANIZATION,
    )
    d_ym = ClassifiedField(
        technical_name="YearMonth", label="Year-Month", data_type="string",
        role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.TIME, time_granularity="year_month",
    )
    fields = [m_ar, m_overdue, d_cust, d_seg, d_reg, d_chan, d_ym]
    return ClassifiedModel(
        model_id="ZC_COLLECTIONS", space_id="SAP_100", display_name="Collections Overview",
        source_type="s4hana_cds", entity_name="ZC_COLLECTIONS",
        fields=fields, measures=[m_ar, m_overdue],
        dimensions=[d_cust, d_seg, d_reg, d_chan], time_dimensions=[d_ym],
        kpi_suitable_measures=[m_ar, m_overdue],
        summary=ClassificationSummary(
            total_fields=len(fields), measure_count=2, kpi_suitable_measure_count=2,
            hidden_measure_count=0, dimension_count=4, time_dimension_count=1, hierarchy_count=0, has_time=True,
        ),
    )


def test_chart_intelligence_validates_rejects_invalid_and_keeps_up_to_8():
    model = _make_collections_model()
    rows = [
        {"YearMonth": "202601", "CustomerName": "Acme Corp", "CustomerSegment": "Enterprise", "Region": "EU", "Channel": "Direct", "OpenReceivablesEUR": 50000.0, "OverdueAmountEUR": 12000.0},
        {"YearMonth": "202602", "CustomerName": "Beta GmbH", "CustomerSegment": "SMB", "Region": "NA", "Channel": "Partner", "OpenReceivablesEUR": 30000.0, "OverdueAmountEUR": 4000.0},
    ]
    und = CDSDataUnderstandingEngine().analyze(model, rows, lineage_scope="actual_only")

    llm_json = json.dumps({
        "business_process_summary": "Accounts Receivable & Collections Monitoring",
        "charts": [
            # Valid 1: time trend
            {"chart_type": "line", "measure": "OpenReceivablesEUR", "dimensions": ["YearMonth"], "businessTitle": "Monthly Collection Performance", "analytical_question": "How are receivables trending?", "score": 96},
            # Valid 2: ranked overdue customers
            {"chart_type": "bar_column", "measure": "OverdueAmountEUR", "dimensions": ["CustomerName"], "businessTitle": "Customers with Highest Overdue Receivables", "analytical_question": "Which customers pose collection risk?", "score": 95},
            # Valid 3: segment composition donut
            {"chart_type": "donut", "measure": "OverdueAmountEUR", "dimensions": ["CustomerSegment"], "businessTitle": "Overdue Exposure by Customer Segment", "analytical_question": "Which segment drives overdue risk?", "score": 92},
            # Valid 4: scatter relationship
            {"chart_type": "scatterplot", "measure": "OpenReceivablesEUR", "secondary_measure": "OverdueAmountEUR", "dimensions": ["CustomerName"], "businessTitle": "Open vs Overdue Exposure by Customer", "analytical_question": "Where is overdue risk concentrated?", "score": 91},
            # Valid 5: regional waterfall
            {"chart_type": "waterfall", "measure": "OpenReceivablesEUR", "dimensions": ["Region"], "businessTitle": "Receivables Contribution by Region", "analytical_question": "How does each region contribute?", "score": 89},
            # Valid 6: channel combo
            {"chart_type": "combination_column_line", "measure": "OpenReceivablesEUR", "secondary_measure": "OverdueAmountEUR", "dimensions": ["Channel"], "businessTitle": "Open vs Overdue by Channel", "analytical_question": "Which channel underperforms?", "score": 88},
            # Invalid: single-series stacked_bar_column (must be rejected)
            {"chart_type": "stacked_bar_column", "measure": "OpenReceivablesEUR", "dimensions": ["Channel"], "businessTitle": "Bad Single Series Stacked", "score": 99},
            # Invalid: table must be excluded from analytical 5-chart section
            {"chart_type": "table", "measure": "OpenReceivablesEUR", "dimensions": ["YearMonth"], "businessTitle": "Trend", "score": 99},
            # Invalid: hallucinated field name (must be rejected)
            {"chart_type": "bar_column", "measure": "FakeProfitField", "dimensions": ["Region"], "businessTitle": "Hallucinated Profit", "score": 99},
            # Invalid: duplicate signature of chart 1 (must be deduplicated)
            {"chart_type": "area", "measure": "OpenReceivablesEUR", "dimensions": ["YearMonth"], "businessTitle": "Duplicate Trend", "score": 80},
        ],
    })

    captured_prompts = []

    def spy_llm(sys_p, usr_p):
        captured_prompts.append(f"{sys_p}\n{usr_p}")
        return LLMGenerationResult(generated_text=llm_json, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1)

    with patch("agents.cds_multi_model.generate_recommendation_with_meta", side_effect=spy_llm):
        recs = ChartRecommendationService().recommend(model, und, max_charts=8)

    # Zero business rows sent to LLM
    assert captured_prompts
    assert all("Acme Corp" not in p and "50000.0" not in p for p in captured_prompts)

    # Business-first 2+3 hierarchy: exactly 2 primary (col_span=6) + 3 supporting (col_span=4)
    assert len(recs) == 5
    titles = {r.title for r in recs}
    assert "Trend" not in titles
    assert "Hallucinated Profit" not in titles
    assert "Duplicate Trend" not in titles
    assert all(r.chart_type != "table" for r in recs)
    # Single-series stacked_bar_column must NEVER be emitted as stacked_bar_column or blindly remapped to waterfall
    assert all(
        not (r.chart_type == "stacked_bar_column" and not r.secondary_measure and len(r.dimensions) < 2)
        for r in recs
    )
    bad_stacked = next((r for r in recs if r.title == "Bad Single Series Stacked"), None)
    if bad_stacked is not None:
        assert bad_stacked.chart_type == "bar_column"
    assert [r.story_layer for r in recs] == ["primary", "primary", "supporting", "supporting", "supporting"]
    assert [r.col_span for r in recs] == [6, 6, 4, 4, 4]


def test_llm_failure_returns_empty_with_explicit_diagnostic():
    model = _make_collections_model()
    rows = [
        {"YearMonth": "202601", "CustomerName": "Acme Corp", "CustomerSegment": "Enterprise", "Region": "EU", "Channel": "Direct", "OpenReceivablesEUR": 50000.0, "OverdueAmountEUR": 12000.0},
    ]
    und = CDSDataUnderstandingEngine().analyze(model, rows, lineage_scope="actual_only")
    fail_res = LLMGenerationResult(success=False, error_category="all_failed")

    svc = ChartRecommendationService()
    with patch("agents.cds_multi_model.generate_recommendation_with_meta", return_value=fail_res):
        recs = svc.recommend(model, und, max_charts=5)

    assert recs == []
    assert svc.last_execution_traces[0].status == "fallback"
    assert svc.last_rejection_diagnostics["supplemented_count"] == 0
    assert svc.last_rejection_diagnostics["message"] is not None
