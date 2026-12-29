"""
Tests for Intelligent LLM-Driven Chart Selection, Table Minimization,
Semantic/Currency Validation, Deterministic Fallback, and Privacy Isolation.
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


def _sample_model_and_understanding():
    rev_eur = ClassifiedField(
        technical_name="NetAmountInEUR", label="Net Revenue", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE,
        aggregation="SUM", unit="EUR", currency_field="TransactionCurrency", kpi_suitable=True,
    )
    rev_usd = ClassifiedField(
        technical_name="NetAmountInUSD", label="Net Revenue USD", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE,
        aggregation="SUM", unit="USD", currency_field="GlobalCurrency", kpi_suitable=True,
    )
    qty = ClassifiedField(
        technical_name="BilledQuantity", label="Billed Quantity", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="quantity", additivity=Additivity.ADDITIVE,
        aggregation="SUM", unit="EA", unit_field="SalesUnit", kpi_suitable=True,
    )
    ym = ClassifiedField(
        technical_name="CalendarYearMonth", label="Month", data_type="string",
        role=ClassifiedRole.TIME, dimension_category=DimensionCategory.TIME,
    )
    org = ClassifiedField(
        technical_name="SalesOrganization", label="Sales Organization", data_type="string",
        role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.ORGANIZATION,
    )
    mat_grp = ClassifiedField(
        technical_name="MaterialGroup", label="Material Group", data_type="string",
        role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.PRODUCT,
    )
    doc = ClassifiedField(
        technical_name="BillingDocument", label="Billing Document", data_type="string",
        role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.DOCUMENT, is_key=True,
    )
    model = ClassifiedModel(
        model_id="ZI_CHART_LLM_TEST",
        space_id="SAP_100",
        display_name="Chart LLM Test",
        source_type="s4hana_cds",
        entity_name="ZI_CHART_LLM_TEST",
        fields=[rev_eur, rev_usd, qty, ym, org, mat_grp, doc],
        measures=[rev_eur, rev_usd, qty],
        dimensions=[org, mat_grp, doc],
        time_dimensions=[ym],
        kpi_suitable_measures=[rev_eur, rev_usd, qty],
        summary=ClassificationSummary(total_fields=7, measure_count=3, kpi_suitable_measure_count=3, hidden_measure_count=0, dimension_count=3, time_dimension_count=1, hierarchy_count=0, has_time=True),
    )
    rows = [
        {"NetAmountInEUR": 1000.0 + i * 100, "NetAmountInUSD": 1100.0, "BilledQuantity": 10.0 + i, "CalendarYearMonth": f"20260{(i % 4) + 1}", "SalesOrganization": f"10{i % 3}0", "MaterialGroup": f"MG{i % 3}", "BillingDocument": f"DOC_{i}"}
        for i in range(10)
    ]
    und = CDSDataUnderstandingEngine().analyze(model, rows, lineage_scope="actual_only")
    return model, und


def test_llm_chart_selection_trend_comparison_donut_table_and_rejections():
    model, und = _sample_model_and_understanding()
    captured_prompts = []

    llm_json = json.dumps({
        "charts": [
            # Valid time-series trend
            {"analytical_question": "How is net revenue trending monthly?", "businessTitle": "Monthly Net Revenue Trend", "reasoning": "Temporal trend analysis", "chart_type": "line", "measure": "NetAmountInEUR", "dimensions": ["CalendarYearMonth"], "aggregation": "SUM", "score": 96},
            # Valid category comparison
            {"analytical_question": "Which sales organizations drive revenue?", "businessTitle": "Revenue by Sales Organization", "reasoning": "Category ranking", "chart_type": "bar_column", "measure": "NetAmountInEUR", "dimensions": ["SalesOrganization"], "aggregation": "SUM", "score": 93},
            # Duplicate perspective (must be dropped)
            {"analytical_question": "Duplicate sales org revenue", "businessTitle": "Duplicate Org Revenue", "reasoning": "Dup", "chart_type": "bar_column", "measure": "NetAmountInEUR", "dimensions": ["SalesOrganization"], "aggregation": "SUM", "score": 90},
            # Valid part-to-whole donut
            {"analytical_question": "What is revenue share by material group?", "businessTitle": "Revenue Distribution by Material Group", "reasoning": "Part-to-whole <= 6 categories", "chart_type": "donut", "measure": "NetAmountInEUR", "dimensions": ["MaterialGroup"], "aggregation": "SUM", "score": 89},
            # Incompatible currencies EUR vs USD (must be rejected)
            {"analytical_question": "Compare EUR and USD", "businessTitle": "Bad Mixed Currency", "reasoning": "Mixed", "chart_type": "combination_column_line", "measure": "NetAmountInEUR", "secondary_measure": "NetAmountInUSD", "dimensions": ["SalesOrganization"], "aggregation": "SUM", "score": 88},
            # Unsupported chart type (must be rejected)
            {"analytical_question": "Unsupported 3D", "businessTitle": "Bad 3D Chart", "reasoning": "Unsupported", "chart_type": "unsupported_3d_cube", "measure": "NetAmountInEUR", "dimensions": ["MaterialGroup"], "aggregation": "SUM", "score": 87},
            # Valid table when detailed records are requested
            {"analytical_question": "Detailed billing documents", "businessTitle": "Billing Document Detail Table", "reasoning": "Row-level inspection", "chart_type": "table", "measure": "NetAmountInEUR", "dimensions": ["BillingDocument"], "aggregation": "SUM", "score": 84},
        ]
    })

    def spy_llm(sys_p, usr_p):
        captured_prompts.append(f"{sys_p}\n{usr_p}")
        return LLMGenerationResult(generated_text=llm_json, provider="gemini", model="gemini-2.5-flash", success=True, attempts=1)

    svc = ChartRecommendationService()
    fail_title_res = LLMGenerationResult(success=False, error_category="all_failed")
    with patch("agents.cds_multi_model.generate_recommendation_with_meta", side_effect=spy_llm), \
         patch("agents.business_naming.generate_recommendation_with_meta", return_value=fail_title_res):
        recs = svc.recommend(model, und, max_charts=6)

    # Strictly Gemini-only + strict table exclusion:
    # - Table candidate is rejected (table_excluded_from_analytical_charts).
    # - Only the 3 valid Gemini charts (line, bar_column, donut) are returned (NO deterministic fallback invention).
    assert len(recs) == 3
    types = [r.chart_type for r in recs]
    assert "line" in types
    assert "bar_column" in types
    assert "donut" in types
    assert "table" not in types
    rej_reasons = [r["reason"] for r in svc.last_rejection_diagnostics["rejected_reasons"]]
    assert "table_excluded_from_analytical_charts" in rej_reasons
    assert svc.last_rejection_diagnostics["supplemented_count"] == 0
    assert svc.last_rejection_diagnostics["message"] is not None
    assert all(r.selectionSource == "llm" for r in recs)
    assert all(r.visualizationDecision is not None and r.visualizationDecision.reasoning for r in recs)
    # Privacy check: no business values in prompt
    assert all("DOC_1" not in p and "1000.0" not in p for p in captured_prompts)


def test_llm_failure_invokes_no_deterministic_chart_invention():
    model, und = _sample_model_and_understanding()
    fail_res = LLMGenerationResult(success=False, error_category="all_failed")

    svc = ChartRecommendationService()
    with patch("agents.cds_multi_model.generate_recommendation_with_meta", return_value=fail_res):
        recs = svc.recommend(model, und, max_charts=5)

    assert recs == []
    assert svc.last_execution_traces[0].status == "fallback"
    assert svc.last_rejection_diagnostics["supplemented_count"] == 0
    assert svc.last_rejection_diagnostics["message"] is not None


def test_eur_plus_eur_combo_accepted_and_eur_plus_usd_rejected():
    rev_eur = ClassifiedField(
        technical_name="NetAmountInEUR", label="Net Revenue", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE,
        aggregation="SUM", unit="EUR", currency_field="TransactionCurrency", kpi_suitable=True,
    )
    cost_eur = ClassifiedField(
        technical_name="CostAmountInEUR", label="Cost Amount", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE,
        aggregation="SUM", unit="EUR", currency_field="TransactionCurrency", kpi_suitable=True,
    )
    rev_usd = ClassifiedField(
        technical_name="NetAmountInUSD", label="Net Revenue USD", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE,
        aggregation="SUM", unit="USD", currency_field="GlobalCurrency", kpi_suitable=True,
    )
    org = ClassifiedField(
        technical_name="SalesOrganization", label="Sales Organization", data_type="string",
        role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.ORGANIZATION,
    )
    model = ClassifiedModel(
        model_id="ZI_CURR_CHECK",
        space_id="SAP_100",
        display_name="Curr Check",
        source_type="s4hana_cds",
        entity_name="ZI_CURR_CHECK",
        fields=[rev_eur, cost_eur, rev_usd, org],
        measures=[rev_eur, cost_eur, rev_usd],
        dimensions=[org],
        time_dimensions=[],
        kpi_suitable_measures=[rev_eur, cost_eur, rev_usd],
        summary=ClassificationSummary(total_fields=4, measure_count=3, kpi_suitable_measure_count=3, hidden_measure_count=0, dimension_count=1, time_dimension_count=0, hierarchy_count=0, has_time=False),
    )
    rows = [{"NetAmountInEUR": 100.0, "CostAmountInEUR": 60.0, "NetAmountInUSD": 110.0, "SalesOrganization": "1000"}]
    und = CDSDataUnderstandingEngine().analyze(model, rows, lineage_scope="actual_only")
    payload = json.dumps({
        "charts": [
            {"businessTitle": "EUR vs EUR Combo", "chart_type": "combination_column_line", "measure": "NetAmountInEUR", "secondary_measure": "CostAmountInEUR", "dimensions": ["SalesOrganization"], "aggregation": "SUM"},
            {"businessTitle": "EUR vs USD Combo", "chart_type": "combination_column_line", "measure": "NetAmountInEUR", "secondary_measure": "NetAmountInUSD", "dimensions": ["SalesOrganization"], "aggregation": "SUM"},
        ]
    })
    svc = ChartRecommendationService()
    with patch("agents.cds_multi_model.generate_recommendation_with_meta", return_value=LLMGenerationResult(generated_text=payload, provider="gemini", model="gemini-3.5-flash-lite", success=True, attempts=1)):
        recs = svc.recommend(model, und, max_charts=5)

    assert len(recs) == 1
    assert recs[0].secondary_measure == "CostAmountInEUR"
    assert any("incompatible_currencies" in r["reason"] for r in svc.last_rejection_diagnostics["rejected_reasons"])

