"""Save dashboards to disk and reopen them later, one JSON file each.

Actual SAP records are never written: a dashboard only shows sample records, so it does not need them. Sample records do reuse category names from SAP (customers, regions), so the
files belong on the machine that runs the app and are kept out of Git.
"""
import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

import config

router = APIRouter(prefix="/api/v1/saved-dashboards")
logger = logging.getLogger("saved_dashboards")
MAX_BYTES = 25 * 1024 * 1024
# Parts of a model analysis that hold actual records, or figures taken from single records.
ACTUAL_DATA_KEYS = ("actual_rows", "exploratory_rows", "understanding", "privacy")


class SaveRequest(BaseModel):
    name: str = Field(max_length=80)
    id: Optional[str] = None  # set to replace a saved dashboard
    state: Dict[str, Any]

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = re.sub(r"\s+", " ", value).strip()
        if not value:
            raise ValueError("Please enter a name.")
        return value


def _path(dashboard_id: str) -> Path:
    # Only ids made here are accepted, so a request can never point outside the folder.
    if not re.fullmatch(r"[0-9a-f]{32}", dashboard_id):
        raise HTTPException(status_code=404, detail="Saved dashboard not found.")
    return Path(config.SAVED_DASHBOARDS_DIR) / f"{dashboard_id}.json"


def _read(path: Path) -> Dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Saved dashboard not found.")
    except ValueError:
        raise HTTPException(status_code=422, detail="This saved dashboard cannot be read. The file is damaged.")


def _summary(doc: Dict[str, Any]) -> Dict[str, Any]:
    dashboards = doc["state"].get("dashboards") or []
    return {
        "id": doc["id"], "name": doc["name"], "saved_at": doc["saved_at"],
        "models": doc["state"].get("selected_model_ids") or [],
        "kpi_count": sum(len(d.get("kpi_widgets") or []) for d in dashboards),
        "chart_count": sum(len(d.get("chart_widgets") or []) for d in dashboards),
    }


@router.get("")
def list_saved() -> List[Dict[str, Any]]:
    found = []
    for path in Path(config.SAVED_DASHBOARDS_DIR).glob("*.json"):
        try:
            found.append(_summary(json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            logger.warning("Skipping unreadable saved dashboard %s", path.name)
    return sorted(found, key=lambda d: d["saved_at"], reverse=True)


@router.post("")
def save(req: SaveRequest) -> Dict[str, Any]:
    if not req.state.get("dashboards"):
        raise HTTPException(status_code=422, detail="There is no dashboard to save.")
    if req.id and not _path(req.id).exists():
        raise HTTPException(status_code=404, detail="This saved dashboard no longer exists. Save it as a new one.")
    analyses = {
        model_id: {k: v for k, v in analysis.items() if k not in ACTUAL_DATA_KEYS}
        for model_id, analysis in (req.state.get("analyses") or {}).items() if isinstance(analysis, dict)
    }
    doc = {
        "version": 1,
        "id": req.id or uuid.uuid4().hex,
        "name": req.name,
        "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "state": {**req.state, "analyses": analyses},
    }
    text = json.dumps(doc, ensure_ascii=False)
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="This dashboard is too large to save.")
    path = _path(doc["id"])
    # Written beside the target and then swapped in, so an interrupted save keeps the earlier version.
    partial = path.with_name(f"{path.stem}.{uuid.uuid4().hex}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        partial.write_text(text, encoding="utf-8")
        os.replace(partial, path)
    except OSError as exc:
        partial.unlink(missing_ok=True)
        logger.error("Saving dashboard failed: %s", exc)
        raise HTTPException(status_code=500, detail="The dashboard could not be written to disk.")
    return _summary(doc)


@router.get("/{dashboard_id}")
def open_saved(dashboard_id: str) -> Dict[str, Any]:
    return _read(_path(dashboard_id))


@router.delete("/{dashboard_id}", status_code=204)
def delete_saved(dashboard_id: str) -> None:
    try:
        _path(dashboard_id).unlink()
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Saved dashboard not found.")
