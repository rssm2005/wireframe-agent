"""Unit tests for data privacy masking and zero-row LLM isolation."""

import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from adapters.base import ExtractedModelMetadata, RawFieldMetadata
from agents.cds_data_service import CDSDataPreviewService, LlmDataSharingPolicy, SyntheticBusinessDataGenerator
from agents.cds_multi_model import ChartRecommendationService
from agents.cds_understanding import CDSDataUnderstandingEngine
from agents.classifier import classify_model
from agents.filter_recommender import recommend_input_filters
from agents.kpi_recommender import recommend_kpis
from clients.llm_client import LLMGenerationResult


def _build_classified_and_rows():
    extracted = ExtractedModelMetadata(
        model_id="ZI_PRIVACY_TEST",
        space_id="SAP_100",
        display_name="Privacy Test View",
        source_type="s4hana_cds",
        is_sample=False,
        entity_name="ZI_PRIVACY_TEST",
        fields=[
            RawFieldMetadata(technical_name="SalesOrganization", label="Sales Organization", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="SoldToParty", label="Customer", data_type="string", edm_type="Edm.String", semantic_object="Customer", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="BillingDocument", label="Billing Document", data_type="string", edm_type="Edm.String", is_key=True, annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="CustomerEmail", label="Customer Email", data_type="string", edm_type="Edm.String", annotations={"Analytics.Dimension": True}),
            RawFieldMetadata(technical_name="NetAmount", label="Net Amount", data_type="decimal", edm_type="Edm.Decimal", aggregatable=True, annotations={"Analytics.Measure": True, "Aggregation.default": "SUM"}),
        ],
    )
    classified = classify_model(extracted)
    actual_rows = [
        {
            "SalesOrganization": "1010",
            "SoldToParty": "SECRET_CUST_9991",
            "BillingDocument": "9000008812",
            "CustomerEmail": "vip@secret-corp.example",
            "NetAmount": 12345.67,
            "__lineage": "actual",
        },
        {
            "SalesOrganization": "1710",
            "SoldToParty": "SECRET_CUST_9992",
            "BillingDocument": "9000008813",
            "CustomerEmail": "ceo@secret-corp.example",
            "NetAmount": 54321.00,
            "__lineage": "actual",
        },
    ]
    return classified, actual_rows


def test_privacy_policy_masks_ids_excludes_sensitive_and_exposes_zero_rows():
    classified, actual_rows = _build_classified_and_rows()
    svc = CDSDataPreviewService()
    report = svc.apply_privacy_policy(actual_rows, classified, LlmDataSharingPolicy())

    assert "CustomerEmail" in report["excluded_fields"]
    assert "SoldToParty" in report["masked_fields"]
    assert "BillingDocument" in report["masked_fields"]
    assert report["llm_rows_exposed"] == 0
    assert report["sanitized_rows_preview"] == []


def test_synthetic_generator_tags_lineage_without_overwriting_actuals():
    classified, actual_rows = _build_classified_and_rows()
    synth = SyntheticBusinessDataGenerator().generate_from_actual(actual_rows, classified, count=10, seed=42)
    assert len(synth) == 10
    assert all(r["__lineage"] == "synthetic" for r in synth)
    assert all(r["__lineage"] == "actual" for r in actual_rows)


def test_llm_prompts_never_contain_actual_business_records():
    classified, actual_rows = _build_classified_and_rows()
    understanding = CDSDataUnderstandingEngine().analyze(classified, actual_rows, lineage_scope="actual_only")
    captured_prompts = []

    def spy_llm(sys_p, usr_p):
        captured_prompts.append(f"{sys_p}\n{usr_p}")
        return LLMGenerationResult(success=False, error_category="all_failed")

    with patch("agents.kpi_recommender.generate_recommendation_with_meta", side_effect=spy_llm), \
         patch("agents.cds_multi_model.generate_recommendation_with_meta", side_effect=spy_llm), \
         patch("agents.filter_recommender.generate_recommendation_with_meta", side_effect=spy_llm), \
         patch("agents.business_naming.generate_recommendation_with_meta", side_effect=spy_llm):
        kpi_resp = recommend_kpis(classified)
        ChartRecommendationService().recommend(classified, understanding, max_charts=5)
        flt_resp = recommend_input_filters(classified, understanding, max_filters=6)

    assert kpi_resp.llm_isolation.data_rows_sent_to_llm == 0
    assert kpi_resp.llm_isolation.prompt_contains_sample_records is False
    assert flt_resp.llm_isolation.data_rows_sent_to_llm == 0
    assert flt_resp.llm_isolation.prompt_contains_sample_records is False

    for prompt in captured_prompts:
        assert "SECRET_CUST_9991" not in prompt
        assert "vip@secret-corp.example" not in prompt
        assert "9000008812" not in prompt
        assert "12345.67" not in prompt
