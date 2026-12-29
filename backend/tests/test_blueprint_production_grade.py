"""
Production-Grade Blueprint Validation, Execution Contracts & Quality Scoring Tests.
Covers all 18 scenarios in Section 13 without requiring a live SAP system.
"""

from agents.blueprint_schema import (
    BlueprintReadinessLevel,
    SACBlueprint,
    build_field_registry_from_models,
)
from agents.blueprint_validator import (
    normalize_global_filters,
    score_blueprint_quality,
    validate_sac_blueprint,
)
from agents.calculated_measures import FormulaEngine
from agents.cds_multi_model import MultiDashboardGenerator, UserDashboardConfig, UserDashboardWidgetConfig
from agents.classifier import (
    Additivity,
    ClassificationSummary,
    ClassifiedField,
    ClassifiedModel,
    ClassifiedRole,
    DimensionCategory,
)
from agents.kpi_recommender import KpiRecommendation
from agents.sac_blueprint_generator import SACBlueprintGenerator
from agents.wireframe_builder import DashboardFilterSpec, WireframeResponse, WireframeValidationReport


def _sample_model() -> ClassifiedModel:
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
    margin_ratio = ClassifiedField(
        technical_name="MarginPct", label="Margin %", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="ratio", additivity=Additivity.NON_ADDITIVE,
        aggregation="AVG", unit="%", kpi_suitable=True,
    )
    qty_ea = ClassifiedField(
        technical_name="BilledQuantity", label="Billed Quantity", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="quantity", additivity=Additivity.ADDITIVE,
        aggregation="SUM", unit="EA", unit_field="SalesUnit", kpi_suitable=True,
    )
    weight_kg = ClassifiedField(
        technical_name="NetWeight", label="Net Weight", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="quantity", additivity=Additivity.ADDITIVE,
        aggregation="SUM", unit="KG", unit_field="WeightUnit",
    )
    unknown_amt = ClassifiedField(
        technical_name="OpaqueAmountInEUR", label="Opaque Amount", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="numeric", additivity=Additivity.ADDITIVE,
        aggregation="SUM",
    )
    org = ClassifiedField(
        technical_name="SalesOrganization", label="Sales Organization", data_type="string",
        role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.ORGANIZATION, is_key=True,
    )
    fields = [rev_eur, rev_usd, margin_ratio, qty_ea, weight_kg, unknown_amt, org]
    return ClassifiedModel(
        model_id="ZI_PROD_BP_TEST",
        space_id="SAP_100",
        display_name="Production Blueprint Test",
        source_type="s4hana_cds",
        entity_name="ZI_PROD_BP_TEST",
        fields=fields,
        measures=fields[:6],
        dimensions=[org],
        time_dimensions=[],
        kpi_suitable_measures=[rev_eur, rev_usd, margin_ratio, qty_ea],
        summary=ClassificationSummary(total_fields=7, measure_count=6, kpi_suitable_measure_count=4, hidden_measure_count=0, dimension_count=1, time_dimension_count=0, hierarchy_count=0),
    )


def test_currency_unit_formula_and_div_zero_guards():
    model = _sample_model()
    assert FormulaEngine.validate_measure_compatibility("SUM(NetAmountInEUR) + SUM(NetAmountInUSD)", model)["validationStatus"] == "invalid"
    assert FormulaEngine.validate_measure_compatibility("SUM(BilledQuantity) + SUM(NetWeight)", model)["validationStatus"] == "invalid"
    assert FormulaEngine.validate_measure_compatibility("SUM(MissingField) / SUM(NetAmountInEUR)", model)["validationStatus"] == "invalid"

    div0 = FormulaEngine.evaluate_formula([{"NetAmountInEUR": 0.0, "BilledQuantity": 5.0}], "BilledQuantity", "FORMULA", "SUM(BilledQuantity) / SUM(NetAmountInEUR)")
    assert div0.status == "division_by_zero"
    assert div0.value is None

    # Missing metadata: OpaqueAmountInEUR has no currency_field/unit -> must not guess EUR
    reg = build_field_registry_from_models([model])
    assert reg.fieldRegistry["OpaqueAmountInEUR"].currencyReference is None


def test_validation_catches_overlap_duplicate_ids_agg_filters_contracts_and_unsupported():
    model = _sample_model()
    bad_bp = {
        "blueprintVersion": "2.0.0",
        "dashboard": {
            "dashboardId": "bp_bad",
            "dashboardName": "Bad Blueprint",
            "canvasWidth": 1440,
            "canvasHeight": 900,
            "pageNavigation": [{"pageId": "exec", "title": "Executive"}],
            "globalFilters": [
                {"technicalFieldName": "FakeDim", "cardinality": 15, "cardinalityConfidence": "exact"},
            ],
        },
        "dataModel": build_field_registry_from_models([model]).model_dump(),
        "widgets": [
            {
                "widgetId": "dup_1",
                "widgetType": "KPI",
                "dashboardPage": "Executive",
                "position": {"x": 0, "y": 0, "width": 300, "height": 100},
                "dataBinding": {"cdsTechnicalName": model.model_id, "primaryMeasure": "MarginPct", "aggregationMethod": "SUM"},
                "chartConfig": {"sacWidgetId": "numeric_point"},
            },
            {
                "widgetId": "dup_1",
                "widgetType": "Chart",
                "dashboardPage": "Executive",
                "position": {"x": 100, "y": 50, "width": 300, "height": 200},
                "dataBinding": {"cdsTechnicalName": model.model_id, "primaryMeasure": "UnknownMeas", "selectedDimensions": ["UnknownDim"], "aggregationMethod": "SUM"},
                "chartConfig": {"sacWidgetId": "unsupported_radar_3d"},
            },
        ],
    }

    res = validate_sac_blueprint(bad_bp, {model.model_id: model})
    codes = {e.code for e in res.errors}
    warn_codes = {w.code for w in res.warnings}
    assert res.valid is False
    assert res.readinessLevel == BlueprintReadinessLevel.DRAFT
    assert "DUPLICATE_WIDGET_ID" in codes
    assert "WIDGET_OVERLAP" in codes
    assert "NON_ADDITIVE_SUM" in codes
    assert "UNKNOWN_MEASURE" in codes
    assert "UNKNOWN_DIMENSION" in codes
    assert "UNSUPPORTED_SAC_WIDGET" in codes
    assert "MISSING_EXECUTION_CONTRACT" in codes
    assert "INVALID_FILTER_FIELD" in codes
    assert "PREVIEW_CARDINALITY_ASSUMPTION" in warn_codes

    q = score_blueprint_quality(bad_bp, res)
    assert q.overallScore < 50.0


def test_normalize_filters_unknown_cardinality_and_lazy_key_control():
    model = _sample_model()
    norm = normalize_global_filters(
        [{"filter_id": "f1", "technicalFieldName": "SalesOrganization", "displayLabel": "Sales Org", "cardinality": 20}],
        model.model_id,
        {model.model_id: model},
    )
    assert norm[0]["cardinality"] == "unknown"
    assert norm[0]["cardinalityConfidence"] == "unknown"
    assert norm[0]["controlType"] == "searchable_lazy_select"


def test_both_generation_paths_emit_contracts_validation_and_unverified_readiness():
    model = _sample_model()
    kpi = KpiRecommendation(
        kpi_id="kpi_rev", kpi_name="Total Net Revenue", source_measure="NetAmountInEUR",
        source_measures=["NetAmountInEUR"], business_explanation="Net revenue",
        aggregation="SUM", additivity="additive", unit="EUR", currency_field="TransactionCurrency",
        format_hint="currency", suitable_dimensions=["SalesOrganization"],
        recommended_chart="bar_column", reason_for_selection="Primary",
    )
    wf = WireframeResponse(
        story={"pages": [{"title": "Executive", "widgets": [{"id": "c1", "type": "bar_column", "title": "Rev by Org", "bindings": {"dimensions": ["SalesOrganization"], "measures": ["NetAmountInEUR"]}}]}]},
        validation=WireframeValidationReport(),
    )
    flt = DashboardFilterSpec(filter_id="f1", field="SalesOrganization", label="Sales Org", dimension_category="organization")
    bp1 = SACBlueprintGenerator().generate(model, [kpi], wf, [flt])
    assert bp1["validationResult"]["valid"] is True
    assert bp1["validationResult"]["readinessLevel"] != BlueprintReadinessLevel.EXECUTION_READY.value
    assert bp1["qualityScore"]["overallScore"] > 80.0
    assert bp1["qualityScore"]["categoryScores"]["executionContractCompleteness"] < 5.0
    assert bp1["widgets"][0]["executionContract"]["automationStatus"] == "unverified"
    assert bp1["dataModel"]["fieldRegistry"]  # metadata only, no rows
    SACBlueprint.from_legacy_dict(bp1)

    dash = UserDashboardConfig(
        dashboard_id="d1",
        name="Executive",
        widgets=[
            UserDashboardWidgetConfig(widget_id="k1", kind="kpi", source_model_id=model.model_id, kpi=kpi.model_dump()),
            UserDashboardWidgetConfig(widget_id="t1", kind="chart", source_model_id=model.model_id, size="half", chart={"title": "Org Table", "chart_type": "table", "measure": "NetAmountInEUR", "dimensions": ["SalesOrganization"]}),
        ],
        accepted_filters=[{"filter_id": "f1", "technicalFieldName": "SalesOrganization", "displayLabel": "Sales Org"}],
    )
    out = MultiDashboardGenerator().generate_dashboards([dash], {model.model_id: model}, [])
    assert "blueprint" in out[0] and "sac_blueprint" in out[0]
    bp2 = out[0]["sac_blueprint"]
    assert bp2["validationResult"]["valid"] is True
    assert bp2["widgets"][1]["tableConfig"]["columnVisibility"]["SalesOrganization"] is True
    assert bp2["globalFiltersNormalized"][0]["cardinality"] == "unknown"


def test_filter_validation_valid_invalid_missing_source_model_and_mixed():
    model = _sample_model()
    base_bp = {
        "blueprintVersion": "2.0.0",
        "dashboard": {
            "dashboardId": "bp_flt",
            "dashboardName": "Filter Validation Test",
            "sourceTechnicalName": model.model_id,
            "canvasWidth": 1440,
            "canvasHeight": 900,
            "pageNavigation": [{"pageId": "exec", "title": "Executive"}],
            "globalFilters": [],
        },
        "dataModel": build_field_registry_from_models([model]).model_dump(),
        "widgets": [
            {
                "widgetId": "k1",
                "widgetType": "KPI",
                "dashboardPage": "Executive",
                "position": {"x": 0, "y": 0, "width": 300, "height": 100},
                "dataBinding": {"cdsTechnicalName": model.model_id, "primaryMeasure": "NetAmountInEUR", "aggregationMethod": "SUM"},
                "chartConfig": {"sacWidgetId": "numeric_point"},
                "executionContract": {"action": "create_numeric_point", "automationStatus": "unverified"},
            }
        ],
    }

    # 1. Valid filter field
    base_bp["dashboard"]["globalFilters"] = [{"technicalFieldName": "SalesOrganization", "sourceModel": model.model_id}]
    res_valid = validate_sac_blueprint(base_bp, {model.model_id: model})
    assert res_valid.valid is True

    # 2. Invalid filter field (known model, unknown field)
    base_bp["dashboard"]["globalFilters"] = [{"technicalFieldName": "NonExistentDim", "sourceModel": model.model_id}]
    res_inv = validate_sac_blueprint(base_bp, {model.model_id: model})
    assert "INVALID_FILTER_FIELD" in {e.code for e in res_inv.errors}
    assert "UNKNOWN_FILTER_SOURCE_MODEL" not in {e.code for e in res_inv.errors}

    # 3. Unknown source model (must not be confused with INVALID_FILTER_FIELD)
    base_bp["dashboard"]["globalFilters"] = [{"technicalFieldName": "SalesOrganization", "sourceModel": "ZI_UNKNOWN_MODEL"}]
    res_unk_src = validate_sac_blueprint(base_bp, {model.model_id: model})
    assert "UNKNOWN_FILTER_SOURCE_MODEL" in {e.code for e in res_unk_src.errors}
    assert "INVALID_FILTER_FIELD" not in {e.code for e in res_unk_src.errors}

    # 4. Mixed filters: 1 valid + 1 invalid
    base_bp["dashboard"]["globalFilters"] = [
        {"technicalFieldName": "SalesOrganization", "sourceModel": model.model_id},
        {"technicalFieldName": "BadFilterField", "sourceModel": model.model_id},
    ]
    res_mixed = validate_sac_blueprint(base_bp, {model.model_id: model})
    inv_errs = [e for e in res_mixed.errors if e.code == "INVALID_FILTER_FIELD"]
    assert len(inv_errs) == 1
    assert inv_errs[0].component == "BadFilterField"
