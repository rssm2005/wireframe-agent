import json

import pytest
from fastapi.testclient import TestClient

import config
import main

URL = "/api/v1/saved-dashboards"
SECRET = "Real Customer GmbH"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SAVED_DASHBOARDS_DIR", str(tmp_path / "saved"))
    return TestClient(main.app)


def _state(**extra):
    return {
        "selected_model_ids": ["ZC_TEST"],
        "dashboards": [{"dashboard_id": "d1", "kpi_widgets": [{}, {}], "chart_widgets": [{}]}],
        "analyses": {"ZC_TEST": {
            "synthetic_rows": [{"Amount": 5}], "actual_rows": [{"Customer": SECRET}],
            "exploratory_rows": [{"Customer": SECRET}], "understanding": {"top": SECRET},
        }},
        **extra,
    }


def test_a_dashboard_can_be_saved_listed_reopened_and_deleted(client):
    assert client.get(URL).json() == []
    meta = client.post(URL, json={"name": "  Sales   demo ", "state": _state(view={"activeFilters": {"f": ["x"]}})}).json()
    assert (meta["name"], meta["kpi_count"], meta["chart_count"]) == ("Sales demo", 2, 1)
    assert client.get(URL).json() == [meta]
    state = client.get(f"{URL}/{meta['id']}").json()["state"]
    assert state["view"] == {"activeFilters": {"f": ["x"]}}
    assert state["analyses"]["ZC_TEST"] == {"synthetic_rows": [{"Amount": 5}]}
    assert client.delete(f"{URL}/{meta['id']}").status_code == 204
    assert client.get(f"{URL}/{meta['id']}").status_code == 404


def test_actual_sap_records_are_never_written(client, tmp_path):
    client.post(URL, json={"name": "A", "state": _state()})
    [file] = (tmp_path / "saved").iterdir()
    assert SECRET not in file.read_text(encoding="utf-8")


def test_saving_again_replaces_and_save_as_new_adds(client):
    first = client.post(URL, json={"name": "A", "state": _state()}).json()
    client.post(URL, json={"name": "B", "id": first["id"], "state": _state()})
    assert [d["name"] for d in client.get(URL).json()] == ["B"]
    client.post(URL, json={"name": "C", "state": _state()})
    assert len(client.get(URL).json()) == 2


@pytest.mark.parametrize("body,status", [
    ({"name": "  ", "state": _state()}, 422),
    ({"name": "A", "state": {"dashboards": []}}, 422),
    ({"name": "A", "id": "0" * 32, "state": _state()}, 404),
    ({"name": "A", "id": "../../main", "state": _state()}, 404),
])
def test_invalid_saves_are_refused(client, body, status):
    assert client.post(URL, json=body).status_code == status


def test_a_damaged_file_does_not_hide_the_others(client, tmp_path):
    client.post(URL, json={"name": "Good", "state": _state()})
    (tmp_path / "saved" / ("a" * 32 + ".json")).write_text("{", encoding="utf-8")
    (tmp_path / "saved" / ("b" * 32 + ".json")).write_text(json.dumps([]), encoding="utf-8")
    assert [d["name"] for d in client.get(URL).json()] == ["Good"]
    assert client.get(f"{URL}/{'a' * 32}").status_code == 422
