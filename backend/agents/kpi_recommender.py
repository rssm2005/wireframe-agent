"""
AI KPI Recommendation Engine (Metadata-Only, Strictly Validated).

Passes ONLY extracted metadata and automatic classification signals to Gemini
(via the existing `clients/llm_client.py` fallback chain). Zero actual or
simulated data rows are ever included in any prompt.

All generated KPI specifications are strictly validated against the model's
classified measures, dimensions, additivity rules, and supported ECharts types.
"""

from __future__ import annotations
import hashlib
import json
import re
from typing import Any, Dict, List, Optional, Set, Tuple
from pydantic import BaseModel, Field
from rich.console import Console

import config
from agents.business_naming import build_business_kpi_title, contains_technical_token, humanize_cds_label
from agents.calculated_measures import (
    FormulaEngine,
    derive_calculated_measures,
    is_currency_field_metadata,
    is_percentage_field_metadata,
    safe_eval_ast,
)
from agents.classifier import Additivity, ClassifiedField, ClassifiedModel, DimensionCategory
from agents.synthetic_data import synthetic_sample_prompt
from agents.kpi_formula_resolver import KPIFormulaResolution, resolve_kpi_formula
from clients.llm_client import AIExecutionTraceEntry, generate_recommendation_with_meta
from utils.sac_visualization_registry import (
    REGISTRY_VERSION as SAC_REGISTRY_VERSION,
    get_allowed_chart_ids,
    resolve_sac_chart_type,
)

console = Console()

GLOBAL_KPI_MIN = 5
GLOBAL_KPI_TARGET = 6
MAX_KPI_CONTINUATION_CALLS = 2

SUPPORTED_CHARTS = set(get_allowed_chart_ids())

FORMULA_KEYWORDS = {
    "SUM", "AVG", "MIN", "MAX", "COUNT", "COUNT_DISTINCT", "ABS", "ROUND",
    "NULLIF", "COALESCE", "IF", "CASE", "WHEN", "THEN", "ELSE", "END",
    "DIV", "MOD", "AND", "OR", "NOT", "CAST", "AS", "DECIMAL", "FLOAT",
}


class KpiIntelligenceDecision(BaseModel):
    """LLM-inferred business intelligence decision for a KPI's direction, comparison, and presentation."""
    business_direction: str = "unclassified"  # higher_is_better | lower_is_better | neutral | unclassified
    comparison_meaningful: bool = True
    comparison_metric: Optional[str] = "Previous Year"
    trend_representation: str = "arrow_with_pct"  # arrow_with_pct | sparkline_with_pct | delta_only | none
    semantic_color_rule: Dict[str, str] = Field(
        default_factory=lambda: {"increase": "#718096", "decrease": "#718096", "neutral": "#718096"}
    )
    recommended_formatting: Dict[str, Any] = Field(default_factory=dict)
    business_interpretation: str = ""
    reasoning: str = ""


class KpiRecommendation(BaseModel):
    kpi_id: str
    kpi_name: str
    source_measure: str
    source_measures: List[str] = Field(default_factory=list)
    business_explanation: str
    formula: Optional[str] = None
    is_derived: bool = False
    aggregation: str = "SUM"
    additivity: str = "undetermined"
    unit: Optional[str] = None
    currency_field: Optional[str] = None
    unit_field: Optional[str] = None
    format_hint: str = "number"                  # currency, percent, duration, integer, number
    suitable_dimensions: List[str] = Field(default_factory=list)
    recommended_chart: str = "bar_column"
    reason_for_selection: str
    additivity_warning: Optional[str] = None
    validation_status: str = "valid"             # valid, repaired, rejected
    validation_notes: List[str] = Field(default_factory=list)
    business_category: Optional[str] = None
    analytical_purpose: Optional[str] = None
    llm_score: Optional[float] = None
    intelligence_decision: Optional[KpiIntelligenceDecision] = None
    formula_resolution: Optional[KPIFormulaResolution] = None
    sac_compatible: bool = True
    sac_registry_version: str = SAC_REGISTRY_VERSION


class LlmIsolationAudit(BaseModel):
    data_rows_sent_to_llm: int = 0          # actual SAP rows: always 0
    synthetic_rows_sent_to_llm: int = 0     # generated rows, neutral codes only
    prompt_contains_sample_records: bool = False
    metadata_fields_sent: int = 0
    relationships_sent: int = 0
    prompt_sha256: str = ""
    isolation_policy: str = (
        "Metadata and coarse field statistics only. Neither actual nor synthetic records are sent."
    )


class KpiValidationReport(BaseModel):
    total_candidates: int = 0
    accepted_count: int = 0
    repaired_count: int = 0
    rejected_count: int = 0
    rejected_reasons: List[str] = Field(default_factory=list)
    pipeline_diagnostics: Dict[str, Any] = Field(default_factory=dict)


class KpiRecommendationResponse(BaseModel):
    model_id: str
    generation_source: str                       # actual provider (e.g. "gemini", "groq") or "metadata_fallback"
    provider: Optional[str] = None
    model: Optional[str] = None
    business_context: Optional[str] = None
    count_rationale: Optional[str] = None
    recommendation_count_status: str = "target_met"  # target_met | insufficient_candidates | exhausted_partial
    llm_status_message: str
    kpis: List[KpiRecommendation] = Field(default_factory=list)
    validation: KpiValidationReport
    llm_isolation: LlmIsolationAudit
    execution_trace: Optional[AIExecutionTraceEntry] = None


def _format_hint_for_measure(m: ClassifiedField, is_pct_formula: bool = False) -> str:
    if is_pct_formula or is_percentage_field_metadata(m):
        return "percent"
    if m.semantic_type == "currency" or is_currency_field_metadata(m):
        return "currency"
    if m.semantic_type == "duration":
        return "duration"
    if m.semantic_type in ("count",) or (m.data_type == "integer" and not m.currency_field):
        return "integer"
    return "number"


def _normalize_chart_id(
    raw_chart: Optional[str],
    has_time: bool,
    dim_count: int,
    measure_count: int,
    semantic_type: Optional[str],
) -> Tuple[str, bool, Optional[str]]:
    return resolve_sac_chart_type(
        raw_chart,
        has_time=has_time,
        dim_count=dim_count,
        measure_count=measure_count,
        semantic_type=semantic_type,
    )


def _extract_formula_identifiers(formula: str) -> List[str]:
    # Remove single-quoted strings if any
    cleaned = re.sub(r"'[^']*'", "", formula)
    tokens = re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", cleaned)
    return [t for t in tokens if t.upper() not in FORMULA_KEYWORDS]


def _pick_default_dimensions(
    model: ClassifiedModel,
    measure: ClassifiedField,
    limit: int = 3,
) -> List[str]:
    dims = [d for d in model.dimensions if not d.is_hidden and d.dimension_category != DimensionCategory.CURRENCY_UNIT]
    selected: List[str] = []

    def _add_first(cat: DimensionCategory, prefer_granularity: Optional[Tuple[str, ...]] = None) -> None:
        cands = [d for d in dims if d.dimension_category == cat and d.technical_name not in selected]
        if not cands:
            return
        if prefer_granularity:
            for kw in prefer_granularity:
                match = next((d for d in cands if kw in (d.label or "").lower() or kw in json.dumps(d.annotations).lower()), None)
                if match:
                    selected.append(match.technical_name)
                    return
        selected.append(cands[0].technical_name)

    _add_first(DimensionCategory.TIME, ("year-month", "yearmonth", "quarter", "date"))
    if measure.semantic_type in ("currency", "quantity"):
        _add_first(DimensionCategory.PRODUCT, ("category", "group"))
        _add_first(DimensionCategory.GEOGRAPHY, ("region", "country"))
        _add_first(DimensionCategory.ORGANIZATION)
        _add_first(DimensionCategory.PARTNER, ("segment",))
    elif measure.semantic_type in ("duration", "count"):
        _add_first(DimensionCategory.STATUS)
        _add_first(DimensionCategory.GEOGRAPHY, ("region", "country"))
        _add_first(DimensionCategory.ORGANIZATION)
    else:
        _add_first(DimensionCategory.ORGANIZATION)
        _add_first(DimensionCategory.GEOGRAPHY, ("region", "country"))
        _add_first(DimensionCategory.PRODUCT, ("category", "group"))

    if len(selected) < limit:
        for d in dims:
            if d.technical_name not in selected and d.dimension_category not in (DimensionCategory.DOCUMENT,):
                selected.append(d.technical_name)
            if len(selected) >= limit:
                break

    return selected[:limit]


def _sanitize_annotations(anns: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not anns:
        return {}
    allowed_prefixes = ("analytics", "aggregation", "measures", "semantics", "common", "objectmodel", "sap:")
    return {
        k: v for k, v in anns.items()
        if any(str(k).lower().startswith(p) for p in allowed_prefixes)
    }


def _build_metadata_only_payload(model: ClassifiedModel) -> Dict[str, Any]:
    """
    Construct a strictly metadata-only dictionary for the LLM prompt.
    Guaranteed to contain ZERO actual or simulated row values.
    """
    return {
        "model_id": model.model_id,
        "display_name": model.display_name,
        "description": model.description,
        "source_type": model.source_type,
        "measures": [
            {
                "technical_name": m.technical_name,
                "label": m.label,
                "description": m.description,
                "data_type": m.data_type,
                "is_key": m.is_key,
                "aggregation": m.aggregation,
                "additivity": m.additivity.value if m.additivity else "undetermined",
                "semantic_type": m.semantic_type,
                "unit": m.unit,
                "currency_field": m.currency_field,
                "unit_field": m.unit_field,
                "kpi_suitable": m.kpi_suitable,
                "kpi_caveats": m.kpi_caveats,
                "annotations": _sanitize_annotations(m.annotations),
            }
            for m in model.measures
            if not m.is_hidden
        ],
        "dimensions": [
            {
                "technical_name": d.technical_name,
                "label": d.label,
                "description": d.description,
                "data_type": d.data_type,
                "role": d.role.value,
                "dimension_category": d.dimension_category.value if d.dimension_category else "other",
                "is_key": d.is_key,
                "source_relationship": d.source_relationship,
                "annotations": _sanitize_annotations(d.annotations),
            }
            for d in {x.technical_name: x for x in [*model.time_dimensions, *model.dimensions]}.values()
            if not d.is_hidden
        ],
        "relationships": [
            {
                "name": r.name,
                "source_field": r.source_field,
                "target_entity": r.target_entity,
                "target_field": r.target_field,
                "cardinality": r.cardinality,
            }
            for r in model.relationships
        ],
        "summary": model.summary.model_dump(),
    }


def _validate_kpi_candidate(
    raw: Dict[str, Any],
    idx: int,
    model: ClassifiedModel,
    valid_measures: Dict[str, ClassifiedField],
    valid_dimensions: Dict[str, ClassifiedField],
) -> Tuple[Optional[KpiRecommendation], Optional[str]]:
    """
    Strictly validate a single KPI candidate against classified model metadata.
    Never allows invented measures, hidden fields, unknown dimensions, or
    unsupported formulas referencing nonexistent columns.
    """
    kpi_name = str(raw.get("kpi_name") or raw.get("name") or "").strip()
    # "QuantityRelevant" and similar field names leave a word that means nothing to the reader.
    kpi_name = re.sub(r"(?<=\w)\s+relevant$", "", kpi_name, flags=re.IGNORECASE)
    if not kpi_name:
        return None, f"Candidate #{idx + 1}: missing kpi_name."

    src_primary = str(raw.get("source_measure") or "").strip()
    raw_sources = raw.get("source_measures")
    source_list: List[str] = []
    if isinstance(raw_sources, list):
        source_list = [str(s).strip() for s in raw_sources if str(s).strip()]
    if src_primary and src_primary not in source_list:
        source_list.insert(0, src_primary)
    elif not src_primary and source_list:
        src_primary = source_list[0]

    # Case-insensitive lookup helper
    meas_lower = {k.lower(): k for k in valid_measures}
    dim_lower = {k.lower(): k for k in valid_dimensions}

    notes: List[str] = []
    status = "valid"

    # A dimension may only be counted: COUNT_DISTINCT(BillingDocument), never summed.
    formula_text = str(raw.get("formula") or "")
    raw_agg = str(raw.get("aggregation") or "").upper()
    countable_dims = {
        name: d for name, d in valid_dimensions.items()
        if d.dimension_category not in (DimensionCategory.CURRENCY_UNIT, DimensionCategory.TIME)
        and (
            re.search(rf"COUNT_DISTINCT\s*\(\s*{re.escape(name)}\s*\)", formula_text, re.IGNORECASE)
            or (raw_agg == "COUNT_DISTINCT" and name == src_primary)
        )
    }

    resolved_primary = valid_measures.get(src_primary) and src_primary or meas_lower.get(src_primary.lower())
    if not resolved_primary and src_primary in countable_dims and raw_agg == "COUNT_DISTINCT":
        resolved_primary = src_primary
    if not resolved_primary:
        return None, f"Candidate '{kpi_name}': source_measure '{src_primary}' does not exist or is hidden/unsuitable."
    if resolved_primary != src_primary:
        notes.append(f"Aligned source_measure '{src_primary}' -> '{resolved_primary}'.")
        status = "repaired"

    resolved_sources: List[str] = []
    for s in source_list:
        match = s if (s in valid_measures or s in countable_dims) else meas_lower.get(s.lower())
        if not match:
            return None, f"Candidate '{kpi_name}': referenced measure '{s}' does not exist or is excluded."
        if match not in resolved_sources:
            resolved_sources.append(match)
    if resolved_primary not in resolved_sources:
        resolved_sources.insert(0, resolved_primary)

    measure_obj = valid_measures.get(resolved_primary) or countable_dims[resolved_primary]
    is_distinct_count = resolved_primary not in valid_measures

    # Validate formula (do not invent unsupported calculations)
    formula_raw = raw.get("formula")
    formula: Optional[str] = str(formula_raw).strip() if formula_raw not in (None, "", "null", "None", "N/A") else None
    is_derived = False
    is_pct_formula = False
    if not formula:
        # A ratio is calculated from its own numerator and denominator, not from its record values.
        formula = (measure_obj.calculation or {}).get("formula")

    if formula:
        identifiers = _extract_formula_identifiers(formula)
        unknown_ids = [
            tok for tok in identifiers
            if tok not in valid_measures and tok not in countable_dims and tok.lower() not in meas_lower
        ]
        if unknown_ids:
            return None, (
                f"Candidate '{kpi_name}': formula '{formula}' references unsupported field(s): "
                + ", ".join(unknown_ids)
                + "."
            )
        # Ensure all formula measure tokens are captured in resolved_sources
        for tok in identifiers:
            canon = tok if (tok in valid_measures or tok in countable_dims) else meas_lower[tok.lower()]
            if canon not in resolved_sources:
                resolved_sources.append(canon)
        # Determine if derived calculation differs from a trivial single-field aggregation
        distinct_formula_measures = {
            tok if (tok in valid_measures or tok in countable_dims) else meas_lower[tok.lower()]
            for tok in identifiers
        }
        has_operator = any(op in formula for op in ("+", "-", "*", "/"))
        if len(distinct_formula_measures) >= 2 or has_operator:
            is_derived = True
            if "* 100" in formula or "*100" in formula or "%" in formula:
                is_pct_formula = True
            # AST syntax check (never eval)
            try:
                norm = FormulaEngine.AGG_PATTERN.sub(lambda m: m.group(2), formula)
                safe_eval_ast(norm, {tok: 100.0 for tok in identifiers})
            except Exception as exc:
                return None, f"Candidate '{kpi_name}': invalid formula syntax '{formula}' ({exc})."
            # Currency & unit compatibility validation via FormulaEngine
            compat = FormulaEngine.validate_measure_compatibility(formula, model)
            if compat["validationStatus"] == "invalid":
                return None, (
                    f"Candidate '{kpi_name}': formula '{formula}' failed compatibility validation: "
                    + "; ".join(compat["validationErrors"])
                )
            if compat["validationWarnings"]:
                notes.extend(compat["validationWarnings"])
                if status == "valid":
                    status = "repaired"
        else:
            # Simple single-field aggregation string -> treat as direct KPI
            formula = None

    # Validate suitable dimensions
    raw_dims = raw.get("suitable_dimensions") or []
    if not isinstance(raw_dims, list):
        raw_dims = []
    valid_dim_names: List[str] = []
    dropped_dims: List[str] = []
    for d in raw_dims:
        d_str = str(d).strip()
        if not d_str:
            continue
        match = d_str if d_str in valid_dimensions else dim_lower.get(d_str.lower())
        if match and valid_dimensions[match].dimension_category != DimensionCategory.CURRENCY_UNIT:
            if match not in valid_dim_names:
                valid_dim_names.append(match)
        else:
            dropped_dims.append(d_str)

    if dropped_dims:
        notes.append(f"Removed unsupported/descriptor dimension(s): {', '.join(dropped_dims)}.")
        status = "repaired"

    if not valid_dim_names:
        valid_dim_names = _pick_default_dimensions(model, measure_obj)
        if valid_dim_names:
            notes.append("Populated suitable_dimensions from classified model dimensions.")
            status = "repaired"

    has_time_in_dims = any(
        valid_dimensions[d].dimension_category == DimensionCategory.TIME
        for d in valid_dim_names
    )

    rec_chart, was_remapped, remap_reason = _normalize_chart_id(
        raw.get("recommended_chart"),
        has_time=has_time_in_dims or model.summary.has_time,
        dim_count=len(valid_dim_names),
        measure_count=len(resolved_sources),
        semantic_type="ratio" if is_pct_formula else measure_obj.semantic_type,
    )
    if was_remapped:
        notes.append(remap_reason or f"Remapped chart '{raw.get('recommended_chart')}' -> SAC-compatible '{rec_chart}'.")
        status = "repaired"

    agg = str(raw.get("aggregation") or measure_obj.aggregation or ("FORMULA" if is_derived else "SUM")).upper()
    if is_derived and formula == (measure_obj.calculation or {}).get("formula"):
        agg = "FORMULA"
    elif not is_derived and (measure_obj.calculation or {}).get("mode") == "NONE" and agg != "COUNT_DISTINCT":
        return None, f"Candidate '{kpi_name}': '{resolved_primary}' is a ratio or average and the CDS view does not say how to calculate it."
    if agg not in {"SUM", "AVG", "MIN", "MAX", "LAST", "FIRST", "COUNT", "COUNT_DISTINCT", "FORMULA"}:
        agg = measure_obj.aggregation or ("FORMULA" if is_derived else "SUM")

    if not is_derived and agg == "SUM" and (measure_obj.additivity == Additivity.NON_ADDITIVE or measure_obj.semantic_type == "ratio" or (measure_obj.unit or "").strip() == "%"):
        return None, f"Candidate '{kpi_name}': percentage/ratio or non-additive measure '{resolved_primary}' cannot use SUM aggregation."

    if formula and "/" not in formula and "SUM(" in formula.upper() and (
        measure_obj.additivity == Additivity.NON_ADDITIVE
        or measure_obj.semantic_type == "ratio"
        or (measure_obj.unit or "").strip() == "%"
    ):
        return None, f"Candidate '{kpi_name}': percentage/ratio measure '{resolved_primary}' requires numerator/denominator formula, not SUM()."

    additivity = (
        Additivity.NON_ADDITIVE.value
        if (is_derived and ("/" in (formula or "") or is_pct_formula))
        else (measure_obj.additivity.value if measure_obj.additivity else Additivity.UNDETERMINED.value)
    )

    additivity_warning: Optional[str] = None
    if additivity == Additivity.SEMI_ADDITIVE.value:
        additivity_warning = "Semi-additive snapshot metric: use latest period value instead of summing across time."
    elif additivity == Additivity.NON_ADDITIVE.value:
        additivity_warning = "Non-additive metric: recompute ratio/average/distinct count at target grain instead of summing."
    elif measure_obj.currency_field:
        additivity_warning = f"Currency-bound ({measure_obj.currency_field}): filter to a single currency or apply FX conversion."

    unit = "%" if is_pct_formula else measure_obj.unit
    format_hint = _format_hint_for_measure(measure_obj, is_pct_formula=is_pct_formula)

    if is_distinct_count:
        agg, format_hint, unit = "COUNT_DISTINCT", "integer", None
        additivity = Additivity.NON_ADDITIVE.value
    elif is_derived and "/" in (formula or "") and not is_pct_formula and not (
        valid_measures.get(resolved_sources[-1]) and valid_measures[resolved_sources[-1]].semantic_type == measure_obj.semantic_type
    ):
        # Value per document or per unit keeps the currency of the value.
        format_hint = _format_hint_for_measure(measure_obj)

    explanation = str(raw.get("business_explanation") or "").strip()
    if not explanation or contains_technical_token(explanation, [measure_obj.technical_name]):
        explanation = f"Shows {humanize_cds_label(measure_obj.label, measure_obj.technical_name, measure_obj.semantic_type, role='measure')} for the selected period, compared with the prior year."
    reason = str(raw.get("reason_for_selection") or measure_obj.kpi_suitability_reason or "High-value KPI-suitable measure identified from metadata.").strip()

    slug = re.sub(r"[^a-z0-9]+", "_", kpi_name.lower()).strip("_") or f"kpi_{idx + 1}"
    raw_id = str(raw.get("kpi_id") or "").strip()
    kpi_id = raw_id if raw_id.startswith("kpi_") else f"kpi_{slug}"
    biz_cat = str(raw.get("business_category") or "").strip() or None
    ana_purpose = str(raw.get("analytical_purpose") or "").strip() or None
    raw_score = raw.get("recommendation_score")
    llm_score: Optional[float] = None
    if raw_score is not None:
        try:
            llm_score = max(0.0, min(100.0, float(raw_score)))
        except (TypeError, ValueError):
            llm_score = None

    raw_dir = str(raw.get("business_direction") or "").strip().lower()
    if raw_dir not in ("higher_is_better", "lower_is_better", "neutral", "unclassified"):
        raw_dir = "unclassified"
    default_colors = (
        {"increase": "#13865C", "decrease": "#D04452", "neutral": "#718096"}
        if raw_dir == "higher_is_better"
        else (
            {"increase": "#D04452", "decrease": "#13865C", "neutral": "#718096"}
            if raw_dir == "lower_is_better"
            else {"increase": "#718096", "decrease": "#718096", "neutral": "#718096"}
        )
    )
    raw_colors = raw.get("semantic_color_rule")
    color_rule = raw_colors if isinstance(raw_colors, dict) and raw_colors.get("increase") else default_colors
    intel_dec = KpiIntelligenceDecision(
        business_direction=raw_dir,
        comparison_meaningful=bool(raw.get("comparison_meaningful", False)),
        comparison_metric=str(raw.get("comparison_metric")).strip() if raw.get("comparison_metric") else None,
        trend_representation=str(raw.get("trend_representation") or "arrow_with_pct").strip(),
        semantic_color_rule=color_rule,
        recommended_formatting=raw.get("recommended_formatting") if isinstance(raw.get("recommended_formatting"), dict) else {"numberFormat": format_hint},
        business_interpretation=str(raw.get("business_interpretation") or "").strip(),
        reasoning=str(raw.get("reasoning") or reason).strip(),
    )

    raw_weight = str(raw.get("weight_field") or "").strip() or None
    formula_res = resolve_kpi_formula(
        kpi_name=kpi_name,
        source_measure=resolved_primary,
        model=model,
        aggregation=agg,
        formula=formula,
        weight_field=raw_weight,
        unit=unit,
        format_hint=format_hint,
    )
    resolved_formula = (
        formula_res.formula
        if (
            not formula
            and formula_res.verification_status in ("verified", "warning")
            and formula_res.formula
            and ((formula_res.numerator_field and formula_res.denominator_field) or formula_res.weight_field)
        )
        else formula
    )
    return KpiRecommendation(
        kpi_id=kpi_id,
        kpi_name=kpi_name,
        source_measure=resolved_primary,
        source_measures=resolved_sources,
        business_explanation=explanation,
        formula=resolved_formula,
        is_derived=is_derived or bool(formula_res.numerator_field and formula_res.denominator_field),
        aggregation=agg,
        additivity=additivity,
        unit=unit,
        currency_field=None if is_pct_formula else measure_obj.currency_field,
        unit_field=None if is_pct_formula else measure_obj.unit_field,
        format_hint=format_hint,
        suitable_dimensions=valid_dim_names[:4],
        recommended_chart=rec_chart,
        reason_for_selection=reason,
        additivity_warning=additivity_warning,
        validation_status=status,
        validation_notes=notes,
        business_category=biz_cat,
        analytical_purpose=ana_purpose,
        llm_score=llm_score,
        intelligence_decision=intel_dec,
        formula_resolution=formula_res,
        sac_compatible=True,
        sac_registry_version=SAC_REGISTRY_VERSION,
    ), None


_KPI_PRIORITY: Tuple[Tuple[str, float], ...] = (
    (r"price|average|percent|pct|ratio|rate$", 38.0),
    (r"count$|numberof", 50.0),
    (r"cash|freight|insurance|commission|confirmed|open|scheduled", 46.0),
    (r"tax", 54.0),
    (r"return|creditmemo", 66.0),
    (r"discount|rebate", 62.0),
    (r"margin|profit", 88.0),
    (r"cost|cogs", 78.0),
    (r"gross|list", 70.0),
    (r"target|plan|budget", 74.0),
    (r"quantity|qty|volume", 84.0),
    (r"net|revenue|sales|turnover|billed(?:amount|value)", 100.0),
)
_DERIVED_PRIORITY = {
    "gross margin %": 92.0, "gross margin": 86.0, "achievement vs target %": 90.0, "utilisation %": 90.0,
    "overdue share %": 90.0, "average transaction value": 82.0, "return rate %": 72.0, "average selling price": 60.0,
}


def _kpi_priority(m: ClassifiedField) -> float:
    """Business priority of a measure; unknown measures fall back to their suitability score."""
    name = _CURRENCY_SUFFIX_RE.sub("", m.technical_name).lower()
    for pattern, score in _KPI_PRIORITY:
        if re.search(pattern, name):
            break
    else:
        score = 75.0 * (m.kpi_suitability_score or 0.5)
    # A stored percentage or average has no verified way to be aggregated, so it comes last.
    return score - 40.0 if m.additivity == Additivity.NON_ADDITIVE else score


def _synthesize_metadata_fallback_kpis(
    model: ClassifiedModel,
    target_max: int = 6,
) -> List[Dict[str, Any]]:
    """
    KPI candidates built from classified metadata alone, best first.

    Used when no LLM answer is available, and to top up a short LLM answer. Mixes direct
    measures with derived ratios (margin %, average transaction value) and distinct counts.
    """
    ranked: List[Tuple[float, Dict[str, Any]]] = []
    measures = list(model.kpi_suitable_measures)
    anchor = measures[0] if measures else next((m for m in model.measures if not m.is_hidden), None)
    if anchor is None:
        return []
    has_time = model.summary.has_time

    seen_priority: Dict[float, int] = {}
    for m in sorted(measures, key=lambda x: (0 if re.match(r"net|billing|order|sales", x.technical_name, re.IGNORECASE) else 1, x.position)):
        priority = _kpi_priority(m)
        # A second measure of the same kind (another quantity, another price) says little new.
        repeats = seen_priority.get(priority, 0)
        seen_priority[priority] = repeats + 1
        ranked.append((priority - 28.0 * repeats, {
            "kpi_name": m.label,
            "source_measure": m.technical_name,
            "source_measures": [m.technical_name],
            "business_explanation": m.description or f"Measures {m.label} across analytical dimensions.",
            "formula": None,
            "aggregation": m.aggregation or ("SUM" if m.additivity == Additivity.ADDITIVE else "AVG"),
            "suitable_dimensions": _pick_default_dimensions(model, m, limit=3),
            "recommended_chart": "time_series" if has_time else "bar_column",
            "reason_for_selection": m.kpi_suitability_reason or f"Selected from classified {m.semantic_type} measures.",
        }))
    for calc in derive_calculated_measures(model):
        primary = calc.primary_measure or (calc.required_source_fields or [None])[0]
        if not primary:
            continue
        ranked.append((_DERIVED_PRIORITY.get(calc.name.lower(), 65.0), {
            "kpi_name": calc.name,
            "source_measure": primary,
            "source_measures": calc.required_source_fields,
            "business_explanation": calc.business_description,
            "formula": calc.formula,
            "aggregation": "FORMULA",
            "suitable_dimensions": _pick_default_dimensions(model, anchor, limit=3),
            "recommended_chart": "line" if has_time else "bar_column",
            "reason_for_selection": f"Derived SAC calculated measure ({calc.output_data_type}).",
        }))
    for category, noun, score in (
        (DimensionCategory.DOCUMENT, "documents", 58.0), (DimensionCategory.PARTNER, "partners", 48.0), (DimensionCategory.PRODUCT, "products", 44.0),
    ):
        dim = next(
            (d for d in model.dimensions if not d.is_hidden and d.dimension_category == category
             and not re.search(r"item|group|type|name|description|region|country|hierarchy", d.technical_name, re.IGNORECASE)),
            None,
        )
        if dim is not None:
            ranked.append((score, {
                "kpi_name": f"Number of {_plural(dim.label or dim.technical_name)}",
                "source_measure": dim.technical_name,
                "source_measures": [dim.technical_name],
                "business_explanation": f"Distinct {dim.label} values in the selected period.",
                "formula": None,
                "aggregation": "COUNT_DISTINCT",
                "suitable_dimensions": _pick_default_dimensions(model, anchor, limit=3),
                "recommended_chart": "time_series" if has_time else "bar_column",
                "reason_for_selection": f"Activity indicator: how many {noun} are behind the result.",
            }))

    ranked.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in ranked[: target_max + 6]]


def _plural(label: str) -> str:
    if re.search(r"[^aeiou]y$", label):
        return label[:-1] + "ies"
    return label if label.endswith("s") else label + "s"


def _parse_llm_kpi_envelope(response_text: str) -> Tuple[List[Dict[str, Any]], Optional[str], Optional[str]]:
    """Parse LLM JSON response, extracting optional business_context & count_rationale alongside kpis."""
    cleaned = response_text.strip()
    if cleaned.startswith("```json"):
        cleaned = cleaned[7:]
    if cleaned.startswith("```"):
        cleaned = cleaned[3:]
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3]
    cleaned = cleaned.strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\[\s*\{.*\}\s*\]", cleaned, re.DOTALL)
        if not match:
            raise
        parsed = json.loads(match.group(0))

    if isinstance(parsed, dict):
        biz_ctx = str(parsed.get("business_context") or "").strip() or None
        cnt_rat = str(parsed.get("count_rationale") or "").strip() or None
        for key in ("kpis", "recommendations", "kpi_recommendations", "items", "data"):
            if isinstance(parsed.get(key), list):
                return parsed[key], biz_ctx, cnt_rat
        for v in parsed.values():
            if isinstance(v, list):
                return v, biz_ctx, cnt_rat
        return [], biz_ctx, cnt_rat
    return (parsed if isinstance(parsed, list) else []), None, None


def _parse_llm_json(response_text: str) -> List[Dict[str, Any]]:
    kpis, _, _ = _parse_llm_kpi_envelope(response_text)
    return kpis


_CURRENCY_SUFFIX_RE = re.compile(
    r"(InEUR|InUSD|InGBP|InINR|InJPY|InCHF|InAUD|InCAD|InCompanyCodeCurrency|InTransactionCurrency|InGlobalCurrency)$",
    flags=re.IGNORECASE,
)


def _formula_key(formula: str) -> Tuple[str, str]:
    """One key for formulas that give the same figure: spaces, currency variants and brackets do not matter."""
    f_clean = re.sub(r"\s+", "", formula)
    # Normalize currency suffixes inside compound formulas for deduplication
    norm_f = re.sub(
        r"([A-Za-z_][A-Za-z0-9_]*)(?:InEUR|InUSD|InGBP|InINR|InJPY|InCHF|InAUD|InCAD|InCompanyCodeCurrency|InTransactionCurrency|InGlobalCurrency)\b",
        r"\1",
        f_clean,
        flags=re.IGNORECASE,
    ).lower()
    # "(a / b) * 100", "a / NULLIF(b, 0) * 100" and "a * 100 / b" are one ratio.
    plain = re.sub(r"nullif\((.+?\)),0\)", r"\1", norm_f)
    plain = re.sub(r"\*100(?:\.0+)?(?![\d.])", "", plain)
    ratio = re.fullmatch(r"\(*([a-z_]+\(\w+\))\)*/\(*([a-z_]+\(\w+\))\)*", plain)
    if ratio:
        return ("ratio", f"{ratio.group(1)}/{ratio.group(2)}")
    return ("formula", norm_f)


def _semantic_concept_key(rec: KpiRecommendation) -> Tuple[str, str]:
    """
    Normalize currency-variant measure names and trivial single-field aggregation
    formulas (e.g. 'SUM(NetAmountInEUR)' vs 'SUM(NetAmountInUSD)') so semantically
    equivalent KPIs map to the same business-metric identity.
    """
    agg_u = (rec.aggregation or "SUM").upper()
    if rec.formula:
        f_clean = re.sub(r"\s+", "", rec.formula)
        single_agg_m = re.fullmatch(
            r"(SUM|AVG|MIN|MAX|COUNT|COUNT_DISTINCT)\(([A-Za-z_][A-Za-z0-9_]*)\)",
            f_clean,
            flags=re.IGNORECASE,
        )
        if single_agg_m:
            base = _CURRENCY_SUFFIX_RE.sub("", single_agg_m.group(2)).lower()
            return (base, single_agg_m.group(1).upper())
        return _formula_key(f_clean)
    base = _CURRENCY_SUFFIX_RE.sub("", rec.source_measure).lower()
    return (base, agg_u)


def prune_kpis_for_display(
    kpis: List[KpiRecommendation],
    rows: List[Dict[str, Any]],
    rejected_reasons: Optional[List[str]] = None,
    keep_at_least: int = 2,
) -> List[KpiRecommendation]:
    """
    Drop KPIs that add nothing to a customer dashboard, always keeping at least `keep_at_least`:
    - one that cannot be calculated from verified metadata (it would only read "Unavailable");
    - one with the same figure as an earlier KPI, such as Gross Sales when every record has
      gross = net (direct measures, compared record by record).
    Each reason goes to `rejected_reasons`, which the recommendations step shows.
    """
    def _blocked(k: KpiRecommendation) -> bool:
        return bool(k.formula_resolution and k.formula_resolution.verification_status in ("unverified", "invalid"))

    usable = [k for k in kpis if not _blocked(k)]
    if len(usable) >= keep_at_least:
        if rejected_reasons is not None:
            rejected_reasons.extend(
                f"KPI '{k.kpi_name}' left out: {k.formula_resolution.rejection_reason or 'its calculation could not be verified'}"
                for k in kpis if _blocked(k)
            )
        kpis = usable
    if len(rows) < 5:
        return kpis
    kept: List[KpiRecommendation] = []
    seen: Dict[Tuple[Any, ...], str] = {}
    for i, k in enumerate(kpis):
        if not k.formula:
            values = tuple(str(r.get(k.source_measure)) for r in rows)
            key = (k.aggregation, values)
            still_available = len(kept) + len(kpis) - i - 1
            if key in seen and len(set(values)) > 1 and still_available >= keep_at_least:
                if rejected_reasons is not None:
                    rejected_reasons.append(f"KPI '{k.kpi_name}': same values as '{seen[key]}' in every record.")
                continue
            seen.setdefault(key, k.kpi_name)
        kept.append(k)
    return kept


def recommend_kpis(
    classified_model: ClassifiedModel,
    target_min: int = GLOBAL_KPI_MIN,
    target_max: int = GLOBAL_KPI_TARGET,
    prepared_context: Optional[Dict[str, Any]] = None,
    deadline_monotonic: Optional[float] = None,
    synthetic_sample: Optional[Dict[str, Any]] = None,
    ensure_minimum: bool = False,
    llm_decides_count: bool = False,
    local_rows: Optional[List[Dict[str, Any]]] = None,
) -> KpiRecommendationResponse:
    """
    Global KPI Recommendation Orchestrator:
    Aims for 6 (minimum 5) valid, distinct KPIs for EVERY CDS model, using bounded
    progress-tracked LLM continuation and deterministic validation.
    Reuses `prepared_context` when supplied to avoid rebuilding metadata.
    `synthetic_sample` (see `build_synthetic_llm_sample`) is appended to the prompt.
    `llm_decides_count` lets the LLM choose any number from `target_min` to `target_max`; it is
    then asked again only when fewer than `target_min` KPIs came back that can be displayed.
    `local_rows` are compared on this machine to find KPIs that show the same figure; they are never sent.
    `ensure_minimum` fills a short LLM answer up to `target_min` from metadata; those KPIs
    carry a validation note and are counted in `pipeline_diagnostics`.
    """
    from agents.cds_metadata_context import clone_sanitized_context
    metadata_payload = (
        clone_sanitized_context(prepared_context)
        if prepared_context is not None
        else _build_metadata_only_payload(classified_model)
    )
    valid_measures = {
        m.technical_name: m
        for m in (classified_model.kpi_suitable_measures or classified_model.measures)
        if not m.is_hidden
    }
    for m in classified_model.measures:
        if not m.is_hidden and not m.is_key and m.technical_name not in valid_measures:
            if m.semantic_type in ("currency", "quantity", "ratio", "duration", "count", "numeric"):
                valid_measures[m.technical_name] = m
    valid_dimensions = {
        d.technical_name: d
        for d in classified_model.dimensions
        if not d.is_hidden
    }

    countable: List[str] = []
    if llm_decides_count:
        # Only measures the dashboard can calculate are offered.
        valid_measures = {n: m for n, m in valid_measures.items() if (m.calculation or {}).get("mode") != "NONE"}
        countable = [
            n for n, d in valid_dimensions.items()
            if d.dimension_category not in (DimensionCategory.CURRENCY_UNIT, DimensionCategory.TIME)
        ]
        count_rule = (
            f"YOU decide how many KPIs this model deserves: between {target_min} and {target_max}. Choose the number from the metadata: "
            "one KPI per distinct business question (net and gross versions of the same amount count as one). "
            f"Never return fewer than {target_min}: with few measures, use ratios, averages per document, differences between two measures, "
            "or the number of distinct customers, products or documents. "
            "Return them most important first and explain the number in \"count_rationale\"."
        )
        no_short_list = ""
    else:
        count_rule = (
            f"Select the {target_min} to {target_max} strongest, non-redundant KPIs (prefer {target_max} when sufficient valid measures exist; "
            f"select {target_min} when only five strong distinct KPIs are available; return fewer than {target_min} ONLY when fewer than "
            f"{target_min} genuinely valid, distinct KPIs can be constructed from the metadata)."
        )
        no_short_list = f", and never return only 1-2 KPIs when the metadata supports {target_min}-{target_max} distinct business KPIs"

    system_prompt = f"""You are a universal enterprise SAP Analytics & BI Consultant.
Analyze the provided sanitized CDS metadata only (neither actual nor synthetic data rows are ever provided). Never assume a predefined domain, model name, or industry.

First, infer the CDS view's business domain, core business process, key analytical questions, meaningful measures/dimensions, and currency/unit conventions purely from the metadata.

{count_rule}
Consider all distinct business perspectives supported by metadata: overall performance, financial exposure, operational performance, growth/achievement ratios, risk/exceptions (including valid KPIs whose current value may be zero), and volume/activity.
When fewer than {target_max} direct additive measures exist, evaluate mathematically valid derived KPIs (e.g., achievement %, overdue %, net variance) using compatible units/currencies and exact measure technical_name values.
Every KPI is shown with its growth rate % against the prior year, so prefer KPIs for which that comparison means something to the customer.
Never generate weak, redundant, or invented KPIs{no_short_list}.
KPI names are read by customers who do not know SAP: use everyday business words ("Net Sales", "Gross Margin %", "Units Sold"), never field names, currency codes or abbreviations. "business_explanation" follows the same rule.

STRICT RULES:
1. NEVER invent measures, columns, or calculations unsupported by the metadata.
2. NEVER reference hidden or non-KPI-suitable measures.
3. Avoid selecting multiple versions of the same KPI merely because different technical fields represent different currency variants; retain multiple currency variants ONLY when both provide distinct analytical value with clearly distinguished names and rationale.
4. For direct measures, set "formula": null. For derived KPIs (e.g., percentage ratios, margins, averages), write a clear arithmetic formula using ONLY exact measure technical_name identifiers (e.g., "(SUM(MeasureA) / SUM(MeasureB)) * 100") and ensure compatible currencies/units.
5. Respect additivity: NEVER use SUM on non-additive measures; flag semi-additive snapshots and non-additive ratios/averages/distinct counts appropriately.
6. Select 2 to 3 exact dimension technical_name values from the metadata for "suitable_dimensions".
7. Choose "recommended_chart" strictly from: {sorted(SUPPORTED_CHARTS)}.
8. Output a valid JSON object: {{"business_context": "...", "count_rationale": "...", "kpis": [ ... ]}} with NO markdown fences.

Each object inside "kpis" MUST include:
- "kpi_id": short snake_case id (e.g. "kpi_net_revenue")
- "kpi_name": concise business-friendly title (2-5 words)
- "source_measure": primary exact measure technical_name
- "source_measures": array of all exact measure technical_name values used
- "business_explanation": clear business definition in 1-2 sentences
- "business_question": concise business question this KPI answers
- "formula": arithmetic formula using exact technical_name fields, or null if direct aggregation or cannot be verified
- "numerator_field": exact technical_name of numerator measure for ratios/percentages, or null
- "denominator_field": exact technical_name of denominator measure for ratios/percentages, or null
- "weight_field": exact technical_name of weight measure when weighted average applies, or null
- "period_days_field": exact technical_name of reporting-period days field for DSO/time ratios, or null
- "dependencies": array of all exact technical_name fields required by the formula
- "aggregation": SUM, AVG, MIN, MAX, LAST, FIRST, COUNT, COUNT_DISTINCT, or FORMULA (never guess SUM for non-additive or UNKNOWN aggregation fields)
- "business_category": e.g. Revenue, Profitability, Volume, Cost, Efficiency, Quality, Risk
- "analytical_purpose": what business question this KPI answers
- "recommendation_score": 0-100 score reflecting business relevance, data availability, and non-redundancy
- "business_direction": "higher_is_better" | "lower_is_better" | "neutral" | "unclassified" (use "unclassified" if unclear; e.g., returns/cost are "lower_is_better", revenue/margin are "higher_is_better")
- "comparison_meaningful": boolean whether period/target comparison is meaningful
- "comparison_metric": e.g., "Previous Year" | "Previous Period" | null
- "trend_representation": "arrow_with_pct" | "sparkline_with_pct" | "delta_only" | "none"
- "semantic_color_rule": {{"increase": "#HEX", "decrease": "#HEX", "neutral": "#HEX"}} (e.g., for Returns Amount increase is red #D04452; for Revenue increase is green #13865C)
- "business_interpretation": concise business meaning of upward/downward movement (leave empty if unclassified)
- "suitable_dimensions": array of 2-3 exact dimension technical_name values
- "recommended_chart": valid chart ID from the allowed list
- "reason_for_selection": why this KPI was prioritized"""

    derived_opps = derive_calculated_measures(classified_model)
    derived_summary = (
        f"\nVALID DERIVED FORMULA OPPORTUNITIES ({len(derived_opps)}): "
        + json.dumps([{"name": cm.name, "formula": cm.formula} for cm in derived_opps[:8]])
        if derived_opps
        else ""
    )
    ctx_meas_map = {m["technical_name"]: m for m in metadata_payload.get("measures", []) if isinstance(m, dict) and m.get("technical_name")}
    eligible_measure_allowlist = [
        {
            "technical_name": m_obj.technical_name,
            "data_type": m_obj.data_type,
            "role": m_obj.role.value,
            "semantic_type": m_obj.semantic_type,
            "unit": m_obj.unit,
            "currency_field": m_obj.currency_field,
            "unit_field": m_obj.unit_field,
            "aggregation": (
                m_obj.aggregation.upper()
                if (m_obj.aggregation and str(m_obj.aggregation).strip())
                else ("NON_ADDITIVE_UNSPECIFIED" if m_obj.additivity == Additivity.NON_ADDITIVE else "UNKNOWN")
            ),
            "additivity": m_obj.additivity.value if m_obj.additivity else "undetermined",
            "description": m_obj.description or m_obj.label,
            "kpi_caveats": list(m_obj.kpi_caveats or []),
            "safe_annotations": ctx_meas_map.get(m_obj.technical_name, {}).get("safe_annotations", {}),
        }
        for m_obj in valid_measures.values()
    ]
    # Deduplicate measures in user_prompt: send eligible_measure_allowlist once instead of repeating them inside metadata_payload
    compact_meta = {k: v for k, v in metadata_payload.items() if k != "measures"}
    user_prompt = (
        (
            f"KPI COUNT: your decision, from {target_min} to {target_max} DISTINCT, valid, high-value KPIs.\n"
            if llm_decides_count else
            f"REQUIRED KPI COUNT: Select {target_max} (minimum {target_min}) DISTINCT, valid, high-value KPIs.\n"
        ) +
        f"AUTHORITATIVE ALLOWED EXACT MEASURE NAMES ({len(eligible_measure_allowlist)}): "
        + json.dumps([m["technical_name"] for m in eligible_measure_allowlist]) + "\n"
        "STRICT GROUNDING: You MUST reference ONLY exact field names from the allowlist above. "
        "NEVER invent standard SAP field names or aliases not present in this list.\n"
        + (f"These dimensions may only be counted (source_measure = the field, aggregation COUNT_DISTINCT): {json.dumps(countable)}\n" if countable else "")
        + "\n"
        "ELIGIBLE MEASURE DETAILS (NO DATA ROWS):\n"
        + json.dumps(eligible_measure_allowlist, indent=2) + "\n\n"
        "MODEL CONTEXT & DIMENSIONS (NO DATA ROWS):\n"
        + json.dumps(compact_meta, indent=2)
        + derived_summary
        + synthetic_sample_prompt(synthetic_sample)
    )

    prompt_digest = hashlib.sha256((system_prompt + "\n" + user_prompt).encode("utf-8")).hexdigest()
    isolation_audit = LlmIsolationAudit(
        data_rows_sent_to_llm=0,
        prompt_contains_sample_records=False,
        metadata_fields_sent=len(metadata_payload["measures"]) + len(metadata_payload["dimensions"]),
        relationships_sent=len(metadata_payload["relationships"]),
        prompt_sha256=prompt_digest,
    )

    has_llm_key = bool(config.GEMINI_API_KEY or config.GEMINI_API_KEY_2 or config.GROQ_API_KEY or config.OPENROUTER_API_KEY)
    raw_candidates: List[Dict[str, Any]] = []
    generation_source = "metadata_fallback"
    actual_provider: Optional[str] = None
    actual_model: Optional[str] = None
    business_context: Optional[str] = None
    count_rationale: Optional[str] = None
    llm_status_message = ""
    trace_entry = AIExecutionTraceEntry(component_name="kpi_recommendations", status="fallback")

    if has_llm_key:
        try:
            console.print(f"[cyan][KPI Recommender] Sending metadata and {synthetic_sample['record_count'] if synthetic_sample else 0} synthetic records (0 actual SAP rows) for {classified_model.model_id}...[/cyan]")
            llm_res = generate_recommendation_with_meta(
                system_prompt, user_prompt, deadline_monotonic=deadline_monotonic
            ) if deadline_monotonic is not None else generate_recommendation_with_meta(system_prompt, user_prompt)
            trace_entry.latency_ms = llm_res.latency_ms
            trace_entry.attempts = llm_res.attempts
            if synthetic_sample and llm_res.attempts:
                isolation_audit.synthetic_rows_sent_to_llm = int(synthetic_sample["record_count"])
            trace_entry.fallback_used = llm_res.fallback_used
            trace_entry.skipped_due_to_circuit = bool(getattr(llm_res, "skipped_due_to_circuit", False))
            trace_entry.error_category = llm_res.error_category
            trace_entry.http_status = getattr(llm_res, "http_status", None)
            trace_entry.input_tokens = llm_res.input_tokens
            trace_entry.output_tokens = llm_res.output_tokens
            trace_entry.stage_deadline_seconds = getattr(llm_res, "stage_deadline_seconds", None)
            trace_entry.stage_elapsed_ms = float(getattr(llm_res, "stage_elapsed_ms", 0.0) or 0.0)
            trace_entry.remaining_budget_ms = getattr(llm_res, "remaining_budget_ms", None)
            trace_entry.semaphore_wait_ms = float(getattr(llm_res, "semaphore_wait_ms", 0.0) or 0.0)
            trace_entry.provider_request_ms = float(getattr(llm_res, "provider_request_ms", 0.0) or 0.0)
            trace_entry.retry_delay_ms = float(getattr(llm_res, "retry_delay_ms", 0.0) or 0.0)
            trace_entry.provider_attempt_count = int(getattr(llm_res, "provider_attempt_count", 0) or 0)
            if llm_res.success and llm_res.generated_text:
                parsed, business_context, count_rationale = _parse_llm_kpi_envelope(llm_res.generated_text)
                if parsed:
                    raw_candidates = parsed
                    actual_provider = llm_res.provider
                    actual_model = llm_res.model
                    generation_source = actual_provider or "llm"
                    trace_entry.provider = actual_provider
                    trace_entry.model = actual_model
                    trace_entry.status = "success"
                    llm_status_message = f"KPIs recommended by {actual_provider} ({actual_model}) from extracted metadata (0 data rows from SAP sent)."
                else:
                    llm_status_message = "LLM returned an empty KPI list; used metadata-driven fallback."
            else:
                llm_status_message = "Configured LLM providers were unavailable; used metadata-driven fallback."
        except Exception as exc:
            console.print(f"[yellow][KPI Recommender] LLM call failed ({exc}); using metadata-driven fallback.[/yellow]")
            llm_status_message = f"LLM call failed; used metadata-driven fallback ({exc})."
            trace_entry.error_category = "parse_or_runtime_error"
    else:
        llm_status_message = "No LLM API key configured in environment; generated metadata-driven fallback KPIs without calling external LLM."
        trace_entry.error_category = "no_valid_keys"

    if not raw_candidates:
        raw_candidates = _synthesize_metadata_fallback_kpis(classified_model, target_max=target_max)

    accepted: List[KpiRecommendation] = []
    rejected_reasons: List[str] = []
    repaired_count = 0
    seen_names: Set[str] = set()
    seen_signatures: Set[Tuple[str, Optional[str]]] = set()
    seen_concepts: Set[Tuple[str, str]] = set()

    def _ingest_candidates(cand_list: List[Dict[str, Any]], start_idx: int = 0) -> int:
        nonlocal repaired_count
        added_now = 0
        for offset, raw_item in enumerate(cand_list):
            if not isinstance(raw_item, dict):
                rejected_reasons.append(f"Candidate #{start_idx + offset + 1}: not a JSON object.")
                continue
            rec, err = _validate_kpi_candidate(raw_item, start_idx + offset, classified_model, valid_measures, valid_dimensions)
            if err or rec is None:
                rejected_reasons.append(err or f"Candidate #{start_idx + offset + 1}: invalid.")
                continue
            name_key = rec.kpi_name.lower()
            sig = (rec.source_measure, rec.formula)
            concept_key = _semantic_concept_key(rec)
            if name_key in seen_names or sig in seen_signatures:
                rejected_reasons.append(f"Candidate '{rec.kpi_name}': duplicate KPI skipped.")
                continue
            if concept_key in seen_concepts:
                has_explicit_curr_rationale = "currency" in (rec.reason_for_selection or "").lower() and "both" in (rec.reason_for_selection or "").lower()
                if not has_explicit_curr_rationale:
                    rejected_reasons.append(f"Candidate '{rec.kpi_name}': redundant semantic/currency variant of '{concept_key[0]}' skipped.")
                    continue
            seen_names.add(name_key)
            seen_signatures.add(sig)
            seen_concepts.add(concept_key)
            if rec.validation_status == "repaired":
                repaired_count += 1
            m_obj = valid_measures.get(rec.source_measure)
            if m_obj and contains_technical_token(rec.kpi_name, [rec.source_measure]):
                rec.kpi_name = build_business_kpi_title(m_obj, rec.aggregation, rec.kpi_name)
            accepted.append(rec)
            added_now += 1
        if llm_decides_count and generation_source != "metadata_fallback":
            # Leave out what the dashboard would not show before counting, so the LLM replaces it.
            shown = prune_kpis_for_display(accepted, local_rows or [], rejected_reasons, keep_at_least=0)
            added_now -= len(accepted) - len(shown)
            accepted[:] = shown
        return added_now

    _ingest_candidates(raw_candidates, 0)

    # Centralized global continuation strategy: aim for target_max (6), minimum target_min (5)
    total_candidates_seen = len(raw_candidates)
    raw_gemini_count = len(raw_candidates) if generation_source != "metadata_fallback" else 0
    wanted = target_min if llm_decides_count else target_max
    continuation_calls = 0
    continuation_stop_reason = "not_needed"
    if generation_source != "metadata_fallback" and has_llm_key:
        stagnant_calls = 0
        for _followup in range(MAX_KPI_CONTINUATION_CALLS):
            used_measures = {r.source_measure for r in accepted}
            unused_measures = [
                m for m, m_obj in valid_measures.items()
                if m not in used_measures
                and (
                    re.sub(r"(InEUR|InUSD|InGBP|InINR|InCompanyCodeCurrency|InTransactionCurrency|InGlobalCurrency)$", "", m, flags=re.IGNORECASE).lower(),
                    (m_obj.aggregation or "SUM").upper(),
                ) not in seen_concepts
            ]
            unused_derived = [
                cm.formula for cm in derived_opps
                if _formula_key(cm.formula) not in seen_concepts
            ]
            if len(accepted) >= wanted:
                continuation_stop_reason = "target_reached"
                break
            if not unused_measures and not unused_derived and not countable:
                continuation_stop_reason = "no_unused_measures_or_formulas"
                break
            # One spare, so a single invalid suggestion does not leave the dashboard short.
            needed = min(target_max, wanted + (1 if llm_decides_count else 0)) - len(accepted)
            # What was found by comparing records stays on this machine.
            told = [r for r in rejected_reasons if "in every record" not in r]
            rej_hint = f"\nPreviously REJECTED KPIs & reasons (DO NOT repeat these field names or errors): {told[-6:]}" if told else ""
            count_hint = f"\nDimensions that may be counted with COUNT_DISTINCT: {countable}" if countable else ""
            derived_hint = f"\nValid derived formula opportunities: {unused_derived[:6]}" if unused_derived else ""
            compact_followup = (
                f"Model: {classified_model.model_id} ({classified_model.display_name}).\n"
                f"Previously accepted KPIs ({len(accepted)}): {[r.kpi_name for r in accepted]} using {sorted(used_measures)}.\n"
                f"Target: {wanted} distinct valid KPIs (minimum {target_min}). Need {needed} more.\n"
                f"ALLOWED EXACT MEASURE NAMES: {sorted(valid_measures.keys())}.\n"
                f"Unused valid measures: {unused_measures}.{derived_hint}{count_hint}{rej_hint}\n"
                f"Valid dimensions: {sorted(valid_dimensions.keys())[:20]}.\n"
                "STRICT GROUNDING: Reference ONLY exact field names listed above. "
                "Do NOT repeat accepted KPIs or invent nonexistent field names. "
                'Return ONLY JSON: {"kpis": [ ... ]}.'
            )
            try:
                continuation_calls += 1
                fu_res = generate_recommendation_with_meta(
                    system_prompt, compact_followup, deadline_monotonic=deadline_monotonic
                ) if deadline_monotonic is not None else generate_recommendation_with_meta(system_prompt, compact_followup)
                trace_entry.attempts += int(fu_res.attempts or 0)
                trace_entry.latency_ms = round(trace_entry.latency_ms + float(fu_res.latency_ms or 0.0), 1)
                trace_entry.fallback_used = trace_entry.fallback_used or bool(fu_res.fallback_used)
                if fu_res.input_tokens is not None:
                    trace_entry.input_tokens = (trace_entry.input_tokens or 0) + fu_res.input_tokens
                if fu_res.output_tokens is not None:
                    trace_entry.output_tokens = (trace_entry.output_tokens or 0) + fu_res.output_tokens
                if not (fu_res.success and fu_res.generated_text):
                    err_cat = fu_res.error_category or "unknown"
                    continuation_stop_reason = f"llm_call_failed:{err_cat}"
                    break
                fu_parsed, _, _ = _parse_llm_kpi_envelope(fu_res.generated_text)
                if not fu_parsed:
                    stagnant_calls += 1
                    if stagnant_calls >= 2:
                        continuation_stop_reason = "empty_continuation_responses"
                        break
                    continue
                if fu_parsed == raw_candidates and _followup == 0:
                    continuation_stop_reason = "repeated_initial_response"
                    break
                total_candidates_seen += len(fu_parsed)
                added = _ingest_candidates(fu_parsed, total_candidates_seen)
                if added == 0:
                    stagnant_calls += 1
                    if stagnant_calls >= 2:
                        continuation_stop_reason = "no_new_valid_candidates"
                        break
                else:
                    stagnant_calls = 0
            except Exception:
                continuation_stop_reason = "continuation_exception"
                break
        if continuation_stop_reason == "not_needed" and continuation_calls > 0:
            continuation_stop_reason = "max_continuations_reached"
    elif generation_source == "metadata_fallback":
        continuation_stop_reason = "llm_unavailable_fallback"

    # Rank and select top target_max KPIs with category diversity (do not pad weak KPIs when LLM succeeded)
    if len(accepted) > 1 and generation_source != "metadata_fallback":
        ranked: List[KpiRecommendation] = []
        seen_cats: Set[str] = set()
        remaining = sorted(accepted, key=lambda r: r.llm_score if r.llm_score is not None else 80.0, reverse=True)
        while remaining and len(ranked) < target_max:
            best_i = 0
            best_val = -1e9
            for i, cand in enumerate(remaining):
                base_sc = cand.llm_score if cand.llm_score is not None else 80.0
                cat = (cand.business_category or cand.format_hint or "general").lower()
                div_bonus = 6.0 if cat not in seen_cats else 0.0
                if base_sc + div_bonus > best_val:
                    best_val = base_sc + div_bonus
                    best_i = i
            chosen = remaining.pop(best_i)
            seen_cats.add((chosen.business_category or chosen.format_hint or "general").lower())
            ranked.append(chosen)
        accepted = ranked
    else:
        accepted = accepted[:target_max]

    # Fall back to deterministic metadata KPIs ONLY when LLM yielded zero valid KPIs
    if not accepted and valid_measures:
        generation_source = "metadata_fallback"
        actual_provider = None
        actual_model = None
        trace_entry.provider = None
        trace_entry.model = None
        trace_entry.status = "fallback"
        fallback_items = _synthesize_metadata_fallback_kpis(classified_model, target_max=target_max)
        for idx, fb in enumerate(fallback_items):
            if len(accepted) >= target_max:
                break
            rec, err = _validate_kpi_candidate(fb, idx, classified_model, valid_measures, valid_dimensions)
            if rec and rec.kpi_name.lower() not in seen_names and (rec.source_measure, rec.formula) not in seen_signatures:
                accepted.append(rec)
                seen_names.add(rec.kpi_name.lower())
                seen_signatures.add((rec.source_measure, rec.formula))

    topup_count = 0
    if ensure_minimum and generation_source != "metadata_fallback" and len(accepted) < target_min:
        before = len(accepted)
        for fb in _synthesize_metadata_fallback_kpis(classified_model, target_max=target_max):
            if len(accepted) >= target_min:
                break
            _ingest_candidates([fb], total_candidates_seen)
        for rec in accepted[before:]:
            rec.validation_notes.append("Added from CDS metadata because the LLM returned too few valid KPIs.")
        topup_count = len(accepted) - before

    # The UI edits and accepts KPIs by id, so "Gross Margin %" and "Gross Margin" must not share one.
    used_ids: Set[str] = set()
    for rec in accepted:
        base, n = rec.kpi_id, 2
        while rec.kpi_id in used_ids:
            rec.kpi_id = f"{base}_{n}"
            n += 1
        used_ids.add(rec.kpi_id)

    validation = KpiValidationReport(
        total_candidates=total_candidates_seen,
        accepted_count=len(accepted),
        repaired_count=repaired_count,
        rejected_count=len(rejected_reasons),
        rejected_reasons=rejected_reasons,
        pipeline_diagnostics={
            "target_kpi_count": target_max,
            "min_kpi_count": target_min,
            "raw_gemini_count": raw_gemini_count,
            "eligible_measure_count": len(valid_measures),
            "derived_opportunity_count": len(derived_opps),
            "final_accepted_count": len(accepted),
            "metadata_topup_count": topup_count,
            "continuation_calls": continuation_calls,
            "continuation_stop_reason": continuation_stop_reason,
        },
    )

    distinct_opportunities = len({
        (
            re.sub(r"(InEUR|InUSD|InGBP|InINR|InCompanyCodeCurrency|InTransactionCurrency|InGlobalCurrency)$", "", m, flags=re.IGNORECASE).lower(),
            (m_obj.aggregation or "SUM").upper(),
        )
        for m, m_obj in valid_measures.items()
    }) + len(derived_opps)
    if len(accepted) >= target_min:
        rec_count_status = "target_met"
    elif distinct_opportunities < target_min:
        rec_count_status = "insufficient_candidates"
    else:
        rec_count_status = "exhausted_partial"

    return KpiRecommendationResponse(
        model_id=classified_model.model_id,
        generation_source=generation_source,
        provider=actual_provider,
        model=actual_model,
        business_context=business_context,
        count_rationale=count_rationale or f"Selected {len(accepted)} non-redundant KPI(s) based on {classified_model.display_name} metadata.",
        recommendation_count_status=rec_count_status,
        llm_status_message=llm_status_message,
        kpis=accepted,
        validation=validation,
        llm_isolation=isolation_audit,
        execution_trace=trace_entry,
    )
