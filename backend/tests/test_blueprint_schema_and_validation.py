"""
Phase A Tests:
- Pydantic v2 blueprint schema construction, serialization, rejection, and v2.0.0 compatibility
- Centralized Field Registry construction (without guessing currency/unit from names)
- Currency & unit compatibility validation in FormulaEngine
- Both blueprint generation paths (SACBlueprintGenerator & MultiDashboardGenerator)
"""

import pytest
from pydantic import ValidationError

from agents.blueprint_schema import (
    DashboardMetadata,
    DesignSystemTheme,
    FieldSemanticCategory,
    SACBlueprint,
    build_field_registry_from_models,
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


def _make_model() -> ClassifiedModel:
    rev_eur = ClassifiedField(
        technical_name="NetAmountInEUR",
        label="Net Revenue",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="currency",
        additivity=Additivity.ADDITIVE,
        aggregation="SUM",
        unit="EUR",
        currency_field="TransactionCurrency",
        kpi_suitable=True,
    )
    margin_eur = ClassifiedField(
        technical_name="GrossMarginInEUR",
        label="Gross Margin",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="currency",
        additivity=Additivity.ADDITIVE,
        aggregation="SUM",
        unit="EUR",
        currency_field="TransactionCurrency",
        kpi_suitable=True,
    )
    rev_usd = ClassifiedField(
        technical_name="NetAmountInUSD",
        label="Net Revenue USD",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="currency",
        additivity=Additivity.ADDITIVE,
        aggregation="SUM",
        unit="USD",
        currency_field="DocCurrency",
    )
    unknown_curr_amt = ClassifiedField(
        technical_name="CustomAmount",
        label="Custom Amount",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="numeric",
        additivity=Additivity.ADDITIVE,
        aggregation="SUM",
    )
    qty_ea = ClassifiedField(
        technical_name="BilledQuantity",
        label="Billed Quantity",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="quantity",
        additivity=Additivity.ADDITIVE,
        aggregation="SUM",
        unit="EA",
        unit_field="SalesUnit",
    )
    weight_kg = ClassifiedField(
        technical_name="NetWeight",
        label="Net Weight",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="quantity",
        additivity=Additivity.ADDITIVE,
        aggregation="SUM",
        unit="KG",
        unit_field="WeightUnit",
    )
    org = ClassifiedField(
        technical_name="SalesOrganization",
        label="Sales Organization",
        data_type="string",
        role=ClassifiedRole.DIMENSION,
        dimension_category=DimensionCategory.ORGANIZATION,
    )
    return ClassifiedModel(
        model_id="ZI_PHASE_A_TEST",
        space_id="SAP_100",
        display_name="Phase A Sales Model",
        source_type="s4hana_cds",
        entity_name="ZI_PHASE_A_TEST",
        fields=[rev_eur, margin_eur, rev_usd, unknown_curr_amt, qty_ea, weight_kg, org],
        measures=[rev_eur, margin_eur, rev_usd, unknown_curr_amt, qty_ea, weight_kg],
        dimensions=[org],
        time_dimensions=[],
        kpi_suitable_measures=[rev_eur, margin_eur],
        summary=ClassificationSummary(
            total_fields=7,
            measure_count=6,
            kpi_suitable_measure_count=2,
            hidden_measure_count=0,
            dimension_count=1,
            time_dimension_count=0,
            hierarchy_count=0,
            has_time=False,
        ),
    )


def test_pydantic_blueprint_construction_serialization_and_rejection():
    meta = DashboardMetadata(dashboardId="dash_1", dashboardName="Sales Executive")
    theme = DesignSystemTheme(primaryColor="#1769C2")
    bp = SACBlueprint(dashboard=meta, designSystem=theme, widgets=[])
    json_str = bp.model_dump_json()
    reloaded = SACBlueprint.model_validate_json(json_str)
    assert reloaded.dashboard.dashboardId == "dash_1"
    assert reloaded.designSystem.primaryColor == "#1769C2"

    with pytest.raises(ValidationError):
        DashboardMetadata(dashboardId="   ", dashboardName="Valid")

    with pytest.raises(ValidationError):
        DesignSystemTheme(primaryColor="not-a-hex")


def test_legacy_v2_blueprint_compatibility():
    legacy_payload = {
        "blueprintVersion": "2.0.0",
        "sacRegistryVersion": "1.0.0",
        "dashboard": {
            "dashboardId": "sac_bp_legacy",
            "dashboardName": "Legacy Dashboard",
            "sourceCdsView": "Legacy View",
            "sourceTechnicalName": "ZI_LEGACY",
        },
        "widgets": [{"widgetId": "w1", "widgetType": "Chart", "displayTitle": "Revenue"}],
    }
    bp = SACBlueprint.from_legacy_dict(legacy_payload)
    assert bp.blueprintVersion == "2.0.0"
    assert bp.dashboard.widgetCount == 1


def test_field_registry_construction_preserves_unknown_without_guessing():
    model = _make_model()
    reg = build_field_registry_from_models([model])
    assert reg.totalFields == 7
    assert reg.fieldRegistry["NetAmountInEUR"].semanticType == FieldSemanticCategory.CURRENCY
    assert reg.fieldRegistry["NetAmountInEUR"].currencyReference == "TransactionCurrency"
    # CustomAmount has no currency/unit metadata -> must NOT guess currency from name
    assert reg.fieldRegistry["CustomAmount"].currencyReference is None
    assert reg.fieldRegistry["CustomAmount"].semanticType == FieldSemanticCategory.DECIMAL


def test_currency_and_unit_compatibility_validation():
    model = _make_model()

    # Incompatible currencies in addition -> invalid
    curr_mismatch = FormulaEngine.validate_measure_compatibility("SUM(NetAmountInEUR) + SUM(NetAmountInUSD)", model)
    assert curr_mismatch["validationStatus"] == "invalid"
    assert any("Incompatible currency" in e for e in curr_mismatch["validationErrors"])

    # Incompatible units in addition -> invalid
    unit_mismatch = FormulaEngine.validate_measure_compatibility("SUM(BilledQuantity) + SUM(NetWeight)", model)
    assert unit_mismatch["validationStatus"] == "invalid"
    assert any("Incompatible quantity units" in e for e in unit_mismatch["validationErrors"])

    # Missing field -> invalid
    missing = FormulaEngine.validate_measure_compatibility("SUM(NonExistentField) / SUM(NetAmountInEUR)", model)
    assert missing["validationStatus"] == "invalid"
    assert any("missing or hidden" in e for e in missing["validationErrors"])

    # Compatible EUR ratio -> valid
    ok = FormulaEngine.validate_measure_compatibility("(SUM(GrossMarginInEUR) / SUM(NetAmountInEUR)) * 100", model)
    assert ok["validationStatus"] == "valid"
    assert ok["outputUnit"] == "%"


def test_formula_engine_division_by_zero_and_null_regression():
    res_div0 = FormulaEngine.evaluate_formula(
        records=[{"GrossMarginInEUR": 10.0, "NetAmountInEUR": 0.0}],
        primary_measure="GrossMarginInEUR",
        aggregation="FORMULA",
        formula="(SUM(GrossMarginInEUR) / SUM(NetAmountInEUR)) * 100",
    )
    assert res_div0.status == "division_by_zero"
    assert res_div0.value is None


def test_both_blueprint_generation_paths_emit_valid_sac_blueprint():
    model = _make_model()
    kpi = KpiRecommendation(
        kpi_id="kpi_rev",
        kpi_name="Total Net Revenue",
        source_measure="NetAmountInEUR",
        source_measures=["NetAmountInEUR"],
        business_explanation="Total net revenue",
        aggregation="SUM",
        additivity="additive",
        unit="EUR",
        currency_field="TransactionCurrency",
        format_hint="currency",
        suitable_dimensions=["SalesOrganization"],
        recommended_chart="bar_column",
        reason_for_selection="Primary revenue measure",
    )

    # Path 1: SACBlueprintGenerator.generate
    wf = WireframeResponse(
        story={"pages": [{"title": "Executive", "widgets": [{"id": "c1", "type": "bar_column", "title": "Rev by Org", "bindings": {"dimensions": ["SalesOrganization"], "measures": ["NetAmountInEUR"]}}]}]},
        validation=WireframeValidationReport(),
    )
    bp1 = SACBlueprintGenerator().generate(
        model,
        [kpi],
        wf,
        [
            DashboardFilterSpec(
                filter_id="flt_sales_org",
                field="SalesOrganization",
                label="Sales Org",
                dimension_category="organization",
            )
        ],
    )
    parsed1 = SACBlueprint.from_legacy_dict(bp1)
    assert parsed1.dataModel is not None
    assert parsed1.dataModel.totalFields == 7
    assert parsed1.layout is not None
    assert parsed1.designSystem is not None

    # Path 2: MultiDashboardGenerator.generate_dashboards
    dash = UserDashboardConfig(
        dashboard_id="dash_multi_1",
        name="Multi Dashboard",
        widgets=[
            UserDashboardWidgetConfig(widget_id="k1", kind="kpi", source_model_id=model.model_id, kpi=kpi.model_dump()),
            UserDashboardWidgetConfig(widget_id="c1", kind="chart", source_model_id=model.model_id, chart={"title": "Rev by Org", "chart_type": "bar_column", "measure": "NetAmountInEUR", "dimensions": ["SalesOrganization"]}),
        ],
    )
    bp2 = MultiDashboardGenerator().generate_dashboards([dash], {model.model_id: model}, [])[0]["blueprint"]
    parsed2 = SACBlueprint.from_legacy_dict(bp2)
    assert parsed2.dataModel is not None
    assert parsed2.dataModel.totalFields == 7
    assert parsed2.layout is not None
    assert parsed2.designSystem is not None
