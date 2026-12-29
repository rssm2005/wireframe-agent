"""Unit tests for MultiDashboardGenerator and SAC Blueprint generation."""

import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from adapters.base import ExtractedModelMetadata, RawFieldMetadata
from agents.cds_multi_model import (
    ChartRecommendationService,
    MultiDashboardGenerator,
    UserDashboardConfig,
    UserDashboardWidgetConfig,
)
from agents.cds_understanding import CDSDataUnderstandingEngine
from agents.classifier import classify_model
from agents.kpi_recommender import recommend_kpis
from clients.llm_client import LLMGenerationResult


def test_multi_dashboard_generator_builds_sac_blueprint_with_filters_and_spans():
    extracted = ExtractedModelMetadata(
        model_id="ZI_SPZ_SALESANALYSISFLAT",
        space_id="SAP_100",
        display_name="Sales Analysis Flat",
        source_type="s4hana_cds",
        is_sample=False,
        entity_name="ZI_SPZ_SALESANALYSISFLAT",
        fields=[
            RawFieldMetadata(technical_name="CalendarYearMonth", label="Year-Month", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True, "Common.IsCalendarYearMonth": True}),
            RawFieldMetadata(technical_name="SalesOrganization", label="Sales Organization", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="DistributionChannel", label="Distribution Channel", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="CustomerGroup", label="Customer Group", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="NetAmount", label="Net Amount", data_type="decimal", edm_type="Edm.Decimal", aggregatable=True, annotations={"Analytics.Measure": True, "Aggregation.default": "SUM"}),
        ],
    )
    classified = classify_model(extracted)
    rows = [
        {"CalendarYearMonth": "202601", "SalesOrganization": "1010", "DistributionChannel": "10", "CustomerGroup": "CG1", "NetAmount": 5000.0},
        {"CalendarYearMonth": "202602", "SalesOrganization": "1710", "DistributionChannel": "20", "CustomerGroup": "CG2", "NetAmount": 7000.0},
    ]
    understanding = CDSDataUnderstandingEngine().analyze(classified, rows, lineage_scope="actual_only")

    fb_res = LLMGenerationResult(success=False, error_category="all_failed")
    with patch("agents.kpi_recommender.generate_recommendation_with_meta", return_value=fb_res), \
         patch("agents.cds_multi_model.generate_recommendation_with_meta", return_value=fb_res), \
         patch("agents.business_naming.generate_recommendation_with_meta", return_value=fb_res):
        kpi_resp = recommend_kpis(classified, target_min=1, target_max=2)
        chart_recs = ChartRecommendationService().recommend(classified, understanding, max_charts=4)

    widgets = [
        UserDashboardWidgetConfig(
            widget_id="kpi_1",
            kind="kpi",
            source_model_id=classified.model_id,
            size="kpi",
            kpi=kpi_resp.kpis[0].model_dump(),
        ),
        *[
            UserDashboardWidgetConfig(
                widget_id=f"ch_{i}",
                kind="chart",
                source_model_id=classified.model_id,
                size="half" if c.col_span == 6 else "third",
                chart=c.model_dump(),
            )
            for i, c in enumerate(chart_recs)
        ],
    ]
    accepted_flt = [{"filter_id": "flt_1", "technicalFieldName": "SalesOrganization", "displayLabel": "Sales Organization"}]
    dash_cfg = UserDashboardConfig(
        dashboard_id="dash_sales",
        name="Sales Analysis Flat Dashboard",
        layout_mode="per_model",
        widgets=widgets,
        accepted_filters=accepted_flt,
    )

    generated = MultiDashboardGenerator().generate_dashboards(
        [dash_cfg],
        {classified.model_id: classified},
        accepted_relationships=[],
    )
    assert len(generated) == 1
    bp = generated[0]["blueprint"]
    assert bp["dashboard"]["globalFilters"] == accepted_flt
    assert len(bp["widgets"]) == len(widgets)
    assert bp["sacCompatibilitySummary"]["unsupportedCount"] == 0
