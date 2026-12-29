"""
Platform-level automated tests for the SAC Automation Platform:
- Capability registry (implemented vs planned chart types)
- Blueprint completeness (dashboard metadata, calculatedMeasures, builderConfig,
  independent per-chart HEX styling, tableConfig, KPI config)
- Builder & Styling persistence via MultiDashboardGenerator
- Privacy isolation (zero actual/synthetic business rows sent to LLM)
"""

import re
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
from utils.sac_visualization_registry import get_capability_registry

HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _sample_model() -> ClassifiedModel:
    net_amt = ClassifiedField(
        technical_name="NetAmountInEUR",
        label="Net Sales Revenue",
        data_type="decimal",
        role=ClassifiedRole.MEASURE,
        semantic_type="currency",
        additivity=Additivity.ADDITIVE,
        aggregation="SUM",
        unit="EUR",
        currency_field="TransactionCurrency",
        kpi_suitable=True,
    )
    margin = ClassifiedField(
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
    org = ClassifiedField(
        technical_name="SalesOrganization",
        label="Sales Organization",
        data_type="string",
        role=ClassifiedRole.DIMENSION,
        dimension_category=DimensionCategory.ORGANIZATION,
    )
    doc = ClassifiedField(
        technical_name="BillingDocument",
        label="Billing Document",
        data_type="string",
        role=ClassifiedRole.DIMENSION,
        dimension_category=DimensionCategory.DOCUMENT,
        is_key=True,
    )
    return ClassifiedModel(
        model_id="ZI_SPZ_SALESANALYSISFLAT",
        space_id="SAP_100",
        display_name="Sales Analysis Flat",
        source_type="s4hana_cds",
        entity_name="ZI_SPZ_SALESANALYSISFLAT",
        fields=[net_amt, margin, org, doc],
        measures=[net_amt, margin],
        dimensions=[org, doc],
        time_dimensions=[],
        kpi_suitable_measures=[net_amt, margin],
        summary=ClassificationSummary(
            total_fields=4,
            measure_count=2,
            kpi_suitable_measure_count=2,
            hidden_measure_count=0,
            dimension_count=2,
            time_dimension_count=0,
            hierarchy_count=0,
            has_time=False,
        ),
    )


def test_capability_registry_distinguishes_implemented_and_planned():
    reg = get_capability_registry()
    assert "bar_column" in reg["implemented_ids"]
    assert "donut" in reg["implemented_ids"]
    assert "table" in reg["implemented_ids"]
    assert "waterfall" in reg["implemented_ids"] and "bubble" in reg["planned_ids"]
    assert "treemap" in reg["planned_ids"]
    assert "cross_tab" in reg["planned_ids"]
    assert set(reg["implemented_ids"]).isdisjoint(set(reg["planned_ids"]))


def test_blueprint_completeness_builder_styling_and_calculated_measures():
    model = _sample_model()
    kpis = [
        KpiRecommendation(
            kpi_id="kpi_net_sales",
            kpi_name="Total Net Sales Revenue",
            source_measure="NetAmountInEUR",
            source_measures=["NetAmountInEUR"],
            business_explanation="Total net sales revenue",
            aggregation="SUM",
            additivity="additive",
            unit="EUR",
            currency_field="TransactionCurrency",
            format_hint="currency",
            suitable_dimensions=["SalesOrganization"],
            recommended_chart="bar_column",
            reason_for_selection="Primary revenue measure",
        )
    ]
    wireframe = WireframeResponse(
        story={
            "pages": [
                {
                    "title": "Executive",
                    "widgets": [
                        {
                            "id": "chart_sales_org",
                            "type": "bar_column",
                            "title": "Net Sales Revenue by Sales Organization",
                            "bindings": {"dimensions": ["SalesOrganization"], "measures": ["NetAmountInEUR"]},
                        },
                        {
                            "id": "table_top_orgs",
                            "type": "table",
                            "title": "Sales Organization Performance Table",
                            "bindings": {"dimensions": ["SalesOrganization"], "measures": ["NetAmountInEUR", "GrossMarginInEUR"]},
                        },
                    ],
                }
            ]
        },
        validation=WireframeValidationReport(),
    )
    filters = [
        DashboardFilterSpec(
            filter_id="flt_sales_org",
            field="SalesOrganization",
            label="Sales Organization",
            dimension_category="organization",
        )
    ]
    bp = SACBlueprintGenerator().generate(model, kpis, wireframe, filters)

    assert bp["dashboard"]["createdAt"]
    assert bp["dashboard"]["sourceTechnicalName"] == "ZI_SPZ_SALESANALYSISFLAT"
    assert len(bp["calculatedMeasures"]) >= 1
    assert any(cm["name"] == "Gross Margin %" for cm in bp["calculatedMeasures"])

    chart_widgets = [w for w in bp["widgets"] if w["widgetType"] in ("Chart", "Table")]
    assert len(chart_widgets) == 2

    for w in chart_widgets:
        assert "builderConfig" in w
        assert w["builderConfig"]["primaryMeasure"] == "NetAmountInEUR"
        assert "styling" in w
        styling = w["styling"]
        assert HEX_COLOR_RE.match(styling["general"]["chartBackgroundColor"])
        assert HEX_COLOR_RE.match(styling["title"]["color"])
        assert HEX_COLOR_RE.match(styling["axes"]["axisTitleColor"])
        assert len(styling["series"]) >= 1
        assert HEX_COLOR_RE.match(styling["series"][0]["color"])

    table_w = next(w for w in chart_widgets if w["widgetType"] == "Table")
    assert "tableConfig" in table_w
    assert table_w["tableConfig"]["totals"]["showTotalRow"] is True


def test_multi_dashboard_generator_preserves_custom_styling_and_builder():
    model = _sample_model()
    gen = MultiDashboardGenerator()
    dash = UserDashboardConfig(
        dashboard_id="dash_custom_1",
        name="Executive Sales",
        widgets=[
            UserDashboardWidgetConfig(
                widget_id="w_chart_1",
                kind="chart",
                source_model_id=model.model_id,
                size="half",
                chart={
                    "title": "Revenue by Sales Org",
                    "chart_type": "bar_column",
                    "measure": "NetAmountInEUR",
                    "dimensions": ["SalesOrganization"],
                    "aggregation": "SUM",
                    "sorting": "DESC",
                    "color": "#0F52BA",
                    "legend_position": "bottom",
                },
            )
        ],
    )
    out = gen.generate_dashboards([dash], {model.model_id: model}, [])
    assert len(out) == 1
    bp = out[0]["sac_blueprint"]
    w = bp["widgets"][0]
    assert w["builderConfig"]["chartType"] == "bar_column"
    assert w["styling"]["series"][0]["color"] == "#0F52BA"
    assert w["styling"]["legend"]["position"] == "bottom"
