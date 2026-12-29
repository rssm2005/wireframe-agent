"""Integration tests for FastAPI CDS endpoints using mocked SAP ADT and LLM layers."""

import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from adapters.base import ExtractedModelMetadata, RawFieldMetadata
from adapters.s4hana_cds_adapter import CDSExtractedPackage
from app.adt_client import SAPADTError
from clients.llm_client import LLMGenerationResult
from main import app

client = TestClient(app)


def _mock_package():
    meta = ExtractedModelMetadata(
        model_id="ZI_SPZ_SALESANALYSISFLAT",
        space_id="SAP_100",
        display_name="Sales Analysis Flat",
        description="Sales Analysis Flat",
        source_type="s4hana_cds",
        is_sample=False,
        entity_name="ZI_SPZ_SALESANALYSISFLAT",
        fields=[
            RawFieldMetadata(technical_name="CalendarYearMonth", label="Year-Month", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True, "Common.IsCalendarYearMonth": True}),
            RawFieldMetadata(technical_name="SalesOrganization", label="Sales Organization", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="DistributionChannel", label="Distribution Channel", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="NetAmount", label="Net Amount", data_type="decimal", edm_type="Edm.Decimal", aggregatable=True, annotations={"Analytics.Measure": True, "Aggregation.default": "SUM"}),
        ],
    )
    return CDSExtractedPackage(
        metadata=meta,
        cds_technical_name="ZI_SPZ_SALESANALYSISFLAT",
        business_area="Sales",
        connection_mode="live_s4hana_adt",
        ddl_source_available=True,
    )


def test_health_endpoint():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert "status" in resp.json()


def test_analyze_model_returns_kpis_charts_filters_and_lineage():
    pkg = _mock_package()
    preloaded = [
        {"CalendarYearMonth": "202601", "SalesOrganization": "1010", "DistributionChannel": "10", "NetAmount": "1200.50"},
        {"CalendarYearMonth": "202602", "SalesOrganization": "1710", "DistributionChannel": "20", "NetAmount": "2400.00"},
    ]
    fb_res = LLMGenerationResult(success=False, error_category="all_failed")
    chart_res = LLMGenerationResult(
        generated_text=json.dumps({
            "charts": [{
                "chart_id": "c1",
                "analytical_question": "How does Net Amount vary by Year-Month?",
                "businessTitle": "Net Amount Trend by Month",
                "businessDescription": "Monthly trend of net revenue.",
                "chart_type": "line",
                "measure": "NetAmount",
                "dimensions": ["CalendarYearMonth"],
                "aggregation": "SUM",
                "story_layer": "primary",
                "score": 95,
            }]
        }),
        provider="gemini",
        model="gemini-2.5-flash",
        success=True,
        attempts=1,
    )
    with patch("main.cds_extractor.extract_package_live", new=AsyncMock(return_value=pkg)), \
         patch("agents.kpi_recommender.generate_recommendation_with_meta", return_value=fb_res), \
         patch("agents.cds_multi_model.generate_recommendation_with_meta", return_value=chart_res), \
         patch("agents.business_naming.generate_recommendation_with_meta", return_value=fb_res), \
         patch("agents.filter_recommender.generate_recommendation_with_meta", return_value=fb_res):
        resp = client.post("/api/v1/cds/analyze-model", json={
            "model_id": "ZI_SPZ_SALESANALYSISFLAT",
            "actual_limit": 20,
            "synthetic_count": 50,
            "preloaded_actual_rows": preloaded,
        })

    assert resp.status_code == 200
    body = resp.json()
    assert body["model_id"] == "ZI_SPZ_SALESANALYSISFLAT"
    assert len(body["actual_rows"]) == 2
    assert len(body["synthetic_rows"]) == 50
    assert len(body["exploratory_rows"]) == 52
    assert len(body["scored_kpis"]) >= 1
    assert len(body["recommended_charts"]) >= 1
    assert len(body["recommended_filters"]) >= 1
    assert body["filter_status"] == "ok"


def test_analyze_model_gracefully_handles_filter_error_without_crashing():
    pkg = _mock_package()
    preloaded = [
        {"CalendarYearMonth": "202601", "SalesOrganization": "1010", "DistributionChannel": "10", "NetAmount": "1200.50"},
    ]
    fb_res = LLMGenerationResult(success=False, error_category="all_failed")
    chart_res = LLMGenerationResult(
        generated_text=json.dumps({
            "charts": [{
                "chart_id": "c1",
                "analytical_question": "How does Net Amount vary by Year-Month?",
                "businessTitle": "Net Amount Trend by Month",
                "businessDescription": "Monthly trend of net revenue.",
                "chart_type": "line",
                "measure": "NetAmount",
                "dimensions": ["CalendarYearMonth"],
                "aggregation": "SUM",
                "story_layer": "primary",
                "score": 95,
            }]
        }),
        provider="gemini",
        model="gemini-2.5-flash",
        success=True,
        attempts=1,
    )
    with patch("main.cds_extractor.extract_package_live", new=AsyncMock(return_value=pkg)), \
         patch("agents.kpi_recommender.generate_recommendation_with_meta", return_value=fb_res), \
         patch("agents.cds_multi_model.generate_recommendation_with_meta", return_value=chart_res), \
         patch("agents.business_naming.generate_recommendation_with_meta", return_value=fb_res), \
         patch("main.recommend_input_filters", side_effect=RuntimeError("Simulated filter failure")):
        resp = client.post("/api/v1/cds/analyze-model", json={
            "model_id": "ZI_SPZ_SALESANALYSISFLAT",
            "preloaded_actual_rows": preloaded,
        })

    assert resp.status_code == 200
    body = resp.json()
    assert body["filter_status"] == "error"
    assert "Simulated filter failure" in body["filter_error"]
    assert len(body["scored_kpis"]) >= 1
    assert len(body["recommended_charts"]) >= 1


def test_filter_data_returns_explicit_unavailable_status_when_adt_fails():
    pkg = _mock_package()
    with patch("main.cds_extractor.extract_package_live", new=AsyncMock(return_value=pkg)), \
         patch("main.sap_adt_client.fetch_filtered_data_preview", new=AsyncMock(side_effect=SAPADTError(503, "SAP offline"))):
        resp = client.post("/api/v1/cds/filter-data", json={
            "model_id": "ZI_SPZ_SALESANALYSISFLAT",
            "filters": [{"technicalFieldName": "SalesOrganization", "value": ["1010"]}],
        })

    assert resp.status_code == 200
    body = resp.json()
    assert body["sap_filtered"] is False
    assert body["data_scope"] == "sap_adt_unavailable"
    assert body["is_simulated"] is False
    assert body["rows"] == []
