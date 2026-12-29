"""
Comprehensive Versioned SAC-Compatible Dashboard Blueprint Generator.

Produces the full JSON blueprint containing:
A. Dashboard configuration (ID, name, CDS View, canvas 1440x900, grid, theme, pages, filters)
B. Widget configuration (ID, name, type, page, title, description, zIndex)
C. Data binding configuration (source model, CDS name, primary/secondary measures, dims, agg, formula, currency/unit, formatting)
D. Chart configuration (native SAC chart type, axes, series, labels, legend, tooltip, colors)
E. Complete explicit HEX styling configuration (no vague colour names)
F. Exact top-left coordinate positioning (x, y, width, height, zIndex) with zero overlap
G. SAC compatibility matrix (native | limited | manual | unsupported)
"""

from __future__ import annotations
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from agents.blueprint_schema import (
    DesignSystemTheme,
    LayoutSpec,
    build_field_registry_from_models,
)
from agents.blueprint_validator import (
    build_widget_execution_contract,
    normalize_global_filters,
    score_blueprint_quality,
    validate_sac_blueprint,
)
from agents.calculated_measures import derive_calculated_measures
from agents.sac_story_construction import (
    PageConfigurationSpec,
    StoryInitializationSpec,
    ThemeConfigurationSpec,
    build_input_controls_spec,
    build_model_selection_spec,
    build_story_construction_plan,
    build_story_objects_spec,
    enrich_widget_tri_spec,
    get_sac_property_capabilities,
)
from agents.classifier import ClassifiedModel
from agents.kpi_recommender import KpiRecommendation
from agents.wireframe_builder import DashboardFilterSpec, WireframeResponse
from utils.sac_visualization_registry import (
    REGISTRY_VERSION as SAC_REGISTRY_VERSION,
    SAC_VERIFIED_WIDGETS,
    resolve_sac_chart_type,
)


SAC_PAGES_META = [
    {"pageId": "executive", "title": "Executive"},
    {"pageId": "trend", "title": "Trend"},
    {"pageId": "sales_area", "title": "Sales Area"},
    {"pageId": "sales_team", "title": "Sales Team"},
    {"pageId": "customers", "title": "Customers"},
    {"pageId": "retention", "title": "Retention"},
    {"pageId": "products", "title": "Products"},
    {"pageId": "margin", "title": "Margin"},
    {"pageId": "returns_target", "title": "Returns & Target"},
    {"pageId": "billing_detail", "title": "Billing Detail"},
]


class SACBlueprintGenerator:
    """Builds a complete, versioned, SAC-compatible Dashboard Blueprint JSON."""

    BLUEPRINT_VERSION = "2.0.0"
    CANVAS_WIDTH = 1440
    CANVAS_HEIGHT = 900

    @staticmethod
    def _kpi_style() -> Dict[str, Any]:
        return {
            "backgroundColor": "#FFFFFF",
            "borderColor": "#D8E5F1",
            "borderWidth": 1,
            "borderRadius": 3,
            "boxShadow": "0 1px 2px rgba(18, 52, 90, 0.04)",
            "leftBorderColor": "#1769C2",
            "leftBorderWidth": 5,
            "titleFontFamily": "Inter, IBM Plex Sans, sans-serif",
            "titleFontSize": 12,
            "titleFontWeight": 500,
            "titleColor": "#20364D",
            "valueFontFamily": "Inter, IBM Plex Sans, sans-serif",
            "valueFontSize": 23,
            "valueFontWeight": 700,
            "valueColor": "#1769C2",
            "unitFontSize": 10,
            "unitColor": "#657C93",
            "legendFontSize": 11,
            "legendColor": "#657C93",
            "axisFontSize": 11,
            "axisColor": "#657C93",
            "positiveColor": "#13865C",
            "negativeColor": "#D04452",
            "neutralColor": "#718096",
            "hoverStyle": {
                "borderColor": "#1769C2",
                "leftBorderColor": "#2491E8",
                "boxShadow": "0 4px 14px rgba(0, 112, 192, 0.13)",
            },
        }

    @staticmethod
    def build_chart_builder_config(
        chart_type: str,
        measures: List[str],
        dimensions: List[str],
        filters: Optional[List[str]] = None,
        aggregation: str = "SUM",
        sorting: str = "DESC",
        ranking: Optional[Dict[str, Any]] = None,
        calculated_measures: Optional[List[str]] = None,
        drill_down_dimensions: Optional[List[str]] = None,
        hierarchies: Optional[List[str]] = None,
        data_labels: bool = False,
        legend_visible: bool = True,
        legend_position: str = "top",
        reference_lines: Optional[List[Dict[str, Any]]] = None,
        comparison_measures: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Build structured SAC Builder configuration for an individual chart."""
        return {
            "chartType": chart_type,
            "primaryMeasure": measures[0] if measures else None,
            "secondaryMeasures": measures[1:] if len(measures) > 1 else [],
            "dimensions": list(dimensions),
            "categoryAxis": dimensions[0] if dimensions else None,
            "valueAxis": measures[0] if measures else None,
            "series": list(measures),
            "colorDimension": dimensions[1] if len(dimensions) > 1 else (dimensions[0] if dimensions else None),
            "filters": list(filters or []),
            "sorting": {"field": measures[0] if measures else (dimensions[0] if dimensions else None), "direction": sorting},
            "ranking": ranking,
            "aggregation": aggregation,
            "calculatedMeasures": list(calculated_measures or []),
            "drillDownDimensions": list(drill_down_dimensions or dimensions[1:]),
            "hierarchies": list(hierarchies or []),
            "dataLabels": {"visible": data_labels, "position": "top"},
            "legend": {"visible": legend_visible, "position": legend_position},
            "referenceLines": list(reference_lines or []),
            "comparisonMeasures": list(comparison_measures or []),
        }

    @staticmethod
    def build_chart_styling_config(
        title: str,
        subtitle: str = "",
        width: int = 696,
        height: int = 240,
        measures: Optional[List[str]] = None,
        dimensions: Optional[List[str]] = None,
        primary_color: str = "#1769C2",
        background_color: str = "#FFFFFF",
        title_color: str = "#1769C2",
        title_font_size: int = 14,
        axis_color: str = "#657C93",
        legend_visible: bool = True,
        legend_position: str = "top",
        data_labels_visible: bool = False,
        number_format: str = "compact",
        decimal_precision: int = 2,
        border_radius: int = 4,
    ) -> Dict[str, Any]:
        """Build independent, complete HEX-based SAC Styling configuration for an individual chart."""
        palette = [primary_color, "#8DBCE8", "#163A5F", "#45A1D9", "#A8D5F2", "#5B83B4"]
        meas_list = measures or ["Primary Measure"]
        return {
            "general": {
                "chartBackgroundColor": background_color,
                "plotBackgroundColor": "#FFFFFF",
                "borderColor": "#D8E5F1",
                "borderWidth": 1,
                "borderRadius": border_radius,
                "padding": {"top": 12, "right": 14, "bottom": 12, "left": 14},
                "width": width,
                "height": height,
            },
            "title": {
                "visible": True,
                "text": title,
                "fontFamily": "Inter, IBM Plex Sans, sans-serif",
                "fontSize": title_font_size,
                "fontWeight": 600,
                "fontStyle": "normal",
                "color": title_color,
                "alignment": "left",
            },
            "subtitle": {
                "visible": bool(subtitle),
                "text": subtitle,
                "fontFamily": "Inter, IBM Plex Sans, sans-serif",
                "fontSize": 11,
                "fontWeight": 400,
                "color": "#657C93",
            },
            "axes": {
                "xAxisTitle": dimensions[0] if dimensions else "",
                "yAxisTitle": meas_list[0] if meas_list else "",
                "axisTitleFontFamily": "Inter, IBM Plex Sans, sans-serif",
                "axisTitleFontSize": 11,
                "axisTitleFontWeight": 600,
                "axisTitleColor": axis_color,
                "tickLabelFontFamily": "Inter, IBM Plex Sans, sans-serif",
                "tickLabelFontSize": 11,
                "tickLabelFontWeight": 400,
                "tickLabelColor": axis_color,
                "axisLineColor": "#CBD5E1",
                "gridlineColor": "#E2ECF5",
                "gridlineWidth": 1,
                "numberFormat": number_format,
                "min": None,
                "max": None,
            },
            "dataLabels": {
                "visible": data_labels_visible,
                "position": "top",
                "fontFamily": "Inter, IBM Plex Sans, sans-serif",
                "fontSize": 10,
                "fontWeight": 600,
                "color": "#20364D",
                "numberFormat": number_format,
                "decimalPrecision": decimal_precision,
            },
            "legend": {
                "visible": legend_visible,
                "position": legend_position,
                "alignment": "center",
                "fontFamily": "Inter, IBM Plex Sans, sans-serif",
                "fontSize": 11,
                "fontWeight": 500,
                "color": "#657C93",
            },
            "series": [
                {
                    "name": m_name,
                    "color": palette[i % len(palette)],
                    "borderColor": palette[i % len(palette)],
                    "borderWidth": 1,
                    "lineWidth": 2,
                    "markerType": "circle",
                    "markerSize": 6,
                    "fillOpacity": 0.9,
                }
                for i, m_name in enumerate(meas_list)
            ],
            "tooltip": {
                "visible": True,
                "backgroundColor": "#FFFFFF",
                "textColor": "#20364D",
                "fontFamily": "Inter, IBM Plex Sans, sans-serif",
                "fontSize": 11,
                "displayFields": list(dimensions or []) + list(meas_list),
                "numberFormat": number_format,
                "decimalPrecision": decimal_precision,
            },
        }

    @staticmethod
    def _chart_style() -> Dict[str, Any]:
        return {
            "backgroundColor": "#FFFFFF",
            "borderColor": "#D8E5F1",
            "borderWidth": 1,
            "borderRadius": 4,
            "boxShadow": "0 1px 3px rgba(18, 52, 90, 0.04)",
            "leftBorderColor": "#D8E5F1",
            "leftBorderWidth": 1,
            "titleFontFamily": "Inter, IBM Plex Sans, sans-serif",
            "titleFontSize": 14,
            "titleFontWeight": 600,
            "titleColor": "#1769C2",
            "valueFontFamily": "Inter, IBM Plex Sans, sans-serif",
            "valueFontSize": 12,
            "valueFontWeight": 600,
            "valueColor": "#20364D",
            "unitFontSize": 11,
            "unitColor": "#657C93",
            "legendFontSize": 11,
            "legendColor": "#657C93",
            "axisFontSize": 11,
            "axisColor": "#657C93",
            "positiveColor": "#13865C",
            "negativeColor": "#D04452",
            "neutralColor": "#718096",
            "seriesPalette": ["#1769C2", "#8DBCE8", "#163A5F", "#45A1D9", "#A8D5F2", "#5B83B4"],
            "hoverStyle": {
                "borderColor": "#1769C2",
                "boxShadow": "0 4px 12px rgba(23, 105, 194, 0.12)",
            },
        }

    def generate(
        self,
        model: ClassifiedModel,
        kpis: List[KpiRecommendation],
        wireframe: WireframeResponse,
        filters: List[DashboardFilterSpec],
        kpi_metadata_extras: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        extras = kpi_metadata_extras or {}
        widgets_bp: List[Dict[str, Any]] = []

        # 1. KPI Widgets across top horizontal strip (exact non-overlapping coordinates)
        kpi_list = kpis[:7]
        kpi_count = max(1, len(kpi_list))
        margin_x = 16
        gap_x = 8
        avail_w = self.CANVAS_WIDTH - (margin_x * 2) - (gap_x * (kpi_count - 1))
        kpi_w = int(avail_w / kpi_count)
        kpi_y = 148
        kpi_h = 90

        for idx, kpi in enumerate(kpi_list):
            ex = extras.get(kpi.kpi_id, {})
            x = margin_x + idx * (kpi_w + gap_x)
            sec_meas = ex.get("secondary_measure") or (kpi.source_measures[1] if len(kpi.source_measures) > 1 else None)
            widgets_bp.append({
                "widgetId": kpi.kpi_id,
                "widgetName": kpi.kpi_name,
                "widgetType": "KPI",
                "dashboardPage": "Executive",
                "displayTitle": kpi.kpi_name,
                "description": kpi.business_explanation,
                "position": {
                    "x": x,
                    "y": kpi_y,
                    "width": kpi_w,
                    "height": kpi_h,
                    "zIndex": 2,
                },
                "dataBinding": {
                    "sourceModel": model.display_name,
                    "cdsTechnicalName": model.model_id,
                    "primaryMeasure": kpi.source_measure,
                    "secondaryMeasure": sec_meas,
                    "additionalMeasures": kpi.source_measures[2:] if len(kpi.source_measures) > 2 else [],
                    "selectedDimensions": kpi.suitable_dimensions,
                    "aggregationMethod": kpi.aggregation,
                    "formula": kpi.formula,
                    "filters": [f.field for f in filters[:4]],
                    "sorting": {"field": kpi.source_measure, "direction": "DESC"},
                    "ranking": None,
                    "currency": kpi.currency_field or kpi.unit,
                    "unit": kpi.unit or kpi.unit_field,
                    "decimalPrecision": ex.get("decimal_precision", 1 if kpi.format_hint == "percent" else 2),
                    "numberFormatting": kpi.format_hint,
                    "timeDimension": next((d.technical_name for d in model.time_dimensions), None),
                    "comparisonPeriod": ex.get("comparison_logic", "Latest Period vs Period Avg"),
                },
                "chartConfig": {
                    "sacChartType": "Numeric Point",
                    "sacWidgetId": "numeric_point",
                    "categoryAxis": None,
                    "valueAxis": kpi.source_measure,
                    "series": [kpi.source_measure],
                    "measures": kpi.source_measures or [kpi.source_measure],
                    "dimensions": [],
                    "aggregation": kpi.aggregation,
                    "sorting": "NONE",
                    "dataLabels": True,
                    "legendVisible": False,
                    "legendPosition": "none",
                    "tooltipConfig": {"showVariance": True, "showComparison": True},
                    "axisTitles": {"x": None, "y": None},
                    "axisFormatting": kpi.format_hint,
                    "gridlinesVisible": False,
                    "colors": ["#1769C2", "#13865C", "#D04452", "#718096"],
                    "chartTitle": kpi.kpi_name,
                    "chartSubtitle": kpi.unit or kpi.currency_field or "",
                },
                "style": self._kpi_style(),
                "kpiConfig": {
                    "kpiCategory": "percentage" if kpi.format_hint == "percent" else ("currency" if kpi.format_hint == "currency" else ("count" if kpi.aggregation in ("COUNT", "COUNT_DISTINCT") else "absolute")),
                    "prefix": "",
                    "suffix": "%" if kpi.format_hint == "percent" else "",
                    "conditionalFormatting": {"positiveColor": "#13865C", "negativeColor": "#D04452", "neutralColor": "#718096"},
                    "thresholds": [],
                    "comparison": {
                        "available": bool(kpi.intelligence_decision and kpi.intelligence_decision.comparison_meaningful),
                        "comparisonMeasure": kpi.intelligence_decision.comparison_metric if kpi.intelligence_decision else None,
                    },
                    "target": None,
                    "variance": {"available": False},
                    "businessDirection": kpi.intelligence_decision.business_direction if kpi.intelligence_decision else "unclassified",
                    "trendRepresentation": kpi.intelligence_decision.trend_representation if kpi.intelligence_decision else "arrow_with_pct",
                    "semanticColorRule": kpi.intelligence_decision.semantic_color_rule if kpi.intelligence_decision else {},
                    "businessInterpretation": kpi.intelligence_decision.business_interpretation if kpi.intelligence_decision else "",
                    "llmDecision": kpi.intelligence_decision.model_dump() if kpi.intelligence_decision else None,
                    "comparisonContract": ex.get("comparison_contract"),
                    "validationStatus": kpi.validation_status,
                },
                "executionContract": build_widget_execution_contract(
                    widget_id=kpi.kpi_id,
                    widget_type="KPI",
                    source_model=model.model_id,
                    measures=kpi.source_measures or [kpi.source_measure],
                    dimensions=kpi.suitable_dimensions,
                    aggregation=kpi.aggregation,
                ),
                "sacCompatibility": {
                    "status": "native",
                    "sacWidgetId": "numeric_point",
                    "sacDisplayName": SAC_VERIFIED_WIDGETS["numeric_point"].sac_name,
                    "notes": "Supported natively in SAC as Numeric Point chart with variance & reference line.",
                    "limitations": ["Inline angular sparkline requires SAC custom widget or adjacent mini-line chart if recreated verbatim in SAC."],
                    "manualSteps": [
                        f"Insert Numeric Point chart bound to CDS View {model.model_id}.",
                        f"Bind Primary Value to {kpi.source_measure} ({kpi.aggregation}).",
                        "Set Left Border Width = 5px (#1769C2) in Styling Panel.",
                    ],
                },
            })

        # 2. Chart & Table Widgets from Wireframe Pages
        story_pages = (wireframe.story or {}).get("pages", [])
        for p_idx, page in enumerate(story_pages):
            page_title = page.get("title") or f"Page {p_idx + 1}"
            page_widgets = page.get("widgets") or []
            chart_widgets = [w for w in page_widgets if w.get("type") != "numeric_point"]

            for w_idx, w in enumerate(chart_widgets):
                raw_type = w.get("type", "bar_column")
                resolved_type, was_remapped, remap_reason = resolve_sac_chart_type(raw_type)
                sac_meta = SAC_VERIFIED_WIDGETS.get(resolved_type)

                # Assign clean 2-column / 3-column grid coordinates below KPI strip
                row_idx = w_idx // 2
                col_idx = w_idx % 2
                w_width = 696
                w_height = 240
                wx = 16 + col_idx * (w_width + 16)
                wy = 250 + row_idx * (w_height + 12)

                dims = w.get("bindings", {}).get("dimensions", [])
                meas = w.get("bindings", {}).get("measures", [])
                w_title = w.get("title") or f"{', '.join(meas) or 'Metric'} by {', '.join(dims) or 'Category'}"
                ranking_cfg = {"topN": 10} if len(dims) == 1 and resolved_type == "bar_column" else None
                legend_vis = len(meas) > 1 or resolved_type in ("donut", "pie", "stacked_bar_column")
                legend_pos = "right" if resolved_type in ("donut", "pie") else "top"
                data_lbls = resolved_type in ("donut", "pie", "waterfall")

                widget_entry: Dict[str, Any] = {
                    "widgetId": w.get("id") or f"w_{p_idx}_{w_idx}",
                    "widgetName": w_title,
                    "widgetType": "Table" if resolved_type == "table" else "Chart",
                    "dashboardPage": page_title,
                    "displayTitle": w_title,
                    "description": f"SAC {sac_meta.sac_name if sac_meta else resolved_type} widget on {page_title}.",
                    "position": {
                        "x": wx,
                        "y": wy,
                        "width": w_width,
                        "height": w_height,
                        "zIndex": 2,
                    },
                    "dataBinding": {
                        "sourceModel": model.display_name,
                        "cdsTechnicalName": model.model_id,
                        "primaryMeasure": meas[0] if meas else None,
                        "secondaryMeasure": meas[1] if len(meas) > 1 else None,
                        "additionalMeasures": meas[2:] if len(meas) > 2 else [],
                        "selectedDimensions": dims,
                        "aggregationMethod": "SUM",
                        "formula": None,
                        "filters": [f.field for f in filters[:4]],
                        "sorting": {"field": meas[0] if meas else (dims[0] if dims else None), "direction": "DESC"},
                        "ranking": ranking_cfg,
                        "currency": next((m.currency_field for m in model.measures if m.technical_name in meas and m.currency_field), None),
                        "unit": next((m.unit or m.unit_field for m in model.measures if m.technical_name in meas and (m.unit or m.unit_field)), None),
                        "decimalPrecision": 2,
                        "numberFormatting": "compact",
                        "timeDimension": next((d for d in dims if any(td.technical_name == d for td in model.time_dimensions)), None),
                        "comparisonPeriod": None,
                    },
                    "builderConfig": self.build_chart_builder_config(
                        chart_type=resolved_type,
                        measures=meas,
                        dimensions=dims,
                        filters=[f.field for f in filters[:4]],
                        aggregation="SUM",
                        sorting="DESC",
                        ranking=ranking_cfg,
                        data_labels=data_lbls,
                        legend_visible=legend_vis,
                        legend_position=legend_pos,
                    ),
                    "styling": self.build_chart_styling_config(
                        title=w_title,
                        width=w_width,
                        height=w_height,
                        measures=meas,
                        dimensions=dims,
                        legend_visible=legend_vis,
                        legend_position=legend_pos,
                        data_labels_visible=data_lbls,
                    ),
                    "chartConfig": {
                        "sacChartType": sac_meta.sac_name if sac_meta else resolved_type,
                        "sacWidgetId": resolved_type,
                        "categoryAxis": dims[0] if dims else None,
                        "valueAxis": meas[0] if meas else None,
                        "series": meas,
                        "measures": meas,
                        "dimensions": dims,
                        "aggregation": "SUM",
                        "sorting": "DESC",
                        "dataLabels": data_lbls,
                        "legendVisible": legend_vis,
                        "legendPosition": legend_pos,
                        "tooltipConfig": {"trigger": "axis" if resolved_type != "donut" else "item", "backgroundColor": "#FFFFFF", "borderColor": "#1769C2"},
                        "axisTitles": {"x": dims[0] if dims else "", "y": meas[0] if meas else ""},
                        "axisFormatting": "compact",
                        "gridlinesVisible": resolved_type not in ("donut", "pie", "table"),
                        "colors": ["#1769C2", "#8DBCE8", "#163A5F", "#45A1D9"],
                        "chartTitle": w_title,
                        "chartSubtitle": f"{model.model_id}",
                    },
                    "style": self._chart_style(),
                    "executionContract": build_widget_execution_contract(
                        widget_id=w.get("id") or f"w_{p_idx}_{w_idx}",
                        widget_type="Table" if resolved_type == "table" else "Chart",
                        source_model=model.model_id,
                        measures=meas,
                        dimensions=dims,
                        aggregation="SUM",
                        chart_type=resolved_type,
                    ),
                    "sacCompatibility": {
                        "status": "limited" if was_remapped else "native",
                        "sacWidgetId": resolved_type,
                        "sacDisplayName": sac_meta.sac_name if sac_meta else resolved_type,
                        "notes": sac_meta.notes if sac_meta else "Verified native SAC widget.",
                        "limitations": [remap_reason] if was_remapped and remap_reason else [],
                        "manualSteps": [
                            f"Add {sac_meta.sac_name if sac_meta else resolved_type} widget bound to {model.model_id}.",
                            f"Set Dimension(s): {', '.join(dims) or 'None'} | Measure(s): {', '.join(meas) or 'None'}.",
                        ],
                    },
                }
                if resolved_type == "table":
                    clean_meas = [m for m in meas if m not in dims]
                    all_cols = dims + clean_meas
                    widget_entry["tableConfig"] = {
                        "dimensions": dims,
                        "measures": clean_meas,
                        "columnOrder": all_cols,
                        "columnVisibility": {c: True for c in all_cols},
                        "columnWidths": {c: 140 for c in all_cols},
                        "drillDown": dims[1:],
                        "sorting": {"field": clean_meas[0] if clean_meas else (dims[0] if dims else None), "direction": "DESC"},
                        "conditionalFormatting": {"enabled": True, "positiveColor": "#13865C", "negativeColor": "#D04452"},
                        "numberFormat": "compact",
                        "currencyAndUnitFormats": {"currency": widget_entry["dataBinding"]["currency"], "unit": widget_entry["dataBinding"]["unit"]},
                        "totals": {"showTotalRow": True, "showSubtotals": False},
                        "fontFamily": "Inter, IBM Plex Sans, sans-serif",
                        "headerColor": "#102A43",
                        "rowColor": "#20364D",
                        "width": w_width,
                        "height": w_height,
                        "sacCompatibility": widget_entry["sacCompatibility"],
                    }
                widgets_bp.append(widget_entry)

        calculated_measures_bp = [cm.model_dump() for cm in derive_calculated_measures(model)]
        data_model_registry = build_field_registry_from_models([model]).model_dump()
        layout_spec = LayoutSpec(
            canvasWidth=self.CANVAS_WIDTH,
            canvasHeight=self.CANVAS_HEIGHT,
            pageNavigation=SAC_PAGES_META,
        ).model_dump()
        design_system = DesignSystemTheme().model_dump()
        normalized_filters = normalize_global_filters(filters, model.model_id, {model.model_id: model})
        tri_widgets = [enrich_widget_tri_spec(w, idx) for idx, w in enumerate(widgets_bp)]
        story_name = f"{model.display_name} — Enterprise SAC Dashboard"
        story_init = StoryInitializationSpec(
            storyName=story_name,
            storyDescription=f"SAC-compatible dashboard blueprint generated from SAP CDS Consumption View {model.model_id}.",
            storyPageCreation=[p["title"] for p in SAC_PAGES_META],
        )
        model_sel = build_model_selection_spec([model])
        page_cfg = PageConfigurationSpec(canvasDimensions={"width": self.CANVAS_WIDTH, "height": self.CANVAS_HEIGHT})
        theme_cfg = ThemeConfigurationSpec()
        input_controls = build_input_controls_spec(normalized_filters)
        story_objects = build_story_objects_spec(story_name, model.display_name)
        story_plan = build_story_construction_plan(story_init, model_sel, tri_widgets, input_controls, story_objects)

        bp_out = {
            "blueprintVersion": self.BLUEPRINT_VERSION,
            "sacRegistryVersion": SAC_REGISTRY_VERSION,
            "storyInitialization": story_init.model_dump(),
            "modelSelection": model_sel.model_dump(),
            "pageConfiguration": page_cfg.model_dump(),
            "themeConfiguration": theme_cfg.model_dump(),
            "inputControls": input_controls,
            "storyObjects": story_objects,
            "capabilityRegistry": get_sac_property_capabilities(),
            "storyConstructionPlan": story_plan.model_dump(),
            "dashboard": {
                "dashboardId": f"sac_bp_{model.model_id.lower()}",
                "dashboardName": story_name,
                "description": story_init.storyDescription,
                "sourceCdsView": model.display_name,
                "sourceTechnicalName": model.model_id,
                "createdAt": datetime.now(timezone.utc).isoformat(),
                "canvasWidth": self.CANVAS_WIDTH,
                "canvasHeight": self.CANVAS_HEIGHT,
                "gridLayout": {"columns": 12, "gutterPx": 8, "kpiRowHeightPx": 90},
                "backgroundColor": "#F4F8FD",
                "filterPanelBackgroundColor": "#EAF3FA",
                "headerBackgroundColor": "#102A43",
                "theme": "Royal Blue Enterprise (PowerPoint SAC Reference)",
                "pageNavigation": SAC_PAGES_META,
                "globalFilters": [f.model_dump() for f in filters],
                "widgetCount": len(tri_widgets),
                "blueprintVersion": self.BLUEPRINT_VERSION,
            },
            "globalFiltersNormalized": normalized_filters,
            "dataModel": data_model_registry,
            "layout": layout_spec,
            "designSystem": design_system,
            "calculatedMeasures": calculated_measures_bp,
            "widgets": tri_widgets,
            "sacCompatibilitySummary": {
                "nativeCount": sum(1 for w in widgets_bp if w["sacCompatibility"]["status"] == "native"),
                "limitedCount": sum(1 for w in widgets_bp if w["sacCompatibility"]["status"] == "limited"),
                "manualCount": sum(1 for w in widgets_bp if w["sacCompatibility"]["status"] == "manual"),
                "unsupportedCount": sum(1 for w in widgets_bp if w["sacCompatibility"]["status"] == "unsupported"),
                "importDisclaimer": "This JSON is an internal SAC Builder Blueprint specification. Individual SAC tenants require story creation via SAC UI or authorized Story REST API.",
            },
        }
        val_res = validate_sac_blueprint(bp_out, {model.model_id: model})
        q_score = score_blueprint_quality(bp_out, val_res)
        bp_out["validationResult"] = val_res.model_dump()
        bp_out["qualityScore"] = q_score.model_dump()
        return bp_out
