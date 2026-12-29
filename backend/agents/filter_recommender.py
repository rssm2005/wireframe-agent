"""
LLM-Powered Input Filter Recommendation Engine (Metadata-Only, Strictly Validated).

Analyzes ALL available dimensions in a ClassifiedModel (technical names, labels,
descriptions, data types, semantic types, cardinality, hierarchies, annotations,
and associations), sends ONLY sanitized metadata to the LLM, and deterministically
validates every recommendation against the actual CDS model.
"""

from __future__ import annotations
import hashlib
import json
import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple
from pydantic import BaseModel, Field

from agents.cds_metadata_context import bucket_cardinality
from agents.cds_understanding import DataUnderstandingReport
from agents.classifier import ClassifiedField, ClassifiedModel, ClassifiedRole, DimensionCategory
from agents.kpi_recommender import LlmIsolationAudit
from agents.synthetic_data import synthetic_sample_prompt
from utils.field_semantics import time_granularity_from_name
from clients.llm_client import AIExecutionTraceEntry, generate_recommendation_with_meta

logger = logging.getLogger("filter_recommender")

ALLOWED_FILTER_CONTROLS = {
    "year_selector",
    "month_selector",
    "date_range",
    "multi_select_dropdown",
    "searchable_multi_select",
    "searchable_lazy_select",
    "geo_selector",
    "boolean_toggle",
}

ALLOWED_SELECTION_MODES = {"single", "multi", "range"}


class RecommendedInputFilter(BaseModel):
    filter_id: str
    source_model_id: str
    technicalFieldName: str
    originalBusinessLabel: str
    displayLabel: str
    description: str
    filterCategory: str = "other"
    filterType: str = "multi_select_dropdown"
    controlType: str = "multi_select_dropdown"
    selectionMode: str = "multi"
    derivedFromDateField: Optional[str] = None
    derivedGranularity: Optional[str] = None  # "year" | "month" | None
    cardinality: Optional[int] = None
    uniquenessRatio: Optional[float] = None
    score: float = 80.0
    rationale: str = ""
    enabled: bool = True
    defaultSelection: Optional[Any] = None
    validationStatus: str = "valid"  # valid | repaired


class FilterValidationReport(BaseModel):
    total_dimensions_analyzed: int = 0
    total_candidates: int = 0
    accepted_count: int = 0
    repaired_count: int = 0
    rejected_count: int = 0
    rejected_reasons: List[str] = Field(default_factory=list)


class FilterRecommendationResponse(BaseModel):
    model_id: str
    generation_source: str  # actual provider (e.g. "gemini", "groq") or "metadata_fallback"
    provider: Optional[str] = None
    model: Optional[str] = None
    llm_status_message: str
    filters: List[RecommendedInputFilter] = Field(default_factory=list)
    validation: FilterValidationReport
    llm_isolation: LlmIsolationAudit
    execution_trace: Optional[AIExecutionTraceEntry] = None


def _collect_all_dimensions(model: ClassifiedModel) -> List[ClassifiedField]:
    """Collect all non-hidden dimensions (time, regular, and hierarchy-role fields) without duplicates."""
    seen: Set[str] = set()
    all_dims: List[ClassifiedField] = []
    hierarchy_fields = [
        f for f in getattr(model, "fields", [])
        if getattr(f, "role", None) == ClassifiedRole.HIERARCHY
    ]
    for f in [
        *getattr(model, "time_dimensions", []),
        *getattr(model, "dimensions", []),
        *hierarchy_fields,
        *getattr(model, "hierarchies", []),
    ]:
        if f.is_hidden:
            continue
        key = f.technical_name.lower()
        if key not in seen:
            seen.add(key)
            all_dims.append(f)
    return all_dims


def _is_date_field(f: ClassifiedField) -> bool:
    dt = (f.data_type or "").lower()
    edm = (f.edm_type or "").lower()
    ann = f.annotations or {}
    return (
        "date" in dt
        or "dats" in dt
        or "date" in edm
        or bool(ann.get("Common.IsCalendarDate"))
    )


def _is_boolean_field(f: ClassifiedField) -> bool:
    dt = (f.data_type or "").lower()
    edm = (f.edm_type or "").lower()
    return "bool" in dt or "boolean" in edm


def _select_control_and_mode(
    field: ClassifiedField,
    cardinality: Optional[int],
    uniqueness_ratio: Optional[float],
    derived_granularity: Optional[str] = None,
    requested_control: Optional[str] = None,
) -> Tuple[str, str]:
    """Deterministically enforce control type & selection mode from semantics, type, and cardinality."""
    if derived_granularity == "year":
        return "year_selector", "multi"
    if derived_granularity == "month":
        return "month_selector", "multi"

    low_name = field.technical_name.lower()
    low_lbl = (field.label or "").lower()
    ann = field.annotations or {}

    if _is_boolean_field(field):
        return "boolean_toggle", "single"

    if ann.get("Common.IsCalendarYear") or (
        ("year" in low_name or "year" in low_lbl)
        and "month" not in low_name
        and "quarter" not in low_name
        and not _is_date_field(field)
    ):
        return "year_selector", "multi"

    if ann.get("Common.IsCalendarYearMonth") or "month" in low_name or "month" in low_lbl:
        return "month_selector", "multi"

    if _is_date_field(field):
        return "date_range", "range"

    if field.dimension_category == DimensionCategory.GEOGRAPHY:
        if cardinality is not None and cardinality >= 25:
            return "searchable_lazy_select", "multi"
        return "geo_selector", "multi"

    if field.dimension_category == DimensionCategory.STATUS:
        return "multi_select_dropdown", "multi"

    # Cardinality-driven rules
    is_high_card_entity = (
        (cardinality is not None and cardinality >= 20)
        or (uniqueness_ratio is not None and uniqueness_ratio >= 0.75 and (cardinality or 0) >= 12)
        or (field.dimension_category in (DimensionCategory.PARTNER, DimensionCategory.PRODUCT, DimensionCategory.DOCUMENT)
            and field.is_key
            and (cardinality is None or cardinality >= 10))
    )
    if is_high_card_entity:
        return "searchable_lazy_select", "multi"

    if cardinality is not None and cardinality >= 8:
        return "searchable_multi_select", "multi"

    if requested_control in ALLOWED_FILTER_CONTROLS:
        mode = "range" if requested_control == "date_range" else ("single" if requested_control == "boolean_toggle" else "multi")
        return requested_control, mode

    return "multi_select_dropdown", "multi"


def _build_sanitized_dimension_context(
    model: ClassifiedModel,
    all_dims: List[ClassifiedField],
    understanding: Optional[DataUnderstandingReport],
) -> Dict[str, Any]:
    """Build strictly metadata-only context for the LLM (zero sample/business rows)."""
    prof_map = {dp.technical_name.lower(): dp for dp in (understanding.dimension_profiles if understanding else [])}
    rel_map: Dict[str, List[Dict[str, str]]] = {}
    for r in model.relationships:
        key = (r.source_field or "").lower()
        rel_map.setdefault(key, []).append({
            "name": r.name,
            "target_entity": r.target_entity,
            "cardinality": r.cardinality,
        })

    dim_specs = []
    for f in all_dims:
        dp = prof_map.get(f.technical_name.lower())
        dim_specs.append({
            "technical_name": f.technical_name,
            "label": f.label,
            "description": f.description or f.label,
            "data_type": f.data_type,
            "edm_type": f.edm_type,
            "role": f.role.value,
            "semantic_type": f.semantic_type,
            "category": f.dimension_category.value if f.dimension_category else "other",
            "is_key": f.is_key,
            "hierarchy": f.role.value == "hierarchy" or bool((f.annotations or {}).get("AnalyticsDetails.query.hierarchy")),
            "annotations": {
                k: v for k, v in (f.annotations or {}).items()
                if any(tok in k.lower() for tok in ("calendar", "fiscal", "address", "country", "region", "semantics", "hierarchy", "text", "label"))
            },
            "cardinality_bucket": bucket_cardinality(dp.cardinality if dp else None),
            "associations": rel_map.get(f.technical_name.lower(), []),
        })

    return {
        "model_id": model.model_id,
        "display_name": model.display_name,
        "description": model.description,
        "total_dimensions": len(dim_specs),
        "dimensions": dim_specs,
        "allowed_control_types": sorted(ALLOWED_FILTER_CONTROLS),
        "allowed_selection_modes": sorted(ALLOWED_SELECTION_MODES),
    }


def _metadata_fallback_filters(
    model: ClassifiedModel,
    all_dims: List[ClassifiedField],
    understanding: Optional[DataUnderstandingReport],
    max_filters: int = 6,
) -> List[Dict[str, Any]]:
    """Deterministic metadata-driven filter recommender when LLM is unavailable."""
    prof_map = {dp.technical_name.lower(): dp for dp in (understanding.dimension_profiles if understanding else [])}
    rel_dims = {r.dimension.lower() for r in (understanding.discovered_relationships if understanding else [])}
    candidates: List[Tuple[float, Dict[str, Any]]] = []

    has_explicit_year = any(
        "year" in d.technical_name.lower() and "month" not in d.technical_name.lower() and not _is_date_field(d)
        for d in all_dims
    )
    has_explicit_month = any(
        "month" in d.technical_name.lower() and "year" not in d.technical_name.lower() and not _is_date_field(d)
        for d in all_dims
    )

    for f in all_dims:
        cat = f.dimension_category
        if cat == DimensionCategory.CURRENCY_UNIT:
            continue
        dp = prof_map.get(f.technical_name.lower())
        card = dp.cardinality if dp else None
        uniq = dp.uniqueness_ratio if dp else None

        score = 60.0
        if cat == DimensionCategory.TIME:
            # Year and month drive the CY vs PY comparison; finer or coarser periods come later.
            granularity = time_granularity_from_name(f.technical_name)
            score = {"year": 90.0, "month": 88.0, "year_month": 82.0, "date": 78.0, "quarter": 74.0}.get(granularity or "", 76.0)
        elif cat == DimensionCategory.ORGANIZATION:
            score = 88.0
        elif cat == DimensionCategory.PARTNER:
            score = 85.0
        elif cat == DimensionCategory.PRODUCT:
            score = 83.0
        elif cat == DimensionCategory.GEOGRAPHY:
            score = 81.0
        elif cat == DimensionCategory.STATUS:
            score = 79.0
        elif cat == DimensionCategory.DOCUMENT and not f.is_key:
            score = 76.0
        elif cat == DimensionCategory.DOCUMENT and f.is_key:
            score = 50.0

        if dp and 2 <= dp.cardinality <= 20:
            score += 4.0
        if dp and dp.missing_count == 0:
            score += 2.0
        if f.technical_name.lower() in rel_dims:
            score += 4.0

        ctrl, mode = _select_control_and_mode(f, card, uniq)
        candidates.append((score, {
            "technicalFieldName": f.technical_name,
            "displayLabel": f.label or f.technical_name,
            "description": f.description or f"Filter dashboard results by {f.label or f.technical_name}.",
            "filterCategory": cat.value if cat else "other",
            "controlType": ctrl,
            "selectionMode": mode,
            "score": round(min(99.0, score), 1),
            "rationale": f"High-value {cat.value if cat else 'dimension'} segment for dashboard slicing.",
        }))

        if _is_date_field(f):
            if not has_explicit_year:
                candidates.append((96.0, {
                    "technicalFieldName": f.technical_name,
                    "displayLabel": "Year",
                    "description": f"Filter by calendar year derived from {f.label or f.technical_name}.",
                    "filterCategory": "time",
                    "controlType": "year_selector",
                    "selectionMode": "multi",
                    "derivedFromDateField": f.technical_name,
                    "derivedGranularity": "year",
                    "score": 93.0,
                    "rationale": f"Derived Year selector mapped to date dimension {f.technical_name}.",
                }))
                has_explicit_year = True
            if not has_explicit_month:
                candidates.append((94.0, {
                    "technicalFieldName": f.technical_name,
                    "displayLabel": "Month",
                    "description": f"Filter by calendar month derived from {f.label or f.technical_name}.",
                    "filterCategory": "time",
                    "controlType": "month_selector",
                    "selectionMode": "multi",
                    "derivedFromDateField": f.technical_name,
                    "derivedGranularity": "month",
                    "score": 90.0,
                    "rationale": f"Derived Month selector mapped to date dimension {f.technical_name}.",
                }))
                has_explicit_month = True

    candidates.sort(key=lambda x: x[0], reverse=True)
    # Spread the filters over business areas: each further one of the same kind ranks lower.
    seen_kinds: Dict[str, int] = {}
    spread: List[Tuple[float, Dict[str, Any]]] = []
    for score, cand in candidates:
        kind = cand["filterCategory"]
        spread.append((score - 7.0 * max(0, seen_kinds.get(kind, 0) - (1 if kind == "time" else 0)), cand))
        seen_kinds[kind] = seen_kinds.get(kind, 0) + 1
    spread.sort(key=lambda x: x[0], reverse=True)
    out = []
    for score, cand in spread[: max_filters * 2]:
        cand["score"] = round(min(99.0, score), 1)
        out.append(cand)
    return out


def _validate_and_normalize_filters(
    raw_candidates: List[Dict[str, Any]],
    model: ClassifiedModel,
    all_dims: List[ClassifiedField],
    understanding: Optional[DataUnderstandingReport],
) -> Tuple[List[RecommendedInputFilter], FilterValidationReport]:
    """Strictly validate every LLM/fallback filter recommendation against actual CDS metadata."""
    dim_by_lower = {d.technical_name.lower(): d for d in all_dims}
    prof_map = {dp.technical_name.lower(): dp for dp in (understanding.dimension_profiles if understanding else [])}

    accepted: List[RecommendedInputFilter] = []
    seen_keys: Set[Tuple[str, str]] = set()
    repaired_count = 0
    rejected_count = 0
    rejected_reasons: List[str] = []

    for idx, raw in enumerate(raw_candidates):
        if not isinstance(raw, dict):
            rejected_count += 1
            rejected_reasons.append(f"Candidate #{idx + 1}: not a JSON object.")
            continue

        tech_name = str(raw.get("technicalFieldName") or raw.get("technical_field_name") or raw.get("field") or "").strip()
        derived_date = str(raw.get("derivedFromDateField") or "").strip() or None
        derived_gran = str(raw.get("derivedGranularity") or "").strip().lower() or None
        if derived_gran not in ("year", "month"):
            derived_gran = None

        target_lookup = (derived_date or tech_name).lower()
        field_obj = dim_by_lower.get(target_lookup)
        if not field_obj:
            rejected_count += 1
            rejected_reasons.append(f"Rejected '{tech_name}': field does not exist in CDS model '{model.model_id}'.")
            continue

        canonical_tech = field_obj.technical_name
        dedup_key = (canonical_tech.lower(), derived_gran or "")
        if dedup_key in seen_keys:
            rejected_count += 1
            rejected_reasons.append(f"Rejected duplicate filter for '{canonical_tech}' ({derived_gran or 'direct'}).")
            continue
        seen_keys.add(dedup_key)

        dp = prof_map.get(canonical_tech.lower())
        card = dp.cardinality if dp else None
        uniq = dp.uniqueness_ratio if dp else None

        req_ctrl = str(raw.get("controlType") or raw.get("filterType") or "").strip()
        ctrl, mode = _select_control_and_mode(
            field_obj,
            card,
            uniq,
            derived_granularity=derived_gran,
            requested_control=req_ctrl,
        )
        was_repaired = bool(req_ctrl and req_ctrl != ctrl)
        if was_repaired:
            repaired_count += 1

        orig_label = field_obj.label or canonical_tech
        display_label = str(raw.get("displayLabel") or raw.get("display_name") or orig_label).strip() or orig_label
        desc = str(raw.get("description") or field_obj.description or f"Filter by {display_label}.").strip()
        cat = str(raw.get("filterCategory") or (field_obj.dimension_category.value if field_obj.dimension_category else "other")).strip()
        score_val = raw.get("score")
        try:
            score_num = max(0.0, min(100.0, float(score_val))) if score_val is not None else 80.0
        except (TypeError, ValueError):
            score_num = 80.0

        suffix = f"_{derived_gran}" if derived_gran else ""
        accepted.append(RecommendedInputFilter(
            filter_id=f"flt_{model.model_id.lower()}_{canonical_tech.lower()}{suffix}",
            source_model_id=model.model_id,
            technicalFieldName=canonical_tech,
            originalBusinessLabel=orig_label,
            displayLabel=display_label,
            description=desc,
            filterCategory=cat,
            filterType=ctrl,
            controlType=ctrl,
            selectionMode=mode,
            derivedFromDateField=canonical_tech if derived_gran else None,
            derivedGranularity=derived_gran,
            cardinality=card,
            uniquenessRatio=uniq,
            score=round(score_num, 1),
            rationale=str(raw.get("rationale") or f"Validated against CDS dimension {canonical_tech}.").strip(),
            enabled=True,
            defaultSelection=None,
            validationStatus="repaired" if was_repaired else "valid",
        ))

    report = FilterValidationReport(
        total_dimensions_analyzed=len(all_dims),
        total_candidates=len(raw_candidates),
        accepted_count=len(accepted),
        repaired_count=repaired_count,
        rejected_count=rejected_count,
        rejected_reasons=rejected_reasons,
    )
    return accepted, report


def _deduplicate_semantic_overlaps(
    filters: List[RecommendedInputFilter],
) -> Tuple[List[RecommendedInputFilter], List[str]]:
    """
    Eliminate overlapping time granularities (e.g., CalendarYear + derived Year,
    YearMonth when Year + Month exist, duplicate Month/Date filters) and text-description duplicates.
    """
    sorted_flts = sorted(filters, key=lambda x: x.score, reverse=True)
    kept: List[RecommendedInputFilter] = []
    removed_reasons: List[str] = []

    has_year = False
    has_month = False
    has_date = False
    seen_labels: Set[str] = set()
    seen_base_concepts: Set[str] = set()

    for flt in sorted_flts:
        low_tech = flt.technicalFieldName.lower()
        norm_lbl = re.sub(r"[^a-z0-9]", "", (flt.displayLabel or "").lower())

        if norm_lbl and norm_lbl in seen_labels:
            removed_reasons.append(f"Removed overlapping filter '{flt.displayLabel}' ({flt.technicalFieldName}): duplicate label.")
            continue

        # Time-granularity overlap elimination
        is_year = flt.controlType == "year_selector" or flt.derivedGranularity == "year" or (
            "year" in low_tech and "month" not in low_tech and "quarter" not in low_tech and flt.controlType != "date_range"
        )
        is_yearmonth = ("yearmonth" in low_tech) or ("year" in low_tech and "month" in low_tech)
        is_month = (flt.controlType == "month_selector" or flt.derivedGranularity == "month" or "month" in low_tech) and not is_yearmonth
        is_date = flt.controlType == "date_range"

        if is_year:
            if has_year:
                removed_reasons.append(f"Removed overlapping Year filter '{flt.displayLabel}' ({flt.technicalFieldName}).")
                continue
            has_year = True
        elif is_month:
            if has_month:
                removed_reasons.append(f"Removed overlapping Month filter '{flt.displayLabel}' ({flt.technicalFieldName}).")
                continue
            has_month = True
        elif is_yearmonth:
            if has_year or has_month:
                removed_reasons.append(f"Removed redundant YearMonth filter '{flt.displayLabel}' ({flt.technicalFieldName}) because Year/Month already exist.")
                continue
        elif is_date:
            if has_date:
                removed_reasons.append(f"Removed overlapping Date filter '{flt.displayLabel}' ({flt.technicalFieldName}).")
                continue
            has_date = True

        # Code vs Text/Description field overlap (e.g., Material vs MaterialDescription / MaterialName)
        base_concept = re.sub(r"(description|desc|text|name|txt)$", "", low_tech)
        if base_concept and base_concept != low_tech and base_concept in seen_base_concepts:
            removed_reasons.append(f"Removed text-description duplicate '{flt.displayLabel}' ({flt.technicalFieldName}).")
            continue
        if base_concept:
            seen_base_concepts.add(base_concept)

        if norm_lbl:
            seen_labels.add(norm_lbl)
        kept.append(flt)

    return kept, removed_reasons


def recommend_input_filters(
    model: ClassifiedModel,
    understanding: Optional[DataUnderstandingReport] = None,
    max_filters: int = 6,
    prepared_context: Optional[Dict[str, Any]] = None,
    deadline_monotonic: Optional[float] = None,
    synthetic_sample: Optional[Dict[str, Any]] = None,
    ensure_minimum: int = 0,
    min_filters: Optional[int] = None,
) -> FilterRecommendationResponse:
    """
    Analyze ALL CDS dimensions and recommend the top 5-6 prioritized, non-overlapping filters.
    Actual SAP rows never leave the backend; `synthetic_sample` holds generated records only.
    `min_filters` lets the LLM choose the number of filters between `min_filters` and `max_filters`.
    """
    all_dims = _collect_all_dimensions(model)
    if prepared_context is not None and isinstance(prepared_context.get("dimensions"), list):
        prof_map = {dp.technical_name.lower(): dp for dp in (understanding.dimension_profiles if understanding else [])}
        context = {
            "model_id": prepared_context.get("model_id", model.model_id),
            "display_name": prepared_context.get("display_name", model.display_name),
            "description": prepared_context.get("description", model.description),
            "total_dimensions": len(prepared_context["dimensions"]),
            "dimensions": [
                {
                    **d,
                    "cardinality_bucket": bucket_cardinality(
                        prof_map[d["technical_name"].lower()].cardinality if d["technical_name"].lower() in prof_map else None
                    ),
                }
                for d in prepared_context["dimensions"]
            ],
            "allowed_control_types": sorted(ALLOWED_FILTER_CONTROLS),
            "allowed_selection_modes": sorted(ALLOWED_SELECTION_MODES),
        }
    else:
        context = _build_sanitized_dimension_context(model, all_dims, understanding)
    context_json = json.dumps(context, indent=2)
    prompt = (
        "You are an expert SAP Analytics Cloud (SAC) BI Architect.\n"
        + (
            "Analyze ALL available dimensions in the SAP CDS model metadata below. YOU decide how many input filters this "
            f"dashboard needs: between {min_filters} and {max_filters}, only those a business user would really use, none overlapping.\n\n"
            if min_filters else
            "Analyze ALL available dimensions in the SAP CDS model metadata below and recommend ONLY the top 5 to 6 most "
            f"business-useful, non-overlapping input filters (max {max_filters}).\n\n"
        ) +
        "Rules:\n"
        "1. Recommend a filter ONLY if its `technicalFieldName` exists in the provided `dimensions` list "
        "(or is a Year/Month filter derived from an existing date dimension via `derivedFromDateField` and `derivedGranularity`).\n"
        "2. Eliminate duplicates and overlaps: never recommend both CalendarYear and a derived Year, never recommend multiple Month filters, "
        "avoid YearMonth when Year and Month are present, and never recommend both a code field and its text/description field.\n"
        "3. Prioritize dimensions that meaningfully segment business performance (time, organization, partner, product, geography, status).\n"
        "4. Choose `controlType` from `allowed_control_types` based on data type, semantics, and cardinality.\n"
        "5. `displayLabel` is read by customers who do not know SAP: 1-3 everyday words such as 'Customer', 'Sales Region', "
        "'Product Line'. No field names, codes or abbreviations.\n"
        "6. Return ONLY a JSON object: {\"filters\": [{\"technicalFieldName\": ..., \"displayLabel\": ..., \"description\": ..., "
        "\"filterCategory\": ..., \"controlType\": ..., \"selectionMode\": ..., \"derivedFromDateField\": null|string, "
        "\"derivedGranularity\": null|\"year\"|\"month\", \"score\": 0-100, \"rationale\": ...}]}.\n\n"
        f"CDS Model Metadata:\n{context_json}"
        + synthetic_sample_prompt(synthetic_sample)
    )
    prompt_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    isolation = LlmIsolationAudit(
        data_rows_sent_to_llm=0,
        prompt_contains_sample_records=False,
        metadata_fields_sent=len(all_dims),
        relationships_sent=len(model.relationships),
        prompt_sha256=prompt_hash,
    )

    generation_source = "metadata_fallback"
    actual_provider: Optional[str] = None
    actual_model: Optional[str] = None
    llm_status = "Using deterministic metadata-driven filter recommendations."
    raw_candidates: List[Dict[str, Any]] = []
    trace_entry = AIExecutionTraceEntry(component_name="filter_recommendations", status="fallback")

    try:
        llm_res = generate_recommendation_with_meta(
            "You are an expert SAP Analytics Cloud (SAC) BI Architect. Return ONLY valid JSON.",
            prompt,
            deadline_monotonic=deadline_monotonic,
        ) if deadline_monotonic is not None else generate_recommendation_with_meta(
            "You are an expert SAP Analytics Cloud (SAC) BI Architect. Return ONLY valid JSON.",
            prompt,
        )
        trace_entry.latency_ms = llm_res.latency_ms
        trace_entry.attempts = llm_res.attempts
        if synthetic_sample and llm_res.attempts:
            isolation.synthetic_rows_sent_to_llm = int(synthetic_sample["record_count"])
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
        llm_res_json = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", llm_res.generated_text.strip())) if (llm_res.success and llm_res.generated_text) else None
        if isinstance(llm_res_json, dict) and isinstance(llm_res_json.get("filters"), list) and llm_res_json["filters"]:
            raw_candidates = llm_res_json["filters"]
            actual_provider = llm_res.provider
            actual_model = llm_res.model
            generation_source = actual_provider or "llm"
            trace_entry.provider = actual_provider
            trace_entry.model = actual_model
            trace_entry.status = "success"
            llm_status = f"Generated by {actual_provider} ({actual_model}) from sanitized CDS dimension metadata."
    except Exception as exc:
        logger.warning("LLM filter recommendation fallback triggered for %s: %s", model.model_id, exc)
        llm_status = f"LLM unavailable ({exc}); used deterministic metadata fallback."
        trace_entry.error_category = "parse_or_runtime_error"

    if not raw_candidates:
        raw_candidates = _metadata_fallback_filters(model, all_dims, understanding, max_filters=max_filters)

    validated, report = _validate_and_normalize_filters(raw_candidates, model, all_dims, understanding)
    if not validated:
        fallback_raw = _metadata_fallback_filters(model, all_dims, understanding, max_filters=max_filters)
        validated, report = _validate_and_normalize_filters(fallback_raw, model, all_dims, understanding)
        generation_source = "metadata_fallback"
        actual_provider = None
        actual_model = None
        trace_entry.provider = None
        trace_entry.model = None
        trace_entry.status = "fallback"

    deduped, overlap_reasons = _deduplicate_semantic_overlaps(validated)
    if overlap_reasons:
        report.rejected_count += len(overlap_reasons)
        report.rejected_reasons.extend(overlap_reasons)

    if generation_source != "metadata_fallback" and len(deduped) < ensure_minimum:
        extra, _ = _validate_and_normalize_filters(
            _metadata_fallback_filters(model, all_dims, understanding, max_filters=max_filters), model, all_dims, understanding
        )
        # LLM choices outrank the added ones, so the overlap check always keeps them.
        for i, flt in enumerate(deduped):
            flt.score = max(flt.score, 99.0 - i * 0.1)
        for flt in extra:
            flt.score = min(flt.score, 90.0)
        merged, _ = _deduplicate_semantic_overlaps([*deduped, *extra])
        deduped = merged[: max(ensure_minimum, len(deduped))]

    final_filters = deduped[:max_filters]
    report.accepted_count = len(final_filters)

    return FilterRecommendationResponse(
        model_id=model.model_id,
        generation_source=generation_source,
        provider=actual_provider,
        model=actual_model,
        llm_status_message=llm_status,
        filters=final_filters,
        validation=report,
        llm_isolation=isolation,
        execution_trace=trace_entry,
    )
