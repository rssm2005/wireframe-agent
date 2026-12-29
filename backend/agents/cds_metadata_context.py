"""
Centralized Sanitized CDS Metadata Context Builder.

Prepares a single reusable, metadata-only context dictionary per CDS model analysis
for KPI, Chart, and Filter recommendation services. Strictly excludes all actual
and synthetic business records as well as parameter values that could carry business data.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, List, Optional

from agents.classifier import Additivity, ClassifiedField, ClassifiedModel, ClassifiedRole


_SAFE_ANNOTATION_KEYS = (
    "DefaultAggregation",
    "Aggregation.default",
    "Aggregation.referenceElement",
    "Aggregation.verified",
    "AnalyticsDetails.query.formula",
    "Semantics.amount.currencyCode",
    "Semantics.quantity.unitOfMeasure",
    "Common.IsCalendarYear",
    "Common.IsCalendarYearMonth",
    "Common.IsCalendarDate",
    "Common.IsFiscalQuarter",
)


def _safe_aggregation_label(field: ClassifiedField) -> str:
    """Never convert missing aggregation metadata into SUM; expose UNKNOWN explicitly."""
    if field.aggregation and str(field.aggregation).strip():
        return str(field.aggregation).strip().upper()
    if field.additivity == Additivity.NON_ADDITIVE:
        return "NON_ADDITIVE_UNSPECIFIED"
    return "UNKNOWN"


def _extract_safe_annotations(field: ClassifiedField) -> Dict[str, Any]:
    """Keep only structural/semantic annotation flags — never arbitrary raw values."""
    anns = field.annotations or {}
    out: Dict[str, Any] = {}
    for k in _SAFE_ANNOTATION_KEYS:
        if k in anns and anns[k] is not None:
            v = anns[k]
            if isinstance(v, (bool, int, float)) or (isinstance(v, str) and len(v) <= 120):
                out[k] = v
    return out


def _infer_time_granularity(field: ClassifiedField) -> Optional[str]:
    existing = getattr(field, "time_granularity", None)
    if existing:
        return existing
    if field.role != ClassifiedRole.TIME:
        return None
    anns = field.annotations or {}
    if anns.get("Common.IsCalendarYearMonth"):
        return "year_month"
    if anns.get("Common.IsCalendarDate"):
        return "date"
    if anns.get("Common.IsCalendarYear"):
        return "year"
    if anns.get("Common.IsFiscalQuarter"):
        return "quarter"
    if anns.get("Common.IsCalendarMonth"):
        return "month"
    if anns.get("Common.IsCalendarWeek"):
        return "week"
    name_l = field.technical_name.lower()
    if "yearmonth" in name_l or ("year" in name_l and "month" in name_l):
        return "year_month"
    if "date" in name_l:
        return "date"
    if "quarter" in name_l:
        return "quarter"
    if "year" in name_l:
        return "year"
    if "month" in name_l:
        return "month"
    return None


def _sanitize_model_parameters(model_parameters: Optional[Any]) -> List[Dict[str, str]]:
    """Expose parameter names and structural data types ONLY — NEVER parameter values."""
    if not model_parameters:
        return []
    params_out: List[Dict[str, str]] = []
    if isinstance(model_parameters, list):
        for p in model_parameters:
            if isinstance(p, dict):
                name = str(p.get("name") or p.get("parameter_name") or "").strip()
                dtype = str(p.get("type") or p.get("data_type") or p.get("edm_type") or "unknown").strip()
                if name:
                    params_out.append({"name": name, "data_type": dtype})
            elif isinstance(p, str) and p.strip():
                params_out.append({"name": p.strip(), "data_type": "unknown"})
    elif isinstance(model_parameters, dict):
        for name, meta in model_parameters.items():
            dtype = "unknown"
            if isinstance(meta, dict):
                dtype = str(meta.get("type") or meta.get("data_type") or meta.get("edm_type") or "unknown").strip()
            params_out.append({"name": str(name), "data_type": dtype})
    return params_out


def _bucket_cardinality(distinct_count: Optional[int]) -> str:
    if distinct_count is None:
        return "unknown"
    if distinct_count <= 5:
        return "low"
    if distinct_count <= 20:
        return "medium"
    return "high"


def build_coarse_field_stats(
    rows: Optional[List[Dict[str, Any]]],
    model: ClassifiedModel,
) -> Dict[str, Dict[str, Any]]:
    """
    Compute coarse, privacy-safe field stats locally:
    ONLY cardinality bucket (low | medium | high | unknown) and null-presence flag (bool).
    Never exposes row values, exact counts, exact totals, numeric distributions, or dates.
    """
    if not rows:
        return {}
    stats: Dict[str, Dict[str, Any]] = {}
    for f in model.fields:
        if f.is_hidden:
            continue
        name = f.technical_name
        vals = [r.get(name) for r in rows]
        has_nulls = any(v is None or (isinstance(v, str) and v.strip() == "") for v in vals)
        non_null = {str(v) for v in vals if v is not None and not (isinstance(v, str) and v.strip() == "")}
        stats[name] = {
            "cardinality_bucket": _bucket_cardinality(len(non_null)),
            "has_nulls": has_nulls,
        }
    return stats


def build_sanitized_cds_context(
    model: ClassifiedModel,
    model_parameters: Optional[Any] = None,
    coarse_stats: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Build a single sanitized, metadata-only context dict (0 business rows, 0 parameter values, coarse stats only)."""
    cs = coarse_stats or {}
    measures: List[Dict[str, Any]] = [
        {
            "technical_name": m.technical_name,
            "label": m.label,
            "description": m.description or m.label,
            "data_type": m.data_type,
            "role": m.role.value,
            "semantic_type": m.semantic_type,
            "additivity": m.additivity.value if m.additivity else "undetermined",
            "aggregation": _safe_aggregation_label(m),
            "unit": m.unit,
            "currency_field": m.currency_field,
            "unit_field": m.unit_field,
            "kpi_suitable": bool(m.kpi_suitable),
            "kpi_caveats": list(m.kpi_caveats or []),
            "safe_annotations": _extract_safe_annotations(m),
            "has_nulls": bool(cs.get(m.technical_name, {}).get("has_nulls", False)) if m.technical_name in cs else None,
        }
        for m in model.measures
        if not m.is_hidden
    ]
    dimensions: List[Dict[str, Any]] = [
        {
            "technical_name": d.technical_name,
            "label": d.label,
            "description": d.description or d.label,
            "data_type": d.data_type,
            "category": d.dimension_category.value if d.dimension_category else "other",
            "is_key": bool(d.is_key),
            "role": d.role.value,
            "time_granularity": _infer_time_granularity(d),
            "cardinality_bucket": cs.get(d.technical_name, {}).get("cardinality_bucket", "unknown"),
            "has_nulls": bool(cs.get(d.technical_name, {}).get("has_nulls", False)) if d.technical_name in cs else None,
        }
        for d in {x.technical_name: x for x in [*model.time_dimensions, *model.dimensions]}.values()
        if not d.is_hidden
    ]
    hierarchies: List[Dict[str, Any]] = [
        {"technical_name": f.technical_name, "label": f.label}
        for f in model.fields
        if not f.is_hidden and f.role == ClassifiedRole.HIERARCHY
    ]
    relationships: List[Dict[str, Any]] = [
        {
            "name": r.name,
            "source_field": r.source_field,
            "target_entity": r.target_entity,
            "cardinality": r.cardinality,
        }
        for r in (model.relationships or [])
    ]
    return {
        "model_id": model.model_id,
        "display_name": model.display_name,
        "description": model.description or model.display_name,
        "measures": measures,
        "dimensions": dimensions,
        "hierarchies": hierarchies,
        "relationships": relationships,
        "model_parameters": _sanitize_model_parameters(model_parameters),
        "data_rows_included": 0,
        "synthetic_rows_included": 0,
    }


def clone_sanitized_context(ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Return an isolated copy so downstream callers cannot mutate shared state."""
    return deepcopy(ctx)
