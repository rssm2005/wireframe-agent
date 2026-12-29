"""Unit tests for SAP ADT client XML parsing, SQL building, and HTTP mocking (app/adt_client.py)."""

import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.adt_client import (
    SAPADTClient,
    SAPADTError,
    _parse_adt_datapreview_xml,
    _parse_adt_properties_xml,
    build_freestyle_sql,
    resolve_default_cds_params,
)


def test_parse_adt_datapreview_xml_enforces_20_row_cap():
    data_elems = "\n".join(f"<dataPreview:data>ROW_{i}</dataPreview:data>" for i in range(35))
    xml_bytes = f"""<?xml version="1.0" encoding="utf-8"?>
    <dataPreview:tableData xmlns:dataPreview="http://www.sap.com/adt/dataPreview">
      <dataPreview:totalRows>35</dataPreview:totalRows>
      <dataPreview:columns>
        <dataPreview:metadata dataPreview:name="SALESORG" dataPreview:description="Sales Org" dataPreview:type="CHAR"/>
        <dataPreview:dataSet>
          {data_elems}
        </dataPreview:dataSet>
      </dataPreview:columns>
    </dataPreview:tableData>
    """.encode("utf-8")

    parsed = _parse_adt_datapreview_xml(xml_bytes, url="https://sap.example/dp", max_rows=20)
    assert parsed["totalRows"] == 35
    assert parsed["rowCount"] == 20
    assert len(parsed["rows"]) == 20
    assert parsed["rows"][0]["SALESORG"] == "ROW_0"
    assert parsed["rows"][19]["SALESORG"] == "ROW_19"


def test_parse_adt_properties_xml_extracts_metadata():
    xml_bytes = b"""<?xml version="1.0" encoding="utf-8"?>
    <ddl:ddlSource xmlns:ddl="http://www.sap.com/adt/ddic/ddl"
                   xmlns:adtcore="http://www.sap.com/adt/core"
                   adtcore:description="Sales Analysis Flat"
                   adtcore:responsible="SAPUSER">
      <adtcore:packageRef adtcore:name="Z_SALES_PKG"/>
    </ddl:ddlSource>
    """
    props = _parse_adt_properties_xml(xml_bytes)
    assert props["description"] == "Sales Analysis Flat"
    assert props["responsible"] == "SAPUSER"
    assert props["package"] == "Z_SALES_PKG"


def test_build_freestyle_sql_with_params_and_where_clauses():
    sql = build_freestyle_sql(
        "ZC_SALES",
        params={"P_Date": "2026-12-24", "P_Currency": "EUR"},
        param_types={"P_Date": "abap.dats", "P_Currency": "abap.cuky"},
        where_clauses=["SALESORG = '1010'"],
    )
    assert "SELECT * FROM ZC_SALES( P_Date = '20261224', P_Currency = 'EUR' )" in sql
    assert "WHERE SALESORG = '1010'" in sql


def test_resolve_default_cds_params_populates_system_fields():
    params = [
        {"name": "P_KeyDate", "type": "abap.dats", "systemField": "#SYSTEM_DATE"},
        {"name": "P_Lang", "type": "abap.lang", "systemField": "#SYSTEM_LANGUAGE"},
    ]
    resolved, ptypes = resolve_default_cds_params(params, user_params={})
    assert len(resolved["P_KeyDate"]) == 8
    assert resolved["P_Lang"] == "E"
    assert ptypes["P_KeyDate"] == "abap.dats"


@pytest.mark.asyncio
async def test_fetch_dimension_values_rejects_invalid_field_name():
    client = SAPADTClient()
    with pytest.raises(SAPADTError) as exc_info:
        await client.fetch_dimension_values("ZC_SALES", "BAD; DROP TABLE")
    assert exc_info.value.status_code == 400


@pytest.mark.asyncio
async def test_fetch_data_preview_falls_back_to_freestyle_on_405(monkeypatch):
    client = SAPADTClient()
    monkeypatch.setattr(client, "get_base_url", lambda: "https://mock-sap.example")
    monkeypatch.setattr(client, "get_sap_client", lambda: "100")

    ddic_405 = MagicMock(status_code=405, content=b"", text="", headers={})
    fs_ok = MagicMock(
        status_code=200,
        headers={},
        content=b"""<tableData><totalRows>1</totalRows><columns><metadata name="ORG" type="CHAR"/><dataSet><data>1010</data></dataSet></columns></tableData>""",
    )

    with patch.object(client, "fetch_csrf_token", new=AsyncMock(return_value="csrf-tok")), \
         patch.object(client, "_request", new=AsyncMock(side_effect=[ddic_405, ddic_405, fs_ok])):
        res = await client.fetch_data_preview("ZI_SALES", top=50)

    assert res["rowCount"] == 1
    assert res["rows"][0]["ORG"] == "1010"
