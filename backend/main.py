import asyncio
import copy
from contextlib import asynccontextmanager
import hashlib
import hmac
import json
import logging
import time
from typing import Any, Dict, List
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from rich.console import Console
from rich.panel import Panel

import config
from utils.models import (
    SimulateDriftRequest, StoryResponse, DriftResponse,
    RecommendChartsRequest, ChartSelectionRequest,
    CDSViewRequest, CDSDataExtractionRequest, CDSUnderstandRequest,
    CDSRecommendKpisRequest, CDSValidateKpiRequest, CDSWireframeRequest,
    CDSAnalyzeModelRequest, CDSCrossModelRequest, CDSValidateChartRequest,
    CDSGenerateDashboardsRequest, CDSLLMDesignRequest,
    CDSRecommendFiltersRequest, CDSFilterQueryRequest, CDSValueHelpRequest,
)
from adapters import CDSConsumptionViewAdapter, CDSMetadataExtractionService
from agents.profiler import profile_fields
from agents.classifier import classify_model
from agents.kpi_recommender import KpiRecommendation, prune_kpis_for_display, recommend_kpis
from agents.cds_metadata_context import build_coarse_field_stats, build_sanitized_cds_context
from clients.llm_client import (
    LLM_REQUEST_DEADLINE_SECONDS,
    get_llm_concurrency_stats,
    log_effective_llm_chain,
    protect_record_values,
)
from agents.business_naming import business_model_name
from agents.filter_recommender import recommend_input_filters
from agents.wireframe_builder import build_demo_wireframe
from agents.cds_data_service import (
    CDSDataPreviewService,
    SyntheticBusinessDataGenerator,
    LlmDataSharingPolicy,
    DataLineageSummary,
)
from agents.synthetic_data import to_number
from agents.cds_understanding import CDSDataUnderstandingEngine
from agents.kpi_scoring import (
    KPIRecommendationScorer,
    KPIDefinitionValidator,
    CustomKPIService,
    CustomKpiInput,
)
from agents.sac_blueprint_generator import SACBlueprintGenerator
from agents.cds_multi_model import (
    ChartRecommendationService,
    CrossModelAnalyzer,
    CrossModelRelationship,
    MultiDashboardGenerator,
    UserDashboardConfig,
)
from agents.llm_dashboard_designer import LLMDashboardDesigner
from utils.sac_visualization_registry import REGISTRY_VERSION as SAC_REGISTRY_VERSION
from utils.design import load_guidelines, style_for_chart, check_accessibility
from agents.builder import build_widget_payload, build_story_payload
from agents.drift import find_missing_fields, propose_repairs, triage, apply_repair
from app.adt_client import SAPADTError, resolve_default_cds_params, sap_adt_client
from app.router import router as adt_router

console = Console()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    console.print(Panel.fit("[bold green]Junior SAC Agent API Started[/bold green]\nReady to receive CDS metadata and generate SAC stories."))
    log_effective_llm_chain()
    yield


app = FastAPI(
    title="Junior SAC Agent API",
    description="Automated BI Developer Agent for SAP S/4HANA CDS to SAC",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key"],
)

_PUBLIC_PATHS = {"/health", "/", "/docs", "/openapi.json", "/redoc"}
_logger = logging.getLogger("sac_agent_api")


@app.middleware("http")
async def api_auth_middleware(request: Request, call_next):
    """Enforce Bearer / X-API-Key authentication on API routes when API_AUTH_TOKEN is configured."""
    token = (config.API_AUTH_TOKEN or "").strip()
    if not token or request.method == "OPTIONS" or request.url.path in _PUBLIC_PATHS:
        return await call_next(request)
    if not request.url.path.startswith("/api/"):
        return await call_next(request)

    auth_header = request.headers.get("Authorization", "")
    provided = ""
    if auth_header.lower().startswith("bearer "):
        provided = auth_header[7:].strip()
    if not provided:
        provided = request.headers.get("X-API-Key", "").strip()

    if not provided or not hmac.compare_digest(provided, token):
        return JSONResponse(status_code=401, content={"detail": "Unauthorized: missing or invalid API token."})

    return await call_next(request)

from pipeline.routes import router as blueprint_router
app.include_router(blueprint_router)
from pipeline.saved_dashboards import router as saved_dashboards_router
app.include_router(saved_dashboards_router)


@app.get("/health")
def health_check():
    return {"status": "Agent is running and ready."}


app.include_router(adt_router)

@app.post("/api/v1/recommend-charts")
async def recommend_charts(req: RecommendChartsRequest):
    raise HTTPException(
        status_code=410,
        detail="SAP Datasphere live connection has been removed. Use SAP CDS Analytical Model endpoints (/api/models, /api/metadata/{model_name}, /api/data/{model_name}, or /api/v1/cds/*).",
    )

@app.post("/api/v1/generate-story", response_model=StoryResponse)
def generate_story(req: ChartSelectionRequest):
    console.print(Panel(f"[bold cyan]=== New Real-Time Request: Generate Story for {req.space_id}/{req.model_id} ===[/bold cyan]"))
    
    model_id = req.model_id
    recs = req.selected_recommendations
    
    widgets = []
    kpi_widgets = []
    guidelines = load_guidelines()
    
    for i, rec in enumerate(recs):
        console.print(f"  [bold yellow]Widget {i+1}: {rec.chart_type} (confidence={rec.confidence})[/bold yellow]")
        console.print(f"  rationale: {rec.rationale}")
        
        # 3. Applying design guidelines
        style = style_for_chart(rec, guidelines)
        issues = check_accessibility(style, guidelines)
        if issues:
            console.print(f"  [bold red]accessibility issues:[/bold red] {issues}")
            
        widget_id = f"w_{i}_{rec.chart_type}"
        actual_model_id = rec.source_model if rec.source_model else model_id
        widget_payload = build_widget_payload(widget_id, rec, style, model_id=actual_model_id)
        
        if rec.chart_type in ("numeric_point", "kpi_card"):
            kpi_widgets.append(widget_payload)
        else:
            widgets.append(widget_payload)
            
    # 4. Generate declarative story
    console.print("\n[cyan]4. Generating SAC Story JSON...[/cyan]")
    digest = hashlib.sha1("|".join(r.chart_type for r in recs).encode("utf-8")).hexdigest()[:8]
    story_id = f"story_{model_id.lower()}_{digest}"
    story_payload = build_story_payload(
        story_id,
        f"Auto Dashboard: {model_id}",
        widgets,
        max_widgets_per_page=4,
        kpis=kpi_widgets
    )

    console.print("[bold green]Story document generation complete (not published to SAC).[/bold green]")
    return StoryResponse(status="document_ready", story=story_payload)

@app.post("/api/v1/simulate-drift", response_model=DriftResponse)
def simulate_drift(request: SimulateDriftRequest):
    console.print(Panel("[bold magenta]=== New Request: Simulate Schema Drift ===[/bold magenta]"))
    
    old_fields = profile_fields(request.old_metadata)
    new_fields = profile_fields(request.new_metadata)

    console.print("[magenta]1. Finding missing fields...[/magenta]")
    missing = find_missing_fields(old_fields, new_fields)
    missing_names = [f.technical_name for f in missing]
    console.print(f"  Missing fields: [bold red]{missing_names}[/bold red]")

    console.print("\n[magenta]2. Proposing repairs...[/magenta]")
    proposals = propose_repairs(missing, new_fields)
    auto, review = triage(proposals)

    auto_dicts = []
    for p in auto:
        console.print(f"  [bold green]Auto-repair candidate:[/bold green] {p.old_field.technical_name} -> {p.new_field.technical_name} (confidence {p.confidence})")
        auto_dicts.append({"old": p.old_field.technical_name, "new": p.new_field.technical_name, "confidence": p.confidence})
        
    review_dicts = []
    for p in review:
        console.print(f"  [bold yellow]Needs human review:[/bold yellow] {p.old_field.technical_name} -> {p.new_field.technical_name} (confidence {p.confidence})")
        review_dicts.append({"old": p.old_field.technical_name, "new": p.new_field.technical_name, "confidence": p.confidence})

    # For demo purposes, we will mock a basic story payload to apply repairs to
    mock_story = {
        "version": 1,
        "pages": [{
            "widgets": [{
                "bindings": {
                    "dimensions": missing_names,
                    "measures": []
                }
            }]
        }]
    }

    console.print("\n[magenta]3. Applying auto-repairs...[/magenta]")
    for repair in auto:
        mock_story = apply_repair(mock_story, repair)
        console.print(f"  Applied repair for {repair.old_field.technical_name}")

    console.print("[bold green]Drift Analysis Complete![/bold green]")
    return DriftResponse(
        status="success",
        missing_fields=missing_names,
        auto_repaired=auto_dicts,
        needs_review=review_dicts,
        story_version=mock_story.get("version", 1),
        repair_log=mock_story.get("repairLog")
    )

# ============================================================================
# SAC Visualization Registry Catalog (Legacy Demo routes removed — CDS ADT Only)
# ============================================================================


@app.get("/api/v1/demo/sac-registry")
def demo_sac_registry():
    from utils.sac_visualization_registry import get_registry_catalog
    return get_registry_catalog()


cds_chart_recommender = ChartRecommendationService()
cds_cross_analyzer = CrossModelAnalyzer()
cds_multi_dash_gen = MultiDashboardGenerator()


@app.post("/api/v1/cds/analyze-model")
async def cds_analyze_single_model(req: CDSAnalyzeModelRequest):
    """Independent end-to-end analysis for ONE live SAP CDS Consumption View."""
    t_start = time.perf_counter()
    t_meta0 = time.perf_counter()
    pkg, classified = await _extract_and_classify_cds(req.model_id, req.space_id)
    metadata_extraction_ms = round((time.perf_counter() - t_meta0) * 1000, 1)
    # Single centralized sanitized CDS metadata context (0 business rows)
    shared_cds_context = build_sanitized_cds_context(
        classified,
        model_parameters=pkg.metadata.model_annotations.get("parameters"),
    )
    # Independent stage-level execution budgets so KPI latency/retries NEVER starve Charts or Filters
    kpi_deadline = time.monotonic() + max(1.0, float(getattr(config, "KPI_LLM_DEADLINE_SECONDS", 30.0)))
    policy = LlmDataSharingPolicy(**req.privacy_policy) if req.privacy_policy else LlmDataSharingPolicy()

    if req.preloaded_actual_rows:
        actual_rows = req.preloaded_actual_rows[: req.actual_limit]
        origin, is_live, fetch_note = "live_s4hana_adt", True, None
    else:
        actual_rows, origin, is_live, fetch_note = await _retrieve_live_actuals(
            classified.model_id,
            limit=req.actual_limit,
            parameters=pkg.metadata.model_annotations.get("parameters"),
            user_params=req.params,
        )
    actual_rows = _align_rows_to_model(actual_rows, classified)
    privacy_report = cds_preview_service.apply_privacy_policy(actual_rows, classified, policy)
    synthetic_rows, lineage = _build_synthetic_rows(actual_rows, classified, req, origin, is_live, fetch_note)
    exploratory_rows = [*actual_rows, *synthetic_rows]
    # Hard privacy rule: NEVER send actual or synthetic business rows to external LLMs.
    # Only structural metadata, coarse cardinality buckets (low/medium/high), and null-presence flags are sent.
    coarse_stats = build_coarse_field_stats(actual_rows or synthetic_rows, classified)
    shared_cds_context = build_sanitized_cds_context(
        classified,
        model_parameters=pkg.metadata.model_annotations.get("parameters"),
        coarse_stats=coarse_stats,
    )
    protect_record_values(actual_rows, json.dumps(shared_cds_context, default=str))

    columns = [
        {
            "technical_name": f.technical_name,
            "label": f.label,
            "data_type": f.data_type,
            "role": f.role.value,
            "additivity": f.additivity.value if f.additivity else None,
            "dimension_category": f.dimension_category.value if f.dimension_category else None,
            "semantic_type": f.semantic_type,
            "unit": f.unit,
            "currency_field": f.currency_field,
            "unit_field": f.unit_field,
        }
        for f in classified.fields
        if not f.is_hidden
    ]

    # Step 1: Run local CDS data understanding FIRST (fast, deterministic, 0 LLM calls)
    t_und0 = time.perf_counter()
    understanding = cds_understanding_engine.analyze(classified, actual_rows, lineage_scope="actual_only")
    data_understanding_ms = round((time.perf_counter() - t_und0) * 1000, 1)

    # Step 2: Launch KPI, Chart, and Filter concurrently with independent stage budgets.
    # Global Gemini concurrency remains bounded by _GEMINI_SEMAPHORE (default 2).
    kpi_deadline = time.monotonic() + max(1.0, float(getattr(config, "KPI_LLM_DEADLINE_SECONDS", 30.0)))
    chart_deadline = time.monotonic() + max(1.0, float(getattr(config, "CHART_LLM_DEADLINE_SECONDS", 30.0)))
    filter_deadline = time.monotonic() + max(1.0, float(getattr(config, "FILTER_LLM_DEADLINE_SECONDS", 20.0)))

    # Per-request copy: the service keeps diagnostics on itself, and models are analyzed in parallel.
    chart_service = copy.copy(cds_chart_recommender)

    def _timed_kpis():
        t0 = time.perf_counter()
        res = recommend_kpis(
            classified, 5, 6, shared_cds_context, kpi_deadline, llm_decides_count=True, local_rows=actual_rows,
            ensure_minimum=True,  # only if the LLM was asked again and still gave fewer than 5
        )
        return res, round((time.perf_counter() - t0) * 1000, 1)

    def _timed_charts():
        t0 = time.perf_counter()
        res = chart_service.recommend(
            classified, understanding, max_charts=4,
            prepared_context=shared_cds_context, deadline_monotonic=chart_deadline,
            min_charts=4,
        )
        return res, round((time.perf_counter() - t0) * 1000, 1)

    def _timed_filters():
        t0 = time.perf_counter()
        res = recommend_input_filters(
            classified, understanding, 6,
            prepared_context=shared_cds_context, deadline_monotonic=filter_deadline,
            min_filters=2,
        )
        return res, round((time.perf_counter() - t0) * 1000, 1)

    kpi_outcome, chart_outcome, filter_outcome = await asyncio.gather(
        asyncio.to_thread(_timed_kpis),
        asyncio.to_thread(_timed_charts),
        asyncio.to_thread(_timed_filters),
        return_exceptions=True,
    )

    if isinstance(kpi_outcome, Exception):
        from agents.kpi_recommender import KpiRecommendationResponse, KpiValidationReport, LlmIsolationAudit
        from clients.llm_client import AIExecutionTraceEntry
        console.print(f"[bold red]KPI recommendation failed for {classified.model_id}:[/bold red] {kpi_outcome}")
        kpi_resp = KpiRecommendationResponse(
            model_id=classified.model_id,
            generation_source="error",
            llm_status_message=f"KPI recommendation error: {type(kpi_outcome).__name__}",
            kpis=[],
            validation=KpiValidationReport(),
            llm_isolation=LlmIsolationAudit(),
            execution_trace=AIExecutionTraceEntry(
                component_name="kpi_recommendations",
                status="error",
                error_category=f"stage_exception:{type(kpi_outcome).__name__}",
            ),
        )
        kpi_recommendation_ms = 0.0
    else:
        kpi_resp, kpi_recommendation_ms = kpi_outcome

    kpi_resp.kpis = prune_kpis_for_display(kpi_resp.kpis, actual_rows, kpi_resp.validation.rejected_reasons)

    # Keep the recommended order (headline figure first); the score is shown, not used to reorder.
    kpi_order = {k.kpi_id: i for i, k in enumerate(kpi_resp.kpis)}
    scored_kpis = sorted(
        cds_kpi_scorer.score_all(kpi_resp.kpis, classified, understanding, actual_rows),
        key=lambda s: kpi_order.get(s.kpi.kpi_id, len(kpi_order)),
    )

    if isinstance(chart_outcome, Exception):
        console.print(f"[bold red]Chart recommendation failed for {classified.model_id}:[/bold red] {chart_outcome}")
        recommended_charts = []
        chart_recommendation_ms = 0.0
    else:
        recommended_charts, chart_recommendation_ms = chart_outcome
    chart_profile = chart_service.last_dashboard_profile or {}
    # Automatic top_up_from_metadata() intentionally removed per architecture decision:
    # accept only validated LLM recommendations (<=5) with zero filler charts.

    filter_status = "ok"
    filter_error = None
    recommended_filters = []
    filter_validation = {
        "total_dimensions_analyzed": 0,
        "total_candidates": 0,
        "accepted_count": 0,
        "repaired_count": 0,
        "rejected_count": 0,
        "rejected_reasons": [],
    }
    filter_generation_source = "error"
    filter_recommendation_ms = 0.0
    if isinstance(filter_outcome, Exception):
        filter_status = "error"
        filter_error = str(filter_outcome)
        console.print(f"[bold red]Filter recommendation failed for {classified.model_id}:[/bold red] {filter_outcome}")
    else:
        filter_resp, filter_recommendation_ms = filter_outcome
        recommended_filters = [f.model_dump() for f in filter_resp.filters]
        filter_validation = filter_resp.validation.model_dump()
        filter_generation_source = filter_resp.generation_source

    total_analyze_ms = round((time.perf_counter() - t_start) * 1000, 1)
    timings_ms = {
        "metadata_extraction_ms": metadata_extraction_ms,
        "kpi_recommendation_ms": kpi_recommendation_ms,
        "data_understanding_ms": data_understanding_ms,
        "chart_recommendation_ms": chart_recommendation_ms,
        "filter_recommendation_ms": filter_recommendation_ms,
        "total_analyze_ms": total_analyze_ms,
    }
    console.print(
        f"[cyan][Analyze Timings][/cyan] {classified.model_id}: "
        f"meta={metadata_extraction_ms}ms kpi={kpi_recommendation_ms}ms "
        f"und={data_understanding_ms}ms chart={chart_recommendation_ms}ms "
        f"filter={filter_recommendation_ms}ms total={total_analyze_ms}ms"
    )

    ai_execution_trace = []
    if getattr(kpi_resp, "execution_trace", None) is not None:
        ai_execution_trace.append(kpi_resp.execution_trace.model_dump())
    for tr in getattr(chart_service, "last_execution_traces", []) or []:
        ai_execution_trace.append(tr.model_dump())
    if not isinstance(filter_outcome, Exception) and getattr(filter_resp, "execution_trace", None) is not None:
        ai_execution_trace.append(filter_resp.execution_trace.model_dump())

    in_vals = [t["input_tokens"] for t in ai_execution_trace if t.get("input_tokens") is not None]
    out_vals = [t["output_tokens"] for t in ai_execution_trace if t.get("output_tokens") is not None]
    llm_usage_summary = {
        "total_input_tokens": sum(in_vals) if in_vals else None,
        "total_output_tokens": sum(out_vals) if out_vals else None,
        "total_llm_requests": sum(int(t.get("attempts") or 0) for t in ai_execution_trace),
        "per_task": {
            t["component_name"]: {
                "provider": t.get("provider"),
                "model": t.get("model"),
                "status": t.get("status"),
                "input_tokens": t.get("input_tokens"),
                "output_tokens": t.get("output_tokens"),
                "attempts": t.get("attempts", 0),
                "http_status": t.get("http_status"),
                "error_category": t.get("error_category"),
                "skipped_due_to_circuit": bool(t.get("skipped_due_to_circuit", False)),
                "latency_ms": t.get("latency_ms", 0.0),
            }
            for t in ai_execution_trace
        },
        "shared_context_prepared_once": True,
        "shared_context_field_count": len(shared_cds_context["measures"]) + len(shared_cds_context["dimensions"]),
    }

    synthetic_rows_sent = 0

    return {
        "model_id": classified.model_id,
        "llm_data_sharing": {"actual_rows_sent": 0, "synthetic_rows_sent": synthetic_rows_sent},
        "package": pkg.model_dump(),
        "classified_model": classified.model_dump(),
        "columns": columns,
        "actual_rows": actual_rows,
        "synthetic_rows": synthetic_rows,
        "synthetic_baseline_rows": cds_synth_generator.earlier_year(synthetic_rows, classified, seed=req.seed),
        "exploratory_rows": exploratory_rows,
        "lineage": lineage.model_dump(),
        "privacy": privacy_report,
        "understanding": understanding.model_dump(),
        "scored_kpis": [s.model_dump() for s in scored_kpis],
        "recommended_charts": [c.model_dump() for c in recommended_charts],
        "recommended_filters": recommended_filters,
        "dashboard_profile": {
            "title": chart_profile.get("title") or business_model_name(classified.display_name or classified.description),
            "subtitle": chart_profile.get("subtitle"),
            "chart_count_rationale": chart_profile.get("count_rationale"),
            "kpi_count_rationale": getattr(kpi_resp, "count_rationale", None),
        },
        "filter_validation": filter_validation,
        "filter_generation_source": filter_generation_source,
        "filter_status": filter_status,
        "filter_error": filter_error,
        "timings_ms": timings_ms,
        "generation_source": kpi_resp.generation_source,
        "kpi_provider": getattr(kpi_resp, "provider", None),
        "kpi_model": getattr(kpi_resp, "model", None),
        "kpi_business_context": getattr(kpi_resp, "business_context", None),
        "kpi_count_rationale": getattr(kpi_resp, "count_rationale", None),
        "recommendation_count_status": getattr(kpi_resp, "recommendation_count_status", "target_met"),
        "kpi_validation": kpi_resp.validation.model_dump(),
        "chart_diagnostics": getattr(chart_service, "last_rejection_diagnostics", {}),
        "llm_concurrency": get_llm_concurrency_stats(),
        "llm_usage_summary": llm_usage_summary,
        "ai_execution_trace": ai_execution_trace,
        "llm_isolation": kpi_resp.llm_isolation.model_dump(),
    }


@app.post("/api/v1/cds/cross-model-analysis")
async def cds_cross_model_analysis(req: CDSCrossModelRequest):
    models = []
    for mid in req.model_ids:
        _, classified = await _extract_and_classify_cds(mid)
        models.append(classified)
    relationships = cds_cross_analyzer.analyze(models)
    return {
        "model_ids": [m.model_id for m in models],
        "relationships": [r.model_dump() for r in relationships],
    }


@app.post("/api/v1/cds/validate-chart")
async def cds_validate_custom_chart(req: CDSValidateChartRequest):
    _, classified = await _extract_and_classify_cds(req.model_id, req.space_id)
    ok, errors, item = cds_chart_recommender.validate_custom_chart(
        classified,
        chart_type=req.chart_type,
        measure=req.measure,
        dimensions=req.dimensions,
        title=req.title,
        secondary_measure=req.secondary_measure,
        aggregation=req.aggregation,
    )
    return {
        "is_valid": ok,
        "errors": errors,
        "chart": item.model_dump(),
    }


@app.post("/api/v1/cds/generate-dashboards")
async def cds_generate_multi_dashboards(req: CDSGenerateDashboardsRequest):
    if not req.dashboards:
        raise HTTPException(status_code=422, detail="At least one dashboard configuration is required.")

    models_by_id = {}
    for d in req.dashboards:
        for w in d.get("widgets", []):
            sid = w.get("source_model_id")
            if sid and sid not in models_by_id:
                _, classified = await _extract_and_classify_cds(sid)
                models_by_id[sid] = classified

    try:
        dash_configs = [UserDashboardConfig(**d) for d in req.dashboards]
        rels = [CrossModelRelationship(**r) for r in req.accepted_relationships]
        generated = cds_multi_dash_gen.generate_dashboards(dash_configs, models_by_id, rels)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Multi-dashboard generation failed: {exc}")

    return {
        "dashboard_count": len(generated),
        "dashboards": generated,
    }


cds_llm_designer = LLMDashboardDesigner()


@app.post("/api/v1/cds/llm-design-dashboard")
async def cds_llm_design_dashboard(req: CDSLLMDesignRequest):
    if not req.model_ids:
        raise HTTPException(status_code=422, detail="At least one CDS model_id is required.")

    models = []
    understandings = {}
    for mid in req.model_ids:
        _, classified = await _extract_and_classify_cds(mid)
        models.append(classified)
        rows = req.actual_records_by_model.get(mid)
        if not rows:
            rows, _, _, _ = await _retrieve_live_actuals(classified.model_id, limit=20)
        understandings[mid] = cds_understanding_engine.analyze(classified, rows, lineage_scope="actual_only")

    blueprint = await asyncio.to_thread(
        cds_llm_designer.design,
        models,
        understandings,
        req.custom_kpis,
        req.user_prompt,
    )
    return blueprint.model_dump()


# ==============================================================================
# SAP S/4HANA CDS CONSUMPTION VIEW WORKFLOW ENDPOINTS
# ==============================================================================

cds_adapter = CDSConsumptionViewAdapter()
cds_extractor = CDSMetadataExtractionService(adapter=cds_adapter)
cds_preview_service = CDSDataPreviewService(adapter=cds_adapter)
cds_synth_generator = SyntheticBusinessDataGenerator()
cds_understanding_engine = CDSDataUnderstandingEngine()
cds_kpi_scorer = KPIRecommendationScorer()
cds_kpi_validator = KPIDefinitionValidator()
cds_custom_kpi_service = CustomKPIService()
sac_blueprint_generator = SACBlueprintGenerator()


def _build_synthetic_rows(actual_rows, classified, req, origin, is_live, fetch_note):
    """Generate the synthetic records for one model and describe where every row came from."""
    synthetic_rows = cds_synth_generator.generate_from_actual(
        actual_rows, classified, count=req.synthetic_count, seed=req.seed, allow_metadata_only=True
    )
    if actual_rows:
        actual_note = fetch_note or f"{len(actual_rows)} actual records read live from SAP S/4HANA."
        synth_note = f"{len(synthetic_rows)} synthetic records generated from {len(actual_rows)} actual records for layout and chart design. "
    else:
        actual_note = fetch_note or f"SAP returned no records for {classified.model_id}."
        synth_note = f"{len(synthetic_rows)} synthetic records generated from metadata alone, because no actual records were available. "
    return synthetic_rows, DataLineageSummary(
        actual_count=len(actual_rows),
        synthetic_count=len(synthetic_rows),
        total_exploratory_count=len(actual_rows) + len(synthetic_rows),
        data_origin=origin,
        is_live_sap=is_live and bool(actual_rows),
        seed=req.seed,
        actual_disclaimer=actual_note,
        synthetic_disclaimer=synth_note + "NEVER present synthetic rows as actual SAP business results.",
    )


def _align_rows_to_model(rows: List[Dict[str, Any]], classified_model) -> List[Dict[str, Any]]:
    """Align SAP ADT uppercase column keys to canonical CDS field names and coerce measure numbers."""
    canon_by_lower = {f.technical_name.lower(): f.technical_name for f in classified_model.fields}
    measure_names = {f.technical_name for f in classified_model.fields if f.role.value == "measure"}
    aligned: List[Dict[str, Any]] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        out: Dict[str, Any] = {}
        for k, v in r.items():
            canon_k = canon_by_lower.get(str(k).lower(), k)
            if canon_k in measure_names and isinstance(v, str) and (num := to_number(v)) is not None:
                v = num
            out[canon_k] = v
        aligned.append(out)
    return aligned


async def _extract_and_classify_cds(model_id: str, space_id: str | None = None):
    try:
        pkg = await cds_extractor.extract_package_live(model_id=model_id, space_id=space_id)
    except SAPADTError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"CDS metadata extraction failed: {exc}")
    classified = classify_model(pkg.metadata)
    return pkg, classified


async def _retrieve_live_actuals(
    model_id: str,
    limit: int = 20,
    parameters: list | None = None,
    user_params: dict | None = None,
):
    """Fetch top N live rows from SAP ADT DataPreview for the given CDS view."""
    try:
        param_dict, param_types = resolve_default_cds_params(parameters or [], user_params or {})
        res = await sap_adt_client.fetch_data_preview(
            view_name=model_id,
            top=min(limit, 20),
            params=param_dict or None,
            param_types=param_types or None,
        )
        numeric_cols = {
            c["name"]
            for c in res.get("columns", [])
            if (c.get("type") or "").upper() in {
                "CURR", "QUAN", "DEC", "FLTP", "INT1", "INT2", "INT4", "INT8", "DECFLOAT16", "DECFLOAT34"
            }
        }
        rows = res.get("rows", [])
        for r in rows:
            if isinstance(r, dict):
                for col in numeric_cols:
                    val = r.get(col)
                    if isinstance(val, str) and (num := to_number(val)) is not None:
                        r[col] = num
                r["__lineage"] = "actual"
        return rows, "live_s4hana_adt", True, None
    except SAPADTError as exc:
        return [], "live_s4hana_adt_error", True, f"SAP ADT fetch warning ({exc.status_code}): {exc.detail}"
    except HTTPException as exc:
        return [], "live_s4hana_adt_error", True, f"SAP ADT fetch warning: {exc.detail}"
    except Exception as exc:
        return [], "live_s4hana_adt_error", True, f"SAP ADT fetch warning: {exc}"


@app.get("/api/v1/cds/status")
def cds_status():
    conn = cds_adapter.get_connection_status()
    return {
        **conn,
        "gemini_configured": bool(config.GEMINI_API_KEY),
        "default_privacy_policy": LlmDataSharingPolicy().model_dump(),
        "sac_registry_version": SAC_REGISTRY_VERSION,
    }


@app.get("/api/v1/cds/views")
async def cds_list_views(search: str | None = None, business_area: str | None = None):
    try:
        views = await cds_adapter.list_views_live(search=search, business_area=business_area)
        areas = sorted({v.business_area for v in views})
        return {
            "views": [v.model_dump() for v in views],
            "business_areas": areas,
            "connection_status": cds_adapter.get_connection_status(),
        }
    except SAPADTError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"CDS view discovery failed: {exc}")


@app.post("/api/v1/cds/extract-metadata")
async def cds_extract_metadata(req: CDSViewRequest):
    pkg, classified = await _extract_and_classify_cds(req.model_id, req.space_id)
    return {
        "package": pkg.model_dump(),
        "classified_model": classified.model_dump(),
    }


@app.post("/api/v1/cds/extract-data")
async def cds_extract_data(req: CDSDataExtractionRequest):
    pkg, classified = await _extract_and_classify_cds(req.model_id, req.space_id)
    policy = LlmDataSharingPolicy(**req.privacy_policy) if req.privacy_policy else LlmDataSharingPolicy()

    actual_rows, origin, is_live, fetch_note = await _retrieve_live_actuals(
        classified.model_id,
        limit=req.actual_limit,
        parameters=pkg.metadata.model_annotations.get("parameters"),
        user_params=req.params,
    )
    actual_rows = _align_rows_to_model(actual_rows, classified)
    privacy_report = cds_preview_service.apply_privacy_policy(actual_rows, classified, policy)
    synthetic_rows, lineage = _build_synthetic_rows(actual_rows, classified, req, origin, is_live, fetch_note)
    exploratory_rows = [*actual_rows, *synthetic_rows]

    columns = [
        {
            "technical_name": f.technical_name,
            "label": f.label,
            "data_type": f.data_type,
            "role": f.role.value,
            "additivity": f.additivity.value if f.additivity else None,
            "dimension_category": f.dimension_category.value if f.dimension_category else None,
            "semantic_type": f.semantic_type,
            "unit": f.unit,
            "currency_field": f.currency_field,
            "unit_field": f.unit_field,
        }
        for f in classified.fields
        if not f.is_hidden
    ]

    return {
        "model_id": classified.model_id,
        "columns": columns,
        "actual_rows": actual_rows,
        "synthetic_rows": synthetic_rows,
        "synthetic_baseline_rows": cds_synth_generator.earlier_year(synthetic_rows, classified, seed=req.seed),
        "exploratory_rows": exploratory_rows,
        "lineage": lineage.model_dump(),
        "privacy": privacy_report,
    }


@app.post("/api/v1/cds/understand")
async def cds_understand_data(req: CDSUnderstandRequest):
    _, classified = await _extract_and_classify_cds(req.model_id, req.space_id)
    records = req.records
    if not records:
        records, _, _, _ = await _retrieve_live_actuals(classified.model_id, limit=20)
    report = cds_understanding_engine.analyze(classified, records, lineage_scope=req.lineage_scope)
    return report.model_dump()


@app.post("/api/v1/cds/recommend-kpis")
async def cds_recommend_kpis(req: CDSRecommendKpisRequest):
    _, classified = await _extract_and_classify_cds(req.model_id, req.space_id)
    actual_rows = req.actual_records
    if not actual_rows:
        actual_rows, _, _, _ = await _retrieve_live_actuals(classified.model_id, limit=20)

    # Strictly metadata-only LLM recommendation + deterministic understanding & 100-pt scoring
    kpi_resp = await asyncio.to_thread(recommend_kpis, classified)
    understanding = cds_understanding_engine.analyze(classified, actual_rows, lineage_scope="actual_only")
    scored_kpis = cds_kpi_scorer.score_all(kpi_resp.kpis, classified, understanding, actual_rows)

    return {
        "model_id": classified.model_id,
        "scored_kpis": [s.model_dump() for s in scored_kpis],
        "understanding": understanding.model_dump(),
        "generation_source": kpi_resp.generation_source,
        "llm_isolation": kpi_resp.llm_isolation.model_dump(),
        "validation_report": kpi_resp.validation.model_dump(),
    }


@app.post("/api/v1/cds/recommend-filters")
async def cds_recommend_filters(req: CDSRecommendFiltersRequest):
    _, classified = await _extract_and_classify_cds(req.model_id, req.space_id)
    actual_rows = req.actual_records
    if not actual_rows:
        actual_rows, _, _, _ = await _retrieve_live_actuals(classified.model_id, limit=20)
    understanding = cds_understanding_engine.analyze(classified, actual_rows, lineage_scope="actual_only")
    resp = await asyncio.to_thread(recommend_input_filters, classified, understanding, req.max_filters)
    return resp.model_dump()


def _build_abap_where_clauses(filters: List[Dict[str, Any]], classified) -> List[str]:
    """Build validated ABAP SQL WHERE clauses from active dashboard filters."""
    valid_fields = {f.technical_name.lower(): f.technical_name.upper() for f in classified.fields if not f.is_hidden}
    clauses: List[str] = []
    for flt in filters or []:
        tech = str(flt.get("derivedFromDateField") or flt.get("technicalFieldName") or "").strip()
        if not tech or tech.lower() not in valid_fields:
            continue
        col = valid_fields[tech.lower()]
        gran = str(flt.get("derivedGranularity") or "").lower()
        ctrl = str(flt.get("controlType") or "").lower()
        val = flt.get("value")
        if val is None or val == "" or val == "ALL" or (isinstance(val, list) and len(val) == 0):
            continue

        if ctrl == "date_range" and isinstance(val, dict):
            start = str(val.get("start") or "").replace("-", "").replace("'", "''").strip()
            end = str(val.get("end") or "").replace("-", "").replace("'", "''").strip()
            if start and end:
                clauses.append(f"{col} BETWEEN '{start}' AND '{end}'")
            elif start:
                clauses.append(f"{col} >= '{start}'")
            elif end:
                clauses.append(f"{col} <= '{end}'")
            continue

        vals = val if isinstance(val, list) else [val]
        clean_vals = [str(v).replace("'", "''").strip() for v in vals if v is not None and str(v).strip() != ""]
        if not clean_vals:
            continue

        if gran == "year":
            or_parts = [f"{col} LIKE '{v[:4]}%'" for v in clean_vals if v[:4].isdigit()]
            if or_parts:
                clauses.append(f"( {' OR '.join(or_parts)} )")
        elif gran == "month":
            or_parts = []
            for v in clean_vals:
                digits = "".join(ch for ch in v if ch.isdigit())
                if len(digits) == 6:
                    or_parts.append(f"{col} LIKE '{digits}%'")
                elif len(digits) in (1, 2):
                    or_parts.append(f"{col} LIKE '____{digits.zfill(2)}%'")
            if or_parts:
                clauses.append(f"( {' OR '.join(or_parts)} )")
        elif len(clean_vals) == 1:
            clauses.append(f"{col} = '{clean_vals[0]}'")
        else:
            quoted = ", ".join(f"'{v}'" for v in clean_vals)
            clauses.append(f"{col} IN ( {quoted} )")
    return clauses


@app.post("/api/v1/cds/filter-data")
async def cds_filter_data(req: CDSFilterQueryRequest):
    """Execute server-side filtered SAP ADT query; never silently substitutes synthetic data."""
    pkg, classified = await _extract_and_classify_cds(req.model_id, req.space_id)
    where_clauses = _build_abap_where_clauses(req.filters, classified)
    try:
        param_dict, param_types = resolve_default_cds_params(
            pkg.metadata.model_annotations.get("parameters") or [], req.params or {}
        )
        res = await sap_adt_client.fetch_filtered_data_preview(
            view_name=classified.model_id,
            where_clauses=where_clauses or None,
            top=req.top,
            params=param_dict or None,
            param_types=param_types or None,
        )
        rows = _align_rows_to_model(res.get("rows", []), classified)
        for r in rows:
            r["__lineage"] = "actual"
        return {
            "model_id": classified.model_id,
            "sap_filtered": True,
            "data_scope": "live_sap_filtered",
            "is_sample": False,
            "is_simulated": False,
            "row_count": len(rows),
            "total_rows": res.get("totalRows", len(rows)),
            "where_clauses": where_clauses,
            "rows": rows,
            "limitation": (
                "SAP ADT DataPreview caps row retrieval (up to 200 rows) and does not execute "
                "server-side KPI aggregations; full enterprise aggregation requires OData V2/V4 Analytical Query or Ina."
            ),
        }
    except Exception as exc:
        _logger.warning("Live SAP ADT filtering unavailable for %s: %s", classified.model_id, exc)
        return {
            "model_id": classified.model_id,
            "sap_filtered": False,
            "data_scope": "sap_adt_unavailable",
            "is_sample": False,
            "is_simulated": False,
            "row_count": 0,
            "where_clauses": where_clauses,
            "rows": [],
            "limitation": "Live SAP ADT filtering is currently unavailable. Client-side filtering is applied only to loaded preview/exploratory records.",
        }


@app.post("/api/v1/cds/value-help")
async def cds_value_help(req: CDSValueHelpRequest):
    """Server-side paginated value search for high-cardinality dimensions via SAP ADT."""
    pkg, classified = await _extract_and_classify_cds(req.model_id)
    valid = {f.technical_name.lower(): f.technical_name for f in classified.fields if not f.is_hidden}
    if req.field_name.lower() not in valid:
        raise HTTPException(status_code=400, detail=f"Unknown field '{req.field_name}' for model '{req.model_id}'.")
    try:
        param_dict, param_types = resolve_default_cds_params(
            pkg.metadata.model_annotations.get("parameters") or [], req.params or {}
        )
        values = await sap_adt_client.fetch_dimension_values(
            view_name=classified.model_id,
            field_name=valid[req.field_name.lower()],
            search=req.search,
            limit=req.limit + req.offset,
            params=param_dict or None,
            param_types=param_types or None,
        )
        paged = values[req.offset : req.offset + req.limit]
        return {
            "model_id": classified.model_id,
            "field_name": valid[req.field_name.lower()],
            "sap_value_help": True,
            "values": paged,
            "has_more": len(values) > req.offset + req.limit,
        }
    except Exception as exc:
        _logger.warning("Live SAP value help unavailable for %s.%s: %s", classified.model_id, req.field_name, exc)
        return {
            "model_id": classified.model_id,
            "field_name": valid[req.field_name.lower()],
            "sap_value_help": False,
            "values": [],
            "has_more": False,
            "limitation": "Live SAP value help is currently unavailable.",
        }


@app.post("/api/v1/cds/validate-kpi")
async def cds_validate_kpi(req: CDSValidateKpiRequest):
    _, classified = await _extract_and_classify_cds(req.model_id, req.space_id)
    actual_rows = req.actual_records
    if not actual_rows:
        actual_rows, _, _, _ = await _retrieve_live_actuals(classified.model_id, limit=20)
    try:
        kpi_in = CustomKpiInput(**req.kpi)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Invalid KPI payload: {exc}")

    scored, validation = cds_custom_kpi_service.build_scored_custom_kpi(
        kpi_in,
        classified,
        actual_records=actual_rows,
        is_edited=req.is_edited,
        is_custom=req.is_custom,
    )
    return {
        "validation": validation.model_dump(),
        "scored_kpi": scored.model_dump(),
    }


@app.post("/api/v1/cds/generate-wireframe")
async def cds_generate_wireframe(req: CDSWireframeRequest):
    _, classified = await _extract_and_classify_cds(req.model_id, req.space_id)
    if not req.selected_kpis:
        raise HTTPException(status_code=422, detail="At least one KPI must be selected before generating a wireframe.")

    validated_kpis: List[KpiRecommendation] = []
    for item in req.selected_kpis:
        try:
            k_obj = KpiRecommendation(**item)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Invalid selected KPI '{item.get('kpi_name', '?')}': {exc}")
        # Validate each selected KPI deterministically
        chk = cds_kpi_validator.validate(
            CustomKpiInput(
                kpi_id=k_obj.kpi_id,
                kpi_name=k_obj.kpi_name,
                description=k_obj.business_explanation,
                primary_measure=k_obj.source_measure,
                secondary_measure=k_obj.source_measures[1] if len(k_obj.source_measures) > 1 else None,
                additional_measures=k_obj.source_measures[2:] if len(k_obj.source_measures) > 2 else [],
                aggregation=k_obj.aggregation,
                formula=k_obj.formula,
                dimensions=k_obj.suitable_dimensions,
                unit=k_obj.unit,
                currency_field=k_obj.currency_field,
            ),
            classified,
        )
        if not chk.is_valid:
            raise HTTPException(status_code=422, detail=f"KPI '{k_obj.kpi_name}' failed validation: {'; '.join(chk.errors)}")
        validated_kpis.append(k_obj)

    wireframe = build_demo_wireframe(classified, validated_kpis)
    blueprint = sac_blueprint_generator.generate(
        model=classified,
        kpis=validated_kpis,
        wireframe=wireframe,
        filters=wireframe.filters,
        kpi_metadata_extras=req.kpi_metadata_extras,
    )
    return {
        **wireframe.model_dump(),
        "blueprint": blueprint,
        "available_metadata": {
            "dimensions": {classified.model_id: [d.technical_name for d in classified.dimensions if not d.is_hidden]},
            "measures": {classified.model_id: [m.technical_name for m in classified.kpi_suitable_measures]},
        },
    }


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8001, reload=True)
