"""Unit tests for the metadata-driven field classification engine (agents/classifier.py)."""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from adapters.base import ExtractedModelMetadata, RawFieldMetadata
from agents.classifier import Additivity, ClassifiedRole, DimensionCategory, classify_model


def _sample_extracted_model() -> ExtractedModelMetadata:
    return ExtractedModelMetadata(
        model_id="ZI_SPZ_SALESANALYSISFLAT",
        space_id="SAP_100",
        display_name="Sales Analysis Flat",
        description="Sales Analysis Flat",
        source_type="s4hana_cds",
        is_sample=False,
        entity_name="ZI_SPZ_SALESANALYSISFLAT",
        odata_version="ADT",
        fields=[
            RawFieldMetadata(
                technical_name="SalesOrganization",
                label="Sales Organization",
                data_type="string",
                edm_type="Edm.String",
                is_key=True,
                semantic_object="SalesOrganization",
                annotations={"Analytics.Dimension": True, "Common.Label": "Sales Organization"},
                position=0,
            ),
            RawFieldMetadata(
                technical_name="BillingDocumentDate",
                label="Billing Date",
                data_type="date",
                edm_type="Edm.DateTime",
                annotations={"Analytics.Dimension": True, "Common.IsCalendarDate": True},
                position=1,
            ),
            RawFieldMetadata(
                technical_name="SoldToParty",
                label="Customer",
                data_type="string",
                edm_type="Edm.String",
                semantic_object="Customer",
                annotations={"Analytics.Dimension": True, "Common.Label": "Customer"},
                position=2,
            ),
            RawFieldMetadata(
                technical_name="TransactionCurrency",
                label="Currency",
                data_type="string",
                edm_type="Edm.String",
                annotations={"Common.IsCurrency": True, "sap:semantics": "currency-code"},
                position=3,
            ),
            RawFieldMetadata(
                technical_name="NetAmount",
                label="Net Amount",
                data_type="decimal",
                edm_type="Edm.Decimal",
                aggregatable=True,
                aggregation="SUM",
                currency_field="TransactionCurrency",
                annotations={"Analytics.Measure": True, "Aggregation.default": "SUM"},
                position=4,
            ),
            RawFieldMetadata(
                technical_name="GrossMarginPercentage",
                label="Gross Margin %",
                data_type="decimal",
                edm_type="Edm.Decimal",
                aggregatable=True,
                aggregation="AVG",
                unit="%",
                annotations={"Analytics.Measure": True, "Aggregation.default": "AVG"},
                position=5,
            ),
        ],
    )


def test_classify_model_roles_additivity_and_categories():
    classified = classify_model(_sample_extracted_model())
    by_name = {f.technical_name: f for f in classified.fields}

    assert by_name["SalesOrganization"].role == ClassifiedRole.DIMENSION
    assert by_name["SalesOrganization"].dimension_category == DimensionCategory.ORGANIZATION

    assert by_name["BillingDocumentDate"].role == ClassifiedRole.TIME
    assert by_name["BillingDocumentDate"].dimension_category == DimensionCategory.TIME

    assert by_name["SoldToParty"].role == ClassifiedRole.DIMENSION
    assert by_name["SoldToParty"].dimension_category == DimensionCategory.PARTNER

    assert by_name["NetAmount"].role == ClassifiedRole.MEASURE
    assert by_name["NetAmount"].additivity == Additivity.ADDITIVE
    assert by_name["NetAmount"].semantic_type == "currency"
    assert by_name["NetAmount"].kpi_suitable is True

    assert by_name["GrossMarginPercentage"].role == ClassifiedRole.MEASURE
    assert by_name["GrossMarginPercentage"].additivity == Additivity.NON_ADDITIVE
    assert by_name["GrossMarginPercentage"].semantic_type == "ratio"

    assert classified.summary.measure_count >= 2
    assert classified.summary.time_dimension_count >= 1
