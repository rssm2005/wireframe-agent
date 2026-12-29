"""
Executable SAC Story Construction Blueprint Builder & Property Capability Registry.

Provides structured specifications for constructing an SAP Analytics Cloud Story:
- Part 1: StoryInitializationSpec (environment, auth prerequisite without credentials, Responsive/Canvas, save location)
- Part 2: ModelSelectionSpec (discovery, technical name, dims, measures, hierarchies, attributes, calculations, units)
- Part 3: PageConfigurationSpec & ThemeConfigurationSpec
- Part 4-9: Separate `builder`, `styling`, `layout` specs for KPI, Chart, Table, Input Control, and Story Objects
- Part 11: 20-step StoryConstructionPlan + dependency cycle & prerequisite validator
- Part 12: SAC_PROPERTY_CAPABILITY_REGISTRY (supported, supported_with_limitations, unsupported, unverified, custom_required)
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from pydantic import BaseModel, ConfigDict, Field

from agents.calculated_measures import derive_calculated_measures
from agents.classifier import ClassifiedModel, ClassifiedRole


# ---------------------------------------------------------------------------
# Part 12: SAC Builder & Styling Property Capability Registry
# ---------------------------------------------------------------------------

SAC_PROPERTY_CAPABILITY_REGISTRY: List[Dict[str, Any]] = [
    {"widgetType": "numeric_point", "sacExperience": "OptimizedDesignExperience", "propertyName": "builder.primaryValue", "supportStatus": "supported", "applicableConditions": "Requires 1 bound measure", "officialDocRef": "SAP SAC Story Designer: Numeric Point", "verificationStatus": "verified_by_spec"},
    {"widgetType": "numeric_point", "sacExperience": "OptimizedDesignExperience", "propertyName": "builder.variance", "supportStatus": "supported_with_limitations", "applicableConditions": "Requires valid comparison period/version", "officialDocRef": "SAP SAC Story Designer: Variance", "verificationStatus": "verified_by_spec"},
    {"widgetType": "numeric_point", "sacExperience": "OptimizedDesignExperience", "propertyName": "styling.numberFormat", "supportStatus": "supported", "applicableConditions": "Scale, decimals, unit/currency display", "officialDocRef": "SAP SAC Styling Panel", "verificationStatus": "verified_by_spec"},
    {"widgetType": "chart", "sacExperience": "OptimizedDesignExperience", "propertyName": "builder.measures_dimensions", "supportStatus": "supported", "applicableConditions": "Subject to chart type min/max", "officialDocRef": "SAP SAC Chart Builder", "verificationStatus": "verified_by_spec"},
    {"widgetType": "chart", "sacExperience": "OptimizedDesignExperience", "propertyName": "builder.topN_ranking", "supportStatus": "supported", "applicableConditions": "Single-dimension comparison charts", "officialDocRef": "SAP SAC Ranking", "verificationStatus": "verified_by_spec"},
    {"widgetType": "chart", "sacExperience": "OptimizedDesignExperience", "propertyName": "builder.referenceLines", "supportStatus": "supported_with_limitations", "applicableConditions": "Numeric value axis charts only", "officialDocRef": "SAP SAC Reference Lines", "verificationStatus": "verified_by_spec"},
    {"widgetType": "chart", "sacExperience": "OptimizedDesignExperience", "propertyName": "styling.datapointColors", "supportStatus": "supported", "applicableConditions": "HEX color palette via Styling Panel", "officialDocRef": "SAP SAC Chart Styling", "verificationStatus": "verified_by_spec"},
    {"widgetType": "table", "sacExperience": "OptimizedDesignExperience", "propertyName": "builder.rows_columns_totals", "supportStatus": "supported", "applicableConditions": "Dimensions & measures on rows/columns", "officialDocRef": "SAP SAC Table Builder", "verificationStatus": "verified_by_spec"},
    {"widgetType": "table", "sacExperience": "OptimizedDesignExperience", "propertyName": "styling.individualCellConditional", "supportStatus": "supported_with_limitations", "applicableConditions": "Thresholds/rules apply per measure or cell", "officialDocRef": "SAP SAC Table Styling", "verificationStatus": "verified_by_spec"},
    {"widgetType": "input_control", "sacExperience": "OptimizedDesignExperience", "propertyName": "builder.dimensionFilter", "supportStatus": "supported", "applicableConditions": "Single/multi selection, search, hierarchy", "officialDocRef": "SAP SAC Input Controls", "verificationStatus": "verified_by_spec"},
    {"widgetType": "story_object", "sacExperience": "OptimizedDesignExperience", "propertyName": "builder.text_image_shape", "supportStatus": "supported", "applicableConditions": "Header text, logo image, divider shape", "officialDocRef": "SAP SAC Story Objects", "verificationStatus": "verified_by_spec"},
    {"widgetType": "all", "sacExperience": "OptimizedDesignExperience", "propertyName": "playwright.domSelectors", "supportStatus": "unverified", "applicableConditions": "Requires live SAC tenant UI inspection", "officialDocRef": "N/A", "verificationStatus": "unverified"},
]


def get_sac_property_capabilities() -> Dict[str, Any]:
    return {
        "registryVersion": "1.0.0",
        "sacExperience": "OptimizedDesignExperience",
        "supportedStatuses": ["supported", "supported_with_limitations", "unsupported", "unverified", "custom_required"],
        "properties": SAC_PROPERTY_CAPABILITY_REGISTRY,
    }


# ---------------------------------------------------------------------------
# Part 1, 2, 3 Models
# ---------------------------------------------------------------------------

class StoryInitializationSpec(BaseModel):
    model_config = ConfigDict(extra="allow")

    sacEnvironmentPrerequisite: str = "SAP Analytics Cloud Tenant (Optimized Design Experience)"
    authenticationPrerequisite: str = "Approved authenticated browser session (no credentials stored in blueprint)"
    storyCreation: str = "Create New Story"
    storyType: str = "Responsive"  # Canvas | Responsive
    storyName: str
    storyDescription: str = ""
    storyPageCreation: List[str] = Field(default_factory=lambda: ["Executive"])
    editingMode: str = "Edit"
    saveLocation: str = "My Files / Public / Generated Stories"


class ModelSelectionSpec(BaseModel):
    model_config = ConfigDict(extra="allow")

    modelDiscovery: str = "SAP Live Data / Import Model Catalog"
    modelSelection: str
    modelTechnicalName: str
    modelDescription: str = ""
    modelSource: str = "SAP S/4HANA CDS Consumption View"
    connectionRequirements: str = "Live S/4HANA Connection or Verified Import Model"
    modelVerification: str = "verified_from_cds_metadata"
    availableDimensions: List[str] = Field(default_factory=list)
    availableMeasures: List[str] = Field(default_factory=list)
    availableHierarchies: List[str] = Field(default_factory=list)
    availableAttributes: List[str] = Field(default_factory=list)
    availableCalculations: List[str] = Field(default_factory=list)
    currencyAndUnitMetadata: Dict[str, Dict[str, Optional[str]]] = Field(default_factory=dict)


class PageConfigurationSpec(BaseModel):
    model_config = ConfigDict(extra="allow")

    pageType: str = "Responsive"
    canvasDimensions: Dict[str, int] = Field(default_factory=lambda: {"width": 1440, "height": 900})
    pageBackground: str = "#F4F8FD"
    grid: Dict[str, Any] = Field(default_factory=lambda: {"columns": 12, "gutterPx": 12, "snapToGrid": True})
    margins: Dict[str, int] = Field(default_factory=lambda: {"top": 16, "right": 16, "bottom": 16, "left": 16})
    header: Dict[str, Any] = Field(default_factory=lambda: {"visible": True, "backgroundColor": "#102A43", "heightPx": 48})
    footer: Dict[str, Any] = Field(default_factory=lambda: {"visible": True, "heightPx": 28})
    pageFormatting: Dict[str, Any] = Field(default_factory=lambda: {"fontFamily": "Inter, IBM Plex Sans, sans-serif"})


class ThemeConfigurationSpec(BaseModel):
    model_config = ConfigDict(extra="allow")

    theme: str = "Royal Blue Enterprise"
    fontColors: Dict[str, str] = Field(default_factory=lambda: {"title": "#163A5F", "body": "#20364D", "muted": "#657C93"})
    backgroundColors: Dict[str, str] = Field(default_factory=lambda: {"canvas": "#F4F8FD", "surface": "#FFFFFF", "filterPanel": "#EAF3FA"})
    borderColors: Dict[str, str] = Field(default_factory=lambda: {"default": "#D8E5F1", "active": "#1769C2"})
    datapointColors: Dict[str, str] = Field(default_factory=lambda: {"positive": "#13865C", "negative": "#D04452", "neutral": "#718096"})
    standardPalette: List[str] = Field(default_factory=lambda: ["#1769C2", "#8DBCE8", "#163A5F", "#45A1D9", "#A8D5F2", "#5B83B4"])
    gradientPalette: List[str] = Field(default_factory=lambda: ["#102A43", "#1769C2", "#66A9DF"])


class StoryConstructionAction(BaseModel):
    model_config = ConfigDict(extra="allow")

    actionId: str
    actionName: str
    targetObject: str
    parameters: Dict[str, Any] = Field(default_factory=dict)
    dependencies: List[str] = Field(default_factory=list)
    preconditions: List[str] = Field(default_factory=list)
    expectedResult: str
    verificationConditions: List[str] = Field(default_factory=list)
    timeoutSeconds: int = 30
    retryPolicy: Dict[str, Any] = Field(default_factory=lambda: {"maxRetries": 2, "backoffSeconds": 2})
    recoveryBehavior: str = "capture_screenshot_and_pause"
    executionStatus: str = "unverified"


class StoryConstructionPlan(BaseModel):
    model_config = ConfigDict(extra="allow")

    planId: str
    storyName: str
    totalSteps: int
    actions: List[StoryConstructionAction] = Field(default_factory=list)
    dependencyValidation: Dict[str, Any] = Field(default_factory=dict)
    automationReadiness: str = "unverified_live_selectors_required"


# ---------------------------------------------------------------------------
# Builders for ModelSelection, Widget Tri-Specs, Story Objects, and 20-Step Plan
# ---------------------------------------------------------------------------

def build_model_selection_spec(models: Sequence[ClassifiedModel]) -> ModelSelectionSpec:
    primary = models[0]
    dims: List[str] = []
    meas: List[str] = []
    hiers: List[str] = []
    attrs: List[str] = []
    curr_unit: Dict[str, Dict[str, Optional[str]]] = {}
    calcs: List[str] = []

    for m in models:
        for f in m.fields:
            if f.is_hidden:
                continue
            if f.role == ClassifiedRole.MEASURE:
                meas.append(f.technical_name)
                curr_unit[f.technical_name] = {"currencyField": f.currency_field, "unitField": f.unit_field, "unit": f.unit}
            elif f.role == ClassifiedRole.HIERARCHY:
                hiers.append(f.technical_name)
            else:
                dims.append(f.technical_name)
                if not f.is_key:
                    attrs.append(f.technical_name)
        calcs.extend(cm.name for cm in derive_calculated_measures(m))

    return ModelSelectionSpec(
        modelSelection=", ".join(m.display_name for m in models),
        modelTechnicalName=", ".join(m.model_id for m in models),
        modelDescription=primary.description or primary.display_name,
        availableDimensions=list(dict.fromkeys(dims)),
        availableMeasures=list(dict.fromkeys(meas)),
        availableHierarchies=list(dict.fromkeys(hiers)),
        availableAttributes=list(dict.fromkeys(attrs)),
        availableCalculations=list(dict.fromkeys(calcs)),
        currencyAndUnitMetadata=curr_unit,
    )


def enrich_widget_tri_spec(widget: Dict[str, Any], idx: int = 0) -> Dict[str, Any]:
    """Ensure every widget explicitly separates `builder`, `styling`, and `layout`."""
    wtype = str(widget.get("widgetType") or "Chart")
    db = widget.get("dataBinding") or {}
    pos = widget.get("position") or {"x": 16, "y": 148, "width": 320, "height": 240, "zIndex": 2}
    cc = widget.get("chartConfig") or {}

    if wtype == "KPI":
        kc = widget.get("kpiConfig") or {}
        builder = {
            "sacWidgetType": "Numeric Point",
            "dataSource": db.get("cdsTechnicalName"),
            "primaryValue": db.get("primaryMeasure"),
            "secondaryValue": db.get("secondaryMeasure"),
            "measure": db.get("primaryMeasure"),
            "aggregation": db.get("aggregationMethod", "SUM"),
            "comparison": kc.get("comparison", {"available": False}),
            "variance": kc.get("variance", {"available": False}),
            "target": kc.get("target"),
            "filters": db.get("filters", []),
            "numberFormatting": db.get("numberFormatting", "number"),
            "currencyAndUnits": {"currency": db.get("currency"), "unit": db.get("unit")},
        }
        st = widget.get("style") or {}
        styling = {
            "titleVisibility": True,
            "titleText": widget.get("displayTitle"),
            "titleFont": st.get("titleFontFamily", "Inter, IBM Plex Sans, sans-serif"),
            "titleSize": st.get("titleFontSize", 12),
            "titleColor": st.get("titleColor", "#20364D"),
            "primaryValueFont": st.get("valueFontFamily", "Inter, IBM Plex Sans, sans-serif"),
            "primaryValueSize": st.get("valueFontSize", 23),
            "primaryValueColor": st.get("valueColor", "#1769C2"),
            "primaryLabelStyling": {"color": st.get("titleColor", "#20364D")},
            "secondaryValueStyling": {"color": st.get("unitColor", "#657C93")},
            "varianceValueStyling": {"positiveColor": st.get("positiveColor", "#13865C"), "negativeColor": st.get("negativeColor", "#D04452")},
            "background": st.get("backgroundColor", "#FFFFFF"),
            "border": {"color": st.get("borderColor", "#D8E5F1"), "width": st.get("borderWidth", 1), "leftColor": st.get("leftBorderColor", "#1769C2"), "leftWidth": st.get("leftBorderWidth", 5)},
            "alignment": "left",
        }
    elif wtype == "Table":
        tc = widget.get("tableConfig") or {}
        builder = {
            "dataSource": db.get("cdsTechnicalName"),
            "rows": tc.get("dimensions", db.get("selectedDimensions", [])),
            "columns": tc.get("columnOrder", []),
            "measures": tc.get("measures", []),
            "dimensions": tc.get("dimensions", []),
            "hierarchies": [],
            "attributes": [],
            "sorting": tc.get("sorting", {}),
            "filters": db.get("filters", []),
            "totals": tc.get("totals", {"showTotalRow": True, "showSubtotals": False}),
            "subtotals": tc.get("totals", {}).get("showSubtotals", False),
        }
        existing_styling = widget.get("styling") if isinstance(widget.get("styling"), dict) else {}
        styling = {
            **existing_styling,
            "tableTitle": widget.get("displayTitle"),
            "headerCells": {"color": tc.get("headerColor", "#102A43"), "backgroundColor": "#F4F8FD"},
            "dataCells": {"color": tc.get("rowColor", "#20364D"), "backgroundColor": "#FFFFFF"},
            "font": tc.get("fontFamily", "Inter, IBM Plex Sans, sans-serif"),
            "background": "#FFFFFF",
            "borders": {"color": "#D8E5F1", "width": 1},
            "numberFormatting": tc.get("numberFormat", "compact"),
            "conditionalStyling": tc.get("conditionalFormatting", {}),
            "columnFormatting": tc.get("columnWidths", {}),
        }
    else:
        bc = widget.get("builderConfig") or {}
        builder = {
            "chartType": bc.get("chartType") or cc.get("sacWidgetId") or "bar_column",
            "dataSource": db.get("cdsTechnicalName"),
            "measures": cc.get("measures") or [m for m in [db.get("primaryMeasure"), db.get("secondaryMeasure")] if m],
            "dimensions": bc.get("dimensions") or db.get("selectedDimensions", []),
            "categoryAxis": bc.get("categoryAxis") or cc.get("categoryAxis"),
            "valueAxis": bc.get("valueAxis") or cc.get("valueAxis"),
            "colorAssignment": bc.get("colorDimension"),
            "filters": bc.get("filters", db.get("filters", [])),
            "sorting": bc.get("sorting", db.get("sorting", {})),
            "hierarchies": bc.get("hierarchies", []),
            "topN": bc.get("ranking"),
            "variance": None,
            "referenceLines": bc.get("referenceLines", []),
        }
        styling = widget.get("styling") or widget.get("style") or {}

    layout = {
        "position": {"x": pos.get("x", 0), "y": pos.get("y", 0)},
        "dimensions": {"width": pos.get("width", 320), "height": pos.get("height", 240)},
        "gridPlacement": {"page": widget.get("dashboardPage", "Executive"), "orderIndex": idx},
        "alignment": "grid_aligned",
        "spacing": {"gapPx": 12},
        "grouping": wtype.lower(),
        "layerOrdering": pos.get("zIndex", 2),
        "responsiveBehavior": "reflow_on_tablet_mobile",
    }

    widget["builder"] = builder
    widget["styling"] = styling
    widget["layout"] = layout
    return widget


def build_input_controls_spec(normalized_filters: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Build separate builder, styling, and layout specs for each SAC Input Control."""
    controls: List[Dict[str, Any]] = []
    for idx, flt in enumerate(normalized_filters):
        controls.append({
            "controlId": flt.get("filterId") or f"ic_{idx + 1}",
            "builder": {
                "inputControlType": flt.get("controlType", "multi_select_dropdown"),
                "sourceModel": flt.get("sourceModel"),
                "dimension": flt.get("technicalFieldName"),
                "selectionBehavior": flt.get("selectionMode", "multi"),
                "defaultValues": flt.get("defaultSelection"),
                "multipleSelections": (flt.get("selectionMode") or "multi") == "multi",
                "search": bool((flt.get("searchConfig") or {}).get("enabled")),
                "hierarchy": None,
                "filterScope": "page",
                "linkedWidgets": "all_compatible_widgets",
            },
            "styling": {
                "title": flt.get("displayLabel"),
                "font": "Inter, IBM Plex Sans, sans-serif",
                "background": "#FFFFFF",
                "border": "#C2D6EA",
                "size": {"width": 200, "height": 30},
                "position": {"x": 16 + idx * 208, "y": 96},
            },
            "layout": {
                "position": {"x": 16 + idx * 208, "y": 96},
                "dimensions": {"width": 200, "height": 30},
                "layerOrdering": 3,
            },
        })
    return controls


def build_story_objects_spec(story_name: str, subtitle: str = "") -> List[Dict[str, Any]]:
    """Build verified Story Object specifications (Text header, Shapes, etc.)."""
    return [
        {
            "objectId": "obj_story_header_text",
            "objectType": "text",
            "builder": {"text": story_name, "subtitle": subtitle, "dynamicTokens": []},
            "styling": {"font": "Inter, IBM Plex Sans, sans-serif", "fontSize": 20, "fontWeight": 700, "color": "#163A5F", "background": "transparent"},
            "layout": {"position": {"x": 16, "y": 16}, "dimensions": {"width": 900, "height": 40}, "layerOrdering": 2},
        }
    ]


def validate_action_dependencies(actions: Sequence[StoryConstructionAction]) -> Dict[str, Any]:
    """Validate that all action dependencies exist and contain no cycles."""
    by_id = {a.actionId: a for a in actions}
    missing: List[str] = []
    for a in actions:
        for dep in a.dependencies:
            if dep not in by_id:
                missing.append(f"{a.actionId} -> missing dependency '{dep}'")

    # DFS cycle detection
    state: Dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=visited
    cycles: List[str] = []

    def _dfs(aid: str) -> None:
        st = state.get(aid, 0)
        if st == 1:
            cycles.append(aid)
            return
        if st == 2:
            return
        state[aid] = 1
        act = by_id.get(aid)
        if act:
            for dep in act.dependencies:
                if dep in by_id:
                    _dfs(dep)
        state[aid] = 2

    for a in actions:
        if state.get(a.actionId, 0) == 0:
            _dfs(a.actionId)

    return {
        "valid": len(missing) == 0 and len(cycles) == 0,
        "missingPrerequisites": missing,
        "dependencyCycles": cycles,
    }


def build_story_construction_plan(
    story_init: StoryInitializationSpec,
    model_sel: ModelSelectionSpec,
    widgets: List[Dict[str, Any]],
    input_controls: List[Dict[str, Any]],
    story_objects: List[Dict[str, Any]],
) -> StoryConstructionPlan:
    """Build the 20-step sequential Story Construction Plan with dependency validation."""
    kpis = [w["widgetId"] for w in widgets if w.get("widgetType") == "KPI"]
    charts = [w["widgetId"] for w in widgets if w.get("widgetType") == "Chart"]
    tables = [w["widgetId"] for w in widgets if w.get("widgetType") == "Table"]

    raw_steps: List[Tuple[str, str, str, Dict[str, Any], List[str], str]] = [
        ("step_01_open_sac", "Open SAC", "SAC_Tenant", {"prerequisite": story_init.sacEnvironmentPrerequisite}, [], "SAC tenant home page is open"),
        ("step_02_authenticate", "Authenticate", "SAC_Session", {"prerequisite": story_init.authenticationPrerequisite}, ["step_01_open_sac"], "Authenticated SAC session active"),
        ("step_03_create_story", "Create Story", "Story", {"action": story_init.storyCreation}, ["step_02_authenticate"], "New Story creation dialog opened"),
        ("step_04_select_story_type", "Select Story Type", "Story", {"storyType": story_init.storyType}, ["step_03_create_story"], f"{story_init.storyType} Story initialized"),
        ("step_05_select_data_model", "Select Data Model", "DataModel", {"modelTechnicalName": model_sel.modelTechnicalName}, ["step_04_select_story_type"], "CDS model attached to Story"),
        ("step_06_verify_model", "Verify Model", "DataModel", {"measures": len(model_sel.availableMeasures), "dimensions": len(model_sel.availableDimensions)}, ["step_05_select_data_model"], "Model fields verified"),
        ("step_07_configure_page", "Configure Page", "Page", {"pages": story_init.storyPageCreation}, ["step_06_verify_model"], "Page canvas & grid configured"),
        ("step_08_apply_theme", "Apply Theme", "Theme", {"storyName": story_init.storyName}, ["step_07_configure_page"], "Theme colors and fonts applied"),
        ("step_09_create_header", "Create Header", "StoryObjects", {"objectIds": [o["objectId"] for o in story_objects]}, ["step_08_apply_theme"], "Story header created"),
        ("step_10_create_filters", "Create Filters", "InputControls", {"controlIds": [c["controlId"] for c in input_controls]}, ["step_06_verify_model", "step_07_configure_page"], "Input controls bound"),
        ("step_11_create_kpis", "Create KPI Widgets", "KPIWidgets", {"widgetIds": kpis}, ["step_06_verify_model", "step_08_apply_theme"], "Numeric Point KPIs created"),
        ("step_12_create_charts", "Create Chart Widgets", "ChartWidgets", {"widgetIds": charts}, ["step_06_verify_model", "step_08_apply_theme"], "Analytical charts created"),
        ("step_13_create_tables", "Create Tables", "TableWidgets", {"widgetIds": tables}, ["step_06_verify_model", "step_08_apply_theme"], "Analytical tables created"),
        ("step_14_create_other_objects", "Create Other Objects", "StoryObjects", {"count": len(story_objects)}, ["step_09_create_header"], "Additional story objects placed"),
        ("step_15_configure_interactions", "Configure Interactions", "LinkedAnalysis", {"scope": "all_page_widgets"}, ["step_10_create_filters", "step_11_create_kpis", "step_12_create_charts", "step_13_create_tables"], "Linked analysis & filters wired"),
        ("step_16_apply_final_styling", "Apply Final Styling", "StylingPanel", {"widgetCount": len(widgets)}, ["step_11_create_kpis", "step_12_create_charts", "step_13_create_tables"], "Per-widget styling applied"),
        ("step_17_arrange_widgets", "Arrange Widgets", "LayoutEngine", {"widgetCount": len(widgets)}, ["step_16_apply_final_styling"], "Widget coordinates arranged"),
        ("step_18_validate", "Validate", "StoryValidator", {"totalWidgets": len(widgets)}, ["step_15_configure_interactions", "step_17_arrange_widgets"], "Zero layout or binding errors"),
        ("step_19_save_story", "Save Story", "Story", {"storyName": story_init.storyName, "saveLocation": story_init.saveLocation}, ["step_18_validate"], "Story saved in SAC repository"),
        ("step_20_capture_screenshot", "Capture Final Screenshot", "Viewport", {"filename": f"{story_init.storyName}.png"}, ["step_19_save_story"], "Final screenshot captured"),
    ]

    actions = [
        StoryConstructionAction(
            actionId=aid,
            actionName=aname,
            targetObject=target,
            parameters=params,
            dependencies=deps,
            preconditions=[f"completed:{d}" for d in deps] or ["browser_ready"],
            expectedResult=expected,
            verificationConditions=[f"verified:{aid}"],
        )
        for aid, aname, target, params, deps, expected in raw_steps
    ]
    dep_val = validate_action_dependencies(actions)
    return StoryConstructionPlan(
        planId=f"plan_{story_init.storyName.lower().replace(' ', '_')[:32]}",
        storyName=story_init.storyName,
        totalSteps=len(actions),
        actions=actions,
        dependencyValidation=dep_val,
    )
