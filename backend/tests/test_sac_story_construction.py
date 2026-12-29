"""
Tests for the Executable SAC Story Construction Blueprint:
- Story initialization & zero-credential guarantee
- Model selection
- Separate builder / styling / layout specs for KPI, Chart, Table, Input Controls, and Story Objects
- Page & Theme configuration
- 20-step storyConstructionPlan, dependency cycle detection, and missing prerequisite detection
- SAC capability registry & backward compatibility
"""

from agents.blueprint_validator import validate_sac_blueprint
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
from agents.sac_story_construction import (
    StoryConstructionAction,
    get_sac_property_capabilities,
    validate_action_dependencies,
)
from agents.wireframe_builder import DashboardFilterSpec, WireframeResponse, WireframeValidationReport


def _make_model() -> ClassifiedModel:
    rev = ClassifiedField(
        technical_name="NetAmountInEUR", label="Net Sales", data_type="decimal",
        role=ClassifiedRole.MEASURE, semantic_type="currency", additivity=Additivity.ADDITIVE,
        aggregation="SUM", unit="EUR", currency_field="TransactionCurrency", kpi_suitable=True,
    )
    org = ClassifiedField(
        technical_name="SalesOrganization", label="Sales Organization", data_type="string",
        role=ClassifiedRole.DIMENSION, dimension_category=DimensionCategory.ORGANIZATION, is_key=True,
    )
    return ClassifiedModel(
        model_id="ZI_STORY_TEST",
        space_id="SAP_100",
        display_name="Story Test View",
        source_type="s4hana_cds",
        entity_name="ZI_STORY_TEST",
        fields=[rev, org],
        measures=[rev],
        dimensions=[org],
        time_dimensions=[],
        kpi_suitable_measures=[rev],
        summary=ClassificationSummary(total_fields=2, measure_count=1, kpi_suitable_measure_count=1, hidden_measure_count=0, dimension_count=1, time_dimension_count=0, hierarchy_count=0),
    )


def test_story_construction_blueprint_sections_and_tri_specs():
    model = _make_model()
    kpi = KpiRecommendation(
        kpi_id="kpi_rev", kpi_name="Total Net Sales", source_measure="NetAmountInEUR",
        source_measures=["NetAmountInEUR"], business_explanation="Net sales",
        aggregation="SUM", additivity="additive", unit="EUR", currency_field="TransactionCurrency",
        format_hint="currency", suitable_dimensions=["SalesOrganization"],
        recommended_chart="bar_column", reason_for_selection="Primary",
    )
    dash = UserDashboardConfig(
        dashboard_id="dash_story_1",
        name="Executive Story",
        widgets=[
            UserDashboardWidgetConfig(widget_id="kpi_rev", kind="kpi", source_model_id=model.model_id, kpi=kpi.model_dump()),
            UserDashboardWidgetConfig(widget_id="ch_1", kind="chart", source_model_id=model.model_id, size="half", chart={"title": "Sales by Org", "chart_type": "bar_column", "measure": "NetAmountInEUR", "dimensions": ["SalesOrganization"]}),
            UserDashboardWidgetConfig(widget_id="tb_1", kind="chart", source_model_id=model.model_id, size="half", chart={"title": "Sales Table", "chart_type": "table", "measure": "NetAmountInEUR", "dimensions": ["SalesOrganization"]}),
        ],
        accepted_filters=[{"filter_id": "flt_org", "technicalFieldName": "SalesOrganization", "displayLabel": "Sales Organization"}],
    )
    out = MultiDashboardGenerator().generate_dashboards([dash], {model.model_id: model}, [])
    assert "blueprint" in out[0] and "sac_blueprint" in out[0]
    bp = out[0]["sac_blueprint"]

    # Story initialization & privacy (no credentials)
    si = bp["storyInitialization"]
    assert si["storyType"] in ("Responsive", "Canvas")
    assert "password" not in str(si).lower() and "secret" not in str(si).lower()

    # Model selection
    ms = bp["modelSelection"]
    assert ms["modelTechnicalName"] == "ZI_STORY_TEST"
    assert "NetAmountInEUR" in ms["availableMeasures"]
    assert "SalesOrganization" in ms["availableDimensions"]

    # Page & Theme
    assert bp["pageConfiguration"]["pageType"] == "Responsive"
    assert bp["themeConfiguration"]["standardPalette"][0].startswith("#")

    # Separate builder, styling, layout on KPI, Chart, and Table
    kpi_w, chart_w, table_w = bp["widgets"]
    for w in (kpi_w, chart_w, table_w):
        assert {"builder", "styling", "layout"}.issubset(w.keys())
    assert kpi_w["builder"]["sacWidgetType"] == "Numeric Point"
    assert kpi_w["styling"]["primaryValueColor"].startswith("#")
    assert chart_w["builder"]["chartType"] == "bar_column"
    assert table_w["builder"]["totals"]["showTotalRow"] is True
    assert "headerCells" in table_w["styling"]

    # Input controls & Story objects
    assert len(bp["inputControls"]) == 1
    assert bp["inputControls"][0]["builder"]["dimension"] == "SalesOrganization"
    assert bp["storyObjects"][0]["objectType"] == "text"

    # 20-step Story Construction Plan
    plan = bp["storyConstructionPlan"]
    assert plan["totalSteps"] == 20
    assert len(plan["actions"]) == 20
    assert plan["dependencyValidation"]["valid"] is True
    assert all(a["executionStatus"] == "unverified" for a in plan["actions"])


def test_dependency_cycle_and_missing_prerequisite_validation():
    a1 = StoryConstructionAction(actionId="a1", actionName="Step 1", targetObject="Story", dependencies=["a2"], expectedResult="ok")
    a2 = StoryConstructionAction(actionId="a2", actionName="Step 2", targetObject="Story", dependencies=["a1", "missing_step"], expectedResult="ok")
    dep_res = validate_action_dependencies([a1, a2])
    assert dep_res["valid"] is False
    assert len(dep_res["dependencyCycles"]) >= 1
    assert any("missing_step" in m for m in dep_res["missingPrerequisites"])

    model = _make_model()
    wf = WireframeResponse(story={"pages": [{"title": "Executive", "widgets": []}]}, validation=WireframeValidationReport())
    bp = SACBlueprintGenerator().generate(model, [], wf, [DashboardFilterSpec(filter_id="f1", field="SalesOrganization", label="Sales Org", dimension_category="organization")])
    bp["storyConstructionPlan"]["actions"][0]["dependencies"] = ["nonexistent_prereq"]
    val = validate_sac_blueprint(bp, {model.model_id: model})
    assert "INVALID_EXECUTION_DEPENDENCY" in {e.code for e in val.errors}


def test_capability_registry_explicit_statuses():
    cap = get_sac_property_capabilities()
    statuses = {p["supportStatus"] for p in cap["properties"]}
    assert "supported" in statuses
    assert "supported_with_limitations" in statuses
    assert "unverified" in statuses
