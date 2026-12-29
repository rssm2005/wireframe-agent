import asyncio
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from adapters import CDSConsumptionViewAdapter, CDSMetadataExtractionService
from agents.classifier import classify_model
from app.adt_client import SAPADTError, resolve_default_cds_params, sap_adt_client
from pipeline.dashboard_deck import DashboardView, render_view
from pipeline.planner import blueprint
from pipeline.pptx_render import render

router = APIRouter()
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
extractor = CDSMetadataExtractionService(adapter=CDSConsumptionViewAdapter())

class BlueprintRequest(BaseModel):
    model_id: str
    sac_model_id: Optional[str] = None
    params: Dict[str, Any] = {}

async def build(req: BlueprintRequest):
    try:
        pkg = await extractor.extract_package_live(model_id=req.model_id)
    except SAPADTError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    model = classify_model(pkg.metadata)
    rows, warning = [], None
    try:
        values, types = resolve_default_cds_params(pkg.metadata.model_annotations.get("parameters") or [], req.params)
        res = await sap_adt_client.fetch_data_preview(
            view_name=model.model_id, top=20, params=values or None, param_types=types or None)
        rows = res.get("rows", [])
    except Exception as exc:
        warning = f"Sample rows unavailable: {getattr(exc, 'detail', exc)}"
    try:
        result = await asyncio.to_thread(blueprint, model, rows, req.sac_model_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if warning:
        result["warnings"].append(warning)
    units = {m.technical_name: m.currency_field or m.unit_field for m in model.measures}
    return result, rows, units

@router.post("/api/v2/blueprint")
async def create_blueprint(req: BlueprintRequest):
    return (await build(req))[0]

class DashboardRequest(BaseModel):
    model_ids: List[str]
    illustrative: bool = True

@router.post("/api/v2/dashboard.pptx")
async def create_dashboard(req: DashboardRequest):
    if not 1 <= len(req.model_ids) <= 10:
        raise HTTPException(status_code=422, detail="Send 1 to 10 CDS view names.")
    pages = [await build(BlueprintRequest(model_id=m)) for m in req.model_ids]
    return Response(await asyncio.to_thread(render, pages, req.illustrative),
                    media_type=PPTX,
                    headers={"Content-Disposition": 'attachment; filename="dashboards.pptx"'})

@router.post("/api/v2/dashboard-view.pptx")
async def export_dashboard_view(view: DashboardView):
    """The dashboard on screen, with the figures the browser sends, as an editable slide."""
    return Response(await asyncio.to_thread(render_view, view), media_type=PPTX,
                    headers={"Content-Disposition": 'attachment; filename="dashboard.pptx"'})
