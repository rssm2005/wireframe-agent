"""
Semantic-Accuracy Audit Tests for ZI_SPZ_SALESANALYSISFLAT Blueprints:
- EUR vs Document/Transaction currency ratios
- Multi-currency monetary averages
- Unknown currency references
- Incorrect / unverified aggregation decisions
- Numeric organizational/geo attributes never classified as measures
- KPI & executionContract aggregation mismatch
- Quality-score penalties & readiness downgrade on critical semantic errors
"""

from adapters.base import ExtractedModelMetadata, RawFieldMetadata
from agents.blueprint_schema import BlueprintReadinessLevel
from agents.blueprint_validator import score_blueprint_quality, validate_sac_blueprint
from agents.calculated_measures import FormulaEngine
from agents.classifier import (
    Additivity,
    ClassificationSummary,
    ClassifiedField,
    ClassifiedModel,
    ClassifiedRole,
    DimensionCategory,
    classify_model,
)


def _sales_model_for_audit() -> ClassifiedModel:
    fields = [
        ClassifiedField(technical_name="GrossMarginInEUR", label="Gross Margin", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.UNDETERMINED, aggregation=None, unit="EUR", kpi_suitable=True),
        ClassifiedField(technical_name="ReturnsAmountInEUR", label="Returns Amount", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE, aggregation="SUM", unit="EUR", kpi_suitable=True),
        ClassifiedField(technical_name="NetAmountDocCrcy", label="Net Amount Doc Crcy", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE, aggregation="SUM", currency_field="TransactionCurrency", kpi_suitable=True),
        ClassifiedField(technical_name="OpaqueAmount", label="Opaque Amount", data_type="decimal", role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE, aggregation="SUM"),
        ClassifiedField(technical_name="BillingDocument", label="Billing Document", data_type="string", role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.DOCUMENT, is_key=True),
    ]
    return ClassifiedModel(
        model_id="ZI_SPZ_SALESANALYSISFLAT",
        space_id="SAP_100",
        display_name="Sales Analysis Flat",
        source_type="s4hana_cds",
        entity_name="ZI_SPZ_SALESANALYSISFLAT",
        fields=fields,
        measures=fields[:4],
        dimensions=[fields[4]],
        time_dimensions=[],
        kpi_suitable_measures=fields[:3],
        summary=ClassificationSummary(total_fields=5, measure_count=4, kpi_suitable_measure_count=3, hidden_measure_count=0, dimension_count=1, time_dimension_count=0, hierarchy_count=0),
    )


def test_eur_vs_doc_currency_ratio_and_multi_currency_average():
    model = _sales_model_for_audit()

    gm_ratio = FormulaEngine.validate_measure_compatibility("(SUM(GrossMarginInEUR) / SUM(NetAmountDocCrcy)) * 100", model)
    assert gm_ratio["validationStatus"] == "invalid"
    assert any("Incompatible currency" in e for e in gm_ratio["validationErrors"])

    ret_ratio = FormulaEngine.validate_measure_compatibility("(SUM(ReturnsAmountInEUR) / SUM(NetAmountDocCrcy)) * 100", model)
    assert ret_ratio["validationStatus"] == "invalid"

    avg_tx = FormulaEngine.validate_measure_compatibility("SUM(NetAmountDocCrcy) / COUNT_DISTINCT(BillingDocument)", model)
    assert avg_tx["validationStatus"] == "warning"
    assert any("variable currency" in w.lower() for w in avg_tx["validationWarnings"])

    unk_curr = FormulaEngine.validate_measure_compatibility("SUM(OpaqueAmount)", model)
    assert unk_curr["validationStatus"] == "unverified"


def test_numeric_organizational_and_geo_attributes_classified_as_dimensions():
    extracted = ExtractedModelMetadata(
        model_id="ZI_SPZ_SALESANALYSISFLAT",
        space_id="SAP_100",
        display_name="Sales Analysis Flat",
        source_type="s4hana_cds",
        is_sample=False,
        entity_name="ZI_SPZ_SALESANALYSISFLAT",
        fields=[
            RawFieldMetadata(technical_name="SalesOrganization", label="Sales Organization", data_type="decimal", edm_type="Edm.Decimal"),
            RawFieldMetadata(technical_name="SalesOffice", label="Sales Office", data_type="decimal", edm_type="Edm.Decimal"),
            RawFieldMetadata(technical_name="SalesEmployee", label="Sales Employee", data_type="decimal", edm_type="Edm.Decimal"),
            RawFieldMetadata(technical_name="Country", label="Country", data_type="decimal", edm_type="Edm.Decimal"),
            RawFieldMetadata(technical_name="NetAmountInEUR", label="Net Amount", data_type="decimal", edm_type="Edm.Decimal", aggregatable=True, aggregation="SUM", unit="EUR"),
        ],
    )
    classified = classify_model(extracted)
    dim_names = {d.technical_name for d in classified.dimensions}
    meas_names = {m.technical_name for m in classified.measures}
    assert {"SalesOrganization", "SalesOffice", "SalesEmployee", "Country"}.issubset(dim_names)
    assert meas_names == {"NetAmountInEUR"}


def test_kpi_execution_contract_mismatch_unverified_agg_and_readiness_downgrade():
    model = _sales_model_for_audit()
    bp = {
        "blueprintVersion": "2.0.0",
        "dashboard": {
            "dashboardId": "bp_audit",
            "dashboardName": "Audit Test",
            "sourceTechnicalName": model.model_id,
            "createdAt": "2026-12-28T00:00:00Z",
            "canvasWidth": 1440,
            "canvasHeight": 900,
            "pageNavigation": [{"pageId": "exec", "title": "Executive"}],
            "globalFilters": [],
        },
        "dataModel": {
            "sourceModels": [model.model_id],
            "fieldRegistry": {
                "GrossMarginInEUR": {
                    "technicalFieldName": "GrossMarginInEUR",
                    "role": "measure",
                    "aggregationBehavior": "unknown",
                    "validationStatus": "unverified",
                },
                "SalesOrganization": {
                    "technicalFieldName": "SalesOrganization",
                    "role": "measure",
                    "aggregationBehavior": "SUM",
                    "validationStatus": "valid",
                },
            },
        },
        "widgets": [
            {
                "widgetId": "kpi_gm",
                "widgetType": "KPI",
                "dashboardPage": "Executive",
                "position": {"x": 16, "y": 148, "width": 300, "height": 90},
                "dataBinding": {"cdsTechnicalName": model.model_id, "primaryMeasure": "GrossMarginInEUR", "aggregationMethod": "AVG"},
                "chartConfig": {"sacWidgetId": "numeric_point"},
                "executionContract": {"action": "create_numeric_point", "aggregation": "SUM", "automationStatus": "unverified"},
            }
        ],
    }

    val = validate_sac_blueprint(bp, {model.model_id: model})
    err_codes = {e.code for e in val.errors}
    unv_codes = {u.code for u in val.unverified}
    assert "IDENTIFIER_AS_MEASURE" in err_codes
    assert "EXECUTION_CONTRACT_AGGREGATION_MISMATCH" in err_codes
    assert "UNVERIFIED_KPI_AGGREGATION" in unv_codes
    assert "UNVERIFIED_FIELD_SEMANTICS" in unv_codes
    assert val.readinessLevel == BlueprintReadinessLevel.DRAFT

    q = score_blueprint_quality(bp, val)
    assert q.overallScore <= 65.0
    assert q.categoryScores["businessSemanticCorrectness"] < 20.0
    assert q.categoryScores["kpiCorrectness"] < 15.0
