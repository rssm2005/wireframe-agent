"""Phase 2 — Backend Stability, Route Registration, Adapter & Undefined-Reference Regression Tests."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def test_app_imports_and_health_endpoint():
    import main

    client = TestClient(main.app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "Agent is running and ready."}


def test_cds_status_endpoint():
    import main

    client = TestClient(main.app)
    resp = client.get("/api/v1/cds/status")
    assert resp.status_code == 200
    body = resp.json()
    assert "connection_mode" in body
    assert "gemini_configured" in body
    assert "default_privacy_policy" in body
    assert body["default_privacy_policy"]["allow_raw_rows_to_llm"] is False


def test_active_and_deprecated_route_registration():
    import main

    # The OpenAPI schema lists included routers in every FastAPI version.
    routes = set(main.app.openapi()["paths"])
    expected_active = {
        "/health",
        "/api/v1/cds/status",
        "/api/v1/cds/views",
        "/api/v1/cds/extract-metadata",
        "/api/v1/cds/extract-data",
        "/api/v1/cds/analyze-model",
        "/api/v1/cds/cross-model-analysis",
        "/api/v1/cds/generate-dashboards",
        "/api/v1/cds/llm-design-dashboard",
        "/api/v1/cds/filter-data",
        "/api/v1/cds/value-help",
        "/api/v1/demo/sac-registry",
        "/api/v2/blueprint",
        "/api/v2/dashboard.pptx",
        "/api/models",
        "/api/metadata/{model_name}",
        "/api/raw-cds/{model_name}",
        "/api/data/{model_name}",
    }
    missing = expected_active - routes
    assert not missing, f"Missing expected routes: {sorted(missing)}"

    # Broken demo routes must be gone
    removed_routes = {
        "/api/v1/demo/status",
        "/api/v1/demo/models",
        "/api/v1/demo/extract-metadata",
        "/api/v1/demo/classify",
        "/api/v1/demo/preview-data",
        "/api/v1/demo/recommend-kpis",
        "/api/v1/demo/generate-wireframe",
    }
    assert not (removed_routes & routes)

    client = TestClient(main.app)
    assert client.get("/api/v1/demo/sac-registry").status_code == 200
    assert client.post("/api/v1/recommend-charts", json={"models": []}).status_code == 410


def test_main_has_no_undefined_legacy_symbols():
    src = (BACKEND_DIR / "main.py").read_text(encoding="utf-8")
    for forbidden in ("demo_adapter", "_extract_and_classify(", "SAPODataError", "@app.on_event("):
        assert forbidden not in src, f"Legacy symbol '{forbidden}' still present in main.py"


def test_retrieve_live_actuals_handles_unexpected_exception(monkeypatch):
    import main

    monkeypatch.setattr(
        main.sap_adt_client,
        "fetch_data_preview",
        AsyncMock(side_effect=RuntimeError("network blip")),
    )
    rows, origin, is_live, note = asyncio.run(main._retrieve_live_actuals("C_TEST_VIEW"))
    assert rows == []
    assert origin == "live_s4hana_adt_error"
    assert is_live is True
    assert "network blip" in (note or "")


def test_adt_view_name_validation():
    from app.adt_client import SAPADTError, _validate_view_name

    assert _validate_view_name("c_salesorder_q") == "C_SALESORDER_Q"
    assert _validate_view_name("/ns/c_view") == "/NS/C_VIEW"
    for bad in ("", "C_VIEW; DROP TABLE X", "C_VIEW/../OTHER", "C_VIEW' OR '1'='1"):
        with pytest.raises(SAPADTError) as exc_info:
            _validate_view_name(bad)
        assert exc_info.value.status_code == 400


def test_legacy_adapter_methods_raise_clear_not_implemented():
    from adapters.s4hana_cds_adapter import CDSConsumptionViewAdapter

    adapter = CDSConsumptionViewAdapter()
    with pytest.raises(NotImplementedError):
        adapter.list_views()
    with pytest.raises(NotImplementedError):
        adapter.extract_metadata("C_TEST_VIEW")


def test_adapter_extract_package_live_works(monkeypatch):
    from adapters.s4hana_cds_adapter import CDSConsumptionViewAdapter, CDSMetadataExtractionService
    import app.adt_client as adt_mod

    sample_ddl = """
    @Analytics.query: true
    @EndUserText.label: 'Test Query'
    define view C_TEST_LIVE as select from I_SOURCE {
      @EndUserText.label: 'Customer'
      key Customer,
      @EndUserText.label: 'Net Amount'
      @Aggregation.default: #SUM
      NetAmount
    }
    """
    monkeypatch.setattr(adt_mod.sap_adt_client, "fetch_ddl_source", AsyncMock(return_value=(sample_ddl, "https://sap/ddl")))
    monkeypatch.setattr(
        adt_mod.sap_adt_client,
        "fetch_object_properties",
        AsyncMock(return_value={"description": "Test", "package": "ZTEST", "responsible": None, "changedOn": None}),
    )

    svc = CDSMetadataExtractionService(adapter=CDSConsumptionViewAdapter())
    pkg = asyncio.run(svc.extract_package_live("C_TEST_LIVE"))
    assert pkg.cds_technical_name == "C_TEST_LIVE"
    assert pkg.connection_mode == "live_s4hana_adt"
    assert pkg.ddl_source_available is True
    assert len(pkg.metadata.fields) == 2
