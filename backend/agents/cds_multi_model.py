"""
Multi-CDS Model Intelligence Services:
- ChartRecommendationService: independent, SAC-compatible, deduplicated chart recommendations per CDS model.
- CrossModelAnalyzer: discovers shared dimensions/keys, currency/unit & grain compatibility across models.
- MultiDashboardGenerator: validates user-composed dashboards (Option A, B, or C) and generates
  independent specifications & versioned SAC-compatible Blueprints per dashboard.
"""

from __future__ import annotations
from datetime import datetime, timezone
import json
import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple
import uuid
from pydantic import BaseModel, Field

logger = logging.getLogger("cds_multi_model")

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
from agents.business_naming import (
    _validate_business_title,
    build_deterministic_chart_title,
    build_grounded_chart_insight,
    clean_dashboard_text,
    contains_technical_token,
    detect_business_domain,
    enrich_chart_titles_with_llm,
)
from agents.calculated_measures import derive_calculated_measures
from agents.cds_understanding import DataUnderstandingReport
from agents.classifier import Additivity, ClassifiedModel, ClassifiedRole, DimensionCategory
from agents.kpi_recommender import KpiRecommendation, _kpi_priority
from agents.kpi_scoring import CustomKpiInput, KPIDefinitionValidator
from agents.sac_blueprint_generator import SACBlueprintGenerator
from agents.wireframe_builder import DashboardFilterSpec, WireframeResponse
from agents.cds_metadata_context import _infer_time_granularity, bucket_cardinality
from agents.synthetic_data import synthetic_sample_prompt
from utils.field_semantics import is_sensitive_name
from clients.llm_client import AIExecutionTraceEntry, generate_recommendation_with_meta
from utils.sac_visualization_registry import (
    DISALLOWED_OR_ALIAS_REMAPS,
    REGISTRY_VERSION as SAC_REGISTRY_VERSION,
    SAC_VERIFIED_WIDGETS,
    get_capability_registry,
    resolve_sac_chart_type,
)


class VisualizationDecision(BaseModel):
    recommendedWidget: str
    businessQuestion: str
    dimensions: List[str] = Field(default_factory=list)
    measures: List[str] = Field(default_factory=list)
    aggregation: Dict[str, str] = Field(default_factory=dict)
    chartConfiguration: Dict[str, Any] = Field(default_factory=dict)
    reasoning: str
    alternativeVisualizations: List[str] = Field(default_factory=list)
    sacCompatibility: str = "supported"
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)


class ChartRecommendationItem(BaseModel):
    chart_id: str
    source_model_id: str
    source_model_name: str
    chart_type: str
    sac_display_name: str
    measure: str
    secondary_measure: Optional[str] = None
    dimensions: List[str] = Field(default_factory=list)
    aggregation: str = "SUM"
    title: str
    businessTitle: str = ""
    businessDescription: str = ""
    technicalMeasureName: str = ""
    technicalDimensionName: Optional[str] = None
    subtitle: str = ""
    analytical_question: str = ""
    business_purpose: str
    business_interpretation: str = ""
    comparison_logic: str = "Category ranking"
    sorting: str = "DESC"
    axis_labels: Dict[str, str] = Field(default_factory=dict)
    number_format: str = "compact_currency"
    tooltip_fields: List[str] = Field(default_factory=list)
    legend_visible: bool = True
    legend_position: str = "top"
    suitability_score: float = 85.0
    story_layer: str = "supporting"  # "primary" | "supporting"
    col_span: int = 4                # 6 for primary row (2x6), 4 for supporting row (3x4)
    sac_compatible: bool = True
    sac_notes: str = ""
    was_remapped: bool = False
    is_custom: bool = False
    selectionSource: str = "llm"  # llm | deterministic_fallback
    visualizationDecision: Optional[VisualizationDecision] = None


class CrossModelRelationship(BaseModel):
    relationship_id: str
    source_model: str
    target_model: str
    relationship_fields: List[str] = Field(default_factory=list)
    cardinality: str = "N:M"
    currency_compatible: bool = True
    grain_compatible: bool = True
    validation_status: str = "valid"  # valid | warning | incompatible
    rationale: str


class UserDashboardWidgetConfig(BaseModel):
    widget_id: str
    kind: str                          # "kpi" | "chart"
    source_model_id: str
    size: str = "third"                # "third" | "wide" | "full" (charts) or "kpi"
    kpi: Optional[Dict[str, Any]] = None
    chart: Optional[Dict[str, Any]] = None


class UserDashboardConfig(BaseModel):
    dashboard_id: str
    name: str
    description: str = ""
    layout_mode: str = "custom"        # "per_model" | "consolidated" | "custom"
    widgets: List[UserDashboardWidgetConfig] = Field(default_factory=list)
    accepted_filters: List[Dict[str, Any]] = Field(default_factory=list)


class ChartRecommendationService:
    """
    Recommends semantically diverse, non-duplicate, SAC-compatible analytical charts
    for a single CDS model.

    Enforces semantic duplicate prevention:
    - At most ONE donut/pie chart per measure (reserved for the best proportional mix
      dimension, such as Distribution Channel or Segment — never repeated across
      Company Code, Sales Org, and Distribution Channel).
    - Rotates across complementary measures (revenue, volume/quantity, cost/margin)
      and chart types (combo, line, bar ranking, donut share, analytical table) so
      every chart answers a distinct business question.
    """

    def __init__(self):
        self.last_execution_traces: List[AIExecutionTraceEntry] = []
        self.last_dashboard_profile: Dict[str, Optional[str]] = {}

    def recommend(
        self,
        model: ClassifiedModel,
        understanding: DataUnderstandingReport,
        max_charts: int = 6,
        prepared_context: Optional[Dict[str, Any]] = None,
        deadline_monotonic: Optional[float] = None,
        synthetic_sample: Optional[Dict[str, Any]] = None,
        min_charts: Optional[int] = None,
    ) -> List[ChartRecommendationItem]:
        """
        `min_charts` lets the LLM choose the number of charts between `min_charts` and
        `max_charts`. Its order and row placement are then kept, and it is asked again only
        when fewer than `min_charts` valid charts came back. Without it the target is
        `max_charts`. The LLM's own dashboard title is kept in `last_dashboard_profile`.
        """
        self.last_execution_traces = []
        self.last_dashboard_profile = {"title": None, "subtitle": None, "count_rationale": None}
        chart_trace = AIExecutionTraceEntry(component_name="chart_recommendations", status="fallback")
        prof_dims = {d.technical_name: d for d in understanding.dimension_profiles}
        meas_candidates = [
            m for m in model.measures
            if not m.is_hidden and m.kpi_suitable and m.additivity != Additivity.NON_ADDITIVE
        ]
        if not meas_candidates:
            meas_candidates = [m for m in model.measures if not m.is_hidden][:3]
        if not meas_candidates:
            return []

        # Only measures the dashboard can calculate are offered to the LLM or accepted from it.
        chartable = [m for m in model.measures if not m.is_hidden and (m.calculation or {}).get("mode") != "NONE"]
        meas_map = {m.technical_name: m for m in chartable}
        dim_map = {d.technical_name: d for d in [*model.time_dimensions, *model.dimensions] if not d.is_hidden}

        def _is_meaningless_chart_dim(d_obj) -> bool:
            if not d_obj:
                return True
            if d_obj.dimension_category in (DimensionCategory.DOCUMENT, DimensionCategory.CURRENCY_UNIT):
                return True
            low = d_obj.technical_name.lower()
            if any(tok in low for tok in ("uuid", "guid", "documentitem", "billingdocument", "salesdocument", "purchaseorder")) and d_obj.is_key:
                return True
            dp = prof_dims.get(d_obj.technical_name)
            if dp and d_obj.is_key and dp.uniqueness_ratio >= 0.9 and dp.cardinality >= 12:
                return True
            return False

        # Try LLM Business Dashboard Designer first (strictly metadata-only: 0 data rows)
        llm_recs: List[ChartRecommendationItem] = []
        cap_reg = get_capability_registry()
        try:
            domain = detect_business_domain(model)
            hierarchies = [
                {"technical_name": f.technical_name, "label": f.label}
                for f in model.fields if not f.is_hidden and f.role == ClassifiedRole.HIERARCHY
            ]
            calc_defs = [
                {"name": cm.name, "formula": cm.formula, "output_data_type": cm.output_data_type, "output_unit_or_currency": cm.output_unit_or_currency}
                for cm in derive_calculated_measures(model)
            ]
            meta_ctx = {
                "model_id": model.model_id,
                "display_name": model.display_name,
                "business_context": domain,
                "dashboard_objective": f"Executive analytical dashboard for {model.display_name}",
                # Flags only: the periods and years themselves are values from SAP records.
                "time_coverage": {
                    "has_time_dimension": bool(understanding.time_coverage.get("has_time_dimension")),
                    "primary_time_field": understanding.time_coverage.get("primary_time_field"),
                },
                "comparison_feasibility": {
                    k: v for k, v in understanding.comparison_feasibility.items() if isinstance(v, bool)
                },
                "hierarchies": hierarchies,
                "calculated_measures": calc_defs,
                "measures": [
                    {
                        "technical_name": m.technical_name,
                        "label": m.label,
                        "description": m.description or m.label,
                        "data_type": m.data_type,
                        "semantic_type": m.semantic_type,
                        "additivity": m.additivity.value if m.additivity else "undetermined",
                        "aggregation": (m.calculation or {}).get("mode") or m.aggregation or "SUM",
                        "currency_or_unit": m.currency_field or m.unit_field or m.unit,
                    }
                    for m in chartable
                ],
                "dimensions": [
                    {
                        "technical_name": d.technical_name,
                        "label": d.label,
                        "description": d.description or d.label,
                        "data_type": d.data_type,
                        "category": d.dimension_category.value if d.dimension_category else "other",
                        "is_key": d.is_key,
                        "cardinality_bucket": bucket_cardinality(
                            prof_dims[d.technical_name].cardinality if d.technical_name in prof_dims else None
                        ),
                    }
                    for d in dim_map.values()
                ],
                "allowed_sac_chart_types": sorted(
                    ct for ct in (cap_reg.get("implemented_ids") or SAC_VERIFIED_WIDGETS.keys())
                    if ct != "table"
                ),
            }
            sys_p = (
                "You are a senior Business Intelligence Consultant and SAP Analytics Cloud Architect advising executives.\n"
                "Core question before choosing ANY chart: 'If I were the business manager responsible for this process, "
                "which charts would I absolutely need to monitor to understand performance, identify problems, and make better decisions?'\n"
                + (
                    (
                        f"Return EXACTLY {max_charts} charts: the {max_charts} that help this customer most to see performance, find the "
                        "cause of a change and decide what to do. Think of more candidates first, then keep only the best. "
                        if min_charts == max_charts else
                        f"YOU decide how many charts this model deserves: between {min_charts} and {max_charts}. Few measures and "
                        f"dimensions -> {min_charts}; several distinct business questions -> more. "
                    ) +
                    "Every chart must answer a question no other chart or KPI answers. Return them in reading order, most important first, "
                    "and explain the choice in `count_rationale`. "
                    f"Never return fewer than {min_charts} charts: use other dimensions, a time trend or a second measure before stopping. "
                    "Mark 2 charts as primary. NEVER fabricate metrics, fields, or calculations:\n"
                    if min_charts else
                    "Select up to 5 business-critical, non-redundant charts organized in a 2+3 business-first hierarchy "
                    "(recommend fewer if fewer genuinely useful insights exist; NEVER fabricate metrics, fields, or calculations):\n"
                ) +
                "- ROW 1 — 2 PRIMARY charts (highest business importance, decision value, and overall performance/risk).\n"
                f"- ROW 2 — {min(5, max_charts) - 2} SUPPORTING charts that explain WHY the primary results occur (contributing factors, entity/product/org breakdowns, bottlenecks/exceptions). Do NOT repeat the primary chart.\n\n"
                "Think in this order:\n"
                "1. Infer the business process, operational risks, bottlenecks, and key decisions from sanitized metadata ONLY (0 data rows).\n"
                "2. Prioritize relevant business categories ONLY where supported by actual fields: "
                "(a) performance & target achievement, (b) historical trends & growth, (c) financial performance, "
                "(d) operational efficiency, (e) delays/overdue items & bottlenecks, (f) customer/supplier/product performance, "
                "(g) risk & exception monitoring, (h) geographic/organizational performance.\n"
                "3. For each question first pick the measure and dimension(s), then the chart type that fits THEM best. Look at whether a "
                "dimension is time, its cardinality bucket, how many dimensions and measures the question needs, and the measure's aggregation:\n"
                "   - `line` / `area`: one measure over time. `combination_column_line`: two measures over time or per category.\n"
                "   - `heat_map`: where or when a measure is high or low across EXACTLY 2 dimensions, e.g. region x month or channel x "
                "product line. Return both in `dimensions`; both with low or medium cardinality.\n"
                "   - `waterfall`: which members of ONE non-time dimension raised or lowered the total from prior year to current year. "
                "SUM measures only.\n"
                "   - `donut` or `pie`: share of a total for ONE low-cardinality dimension (2-6 values), non-time, SUM measures only. "
                "`pie` for 2-4 values, `donut` for more. At most one of the two per dashboard, unless the metadata offers little else.\n"
                "   - `stacked_bar_column` / `stacked_area`: how parts make up each month or category. EXACTLY 2 dimensions, the one with "
                "fewer values second; SUM measures only. `stacked_area` needs a time dimension first.\n"
                "   - `scatterplot`: relationship of 2 measures across customers, products or other entities; `measure` and "
                "`secondary_measure`, never on time.\n"
                "   - `bullet`: actual against target, plan or budget. Only if the metadata has such a target field; put it in `secondary_measure`.\n"
                "   - `bar_column`: ranking or comparison of one measure by one dimension.\n"
                "   VARIETY: use a different chart type for each chart wherever the metadata supports it, "
                "and not more than one plain `bar_column`. With 2 suitable dimensions include a `heat_map`; with a SUM measure "
                "that has a prior year include a `waterfall`. Do NOT force a type whose measures or dimensions are missing.\n"
                "   NEVER use `donut`, `pie`, `waterfall` or `scatterplot` on a time dimension, or `donut`/`pie` for rankings. "
                "Never stack independent monetary measures into 100%.\n"
                "4. DASHBOARD-LEVEL REVIEW (evaluate all charts collectively before returning):\n"
                "   - Ensure every chart answers a DISTINCT business question, using diverse chart types and diverse dimensions.\n"
                "   - At most 2 charts from the same basic visualization family (e.g., comparison, trend, distribution, relationship) "
                "unless metadata genuinely limits valid alternatives.\n"
                "   - Never use `area` when fill implies misleading cumulation.\n"
                "5. STRICT TABLE EXCLUSION: NEVER recommend `table`, `scorecard`, or `reconciliation_table` as one of the charts.\n"
                "6. CUSTOMER-FACING DIMENSIONS: Prefer human-readable name/description dimensions (e.g., customer name, organization description, product description) over opaque technical IDs/codes whenever available in the metadata. NEVER use UUIDs or document numbers as primary chart dimensions.\n"
                "7. Enforce compatible currencies and aggregations (never SUM non-additive measures, never mix incompatible currencies).\n"
                "8. Write concise, descriptive enterprise `businessTitle`s (3-8 words, max 60 chars) — NOT conversational questions.\n"
                "   - Lead with the measure, followed by the dimension (e.g., 'Sales Revenue by Region', 'Gross Margin by Product Category', "
                "'Sales Revenue by Customer', 'Cost of Goods Sold by Material Group').\n"
                "   - For time-based charts, use 'Monthly', 'Quarterly', or 'Yearly' (e.g., 'Monthly Net Sales Performance', 'Gross Margin by Year').\n"
                "   - A `waterfall` title says what changed ('Change in Net Sales by Product Line'); a chart with 2 dimensions names both "
                "('Net Sales by Region and Month').\n"
                "   - Avoid generic titles like 'Performance Analysis' or 'Data Distribution', raw CDS field names, or invented meanings.\n"
                "   - The reader is a customer who has never seen SAP. Use everyday business words: 'Customer' not 'Sold-to Party', "
                "'Product Line' not 'Material Group' or 'Hierarchy L1', 'Sales Region' not 'Sales Organization', 'Net Sales' not 'Net Amount'. "
                "No currency codes, no abbreviations, no words like 'flat', 'query', 'view', 'item' or 'CDS'.\n"
                "   - Also return `dashboard_title` (2-5 words naming the business topic, e.g. 'Sales and Margin Performance') and "
                "`dashboard_subtitle` (max 55 characters, what the reader learns), under the same rules.\n"
                "Charts with a time dimension or a category show the current year next to the prior year, with growth %. "
                "Use the provided coarse cardinality buckets (`low`, `medium`, `high`) to avoid dimensions with too many values.\n"
                "9. Return ONLY valid JSON: {\"dashboard_title\": ..., \"dashboard_subtitle\": ..., \"count_rationale\": ..., "
                "\"business_process_summary\": ..., \"target_audience\": ..., \"charts\": [{"
                "\"analytical_question\": ..., \"business_objective\": ..., \"businessTitle\": ..., \"businessDescription\": ..., "
                "\"business_purpose\": ..., \"chart_type\": ..., \"measure\": ..., \"secondary_measure\": null|string, "
                "\"dimensions\": [...], \"aggregation\": \"SUM\"|\"AVG\"|\"COUNT_DISTINCT\", "
                "\"business_importance_score\": 0-100, \"business_justification\": ..., "
                "\"story_layer\": \"primary\"|\"supporting\", \"selection_reason\": ..., "
                "\"expected_insight\": ..., \"alternativeVisualizations\": [...]}]}."
            )
            chart_prompt = (
                f"Sanitized CDS Metadata (0 data rows from SAP):\n{json.dumps(meta_ctx, indent=2)}"
                + synthetic_sample_prompt(synthetic_sample)
            )
            llm_res = generate_recommendation_with_meta(
                sys_p,
                chart_prompt,
                deadline_monotonic=deadline_monotonic,
            ) if deadline_monotonic is not None else generate_recommendation_with_meta(
                sys_p,
                chart_prompt,
            )
            chart_trace.latency_ms = llm_res.latency_ms
            chart_trace.attempts = llm_res.attempts
            chart_trace.fallback_used = llm_res.fallback_used
            chart_trace.skipped_due_to_circuit = bool(getattr(llm_res, "skipped_due_to_circuit", False))
            chart_trace.error_category = llm_res.error_category
            chart_trace.http_status = getattr(llm_res, "http_status", None)
            chart_trace.input_tokens = llm_res.input_tokens
            chart_trace.output_tokens = llm_res.output_tokens
            chart_trace.stage_deadline_seconds = getattr(llm_res, "stage_deadline_seconds", None)
            chart_trace.stage_elapsed_ms = float(getattr(llm_res, "stage_elapsed_ms", 0.0) or 0.0)
            chart_trace.remaining_budget_ms = getattr(llm_res, "remaining_budget_ms", None)
            chart_trace.semaphore_wait_ms = float(getattr(llm_res, "semaphore_wait_ms", 0.0) or 0.0)
            chart_trace.provider_request_ms = float(getattr(llm_res, "provider_request_ms", 0.0) or 0.0)
            chart_trace.retry_delay_ms = float(getattr(llm_res, "retry_delay_ms", 0.0) or 0.0)
            chart_trace.provider_attempt_count = int(getattr(llm_res, "provider_attempt_count", 0) or 0)
            if llm_res.skipped_due_to_circuit:
                chart_trace.status = "skipped_circuit_open"
            raw_txt = (llm_res.generated_text or "").strip() if llm_res.success else ""
            raw_response_preview = raw_txt[:600] if raw_txt else None
            if raw_txt.startswith("```json"):
                raw_txt = raw_txt[7:]
            elif raw_txt.startswith("```"):
                raw_txt = raw_txt[3:]
            if raw_txt.endswith("```"):
                raw_txt = raw_txt[:-3]
            try:
                parsed = json.loads(raw_txt.strip()) if raw_txt.strip() else None
            except json.JSONDecodeError as j_exc:
                parsed = None
                chart_trace.error_category = f"invalid_json:{j_exc.msg}"
            raw_list = parsed.get("charts") if isinstance(parsed, dict) else None
            if isinstance(parsed, dict):
                names = [f.technical_name for f in model.fields]
                self.last_dashboard_profile = {
                    "title": clean_dashboard_text(parsed.get("dashboard_title"), 48, names),
                    "subtitle": clean_dashboard_text(parsed.get("dashboard_subtitle"), 60, names),
                    "count_rationale": clean_dashboard_text(parsed.get("count_rationale"), 240, names),
                }
            if isinstance(raw_list, list):
                llm_seen: Set[Tuple[str, Tuple[str, ...]]] = set()
                llm_donut_used: Set[str] = set()
                rejected_reasons: List[Dict[str, str]] = []
                for item in raw_list:
                    if not isinstance(item, dict):
                        rejected_reasons.append({"title": "", "reason": "candidate_not_object"})
                        continue
                    cand_label = str(item.get("businessTitle") or item.get("title") or "").strip()
                    m_id = str(item.get("measure") or "").strip()
                    sec_id = str(item.get("secondary_measure") or "").strip() or None
                    dims_list = [str(x).strip() for x in (item.get("dimensions") or []) if str(x).strip()]
                    if m_id not in meas_map or not dims_list or any(d not in dim_map for d in dims_list):
                        rejected_reasons.append({"title": cand_label, "reason": f"invalid_field_reference:{m_id}:{dims_list}"})
                        continue
                    if sec_id and sec_id not in meas_map:
                        sec_id = None
                    raw_type = str(item.get("chart_type") or "bar_column").strip()
                    low_raw_type = raw_type.lower().replace("-", "_").replace(" ", "_")
                    if low_raw_type == "table":
                        rejected_reasons.append({"title": cand_label, "reason": "table_excluded_from_analytical_charts"})
                        continue
                    if low_raw_type not in SAC_VERIFIED_WIDGETS and low_raw_type not in DISALLOWED_OR_ALIAS_REMAPS:
                        rejected_reasons.append({"title": cand_label, "reason": f"unsupported_chart_type:{raw_type}"})
                        continue
                    primary_d_obj = dim_map[dims_list[0]]
                    if raw_type != "table" and _is_meaningless_chart_dim(primary_d_obj):
                        rejected_reasons.append({"title": cand_label, "reason": f"meaningless_chart_dimension:{primary_d_obj.technical_name}"})
                        continue
                    m_obj = meas_map[m_id]
                    agg = self._chart_aggregation(m_obj, item.get("aggregation"))
                    sem_err = self._check_measure_semantic_validity(m_obj, agg, model)
                    if sem_err is not None:
                        rejected_reasons.append({"title": cand_label, "reason": sem_err})
                        continue
                    if sec_id:
                        sec_obj = meas_map[sec_id]
                        sec_agg = self._chart_aggregation(sec_obj, None)
                        sec_sem_err = self._check_measure_semantic_validity(sec_obj, sec_agg, model)
                        if sec_sem_err is not None:
                            rejected_reasons.append({"title": cand_label, "reason": f"secondary_{sec_sem_err}"})
                            continue
                    if low_raw_type in ("scatterplot", "bubble"):
                        if not sec_id:
                            rejected_reasons.append({"title": cand_label, "reason": "scatter_requires_two_measures"})
                            continue
                        if primary_d_obj.dimension_category == DimensionCategory.TIME:
                            rejected_reasons.append({"title": cand_label, "reason": f"scatter_invalid_on_time_dimension:{primary_d_obj.technical_name}"})
                            continue
                    if low_raw_type in ("donut", "pie") and primary_d_obj.dimension_category == DimensionCategory.TIME:
                        rejected_reasons.append({"title": cand_label, "reason": f"donut_invalid_on_time_dimension:{primary_d_obj.technical_name}"})
                        continue
                    if sec_id:
                        sec_obj = meas_map[sec_id]
                        compat = self._check_pair_currency_compatibility(m_obj, sec_obj, model)
                        if compat is not None:
                            rejected_reasons.append({"title": cand_label, "reason": compat})
                            continue
                    raw_type, dims_list = self._fit_chart_type(raw_type, m_obj, sec_id, dims_list, dim_map, prof_dims, llm_donut_used, _is_meaningless_chart_dim)
                    sig = (m_id, sec_id or "", tuple(dims_list))
                    if sig in llm_seen:
                        rejected_reasons.append({"title": cand_label, "reason": f"duplicate_signature:{m_id}:{sec_id or ''}:{dims_list}"})
                        continue
                    llm_seen.add(sig)
                    if raw_type in ("donut", "pie"):
                        llm_donut_used.add(m_id)
                    has_time_dim = any(
                        dim_map[d].dimension_category == DimensionCategory.TIME
                        for d in dims_list
                        if d in dim_map
                    )
                    resolved_type, was_remapped, reason = resolve_sac_chart_type(
                        raw_type,
                        has_time=has_time_dim,
                        dim_count=len(dims_list),
                        measure_count=2 if sec_id else 1,
                        semantic_type=m_obj.semantic_type,
                    )
                    sac_def = SAC_VERIFIED_WIDGETS.get(resolved_type)
                    if sac_def and (len(dims_list) < sac_def.min_dimensions or len(dims_list) > sac_def.max_dimensions):
                        rejected_reasons.append({"title": cand_label, "reason": f"dimension_count_mismatch:{resolved_type}:{len(dims_list)}"})
                        continue
                    det_title, det_desc = build_deterministic_chart_title(
                        m_obj, primary_d_obj, resolved_type, agg, meas_map.get(sec_id) if sec_id else None,
                        dim_map[dims_list[1]] if len(dims_list) > 1 else None,
                    )
                    cand_title = str(item.get("businessTitle") or "").strip()
                    final_title = cand_title if _validate_business_title(cand_title, m_obj, primary_d_obj) else det_title
                    cand_desc = str(item.get("businessDescription") or "").strip()
                    final_desc = cand_desc if (cand_desc and not contains_technical_token(cand_desc)) else det_desc
                    reasoning_txt = str(
                        item.get("business_justification")
                        or item.get("selection_reason")
                        or item.get("reasoning")
                        or item.get("analytical_question")
                        or final_desc
                    ).strip()
                    raw_imp = item.get("business_importance_score")
                    if raw_imp is None:
                        raw_imp = item.get("score")
                    conf_val = min(1.0, max(0.0, float(raw_imp or 90.0) / 100.0))
                    vis_dec = VisualizationDecision(
                        recommendedWidget=sac_def.sac_name if sac_def else resolved_type,
                        businessQuestion=str(item.get("analytical_question") or final_desc),
                        dimensions=dims_list,
                        measures=[x for x in [m_id, sec_id] if x],
                        aggregation={m_id: agg},
                        chartConfiguration={"chartType": resolved_type},
                        reasoning=reasoning_txt,
                        alternativeVisualizations=[str(a) for a in (item.get("alternativeVisualizations") or [])],
                        sacCompatibility="supported" if not was_remapped else "supported_with_limitations",
                        confidence=round(conf_val, 2),
                    )
                    raw_layer = str(item.get("story_layer") or item.get("storyLayer") or "").strip().lower()
                    norm_layer = "primary" if raw_layer == "primary" else ("supporting" if raw_layer in ("supporting", "secondary") else "")
                    exp_insight = str(item.get("expected_insight") or "").strip()
                    safe_insight = exp_insight if (exp_insight and not contains_technical_token(exp_insight)) else ""
                    llm_recs.append(ChartRecommendationItem(
                        chart_id=f"ch_{model.model_id.lower()}_{len(llm_recs) + 1}",
                        source_model_id=model.model_id,
                        source_model_name=model.display_name,
                        chart_type=resolved_type,
                        sac_display_name=sac_def.sac_name if sac_def else resolved_type,
                        measure=m_id,
                        secondary_measure=sec_id,
                        dimensions=dims_list,
                        aggregation=agg,
                        title=final_title,
                        businessTitle=final_title,
                        businessDescription=final_desc,
                        technicalMeasureName=m_id,
                        technicalDimensionName=dims_list[0],
                        analytical_question=str(item.get("analytical_question") or final_desc),
                        business_purpose=str(item.get("business_objective") or item.get("business_purpose") or final_desc),
                        business_interpretation=safe_insight or build_grounded_chart_insight(m_obj, primary_d_obj, understanding) or final_desc,
                        suitability_score=round(float(raw_imp or (94.0 - len(llm_recs) * 2)), 1),
                        story_layer=norm_layer or "supporting",
                        sac_compatible=True,
                        sac_notes=reason or (sac_def.notes if sac_def else "Verified native SAC widget."),
                        was_remapped=was_remapped,
                        selectionSource="llm",
                        visualizationDecision=vis_dec,
                    ))
        except Exception as exc:
            logger.warning("LLM chart designer error for %s: %s", model.model_id, exc)
            chart_trace.error_category = f"parse_or_runtime_error:{type(exc).__name__}"
            raw_response_preview = None

        target_count = min(5, max_charts)
        continuation_attempted = False
        continuation_status = "not_needed"
        continuation_error = None
        continuation_candidates_count = 0
        continuation_accepted_count = 0
        # If Gemini returned some valid charts (< target_count), ask once for only the missing valid charts
        # (even if 0 candidates were rejected — the model may simply have returned fewer than 5).
        wanted = min(min_charts, target_count) if min_charts else target_count
        # With a minimum set, ask again even when none of the first charts was valid.
        if (0 if min_charts else 1) <= len(llm_recs) < wanted and isinstance(raw_list, list):
            continuation_attempted = True
            # One spare, so a single invalid suggestion does not leave the dashboard short.
            needed = wanted + (1 if min_charts else 0) - len(llm_recs)
            existing_sigs = [(r.measure, r.dimensions) for r in llm_recs]
            used_dims = {d for r in llm_recs for d in (r.dimensions or [])}
            eligible_dims = sorted(
                d_name for d_name, d_obj in dim_map.items()
                if not _is_meaningless_chart_dim(d_obj)
            )
            unused_eligible_dims = [d for d in eligible_dims if d not in used_dims]
            followup_msg = (
                f"Model: {model.model_id} ({model.display_name}).\n"
                f"Allowed measures: {sorted(meas_map.keys())}.\n"
                f"Eligible dimensions (human-readable/non-key): {eligible_dims}.\n"
                f"Preferred UNUSED eligible dimensions: {unused_eligible_dims}.\n"
                f"Allowed chart types: {meta_ctx['allowed_sac_chart_types']}.\n"
                f"Already selected ({len(llm_recs)}): {[r.title for r in llm_recs]} using pairs {existing_sigs}.\n"
                f"Chart types already used: {[r.chart_type for r in llm_recs]}. Prefer other types that fit the fields.\n"
                f"Rejected issues to avoid: {rejected_reasons[-4:]}.\n"
                f"Recommend {needed} more DISTINCT, non-table, business-critical analytical charts "
                "(no donut/pie on time dimensions, no scatter on time dimensions, no duplicate measure+dimension pairs). "
                "Return ONLY valid JSON with {\"charts\": [...]}."
            )
            try:
                fu_res = generate_recommendation_with_meta(
                    sys_p, followup_msg, deadline_monotonic=deadline_monotonic
                ) if deadline_monotonic is not None else generate_recommendation_with_meta(sys_p, followup_msg)
                chart_trace.attempts += int(fu_res.attempts or 0)
                chart_trace.latency_ms = round(chart_trace.latency_ms + float(fu_res.latency_ms or 0.0), 1)
                chart_trace.fallback_used = chart_trace.fallback_used or bool(fu_res.fallback_used)
                if fu_res.input_tokens is not None:
                    chart_trace.input_tokens = (chart_trace.input_tokens or 0) + fu_res.input_tokens
                if fu_res.output_tokens is not None:
                    chart_trace.output_tokens = (chart_trace.output_tokens or 0) + fu_res.output_tokens
                if not (fu_res.success and fu_res.generated_text):
                    continuation_status = "failed"
                    continuation_error = fu_res.error_category or fu_res.error_summary or "llm_call_failed"
                    fu_list = None
                else:
                    fu_txt = fu_res.generated_text.strip()
                    if fu_txt.startswith("```json"):
                        fu_txt = fu_txt[7:]
                    elif fu_txt.startswith("```"):
                        fu_txt = fu_txt[3:]
                    if fu_txt.endswith("```"):
                        fu_txt = fu_txt[:-3]
                    try:
                        fu_parsed = json.loads(fu_txt.strip())
                    except json.JSONDecodeError as j_exc:
                        continuation_status = "json_error"
                        continuation_error = f"invalid_json:{j_exc.msg}"
                        fu_parsed = None
                    fu_list = fu_parsed.get("charts") if isinstance(fu_parsed, dict) else None
                if isinstance(fu_list, list):
                    continuation_candidates_count = len(fu_list)
                    for item in fu_list:
                        if len(llm_recs) >= target_count or not isinstance(item, dict):
                            break
                        cand_label = str(item.get("businessTitle") or item.get("title") or "").strip()
                        m_id = str(item.get("measure") or "").strip()
                        sec_id = str(item.get("secondary_measure") or "").strip() or None
                        dims_list = [str(x).strip() for x in (item.get("dimensions") or []) if str(x).strip()]
                        if m_id not in meas_map or not dims_list or any(d not in dim_map for d in dims_list):
                            rejected_reasons.append({"title": cand_label, "reason": f"continuation_invalid_field_reference:{m_id}:{dims_list}"})
                            continue
                        if sec_id and sec_id not in meas_map:
                            sec_id = None
                        raw_type = str(item.get("chart_type") or "bar_column").strip()
                        low_raw_type = raw_type.lower().replace("-", "_").replace(" ", "_")
                        if low_raw_type == "table":
                            rejected_reasons.append({"title": cand_label, "reason": "continuation_table_excluded"})
                            continue
                        if low_raw_type not in SAC_VERIFIED_WIDGETS and low_raw_type not in DISALLOWED_OR_ALIAS_REMAPS:
                            rejected_reasons.append({"title": cand_label, "reason": f"continuation_unsupported_chart_type:{raw_type}"})
                            continue
                        primary_d_obj = dim_map[dims_list[0]]
                        if _is_meaningless_chart_dim(primary_d_obj):
                            rejected_reasons.append({"title": cand_label, "reason": f"continuation_meaningless_dimension:{primary_d_obj.technical_name}"})
                            continue
                        if low_raw_type in ("scatterplot", "bubble") and (not sec_id or primary_d_obj.dimension_category == DimensionCategory.TIME):
                            rejected_reasons.append({"title": cand_label, "reason": "continuation_invalid_scatter"})
                            continue
                        if low_raw_type in ("donut", "pie") and primary_d_obj.dimension_category == DimensionCategory.TIME:
                            rejected_reasons.append({"title": cand_label, "reason": "continuation_donut_on_time_dimension"})
                            continue
                        m_obj = meas_map[m_id]
                        agg = self._chart_aggregation(m_obj, item.get("aggregation"))
                        sem_err = self._check_measure_semantic_validity(m_obj, agg, model)
                        if sem_err is not None:
                            rejected_reasons.append({"title": cand_label, "reason": f"continuation_{sem_err}"})
                            continue
                        if sec_id:
                            sec_obj = meas_map[sec_id]
                            sec_agg = self._chart_aggregation(sec_obj, None)
                            sec_sem_err = self._check_measure_semantic_validity(sec_obj, sec_agg, model)
                            if sec_sem_err is not None:
                                rejected_reasons.append({"title": cand_label, "reason": f"continuation_secondary_{sec_sem_err}"})
                                continue
                            compat = self._check_pair_currency_compatibility(m_obj, sec_obj, model)
                            if compat is not None:
                                rejected_reasons.append({"title": cand_label, "reason": f"continuation_{compat}"})
                                continue
                        raw_type, dims_list = self._fit_chart_type(raw_type, m_obj, sec_id, dims_list, dim_map, prof_dims, llm_donut_used, _is_meaningless_chart_dim)
                        sig = (m_id, sec_id or "", tuple(dims_list))
                        if sig in llm_seen:
                            rejected_reasons.append({"title": cand_label, "reason": f"continuation_duplicate_signature:{m_id}:{sec_id or ''}:{dims_list}"})
                            continue
                        llm_seen.add(sig)
                        if raw_type in ("donut", "pie"):
                            llm_donut_used.add(m_id)
                        has_time_dim = any(
                            dim_map[d].dimension_category == DimensionCategory.TIME
                            for d in dims_list
                            if d in dim_map
                        )
                        resolved_type, was_remapped, reason = resolve_sac_chart_type(
                            raw_type,
                            has_time=has_time_dim,
                            dim_count=len(dims_list),
                            measure_count=2 if sec_id else 1,
                            semantic_type=m_obj.semantic_type,
                        )
                        sac_def = SAC_VERIFIED_WIDGETS.get(resolved_type)
                        det_title, det_desc = build_deterministic_chart_title(m_obj, primary_d_obj, resolved_type, agg, meas_map.get(sec_id) if sec_id else None, dim_map[dims_list[1]] if len(dims_list) > 1 else None)
                        cand_title = str(item.get("businessTitle") or "").strip()
                        final_title = cand_title if _validate_business_title(cand_title, m_obj, primary_d_obj) else det_title
                        cand_desc = str(item.get("businessDescription") or "").strip()
                        final_desc = cand_desc if (cand_desc and not contains_technical_token(cand_desc)) else det_desc
                        llm_recs.append(ChartRecommendationItem(
                            chart_id=f"ch_{model.model_id.lower()}_{len(llm_recs) + 1}",
                            source_model_id=model.model_id,
                            source_model_name=model.display_name,
                            chart_type=resolved_type,
                            sac_display_name=sac_def.sac_name if sac_def else resolved_type,
                            measure=m_id,
                            secondary_measure=sec_id,
                            dimensions=dims_list,
                            aggregation=agg,
                            title=final_title,
                            businessTitle=final_title,
                            businessDescription=final_desc,
                            technicalMeasureName=m_id,
                            technicalDimensionName=dims_list[0],
                            analytical_question=str(item.get("analytical_question") or final_desc),
                            business_purpose=str(item.get("business_objective") or item.get("business_purpose") or final_desc),
                            business_interpretation=build_grounded_chart_insight(m_obj, primary_d_obj, understanding) or final_desc,
                            suitability_score=round(float(item.get("business_importance_score") or item.get("score") or 88.0), 1),
                            sac_compatible=True,
                            sac_notes=reason or (sac_def.notes if sac_def else "Verified native SAC widget."),
                            was_remapped=was_remapped,
                            selectionSource="llm",
                        ))
                        continuation_accepted_count += 1
                    continuation_status = "success" if continuation_accepted_count > 0 else "no_new_valid_candidates"
            except Exception as exc:
                continuation_status = "error"
                continuation_error = f"{type(exc).__name__}: {exc}"
                logger.warning("LLM chart continuation failed for %s (%s)", model.model_id, exc)

        # Strictly Gemini-only chart selection: never invent or supplement charts deterministically.
        if min_charts and llm_recs:
            final_llm = self._keep_llm_order(llm_recs, target_count)
        else:
            final_llm = self._prioritize_and_assign_story_layers(llm_recs, model, understanding, max_charts=target_count) if llm_recs else []
        raw_total = (len(raw_list) if isinstance(raw_list, list) else 0) + continuation_candidates_count
        rej_list = rejected_reasons if isinstance(raw_list, list) else []

        if final_llm:
            chart_trace.provider = llm_res.provider
            chart_trace.model = llm_res.model
            chart_trace.status = "success"
            diag_state = "complete" if len(final_llm) >= wanted else "insufficient_valid_recommendations"
            shortfall_msg = (
                None
                if len(final_llm) >= wanted
                else f"Only {len(final_llm)} of {wanted} requested Gemini chart recommendations passed validation."
            )
        else:
            err_cat = chart_trace.error_category or "unknown"
            http_info = f" HTTP {getattr(llm_res, 'http_status', None)}" if getattr(llm_res, "http_status", None) else ""
            err_sum = f" ({llm_res.error_summary})" if getattr(llm_res, "error_summary", None) else ""
            if getattr(llm_res, "skipped_due_to_circuit", False):
                chart_trace.status = "skipped_circuit_open"
                diag_state = "skipped_circuit_open"
                shortfall_msg = (
                    f"Chart LLM call skipped because circuit breaker is open ({err_cat}{http_info}){err_sum}; "
                    "no chart HTTP request was attempted."
                )
            elif err_cat.startswith("invalid_json"):
                chart_trace.status = "fallback"
                diag_state = "invalid_json"
                shortfall_msg = f"LLM chart response was invalid JSON ({err_cat}); deterministic chart invention is disabled."
            elif err_cat.startswith("parse_or_runtime_error"):
                chart_trace.status = "fallback"
                diag_state = "invalid_json_or_runtime_error"
                shortfall_msg = f"LLM chart response failed to parse/validate ({err_cat}); deterministic chart invention is disabled."
            elif raw_total == 0:
                chart_trace.status = "fallback"
                diag_state = "llm_request_failed"
                shortfall_msg = f"LLM chart request failed or returned 0 charts ({err_cat}{http_info}){err_sum}; deterministic chart invention is disabled."
            else:
                chart_trace.status = "fallback"
                diag_state = "all_candidates_rejected"
                shortfall_msg = f"All {raw_total} Gemini chart candidates were rejected by validation; deterministic chart invention is disabled."

        self.last_execution_traces = [chart_trace]
        diversity_summary = self.compute_chart_diversity_score(final_llm)
        self.last_rejection_diagnostics = {
            "state": diag_state,
            "error_category": chart_trace.error_category,
            "http_status": getattr(llm_res, "http_status", None),
            "error_summary": getattr(llm_res, "error_summary", None),
            "skipped_due_to_circuit": bool(getattr(llm_res, "skipped_due_to_circuit", False)),
            "provider": getattr(llm_res, "provider", None),
            "model": getattr(llm_res, "model", None),
            "raw_response_preview": locals().get("raw_response_preview"),
            "continuation_attempted": continuation_attempted,
            "continuation_status": continuation_status,
            "continuation_error": continuation_error,
            "continuation_candidates_count": continuation_candidates_count,
            "continuation_accepted_count": continuation_accepted_count,
            "diversity": diversity_summary,
            "total_candidates": raw_total,
            "accepted_count": len(llm_recs),
            "supplemented_count": 0,
            "rejected_count": len(rej_list),
            "rejected_reasons": rej_list,
            "final_count": len(final_llm),
            "message": shortfall_msg,
        }
        return final_llm

    def top_up_from_metadata(
        self,
        charts: List[ChartRecommendationItem],
        model: ClassifiedModel,
        target_count: int = 5,
        cardinality: Optional[Dict[str, int]] = None,
    ) -> List[ChartRecommendationItem]:
        """
        Fill a short LLM answer up to `target_count` with charts built from metadata.

        LLM charts are kept and stay first. Added charts carry
        `selectionSource="deterministic_fallback"` so the UI can tell them apart.
        Follows the reference deck: trend and ranking on row 1; mix, volume and a second
        breakdown on row 2. `cardinality` holds distinct values per dimension.
        """
        if len(charts) >= target_count:
            return charts
        card = cardinality or {}
        measures = [
            m for m in model.measures
            if not m.is_hidden and m.kpi_suitable and m.additivity != Additivity.NON_ADDITIVE
        ]
        if not measures:
            return charts
        measures.sort(key=_kpi_priority, reverse=True)
        main = measures[0]
        volume = next((m for m in measures if m.semantic_type == "quantity"), None)
        second = next((m for m in measures[1:] if m is not volume), None) or volume or main
        third = volume or second

        time_dims = [d for d in model.time_dimensions if not d.is_hidden]
        order = {"year_month": 0, "month": 1, "date": 2, "quarter": 3, "week": 4, "year": 5}
        time_dims.sort(key=lambda d: order.get(_infer_time_granularity(d) or "", 6))
        kinds = [
            DimensionCategory.ORGANIZATION, DimensionCategory.PRODUCT, DimensionCategory.PARTNER,
            DimensionCategory.GEOGRAPHY, DimensionCategory.STATUS, DimensionCategory.OTHER,
        ]

        def rank(d) -> Tuple[int, int, int]:
            n = card.get(d.technical_name, 5)
            readable = bool(re.search(r"name|description|text", d.technical_name, re.IGNORECASE))
            grouped = bool(re.search(r"group|category|region|office|segment", d.technical_name, re.IGNORECASE))
            return (0 if 3 <= n <= 12 else 1, 0 if grouped else 1, 0 if readable else 1)

        by_kind: Dict[Any, List[Any]] = {}
        for d in model.dimensions:
            if d.is_hidden or d.dimension_category not in kinds or is_sensitive_name(d.technical_name, d.label):
                continue
            if not 2 <= card.get(d.technical_name, 5) <= 40:
                continue
            by_kind.setdefault(d.dimension_category, []).append(d)
        for ds in by_kind.values():
            ds.sort(key=rank)
        # One dimension of each kind in turn, so five charts show five different angles.
        ring = [ds[i] for i in range(12) for k in kinds if i < len(ds := by_kind.get(k, []))]

        used_dims = {d for c in charts for d in c.dimensions}
        used_types = {c.chart_type for c in charts}
        used_pairs = {(c.measure, tuple(c.dimensions)) for c in charts}
        plans: List[Tuple[str, Any, Any, Any]] = []
        if time_dims and not any(d.technical_name in used_dims for d in time_dims):
            plans.append(("time_series", main, time_dims[0], None))
        free = [d for d in ring if d.technical_name not in used_dims]
        donut_dim = None
        if not used_types & {"donut", "pie"}:
            small = [d for d in free if 2 <= card.get(d.technical_name, 5) <= 6]
            donut_dim = next((d for d in small if re.search(r"channel|segment|group", d.technical_name, re.IGNORECASE)), None) or next(
                (d for d in small if d is not (free[0] if free else None)), None
            )
        bars = [d for d in free if d is not donut_dim]
        if bars:
            plans.append(("bar_column", main, bars[0], None))
        if donut_dim is not None:
            plans.append(("donut", main, donut_dim, None))
        if len(bars) > 1:
            plans.append(("bar_column", second, bars[1], None))
        if len(bars) > 2:
            same_currency = second is not main and self._check_pair_currency_compatibility(main, second, model) is None
            pair = second if same_currency and second.semantic_type == main.semantic_type == "currency" else None
            plans.append(("combination_column_line" if pair else "bar_column", main if pair else third, bars[2], pair))
        # Models with few dimensions: reuse them with another measure rather than leave a gap.
        for m in (second, third, main, *measures[2:6]):
            plans.extend(("time_series", m, d, None) for d in time_dims[:1])
            plans.extend(("bar_column", m, d, None) for d in ring)

        out = list(charts)
        for chart_type, m, d, sec in plans:
            if len(out) >= target_count:
                break
            pair_key = (m.technical_name, (d.technical_name,))
            if pair_key in used_pairs:
                continue
            used_pairs.add(pair_key)
            resolved_type, _, _ = resolve_sac_chart_type(
                chart_type, has_time=d.dimension_category == DimensionCategory.TIME, dim_count=1,
                measure_count=2 if sec else 1, semantic_type=m.semantic_type,
            )
            sac_def = SAC_VERIFIED_WIDGETS.get(resolved_type)
            agg = (m.aggregation or "SUM").upper()
            title, desc = build_deterministic_chart_title(m, d, resolved_type, agg, sec)
            out.append(ChartRecommendationItem(
                chart_id=f"ch_{model.model_id.lower()}_{len(out) + 1}",
                source_model_id=model.model_id,
                source_model_name=model.display_name,
                chart_type=resolved_type,
                sac_display_name=sac_def.sac_name if sac_def else resolved_type,
                measure=m.technical_name,
                secondary_measure=sec.technical_name if sec else None,
                dimensions=[d.technical_name],
                aggregation=agg,
                title=title,
                businessTitle=title,
                businessDescription=desc,
                technicalMeasureName=m.technical_name,
                technicalDimensionName=d.technical_name,
                analytical_question=desc,
                business_purpose=desc,
                business_interpretation=desc,
                sac_notes=sac_def.notes if sac_def else "Verified native SAC widget.",
                selectionSource="deterministic_fallback",
            ))
        for idx, item in enumerate(out):
            item.story_layer = "primary" if idx < 2 else "supporting"
            item.col_span = 6 if idx < 2 else 4
        added = len(out) - len(charts)
        if added:
            diag = dict(getattr(self, "last_rejection_diagnostics", None) or {})
            diag.update({
                "supplemented_count": added,
                "final_count": len(out),
                "llm_chart_count": len(charts),
                "topup_message": f"{added} of {len(out)} charts were built from CDS metadata because the LLM returned {len(charts)} valid chart(s).",
                "diversity": self.compute_chart_diversity_score(out),
            })
            self.last_rejection_diagnostics = diag
        return out

    @staticmethod
    def _fit_chart_type(raw_type, m_obj, sec_id, dims, dim_map, prof_dims, share_used, is_meaningless) -> Tuple[str, List[str]]:
        """
        Keep the chart type the LLM chose when its fields can be drawn that way, else the closest one that can.
        Returns the type and the dimensions it really shows.
        """
        key = str(raw_type).lower().replace("-", "_").replace(" ", "_")
        chart = DISALLOWED_OR_ALIAS_REMAPS[key][0] if key in DISALLOWED_OR_ALIAS_REMAPS else key

        def is_time(name):
            return dim_map[name].dimension_category == DimensionCategory.TIME

        dims = list(dict.fromkeys(dims))
        pair = [dims[0]] + [d for d in dims[1:] if not is_meaningless(dim_map[d])][:1]
        additive = (m_obj.calculation or {}).get("mode", "SUM") == "SUM"
        on_time = is_time(dims[0])
        plain = "line" if on_time else "bar_column"

        if chart == "heat_map":
            return (chart, pair) if len(pair) == 2 else (plain, pair)
        if chart in ("stacked_bar_column", "stacked_area", "combination_stacked_column_line") and not sec_id:
            if len(pair) == 2 and additive:
                return ("stacked_area" if chart == "stacked_area" and on_time else "stacked_bar_column"), pair
            return ("area" if chart == "stacked_area" and on_time else plain), pair[:1]
        if chart in ("donut", "pie"):
            profile = prof_dims.get(dims[0])
            fits = additive and m_obj.technical_name not in share_used and not (profile and profile.cardinality > 6)
            return (chart if fits else "bar_column"), pair[:1]
        if chart == "waterfall" and (on_time or not additive):
            return plain, pair[:1]
        if chart == "bullet" and (on_time or not sec_id):
            return plain, pair[:1]
        return chart, pair[:1]

    @staticmethod
    def _chart_aggregation(m_obj, suggested: Any) -> str:
        """The measure's own calculation; the LLM may only choose to count instead."""
        suggested = str(suggested or "").strip().upper()
        if suggested in ("COUNT", "COUNT_DISTINCT"):
            return suggested
        return (m_obj.calculation or {}).get("mode") or suggested or str(m_obj.aggregation or "SUM").upper()

    @staticmethod
    def _check_measure_semantic_validity(m_obj, agg: str, model: ClassifiedModel) -> Optional[str]:
        """
        Reject unverified non-additive, percentage/ratio, and DSO/duration-ratio measures
        unless CDS metadata explicitly verifies AVG semantics or a numerator/denominator formula.
        Reuses existing `calculated_measures.is_currency_field_metadata` and
        `is_percentage_field_metadata` metadata checks without misclassifying additive
        monetary amounts like `GrossMarginInEUR`.
        """
        from agents.calculated_measures import is_currency_field_metadata, is_percentage_field_metadata

        m_id = m_obj.technical_name
        if m_obj.calculation:
            return f"no_verified_calculation:{m_id}" if m_obj.calculation["mode"] == "NONE" else None
        eff_agg = (agg or "").strip().upper()
        meta_agg = str(m_obj.aggregation or "").strip().upper()
        anns = m_obj.annotations or {}
        has_formula = bool(
            anns.get("AnalyticsDetails.query.formula")
            or anns.get("Aggregation.referenceElement")
            or (hasattr(m_obj, "numerator_field") and getattr(m_obj, "numerator_field") and getattr(m_obj, "denominator_field"))
        )
        explicit_verified_avg = (
            meta_agg == "AVG"
            and str(anns.get("Aggregation.verified", "")).strip().lower() not in ("false", "0", "no")
        ) or (
            str(anns.get("Aggregation.default") or anns.get("DefaultAggregation") or "").strip().lstrip("#").upper() == "AVG"
        )

        # Explicitly non-additive measure cannot be SUMmed
        if eff_agg == "SUM" and m_obj.additivity == Additivity.NON_ADDITIVE:
            return f"non_additive_sum:{m_id}"

        # DSO / DPO / DIO duration-ratio check
        name_low = m_id.lower()
        is_dso_like = bool(re.search(r"dayssalesoutstanding|days_sales_outstanding|\bdso\b|\bdpo\b|\bdio\b", name_low))
        if is_dso_like and not (explicit_verified_avg or has_formula):
            return f"unverified_dso_aggregation:{m_id}"

        # Percentage / utilization / ratio check (additive monetary amounts like GrossMarginInEUR are excluded)
        is_currency = is_currency_field_metadata(m_obj)
        sem_low = (m_obj.semantic_type or "").strip().lower()
        is_pct = is_percentage_field_metadata(m_obj) or (
            not is_currency
            and (
                sem_low in ("ratio", "percentage", "percent")
                or bool(re.search(r"(?:pct|percent|percentage|ratio)$", name_low))
            )
        )
        if is_pct and not (explicit_verified_avg or has_formula):
            return f"unverified_percentage_aggregation:{m_id}"

        return None

    @staticmethod
    def _check_pair_currency_compatibility(m_obj, sec_obj, model: ClassifiedModel) -> Optional[str]:
        """Reuse FormulaEngine.validate_measure_compatibility to enforce currency compatibility
        for multi-measure charts (combo, scatter, bubble, stacked) across both initial and continuation loops.
        Returns a rejection reason string if incompatible, else None.
        """
        from agents.calculated_measures import FormulaEngine
        if m_obj.semantic_type != "currency" or sec_obj.semantic_type != "currency":
            return None
        compat = FormulaEngine.validate_measure_compatibility(
            f"SUM({m_obj.technical_name}) + SUM({sec_obj.technical_name})",
            model,
        )
        if compat.get("validationStatus") == "invalid":
            m_curr = (m_obj.unit or m_obj.currency_field or "unknown").upper()
            s_curr = (sec_obj.unit or sec_obj.currency_field or "unknown").upper()
            return f"incompatible_currencies:{m_curr}!={s_curr}"
        return None

    @staticmethod
    def _chart_family(chart_type: str) -> str:
        t = (chart_type or "").strip().lower()
        if t in ("line", "area", "stacked_area", "time_series"):
            return "trend"
        if t in ("donut", "pie"):
            return "distribution"
        if t in ("combination_column_line", "combination_stacked_column_line"):
            return "multi_measure"
        if t in ("scatterplot", "bubble", "heat_map", "waterfall"):
            return "relationship"
        if t in ("bar_column", "stacked_bar_column", "bullet"):
            return "comparison"
        return "other"

    @classmethod
    def compute_chart_diversity_score(cls, charts: List[ChartRecommendationItem]) -> Dict[str, Any]:
        """Compute deterministic 0-100 diversity score penalizing repeated types, families, and pairs."""
        if not charts:
            return {
                "score": 0.0,
                "unique_types": 0,
                "unique_families": 0,
                "type_counts": {},
                "family_counts": {},
                "repeated_types": {},
                "duplicate_pairs": 0,
            }
        type_counts: Dict[str, int] = {}
        family_counts: Dict[str, int] = {}
        pair_counts: Dict[Tuple[str, Tuple[str, ...]], int] = {}
        for c in charts:
            ct = (c.chart_type or "").lower()
            fam = cls._chart_family(ct)
            type_counts[ct] = type_counts.get(ct, 0) + 1
            family_counts[fam] = family_counts.get(fam, 0) + 1
            pk = (c.measure, tuple(c.dimensions or []))
            pair_counts[pk] = pair_counts.get(pk, 0) + 1

        repeated_types = {k: v for k, v in type_counts.items() if v > 1}
        duplicate_pairs = sum(v - 1 for v in pair_counts.values() if v > 1)
        excess_family = sum(max(0, v - 2) for v in family_counts.values())
        excess_types = sum(v - 1 for v in type_counts.values() if v > 1)

        score = 100.0
        score -= excess_types * 15.0
        score -= excess_family * 15.0
        score -= duplicate_pairs * 25.0
        # Small bonus when >= 4 unique families are represented
        if len(family_counts) >= 4:
            score = min(100.0, score + 5.0)
        score = round(max(0.0, min(100.0, score)), 1)
        return {
            "score": score,
            "unique_types": len(type_counts),
            "unique_families": len(family_counts),
            "type_counts": type_counts,
            "family_counts": family_counts,
            "repeated_types": repeated_types,
            "duplicate_pairs": duplicate_pairs,
        }

    @staticmethod
    def _keep_llm_order(recs: List[ChartRecommendationItem], max_charts: int) -> List[ChartRecommendationItem]:
        """Keep the LLM's choice and order. Row 1 holds 2 charts, or 1 wide chart on a dashboard of 3 (or 1)."""
        picked = [r for r in recs if (r.chart_type or "").lower() != "table"][:max_charts]
        lead = 1 if len(picked) in (1, 3) else 2
        # A stable sort moves charts the LLM called primary forward and leaves the rest as returned.
        picked.sort(key=lambda r: r.story_layer != "primary")
        for idx, item in enumerate(picked):
            item.story_layer = "primary" if idx < lead else "supporting"
            item.col_span = (12 if lead == 1 else 6) if idx < lead else (6 if len(picked) in (3, 4) else 4)
        return picked

    def _prioritize_and_assign_story_layers(
        self,
        recs: List[ChartRecommendationItem],
        model: ClassifiedModel,
        understanding: DataUnderstandingReport,
        max_charts: int = 5,
    ) -> List[ChartRecommendationItem]:
        """
        Deterministically score, deduplicate, and assign storytelling rows:
        - Row 1 (Primary Performance): top 2 non-redundant charts (col_span = 6)
        - Row 2 (Supporting Analysis): next 3 complementary charts (col_span = 4)
        """
        meas_map = {m.technical_name: m for m in model.measures}
        dim_map = {d.technical_name: d for d in [*model.time_dimensions, *model.dimensions]}
        prof_dims = {d.technical_name: d for d in understanding.dimension_profiles}

        scored: List[Tuple[float, ChartRecommendationItem]] = []
        seen_dims: Set[str] = set()
        for r in recs:
            if (r.chart_type or "").lower() == "table":
                continue
            m_obj = meas_map.get(r.measure)
            d_key = (r.dimensions or [""])[0]
            d_obj = dim_map.get(d_key)
            dp = prof_dims.get(d_key)

            # Deterministic 100-pt rubric
            score = 0.0
            # 1. Measure quality & additivity (25 pts)
            if m_obj:
                score += 25.0 if (m_obj.kpi_suitable and m_obj.additivity == Additivity.ADDITIVE) else 15.0
            # 2. Dimension quality & cardinality (25 pts)
            if d_obj:
                if d_obj.dimension_category == DimensionCategory.TIME:
                    score += 25.0
                elif d_obj.dimension_category in (DimensionCategory.ORGANIZATION, DimensionCategory.PARTNER, DimensionCategory.PRODUCT, DimensionCategory.GEOGRAPHY):
                    score += 23.0 if (dp and dp.breakdown_suitable) else 18.0
                else:
                    score += 14.0
            # 3. Analytical question & visualization suitability (25 pts)
            has_q = bool(r.analytical_question and len(r.analytical_question) > 12)
            score += 15.0 if has_q else 8.0
            if d_obj and d_obj.dimension_category == DimensionCategory.TIME and r.chart_type in ("line", "combination_column_line", "bar_column"):
                score += 10.0
            elif r.chart_type in ("bar_column", "donut", "table", "stacked_bar_column"):
                score += 8.0
            # 4. Non-redundancy & LLM confidence alignment (25 pts)
            score += 15.0 if d_key not in seen_dims else 4.0
            seen_dims.add(d_key)
            score += min(10.0, max(0.0, (r.suitability_score or 80.0) / 10.0))

            r.suitability_score = round(min(99.0, score), 1)
            scored.append((r.suitability_score, r))

        scored.sort(key=lambda x: x[0], reverse=True)
        # 3-pass diversity-aware selection:
        #   Pass 1: Prefer unique chart_type (max 1 per type)
        #   Pass 2: Allow up to 2 per chart_type if fewer than max_charts selected
        #   Pass 3: Relax cap only when insufficient valid alternatives exist
        selected: List[ChartRecommendationItem] = []
        selected_ids: Set[int] = set()
        type_counts: Dict[str, int] = {}
        family_counts: Dict[str, int] = {}
        pair_counts: Dict[Tuple[str, str, Tuple[str, ...]], int] = {}

        for max_per_type in (1, 2, max_charts):
            while len(selected) < max_charts:
                best_pos = None
                best_adj = -1e9
                for pos, (base_sc, item) in enumerate(scored):
                    if pos in selected_ids:
                        continue
                    ct = (item.chart_type or "").lower()
                    fam = self._chart_family(ct)
                    if type_counts.get(ct, 0) >= max_per_type:
                        continue
                    pk = (item.measure, item.secondary_measure or "", tuple(item.dimensions or []))
                    fam_adj = 12.0 if family_counts.get(fam, 0) == 0 else (-6.0 if family_counts.get(fam, 0) == 1 else -18.0)
                    pair_adj = -25.0 * pair_counts.get(pk, 0)
                    adj = base_sc + fam_adj + pair_adj
                    if adj > best_adj:
                        best_adj = adj
                        best_pos = pos
                if best_pos is None:
                    break
                _, chosen = scored[best_pos]
                selected_ids.add(best_pos)
                ct = (chosen.chart_type or "").lower()
                fam = self._chart_family(ct)
                pk = (chosen.measure, chosen.secondary_measure or "", tuple(chosen.dimensions or []))
                type_counts[ct] = type_counts.get(ct, 0) + 1
                family_counts[fam] = family_counts.get(fam, 0) + 1
                pair_counts[pk] = pair_counts.get(pk, 0) + 1
                selected.append(chosen)

        for idx, item in enumerate(selected):
            if idx < 2:
                item.story_layer = "primary"
                item.col_span = 6
            else:
                item.story_layer = "supporting"
                item.col_span = 4
        return selected

    def validate_custom_chart(
        self,
        model: ClassifiedModel,
        chart_type: str,
        measure: str,
        dimensions: List[str],
        title: str,
        secondary_measure: Optional[str] = None,
        aggregation: str = "SUM",
    ) -> Tuple[bool, List[str], ChartRecommendationItem]:
        errors: List[str] = []
        meas_map = {m.technical_name: m for m in model.measures if not m.is_hidden}
        dim_map = {d.technical_name: d for d in (model.dimensions + model.time_dimensions) if not d.is_hidden}

        if not title.strip():
            errors.append("Chart title is required.")
        if measure not in meas_map:
            errors.append(f"Measure '{measure}' is not available in CDS View '{model.model_id}'.")
        if secondary_measure and secondary_measure not in meas_map:
            errors.append(f"Secondary measure '{secondary_measure}' is not available in CDS View '{model.model_id}'.")
        for d in dimensions:
            if d not in dim_map:
                errors.append(f"Dimension '{d}' is not available in CDS View '{model.model_id}'.")

        resolved_type, was_remapped, reason = resolve_sac_chart_type(chart_type)
        sac_def = SAC_VERIFIED_WIDGETS.get(resolved_type)
        if sac_def:
            if len(dimensions) < sac_def.min_dimensions:
                errors.append(f"{sac_def.sac_name} requires at least {sac_def.min_dimensions} dimension(s).")
            if len(dimensions) > sac_def.max_dimensions:
                errors.append(f"{sac_def.sac_name} supports at most {sac_def.max_dimensions} dimension(s).")

        m_obj = meas_map.get(measure)
        d_obj = dim_map.get(dimensions[0]) if dimensions else None
        sec_obj = meas_map.get(secondary_measure) if secondary_measure else None
        clean_title = title.strip()
        clean_desc = "User-configured custom SAC chart."
        if m_obj and (not clean_title or contains_technical_token(clean_title, [measure, *(dimensions or [])])):
            clean_title, clean_desc = build_deterministic_chart_title(
                m_obj, d_obj, resolved_type, aggregation.upper(), sec_obj
            )

        item = ChartRecommendationItem(
            chart_id=f"custom_ch_{uuid.uuid4().hex[:8]}",
            source_model_id=model.model_id,
            source_model_name=model.display_name,
            chart_type=resolved_type,
            sac_display_name=sac_def.sac_name if sac_def else resolved_type,
            measure=measure,
            secondary_measure=secondary_measure or None,
            dimensions=dimensions,
            aggregation=aggregation.upper(),
            title=clean_title or f"{measure} by {', '.join(dimensions)}",
            businessTitle=clean_title,
            businessDescription=clean_desc,
            technicalMeasureName=measure,
            technicalDimensionName=dimensions[0] if dimensions else None,
            subtitle=model.model_id,
            business_purpose=clean_desc,
            legend_visible=bool(secondary_measure or resolved_type in ("donut", "pie", "combination_column_line", "stacked_bar_column")),
            suitability_score=92.0 if not errors else 40.0,
            sac_compatible=True,
            sac_notes=reason or (sac_def.notes if sac_def else ""),
            was_remapped=was_remapped,
            is_custom=True,
        )
        return len(errors) == 0, errors, item


class CrossModelAnalyzer:
    """Discovers valid shared dimensions, keys, and compatibility across multiple CDS models."""

    def analyze(self, models: List[ClassifiedModel]) -> List[CrossModelRelationship]:
        relationships: List[CrossModelRelationship] = []
        if len(models) < 2:
            return relationships

        for i in range(len(models)):
            for j in range(i + 1, len(models)):
                m1 = models[i]
                m2 = models[j]

                dims1 = {d.technical_name: d for d in (m1.dimensions + m1.time_dimensions) if not d.is_hidden}
                dims2 = {d.technical_name: d for d in (m2.dimensions + m2.time_dimensions) if not d.is_hidden}

                shared_exact = sorted(set(dims1.keys()) & set(dims2.keys()))
                # Exclude pure currency/unit technical columns from primary join keys
                join_fields = [
                    k for k in shared_exact
                    if dims1[k].dimension_category not in (DimensionCategory.CURRENCY_UNIT,)
                ]

                if not join_fields:
                    relationships.append(CrossModelRelationship(
                        relationship_id=f"rel_{m1.model_id}_{m2.model_id}",
                        source_model=m1.model_id,
                        target_model=m2.model_id,
                        relationship_fields=[],
                        cardinality="None",
                        currency_compatible=False,
                        grain_compatible=False,
                        validation_status="incompatible",
                        rationale=f"No shared business dimensions or keys discovered between {m1.model_id} and {m2.model_id}.",
                    ))
                    continue

                # Check currency & grain compatibility
                curr1 = {m.currency_field for m in m1.measures if m.currency_field}
                curr2 = {m.currency_field for m in m2.measures if m.currency_field}
                curr_compat = bool(curr1 and curr2) or (not curr1 and not curr2)

                has_time_join = any(dims1[k].role.value == "time" for k in join_fields)
                has_entity_join = any(
                    dims1[k].dimension_category in (
                        DimensionCategory.PARTNER, DimensionCategory.PRODUCT, DimensionCategory.ORGANIZATION, DimensionCategory.GEOGRAPHY
                    )
                    for k in join_fields
                )

                if has_entity_join and has_time_join:
                    status = "valid"
                    card = "N:M (Conformed Dimensions)"
                    grain_ok = True
                    rationale = f"Conformed dimensions ({', '.join(join_fields[:4])}) allow safe cross-model filtering and aligned KPIs."
                elif has_entity_join or has_time_join:
                    status = "warning"
                    card = "N:M (Partial Conformance)"
                    grain_ok = True
                    rationale = f"Partial conformance on {', '.join(join_fields[:3])}; avoid mixing incompatible document-item grains."
                else:
                    status = "incompatible"
                    card = "None"
                    grain_ok = False
                    rationale = "Shared fields are insufficient for safe analytical joining."

                relationships.append(CrossModelRelationship(
                    relationship_id=f"rel_{m1.model_id}_{m2.model_id}",
                    source_model=m1.model_id,
                    target_model=m2.model_id,
                    relationship_fields=join_fields,
                    cardinality=card,
                    currency_compatible=curr_compat,
                    grain_compatible=grain_ok,
                    validation_status=status,
                    rationale=rationale,
                ))

        return relationships


class MultiDashboardGenerator:
    """Validates and builds independent dashboards + SAC Blueprints from user configuration."""

    def __init__(self):
        self.kpi_validator = KPIDefinitionValidator()
        self.bp_generator = SACBlueprintGenerator()

    def generate_dashboards(
        self,
        dashboards: List[UserDashboardConfig],
        models_by_id: Dict[str, ClassifiedModel],
        accepted_relationships: List[CrossModelRelationship],
    ) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        valid_rel_pairs = {
            tuple(sorted([r.source_model, r.target_model]))
            for r in accepted_relationships
            if r.validation_status in ("valid", "warning")
        }

        for dash in dashboards:
            if not dash.widgets:
                raise ValueError(f"Dashboard '{dash.name}' has no widgets selected.")

            source_ids = sorted({w.source_model_id for w in dash.widgets})
            for sid in source_ids:
                if sid not in models_by_id:
                    raise ValueError(f"Dashboard '{dash.name}' references unknown CDS model '{sid}'.")

            # If multiple models are combined on one dashboard, ensure relationships are valid & accepted
            if len(source_ids) > 1:
                for i in range(len(source_ids)):
                    for j in range(i + 1, len(source_ids)):
                        pair = tuple(sorted([source_ids[i], source_ids[j]]))
                        if pair not in valid_rel_pairs:
                            raise ValueError(
                                f"Dashboard '{dash.name}' combines '{source_ids[i]}' and '{source_ids[j]}' without an accepted valid cross-model relationship."
                            )

            # Validate every KPI & chart widget against its own source CDS model
            kpi_widgets = [w for w in dash.widgets if w.kind == "kpi" and w.kpi]
            chart_widgets = [w for w in dash.widgets if w.kind == "chart" and w.chart]

            validated_kpis: List[KpiRecommendation] = []
            calc_measures_by_kpi_id: Dict[str, Any] = {}
            for kw in kpi_widgets:
                m = models_by_id[kw.source_model_id]
                k_dict = kw.kpi
                chk = self.kpi_validator.validate(
                    CustomKpiInput(
                        kpi_id=k_dict.get("kpi_id"),
                        kpi_name=k_dict.get("kpi_name", ""),
                        description=k_dict.get("business_explanation", ""),
                        primary_measure=k_dict.get("source_measure", ""),
                        secondary_measure=(k_dict.get("source_measures") or [None, None])[1] if len(k_dict.get("source_measures") or []) > 1 else None,
                        aggregation=k_dict.get("aggregation", "SUM"),
                        formula=k_dict.get("formula"),
                        dimensions=k_dict.get("suitable_dimensions") or [],
                        unit=k_dict.get("unit"),
                        currency_field=k_dict.get("currency_field"),
                        format_hint=k_dict.get("format_hint", "number"),
                    ),
                    m,
                )
                if not chk.is_valid:
                    raise ValueError(f"KPI '{k_dict.get('kpi_name')}' on '{dash.name}' failed validation: {'; '.join(chk.errors)}")
                k_obj = KpiRecommendation(**k_dict)
                validated_kpis.append(k_obj)
                if chk.calculated_measure is not None:
                    calc_measures_by_kpi_id[k_obj.kpi_id] = chk.calculated_measure.model_dump()

            # Build per-dashboard wireframe & accurate SAC blueprint reflecting ONLY the user's selected widgets
            primary_model = models_by_id[source_ids[0]]
            bp_widgets: List[Dict[str, Any]] = []
            canvas_w = 1440
            margin_x = 16

            # Position KPIs in top horizontal row
            if validated_kpis:
                gap_x = 8
                n_k = len(validated_kpis)
                kpi_w = int((canvas_w - margin_x * 2 - gap_x * (n_k - 1)) / n_k)
                for idx, kw in enumerate(kpi_widgets):
                    k = validated_kpis[idx]
                    bp_widgets.append({
                        "widgetId": k.kpi_id,
                        "widgetName": k.kpi_name,
                        "widgetType": "KPI",
                        "dashboardPage": dash.name,
                        "displayTitle": k.kpi_name,
                        "description": k.business_explanation,
                        "sourceModel": kw.source_model_id,
                        "position": {"x": margin_x + idx * (kpi_w + gap_x), "y": 148, "width": kpi_w, "height": 90, "zIndex": 2},
                        "dataBinding": {
                            "sourceModel": models_by_id[kw.source_model_id].display_name,
                            "cdsTechnicalName": kw.source_model_id,
                            "primaryMeasure": k.source_measure,
                            "secondaryMeasure": k.source_measures[1] if len(k.source_measures) > 1 else None,
                            "selectedDimensions": k.suitable_dimensions,
                            "aggregationMethod": k.aggregation,
                            "formula": k.formula,
                            "calculatedMeasure": calc_measures_by_kpi_id.get(k.kpi_id),
                            "currency": k.currency_field or k.unit,
                            "unit": k.unit or k.unit_field,
                            "decimalPrecision": 2,
                        },
                        "chartConfig": {
                            "sacChartType": "Numeric Point",
                            "sacWidgetId": "numeric_point",
                            "chartTitle": k.kpi_name,
                            "chartSubtitle": kw.source_model_id,
                            "colors": ["#1769C2", "#13865C", "#D04452", "#718096"],
                        },
                        "style": SACBlueprintGenerator._kpi_style(),
                        "kpiConfig": {
                            "kpiCategory": "percentage" if k.format_hint == "percent" else ("currency" if k.format_hint == "currency" else ("count" if k.aggregation in ("COUNT", "COUNT_DISTINCT") else "absolute")),
                            "prefix": "",
                            "suffix": "%" if k.format_hint == "percent" else "",
                            "conditionalFormatting": {"positiveColor": "#13865C", "negativeColor": "#D04452", "neutralColor": "#718096"},
                            "thresholds": [],
                            "comparison": {
                                "available": bool(k.intelligence_decision and k.intelligence_decision.comparison_meaningful),
                                "comparisonMeasure": k.intelligence_decision.comparison_metric if k.intelligence_decision else None,
                            },
                            "target": None,
                            "variance": {"available": False},
                            "businessDirection": k.intelligence_decision.business_direction if k.intelligence_decision else "unclassified",
                            "trendRepresentation": k.intelligence_decision.trend_representation if k.intelligence_decision else "arrow_with_pct",
                            "semanticColorRule": k.intelligence_decision.semantic_color_rule if k.intelligence_decision else {},
                            "businessInterpretation": k.intelligence_decision.business_interpretation if k.intelligence_decision else "",
                            "llmDecision": k.intelligence_decision.model_dump() if k.intelligence_decision else None,
                            "validationStatus": k.validation_status,
                        },
                        "executionContract": build_widget_execution_contract(
                            widget_id=k.kpi_id,
                            widget_type="KPI",
                            source_model=kw.source_model_id,
                            measures=k.source_measures or [k.source_measure],
                            dimensions=k.suitable_dimensions,
                            aggregation=k.aggregation,
                        ),
                        "sacCompatibility": {
                            "status": "native",
                            "sacWidgetId": "numeric_point",
                            "sacDisplayName": "Numeric Point",
                            "notes": "Native SAC Numeric Point widget.",
                            "limitations": ["Angular mini-sparkline requires SAC custom widget or adjacent mini-chart."],
                            "manualSteps": [f"Bind Numeric Point to {kw.source_model_id}.{k.source_measure} ({k.aggregation})."],
                        },
                    })

            # Position charts cleanly in a 3-column (3x2 for 6 charts) non-overlapping grid below KPI row
            cur_y = 264 if validated_kpis else 148
            cur_x = margin_x
            row_max_h = 260
            chart_gap = 12
            third_w = int((canvas_w - margin_x * 2 - chart_gap * 2) / 3)
            for cw in chart_widgets:
                ch = cw.chart
                raw_type = ch.get("chart_type", "bar_column")
                resolved_type, was_remapped, remap_reason = resolve_sac_chart_type(raw_type)
                sac_def = SAC_VERIFIED_WIDGETS.get(resolved_type)

                half_w = int((canvas_w - margin_x * 2 - chart_gap) / 2)
                c_span = ch.get("col_span")
                w_span = (
                    canvas_w - margin_x * 2
                    if cw.size == "full" or c_span == 12
                    else (half_w if cw.size == "half" or c_span == 6 else (third_w * 2 + chart_gap if cw.size == "wide" else third_w))
                )
                if cur_x + w_span > canvas_w - margin_x + 4:
                    cur_x = margin_x
                    cur_y += row_max_h + chart_gap

                meas_list = [m for m in [ch.get("measure"), ch.get("secondary_measure")] if m]
                dims_list = ch.get("dimensions") or []
                chart_title = ch.get("title") or "Chart"
                legend_vis = ch.get("legend_visible", True)
                legend_pos = ch.get("legend_position", "top")
                primary_hex = ch.get("color") or "#1769C2"

                chart_entry: Dict[str, Any] = {
                    "widgetId": cw.widget_id,
                    "widgetName": chart_title,
                    "widgetType": "Table" if resolved_type == "table" else "Chart",
                    "dashboardPage": dash.name,
                    "displayTitle": chart_title,
                    "description": ch.get("business_purpose", ""),
                    "sourceModel": cw.source_model_id,
                    "position": {"x": cur_x, "y": cur_y, "width": w_span, "height": row_max_h, "zIndex": 2},
                    "dataBinding": {
                        "sourceModel": models_by_id[cw.source_model_id].display_name,
                        "cdsTechnicalName": cw.source_model_id,
                        "primaryMeasure": ch.get("measure"),
                        "secondaryMeasure": ch.get("secondary_measure"),
                        "selectedDimensions": dims_list,
                        "aggregationMethod": ch.get("aggregation", "SUM"),
                        "formula": None,
                    },
                    "builderConfig": SACBlueprintGenerator.build_chart_builder_config(
                        chart_type=resolved_type,
                        measures=meas_list,
                        dimensions=dims_list,
                        aggregation=ch.get("aggregation", "SUM"),
                        sorting=ch.get("sorting", "DESC"),
                        legend_visible=legend_vis,
                        legend_position=legend_pos,
                    ),
                    "styling": SACBlueprintGenerator.build_chart_styling_config(
                        title=chart_title,
                        subtitle=ch.get("subtitle", ""),
                        width=w_span,
                        height=row_max_h,
                        measures=meas_list,
                        dimensions=dims_list,
                        primary_color=primary_hex,
                        legend_visible=legend_vis,
                        legend_position=legend_pos,
                    ),
                    "chartConfig": {
                        "sacChartType": sac_def.sac_name if sac_def else resolved_type,
                        "sacWidgetId": resolved_type,
                        "categoryAxis": (dims_list or [None])[0],
                        "valueAxis": ch.get("measure"),
                        "series": meas_list,
                        "measures": meas_list,
                        "dimensions": dims_list,
                        "legendVisible": legend_vis,
                        "legendPosition": legend_pos,
                        "colors": [primary_hex, "#8DBCE8", "#163A5F", "#45A1D9"],
                        "chartTitle": chart_title,
                        "chartSubtitle": cw.source_model_id,
                    },
                    "style": SACBlueprintGenerator._chart_style(),
                    "executionContract": build_widget_execution_contract(
                        widget_id=cw.widget_id,
                        widget_type="Table" if resolved_type == "table" else "Chart",
                        source_model=cw.source_model_id,
                        measures=meas_list,
                        dimensions=dims_list,
                        aggregation=ch.get("aggregation", "SUM"),
                        chart_type=resolved_type,
                    ),
                    "sacCompatibility": {
                        "status": "limited" if was_remapped else "native",
                        "sacWidgetId": resolved_type,
                        "sacDisplayName": sac_def.sac_name if sac_def else resolved_type,
                        "notes": sac_def.notes if sac_def else "Verified native SAC widget.",
                        "limitations": [remap_reason] if was_remapped and remap_reason else [],
                        "manualSteps": [f"Add {sac_def.sac_name if sac_def else resolved_type} bound to {cw.source_model_id}."],
                    },
                }
                if resolved_type == "table":
                    clean_meas = [m for m in meas_list if m not in dims_list]
                    all_cols = dims_list + clean_meas
                    chart_entry["tableConfig"] = {
                        "dimensions": dims_list,
                        "measures": clean_meas,
                        "columnOrder": all_cols,
                        "columnVisibility": {c: True for c in all_cols},
                        "columnWidths": {c: 140 for c in all_cols},
                        "drillDown": dims_list[1:],
                        "sorting": {"field": ch.get("measure") or (dims_list[0] if dims_list else None), "direction": ch.get("sorting", "DESC")},
                        "conditionalFormatting": {"enabled": True, "positiveColor": "#13865C", "negativeColor": "#D04452"},
                        "numberFormat": ch.get("number_format", "compact_currency"),
                        "totals": {"showTotalRow": True, "showSubtotals": False},
                        "fontFamily": "Inter, IBM Plex Sans, sans-serif",
                        "headerColor": "#102A43",
                        "rowColor": "#20364D",
                        "width": w_span,
                        "height": row_max_h,
                        "sacCompatibility": chart_entry["sacCompatibility"],
                    }
                bp_widgets.append(chart_entry)
                cur_x += w_span + chart_gap

            calc_measures_list = []
            for sid in source_ids:
                calc_measures_list.extend(cm.model_dump() for cm in derive_calculated_measures(models_by_id[sid]))

            source_models_objs = [models_by_id[sid] for sid in source_ids]
            data_model_registry = build_field_registry_from_models(source_models_objs).model_dump()
            canvas_h = max(900, cur_y + row_max_h + 40)
            layout_spec = LayoutSpec(
                canvasWidth=canvas_w,
                canvasHeight=canvas_h,
                pageNavigation=[{"pageId": dash.dashboard_id, "title": dash.name}],
            ).model_dump()
            design_system = DesignSystemTheme().model_dump()
            normalized_filters = normalize_global_filters(dash.accepted_filters, primary_model.model_id, models_by_id)
            tri_widgets = [enrich_widget_tri_spec(w, idx) for idx, w in enumerate(bp_widgets)]
            story_init = StoryInitializationSpec(
                storyName=dash.name,
                storyDescription=dash.description or f"User-composed SAC dashboard from {', '.join(source_ids)}.",
                storyPageCreation=[dash.name],
            )
            model_sel = build_model_selection_spec(source_models_objs)
            page_cfg = PageConfigurationSpec(canvasDimensions={"width": canvas_w, "height": canvas_h})
            theme_cfg = ThemeConfigurationSpec()
            input_controls = build_input_controls_spec(normalized_filters)
            story_objects = build_story_objects_spec(dash.name, primary_model.display_name)
            story_plan = build_story_construction_plan(story_init, model_sel, tri_widgets, input_controls, story_objects)

            blueprint = {
                "blueprintVersion": SACBlueprintGenerator.BLUEPRINT_VERSION,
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
                    "dashboardId": dash.dashboard_id,
                    "dashboardName": dash.name,
                    "description": story_init.storyDescription,
                    "sourceCdsView": primary_model.display_name if len(source_ids) == 1 else f"Consolidated ({len(source_ids)} CDS Views)",
                    "sourceTechnicalName": ", ".join(source_ids),
                    "sourceModels": source_ids,
                    "createdAt": datetime.now(timezone.utc).isoformat(),
                    "relationships": [
                        r.model_dump() for r in accepted_relationships
                        if r.source_model in source_ids and r.target_model in source_ids
                    ],
                    "canvasWidth": canvas_w,
                    "canvasHeight": canvas_h,
                    "backgroundColor": "#F4F8FD",
                    "filterPanelBackgroundColor": "#EAF3FA",
                    "headerBackgroundColor": "#102A43",
                    "theme": "Royal Blue Enterprise (PowerPoint SAC Reference)",
                    "pageNavigation": [{"pageId": dash.dashboard_id, "title": dash.name}],
                    "globalFilters": dash.accepted_filters,
                    "widgetCount": len(tri_widgets),
                    "blueprintVersion": SACBlueprintGenerator.BLUEPRINT_VERSION,
                },
                "globalFiltersNormalized": normalized_filters,
                "dataModel": data_model_registry,
                "layout": layout_spec,
                "designSystem": design_system,
                "calculatedMeasures": calc_measures_list,
                "widgets": tri_widgets,
                "sacCompatibilitySummary": {
                    "nativeCount": sum(1 for w in bp_widgets if w["sacCompatibility"]["status"] == "native"),
                    "limitedCount": sum(1 for w in bp_widgets if w["sacCompatibility"]["status"] == "limited"),
                    "manualCount": 0,
                    "unsupportedCount": 0,
                    "importDisclaimer": "Internal SAC Builder Blueprint JSON representing this dashboard's exact configured widgets.",
                },
            }
            val_res = validate_sac_blueprint(blueprint, models_by_id)
            q_score = score_blueprint_quality(blueprint, val_res)
            blueprint["validationResult"] = val_res.model_dump()
            blueprint["qualityScore"] = q_score.model_dump()

            results.append({
                "dashboard_id": dash.dashboard_id,
                "name": dash.name,
                "layout_mode": dash.layout_mode,
                "source_models": source_ids,
                "accepted_filters": dash.accepted_filters,
                "kpi_widgets": [w.model_dump() for w in kpi_widgets],
                "chart_widgets": [w.model_dump() for w in chart_widgets],
                "blueprint": blueprint,
                "sac_blueprint": blueprint,
            })

        return results
