"""
Production-Grade SAC Blueprint Validation, Execution Contract & Quality Scoring Engine.

Validates:
- Structural completeness & duplicate widget IDs
- Field existence, currency/unit consistency, and aggregation semantics
- KPI, Chart, Table, and Global Filter configurations
- Layout bounds, negative dimensions, and widget overlaps
- SAC capability registry status & unverified Playwright execution contracts
- Deterministic 0-100 quality score across 8 weighted categories
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set, Tuple

from agents.blueprint_schema import (
    BlueprintQualityScore,
    BlueprintReadinessLevel,
    BlueprintValidationResult,
    ExecutionContract,
    ValidationIssue,
    ValidationSeverity,
)
from agents.calculated_measures import FormulaEngine
from agents.classifier import Additivity, ClassifiedModel
from agents.sac_story_construction import StoryConstructionAction, validate_action_dependencies
from utils.sac_visualization_registry import SAC_VERIFIED_WIDGETS, get_capability_registry


def build_widget_execution_contract(
    widget_id: str,
    widget_type: str,
    source_model: str,
    measures: Optional[List[str]] = None,
    dimensions: Optional[List[str]] = None,
    aggregation: str = "SUM",
    chart_type: Optional[str] = None,
    dependencies: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Build an internal Playwright execution contract without inventing UI selectors."""
    w_type = (widget_type or "Chart").lower()
    if w_type == "kpi":
        action = "create_numeric_point"
        expected = ["numeric_point_exists", "measure_is_bound", "aggregation_is_verified"]
    elif w_type == "table":
        action = "create_analytical_table"
        expected = ["table_widget_exists", "columns_are_bound", "totals_configured"]
    else:
        action = f"create_chart_{chart_type or 'bar_column'}"
        expected = ["chart_widget_exists", "dimensions_and_measures_bound", "chart_type_verified"]

    return ExecutionContract(
        widgetId=widget_id,
        action=action,
        actionType=w_type,
        sourceModel=source_model,
        dimensions=list(dimensions or []),
        measures=list(measures or []),
        aggregation=aggregation or "SUM",
        dependencies=list(dependencies or ["connect_cds_model", "create_or_open_story"]),
        preconditions=["story_is_open", "story_is_in_edit_mode", "source_model_is_available"],
        expectedResult=expected,
        verificationConditions=[f"widget_visible:{widget_id}", f"data_bound:{source_model}"],
        screenshotCheckpoint=f"after_{widget_id}",
        recoveryCheckpoint=f"before_{widget_id}",
        status="pending",
        automationStatus="unverified",
    ).model_dump()


def normalize_global_filters(
    raw_filters: List[Any],
    default_model_id: str,
    models_by_id: Optional[Dict[str, ClassifiedModel]] = None,
) -> List[Dict[str, Any]]:
    """
    Normalize global filters with explicit unknown-cardinality guards when full
    distinct counts from SAP are unavailable.
    """
    normalized: List[Dict[str, Any]] = []
    for idx, flt in enumerate(raw_filters or []):
        if hasattr(flt, "model_dump"):
            f = flt.model_dump()
        elif isinstance(flt, dict):
            f = dict(flt)
        else:
            f = {"technicalFieldName": str(flt), "displayLabel": str(flt)}

        tech = str(f.get("technicalFieldName") or f.get("field") or "").strip()
        src_model = str(f.get("source_model_id") or f.get("sourceModel") or default_model_id).strip()
        label = str(f.get("displayLabel") or f.get("label") or tech or f"Filter {idx + 1}").strip()
        fid = str(f.get("filterId") or f.get("filter_id") or f"flt_{tech.lower() or idx + 1}")

        model_obj = (models_by_id or {}).get(src_model)
        field_obj = None
        if model_obj and tech:
            field_obj = next((fld for fld in model_obj.fields if fld.technical_name == tech and not fld.is_hidden), None)

        # Do not infer complete cardinality from a 20-row preview
        raw_card = f.get("cardinality")
        has_full_card = bool(f.get("cardinalityConfidence") == "exact" and isinstance(raw_card, int))
        cardinality = raw_card if has_full_card else "unknown"
        cardinality_confidence = "exact" if has_full_card else "unknown"

        ctrl = str(f.get("controlType") or f.get("filterType") or "multi_select_dropdown")
        if field_obj and field_obj.is_key and cardinality == "unknown" and ctrl == "multi_select_dropdown":
            ctrl = "searchable_lazy_select"

        val_status = "valid" if (not model_obj or field_obj is not None) else "invalid"

        normalized.append({
            **f,
            "filterId": fid,
            "sourceModel": src_model,
            "technicalFieldName": tech,
            "displayLabel": label,
            "dataType": field_obj.data_type if field_obj else f.get("dataType", "unknown"),
            "filterCategory": f.get("filterCategory") or f.get("dimension_category") or "other",
            "controlType": ctrl,
            "selectionMode": f.get("selectionMode") or "multi",
            "defaultSelection": f.get("defaultSelection"),
            "searchConfig": {"enabled": "searchable" in ctrl, "lazy": "lazy" in ctrl},
            "multiSelectConfig": {"enabled": (f.get("selectionMode") or "multi") == "multi"},
            "cardinality": cardinality,
            "cardinalityConfidence": cardinality_confidence,
            "validationStatus": val_status,
            "sacCompatibility": f.get("sacCompatibility") or {"status": "unverified"},
        })
    return normalized


def validate_sac_blueprint(
    blueprint: Dict[str, Any],
    models_by_id: Optional[Dict[str, ClassifiedModel]] = None,
) -> BlueprintValidationResult:
    """Run comprehensive 11-point validation across structure, semantics, layout, SAC compatibility, and execution contracts."""
    errors: List[ValidationIssue] = []
    warnings: List[ValidationIssue] = []
    unverified: List[ValidationIssue] = []

    dash = blueprint.get("dashboard") or {}
    widgets = blueprint.get("widgets") or []
    data_model = blueprint.get("dataModel") or {}
    field_registry = data_model.get("fieldRegistry") or {}
    calc_measures = blueprint.get("calculatedMeasures") or []
    global_filters = blueprint.get("globalFiltersNormalized") or dash.get("globalFilters") or []

    if not dash.get("dashboardId") or not dash.get("dashboardName"):
        errors.append(ValidationIssue(code="MISSING_DASHBOARD_ID", severity=ValidationSeverity.ERROR, component="dashboard", message="Dashboard ID and name are required."))
    if not widgets:
        errors.append(ValidationIssue(code="EMPTY_WIDGETS", severity=ValidationSeverity.ERROR, component="widgets", message="Blueprint contains zero widgets."))
    if not field_registry:
        warnings.append(ValidationIssue(code="MISSING_FIELD_REGISTRY", severity=ValidationSeverity.WARNING, component="dataModel", message="Centralized field registry is missing."))

    # Validate field registry semantics (detect org/geo identifiers misclassified as measures & unverified fields)
    unverified_field_count = 0
    for f_key, f_entry in field_registry.items():
        if not isinstance(f_entry, dict):
            continue
        f_name = str(f_entry.get("technicalFieldName") or f_key)
        f_role = str(f_entry.get("role") or "")
        if f_role == "measure" and any(
            tok in f_name.lower()
            for tok in ("salesorganization", "salesoffice", "salesemployee", "country", "companycode", "plant")
        ):
            errors.append(ValidationIssue(
                code="IDENTIFIER_AS_MEASURE",
                severity=ValidationSeverity.ERROR,
                component=f_name,
                message=f"Organizational/geographic identifier '{f_name}' must not be classified as an additive measure.",
            ))
        if f_entry.get("validationStatus") == "unverified":
            unverified_field_count += 1
            unverified.append(ValidationIssue(
                code="UNVERIFIED_FIELD_SEMANTICS",
                severity=ValidationSeverity.UNVERIFIED,
                component=f_name,
                message=f"Field '{f_name}' lacks verified currency/unit/aggregation metadata.",
            ))

    # Validate calculated measures
    for cm in calc_measures:
        st = cm.get("validationStatus") or cm.get("validation_status") or "valid"
        name = cm.get("name") or cm.get("displayLabel") or "CalculatedMeasure"
        if st == "invalid":
            errors.append(ValidationIssue(code="INVALID_FORMULA", severity=ValidationSeverity.ERROR, component=name, message="; ".join(cm.get("validationErrors") or ["Invalid formula."])))
        elif st == "warning":
            warnings.append(ValidationIssue(code="FORMULA_WARNING", severity=ValidationSeverity.WARNING, component=name, message="; ".join(cm.get("validationWarnings") or ["Formula has metadata warnings."])))
        elif st == "unverified":
            unverified.append(ValidationIssue(code="FORMULA_UNVERIFIED", severity=ValidationSeverity.UNVERIFIED, component=name, message="; ".join(cm.get("validationWarnings") or ["Currency/unit metadata is unverified."])))

    # Validate widgets: duplicate IDs, fields, aggregation, table overlap, layout bounds, SAC compat, execution contracts
    seen_ids: Set[str] = set()
    boxes_by_page: Dict[str, List[Tuple[str, int, int, int, int]]] = {}
    canvas_w = int(dash.get("canvasWidth") or 1440)
    canvas_h = int(dash.get("canvasHeight") or 900)
    valid_pages = {p.get("title") for p in (dash.get("pageNavigation") or []) if p.get("title")}
    cap_reg = get_capability_registry()
    implemented_ids = set(cap_reg.get("implemented_ids") or [])

    kpi_count = 0
    chart_count = 0
    table_count = 0

    for w in widgets:
        wid = str(w.get("widgetId") or "")
        wtype = str(w.get("widgetType") or "Chart")
        if wtype == "KPI":
            kpi_count += 1
        elif wtype == "Table":
            table_count += 1
        else:
            chart_count += 1

        if not wid:
            errors.append(ValidationIssue(code="MISSING_WIDGET_ID", severity=ValidationSeverity.ERROR, component="widget", message="Widget is missing widgetId."))
        elif wid in seen_ids:
            errors.append(ValidationIssue(code="DUPLICATE_WIDGET_ID", severity=ValidationSeverity.ERROR, component=wid, message=f"Duplicate widgetId '{wid}'."))
        seen_ids.add(wid)

        db = w.get("dataBinding") or {}
        src_model = db.get("cdsTechnicalName") or w.get("sourceModel") or dash.get("sourceTechnicalName")
        model_obj = (models_by_id or {}).get(src_model)
        prim_meas = db.get("primaryMeasure")
        dims = db.get("selectedDimensions") or []
        agg = str(db.get("aggregationMethod") or "SUM").upper()

        # Table dimension vs measure collision check
        if wtype == "Table" and prim_meas and prim_meas in dims:
            errors.append(ValidationIssue(code="TABLE_FIELD_CONFLICT", severity=ValidationSeverity.ERROR, component=wid, message=f"Field '{prim_meas}' cannot be both a dimension and measure."))

        if model_obj:
            meas_map = {m.technical_name: m for m in model_obj.measures if not m.is_hidden}
            dim_map = {d.technical_name: d for d in [*model_obj.dimensions, *model_obj.time_dimensions] if not d.is_hidden}
            if prim_meas and prim_meas not in meas_map:
                errors.append(ValidationIssue(code="UNKNOWN_MEASURE", severity=ValidationSeverity.ERROR, component=wid, message=f"Measure '{prim_meas}' not found in '{src_model}'."))
            elif prim_meas and agg == "SUM" and meas_map[prim_meas].additivity == Additivity.NON_ADDITIVE:
                errors.append(ValidationIssue(code="NON_ADDITIVE_SUM", severity=ValidationSeverity.ERROR, component=wid, message=f"Measure '{prim_meas}' is non-additive and cannot use SUM."))
            for d in dims:
                if d not in dim_map:
                    errors.append(ValidationIssue(code="UNKNOWN_DIMENSION", severity=ValidationSeverity.ERROR, component=wid, message=f"Dimension '{d}' not found in '{src_model}'."))
            if db.get("formula"):
                f_compat = FormulaEngine.validate_measure_compatibility(db["formula"], model_obj)
                if f_compat["validationStatus"] == "invalid":
                    errors.append(ValidationIssue(code="INVALID_WIDGET_FORMULA", severity=ValidationSeverity.ERROR, component=wid, message="; ".join(f_compat["validationErrors"])))

        # Layout validation
        pos = w.get("position")
        page = w.get("dashboardPage") or "Executive"
        if valid_pages and page not in valid_pages:
            warnings.append(ValidationIssue(code="INVALID_PAGE_REF", severity=ValidationSeverity.WARNING, component=wid, message=f"Page '{page}' is not listed in pageNavigation."))
        if not isinstance(pos, dict):
            errors.append(ValidationIssue(code="MISSING_POSITION", severity=ValidationSeverity.ERROR, component=wid, message="Widget is missing position."))
        else:
            x, y, ww, hh = int(pos.get("x", 0)), int(pos.get("y", 0)), int(pos.get("width", 0)), int(pos.get("height", 0))
            if ww <= 0 or hh <= 0 or x < 0 or y < 0:
                errors.append(ValidationIssue(code="NEGATIVE_DIMENSIONS", severity=ValidationSeverity.ERROR, component=wid, message=f"Invalid widget geometry ({x}, {y}, {ww}x{hh})."))
            if x + ww > canvas_w + 4 or y + hh > canvas_h + 4:
                warnings.append(ValidationIssue(code="OUTSIDE_CANVAS", severity=ValidationSeverity.WARNING, component=wid, message=f"Widget exceeds canvas bounds ({canvas_w}x{canvas_h})."))
            for o_id, ox, oy, ow, oh in boxes_by_page.get(page, []):
                if x < ox + ow and x + ww > ox and y < oy + oh and y + hh > oy:
                    errors.append(ValidationIssue(code="WIDGET_OVERLAP", severity=ValidationSeverity.ERROR, component=wid, message=f"Widget '{wid}' overlaps '{o_id}' on page '{page}'."))
            boxes_by_page.setdefault(page, []).append((wid, x, y, ww, hh))

        # SAC Compatibility
        sac_id = (w.get("chartConfig") or {}).get("sacWidgetId") or (w.get("sacCompatibility") or {}).get("sacWidgetId")
        if sac_id and sac_id not in SAC_VERIFIED_WIDGETS:
            errors.append(ValidationIssue(code="UNSUPPORTED_SAC_WIDGET", severity=ValidationSeverity.ERROR, component=wid, message=f"Widget type '{sac_id}' is not in SAC_VERIFIED_WIDGETS."))
        elif sac_id and sac_id not in implemented_ids:
            unverified.append(ValidationIssue(code="PLANNED_SAC_WIDGET", severity=ValidationSeverity.UNVERIFIED, component=wid, message=f"Widget type '{sac_id}' is planned/unverified in current renderer."))

        # Execution contract & KPI aggregation validation
        ec = w.get("executionContract")
        if not isinstance(ec, dict) or not ec.get("action"):
            errors.append(ValidationIssue(code="MISSING_EXECUTION_CONTRACT", severity=ValidationSeverity.ERROR, component=wid, message="Widget is missing executionContract."))
        else:
            if wtype == "KPI" and ec.get("aggregation") and str(ec.get("aggregation")).upper() != agg:
                errors.append(ValidationIssue(
                    code="EXECUTION_CONTRACT_AGGREGATION_MISMATCH",
                    severity=ValidationSeverity.ERROR,
                    component=wid,
                    message=f"KPI aggregation '{agg}' does not match executionContract aggregation '{ec.get('aggregation')}'.",
                ))
            if ec.get("automationStatus") == "unverified":
                unverified.append(ValidationIssue(code="UNVERIFIED_AUTOMATION", severity=ValidationSeverity.UNVERIFIED, component=wid, message="Playwright UI selectors for SAC have not been verified against a live tenant."))

        if wtype == "KPI" and prim_meas:
            reg_entry = field_registry.get(prim_meas) or field_registry.get(f"{src_model}.{prim_meas}")
            if isinstance(reg_entry, dict) and reg_entry.get("aggregationBehavior") == "unknown" and agg in ("SUM", "AVG"):
                unverified.append(ValidationIssue(
                    code="UNVERIFIED_KPI_AGGREGATION",
                    severity=ValidationSeverity.UNVERIFIED,
                    component=wid,
                    message=f"KPI '{wid}' uses '{agg}' on '{prim_meas}' whose CDS aggregationBehavior is 'unknown'.",
                ))

    # Filter validation
    dm_source_models = set(data_model.get("sourceModels") or [])
    default_src_model = (
        dash.get("sourceTechnicalName")
        or (dash.get("sourceModels")[0] if isinstance(dash.get("sourceModels"), list) and len(dash.get("sourceModels")) == 1 else None)
        or (data_model.get("sourceModels")[0] if isinstance(data_model.get("sourceModels"), list) and len(data_model.get("sourceModels")) == 1 else None)
        or (next(iter(models_by_id.keys())) if models_by_id and len(models_by_id) == 1 else None)
    )
    registry_fields_by_model: Dict[str, Set[str]] = {}
    for entry in field_registry.values():
        if isinstance(entry, dict) and entry.get("technicalFieldName"):
            src_cds = entry.get("sourceCDSView") or default_src_model or ""
            registry_fields_by_model.setdefault(src_cds, set()).add(entry["technicalFieldName"])

    for flt in global_filters:
        f_tech = (flt.get("derivedFromDateField") or flt.get("technicalFieldName") or flt.get("field")) if isinstance(flt, dict) else str(flt)
        f_src = (flt.get("sourceModel") or flt.get("source_model_id") or default_src_model) if isinstance(flt, dict) else default_src_model

        if not f_tech:
            errors.append(ValidationIssue(code="INVALID_FILTER_FIELD", severity=ValidationSeverity.ERROR, component="filter", message="Filter is missing technicalFieldName."))
        elif f_src:
            if models_by_id and f_src in models_by_id:
                valid_f = {fld.technical_name for fld in models_by_id[f_src].fields if not fld.is_hidden}
                if f_tech not in valid_f:
                    errors.append(ValidationIssue(code="INVALID_FILTER_FIELD", severity=ValidationSeverity.ERROR, component=f_tech, message=f"Filter field '{f_tech}' not found in '{f_src}'."))
            elif f_src in registry_fields_by_model or f_src in dm_source_models:
                valid_f = registry_fields_by_model.get(f_src, set())
                if f_tech not in valid_f:
                    errors.append(ValidationIssue(code="INVALID_FILTER_FIELD", severity=ValidationSeverity.ERROR, component=f_tech, message=f"Filter field '{f_tech}' not found in field registry for '{f_src}'."))
            elif models_by_id or dm_source_models:
                errors.append(ValidationIssue(code="UNKNOWN_FILTER_SOURCE_MODEL", severity=ValidationSeverity.ERROR, component=str(f_src), message=f"Filter '{f_tech}' references unknown source model '{f_src}'."))
        if isinstance(flt, dict) and flt.get("cardinalityConfidence") == "exact" and isinstance(flt.get("cardinality"), int) and flt.get("cardinality", 0) <= 20:
            warnings.append(ValidationIssue(code="PREVIEW_CARDINALITY_ASSUMPTION", severity=ValidationSeverity.WARNING, component=str(f_tech), message="Filter cardinality appears capped at 20-row preview; mark as unknown unless queried via SAP value help."))

    # Story Construction Plan dependency & cycle validation
    scp = blueprint.get("storyConstructionPlan")
    if isinstance(scp, dict) and isinstance(scp.get("actions"), list):
        try:
            act_objs = [StoryConstructionAction(**a) for a in scp["actions"]]
            dep_res = validate_action_dependencies(act_objs)
            if not dep_res["valid"]:
                for msg in dep_res["missingPrerequisites"]:
                    errors.append(ValidationIssue(code="INVALID_EXECUTION_DEPENDENCY", severity=ValidationSeverity.ERROR, component="storyConstructionPlan", message=msg))
                for cyc in dep_res["dependencyCycles"]:
                    errors.append(ValidationIssue(code="EXECUTION_DEPENDENCY_CYCLE", severity=ValidationSeverity.ERROR, component=cyc, message=f"Dependency cycle detected involving '{cyc}'."))
        except Exception as exc:
            errors.append(ValidationIssue(code="INVALID_STORY_PLAN", severity=ValidationSeverity.ERROR, component="storyConstructionPlan", message=str(exc)))
        if scp.get("automationReadiness", "").startswith("unverified"):
            unverified.append(ValidationIssue(code="UNVERIFIED_STORY_PLAN", severity=ValidationSeverity.UNVERIFIED, component="storyConstructionPlan", message="Story Construction Plan actions are unverified against a live SAC tenant."))

    is_valid = len(errors) == 0
    if not is_valid:
        overall = ValidationSeverity.ERROR
        readiness = BlueprintReadinessLevel.DRAFT
    elif warnings:
        overall = ValidationSeverity.WARNING
        readiness = BlueprintReadinessLevel.VALIDATED
    elif unverified:
        overall = ValidationSeverity.UNVERIFIED
        readiness = BlueprintReadinessLevel.PARTIALLY_EXECUTABLE
    else:
        overall = ValidationSeverity.INFO
        readiness = BlueprintReadinessLevel.EXECUTION_READY

    return BlueprintValidationResult(
        valid=is_valid,
        overallStatus=overall,
        readinessLevel=readiness,
        errors=errors,
        warnings=warnings,
        unverified=unverified,
        validatedComponents={
            "kpis": kpi_count,
            "charts": chart_count,
            "tables": table_count,
            "filters": len(global_filters),
        },
    )


def score_blueprint_quality(
    blueprint: Dict[str, Any],
    validation: BlueprintValidationResult,
) -> BlueprintQualityScore:
    """Deterministic 0-100 blueprint quality score based on actual validation results."""
    dash = blueprint.get("dashboard") or {}
    widgets = blueprint.get("widgets") or []
    data_model = blueprint.get("dataModel") or {}
    err_codes = {e.code for e in validation.errors}

    meta_sc = 15.0 if (dash.get("dashboardId") and dash.get("dashboardName") and dash.get("createdAt") and data_model.get("fieldRegistry")) else 8.0
    sem_err_cnt = sum(1 for e in validation.errors if e.code in {"INVALID_FORMULA", "INVALID_WIDGET_FORMULA", "NON_ADDITIVE_SUM", "UNKNOWN_MEASURE", "UNKNOWN_DIMENSION", "TABLE_FIELD_CONFLICT", "IDENTIFIER_AS_MEASURE"})
    unverified_sem_cnt = sum(1 for u in validation.unverified if u.code in {"UNVERIFIED_FIELD_SEMANTICS", "FORMULA_UNVERIFIED"})
    sem_sc = max(0.0, 20.0 - sem_err_cnt * 7.0 - len(validation.warnings) * 1.5 - min(6.0, unverified_sem_cnt * 1.5))

    kpis = [w for w in widgets if w.get("widgetType") == "KPI"]
    kpi_ok = all((w.get("dataBinding") or {}).get("primaryMeasure") for w in kpis) if kpis else True
    unverified_kpi_agg = sum(1 for u in validation.unverified if u.code == "UNVERIFIED_KPI_AGGREGATION")
    kpi_err_cnt = sum(1 for e in validation.errors if e.code in {"NON_ADDITIVE_SUM", "EXECUTION_CONTRACT_AGGREGATION_MISMATCH"})
    kpi_sc = max(0.0, (15.0 if (kpis and kpi_ok) else (7.0 if kpis else 5.0)) - kpi_err_cnt * 5.0 - min(4.0, unverified_kpi_agg * 2.0))

    charts = [w for w in widgets if w.get("widgetType") in ("Chart", "Table")]
    chart_ok = all((w.get("builderConfig") and w.get("styling")) for w in charts) if charts else False
    chart_sc = 15.0 if (chart_ok and "UNSUPPORTED_SAC_WIDGET" not in err_codes) else 6.0

    flt_sc = 10.0 if "INVALID_FILTER_FIELD" not in err_codes else 3.0
    if "PREVIEW_CARDINALITY_ASSUMPTION" in {w.code for w in validation.warnings}:
        flt_sc = max(0.0, flt_sc - 3.0)

    layout_errs = {"MISSING_POSITION", "NEGATIVE_DIMENSIONS", "WIDGET_OVERLAP", "DUPLICATE_WIDGET_ID"}
    layout_sc = 10.0 if not (err_codes & layout_errs) else 2.0

    # Never award full compatibility or execution points to unverified features
    has_unverified_compat = any(u.code == "PLANNED_SAC_WIDGET" for u in validation.unverified)
    compat_sc = 0.0 if "UNSUPPORTED_SAC_WIDGET" in err_codes else (6.0 if has_unverified_compat else 10.0)

    has_contracts = bool(widgets) and "MISSING_EXECUTION_CONTRACT" not in err_codes
    all_unverified_exec = any(u.code == "UNVERIFIED_AUTOMATION" for u in validation.unverified)
    exec_sc = 0.0 if not has_contracts else (2.5 if all_unverified_exec else 5.0)

    cat_scores = {
        "metadataCompleteness": round(meta_sc, 1),
        "businessSemanticCorrectness": round(sem_sc, 1),
        "kpiCorrectness": round(kpi_sc, 1),
        "chartConfiguration": round(chart_sc, 1),
        "filterCorrectness": round(flt_sc, 1),
        "layoutCompleteness": round(layout_sc, 1),
        "sacCompatibility": round(compat_sc, 1),
        "executionContractCompleteness": round(exec_sc, 1),
    }
    overall = round(sum(cat_scores.values()), 1)
    # Critical semantic or structural errors must cap quality score so structure cannot mask broken calculations
    if not validation.valid:
        overall = min(overall, 65.0)

    return BlueprintQualityScore(
        overallScore=overall,
        categoryScores=cat_scores,
        criticalIssues=[e.message for e in validation.errors],
        warnings=[w.message for w in validation.warnings],
        unverifiedComponents=[f"{u.component}: {u.message}" for u in validation.unverified],
        recommendedCorrections=[f"Fix {e.code} on {e.component}" for e in validation.errors] + [f"Review {w.code} on {w.component}" for w in validation.warnings],
    )
