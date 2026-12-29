"""Unit tests for the LLM Input Filter Recommendation Engine (agents/filter_recommender.py)."""

import json
import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from adapters.base import ExtractedModelMetadata, RawFieldMetadata
from agents.cds_understanding import CDSDataUnderstandingEngine
from agents.classifier import classify_model
from agents.filter_recommender import _collect_all_dimensions, recommend_input_filters
from clients.llm_client import LLMGenerationResult


def _build_sales_model():
    extracted = ExtractedModelMetadata(
        model_id="ZI_SPZ_SALESANALYSISFLAT",
        space_id="SAP_100",
        display_name="Sales Analysis Flat",
        source_type="s4hana_cds",
        is_sample=False,
        entity_name="ZI_SPZ_SALESANALYSISFLAT",
        fields=[
            RawFieldMetadata(technical_name="BillingDocumentDate", label="Billing Date", data_type="date", edm_type="Edm.DateTime", annotations={"Analytics.Dimension": True, "Common.IsCalendarDate": True}),
            RawFieldMetadata(technical_name="CalendarYear", label="Calendar Year", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True, "Common.IsCalendarYear": True}),
            RawFieldMetadata(technical_name="CalendarYearMonth", label="Year-Month", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True, "Common.IsCalendarYearMonth": True}),
            RawFieldMetadata(technical_name="SalesOrganization", label="Sales Organization", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="CustomerGroup", label="Customer Group", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="SoldToParty", label="Customer", data_type="string", edm_type="Edm.String", is_key=True, annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="Material", label="Material", data_type="string", edm_type="Edm.String", is_key=True, annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="MaterialDescription", label="Material Description", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="DistributionChannel", label="Distribution Channel", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="Division", label="Division", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="NetAmount", label="Net Amount", data_type="decimal", edm_type="Edm.Decimal", aggregatable=True, annotations={"Analytics.Measure": True, "Aggregation.default": "SUM"}),
        ],
    )
    classified = classify_model(extracted)
    rows = [
        {
            "BillingDocumentDate": f"2026-0{(i % 9) + 1}-15",
            "CalendarYear": "2026",
            "CalendarYearMonth": f"20260{(i % 9) + 1}",
            "SalesOrganization": f"10{i % 4}0",
            "CustomerGroup": f"CG{i % 3}",
            "SoldToParty": f"CUST_{i:04d}",
            "Material": f"MAT_{i:04d}",
            "MaterialDescription": f"Pump {i}",
            "DistributionChannel": f"{(i % 2) + 1}0",
            "Division": f"0{i % 3}",
            "NetAmount": 1000.0 + i * 50,
        }
        for i in range(20)
    ]
    understanding = CDSDataUnderstandingEngine().analyze(classified, rows, lineage_scope="actual_only")
    return classified, understanding


def test_collect_all_dimensions_works_without_hierarchies_attr():
    classified, _ = _build_sales_model()
    assert not hasattr(classified, "hierarchies")
    dims = _collect_all_dimensions(classified)
    names = {d.technical_name for d in dims}
    assert "SalesOrganization" in names
    assert "BillingDocumentDate" in names
    assert "SoldToParty" in names


def test_recommend_input_filters_rejects_fake_fields_and_deduplicates_overlaps():
    classified, understanding = _build_sales_model()
    mock_llm = json.dumps({
        "filters": [
            {"technicalFieldName": "NonExistentField", "displayLabel": "Fake", "controlType": "multi_select_dropdown", "score": 99},
            {"technicalFieldName": "CalendarYear", "displayLabel": "Year", "controlType": "year_selector", "score": 95},
            {"technicalFieldName": "BillingDocumentDate", "displayLabel": "Derived Year", "controlType": "year_selector", "derivedFromDateField": "BillingDocumentDate", "derivedGranularity": "year", "score": 91},
            {"technicalFieldName": "CalendarYearMonth", "displayLabel": "Year Month", "controlType": "month_selector", "score": 89},
            {"technicalFieldName": "SalesOrganization", "displayLabel": "Sales Organization", "controlType": "multi_select_dropdown", "score": 90},
            {"technicalFieldName": "SoldToParty", "displayLabel": "Customer", "controlType": "multi_select_dropdown", "score": 86},
            {"technicalFieldName": "Material", "displayLabel": "Material", "controlType": "multi_select_dropdown", "score": 85},
            {"technicalFieldName": "MaterialDescription", "displayLabel": "Material Description", "controlType": "multi_select_dropdown", "score": 80},
            {"technicalFieldName": "CustomerGroup", "displayLabel": "Customer Group", "controlType": "multi_select_dropdown", "score": 84},
            {"technicalFieldName": "Division", "displayLabel": "Division", "controlType": "multi_select_dropdown", "score": 82},
        ]
    })

    mock_res = LLMGenerationResult(
        generated_text=mock_llm,
        provider="gemini",
        model="gemini-2.5-flash",
        success=True,
        attempts=1,
        fallback_used=False,
    )
    with patch("agents.filter_recommender.generate_recommendation_with_meta", return_value=mock_res):
        resp = recommend_input_filters(classified, understanding, max_filters=6)

    assert resp.generation_source == "gemini"
    assert len(resp.filters) <= 6
    techs = [f.technicalFieldName for f in resp.filters]
    assert "NonExistentField" not in techs
    assert "MaterialDescription" not in techs
    # High-cardinality SoldToParty should be upgraded to searchable_lazy_select
    cust_flt = next(f for f in resp.filters if f.technicalFieldName == "SoldToParty")
    assert cust_flt.controlType == "searchable_lazy_select"
    assert resp.validation.rejected_count >= 2
