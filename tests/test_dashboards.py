import json

import httpx
import pytest
import respx
from test_logic_client import BASE, make_client

from homey_mcp.client import dashboards as module
from homey_mcp.client.dashboards import validate_changes
from homey_mcp.tools import DashboardTools

D = "/api/manager/dashboards/dashboard"
COL, W1, W2 = (f"00000000-0000-4000-8000-00000000000{n}" for n in range(3))
WEATHER = {"id": W1, "type": "weather", "data": {}}
HOME = {
    "id": "d1",
    "name": "Home",
    "columns": [{"id": COL, "widgets": [WEATHER, {"id": W2, "type": "users_avatars"}]}],
}


@pytest.fixture
def homey():
    with respx.mock(base_url=BASE, assert_all_called=False) as mock:
        mock.get(D).respond(200, json={"d1": HOME})
        yield mock


@pytest.fixture(autouse=True)
def backups(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "BACKUP_DIR", tmp_path / "dashboards")
    return tmp_path / "dashboards"


def columns(*widgets):
    return {"columns": [{"id": COL, "widgets": list(widgets)}]}


def test_dashboard_as_returned_by_homey_is_valid():
    assert validate_changes({"name": HOME["name"], "columns": HOME["columns"]}) == []


@pytest.mark.parametrize(
    "changes, expected",
    [
        ({}, "nothing to update"),
        ({"name": " "}, "name must be"),
        ({"name": "null"}, "name must be"),
        ({"widgets": []}, "unknown field 'widgets'"),
        ({"columns": {}}, "columns must be a list"),
        ({"columns": ["x"]}, "columns[0] must be an object"),
        ({"columns": [{"id": COL}]}, "widgets list"),
        (columns("x"), "widgets[0] must be an object"),
        (columns({"id": "w1", "type": "weather"}), "must be a UUID"),
        (columns(WEATHER, WEATHER), "used twice"),
        (columns({"id": W1, "data": {}}), "type must be"),
        (columns({**WEATHER, "data": []}), "data must be"),
    ],
)
async def test_broken_changes_send_nothing(homey, changes, expected):
    route = homey.put(f"{D}/d1")
    with pytest.raises(ValueError) as error:
        await make_client().dashboards.update_dashboard("d1", changes)
    assert expected in str(error.value) and route.call_count == 0


async def test_tool_is_a_dry_run_by_default_and_shows_the_difference(homey, backups):
    route = homey.put(f"{D}/d1")
    changes = columns(WEATHER, {"type": "nieuw", "title": "Test"})
    tools = DashboardTools(make_client())
    text = (await tools.handle_update_dashboard({"dashboard_id": "d1", "changes": changes}))[0].text
    assert "Dry run OK" in text
    assert "added: nieuw Test" in text and "removed: users_avatars" in text
    assert "does not check them: nieuw" in text
    assert route.call_count == 0 and not backups.exists()


async def test_update_backs_up_then_sends_root_body_with_new_ids(homey, backups):
    def reply(request):
        assert len(list(backups.glob("d1.*.json"))) == 1  # the backup is there before the write
        return httpx.Response(200, json=HOME)

    route = homey.put(f"{D}/d1").mock(side_effect=reply)
    changes = {"columns": [{"widgets": [WEATHER, {"type": "weather"}]}]}
    result = await make_client().dashboards.update_dashboard("d1", changes)
    sent = json.loads(route.calls.last.request.content)
    assert list(sent) == ["columns"] and validate_changes(sent) == []
    assert "id" not in changes["columns"][0]  # the caller's object is left alone
    with open(result["backup"], encoding="utf-8") as backup:
        assert json.load(backup) == HOME


async def test_unknown_dashboard(homey):
    with pytest.raises(ValueError, match="not found"):
        await make_client().dashboards.update_dashboard("nope", {"name": "x"})


async def test_missing_scope_is_explained(homey):
    homey.put(f"{D}/d1").respond(403, json={"error": "Missing Scopes"})
    with pytest.raises(ValueError, match="lacks the homey.dashboard scope"):
        await make_client().dashboards.update_dashboard("d1", {"name": "x"})


async def test_demo_reads_but_refuses_writes(backups):
    dashboards = make_client(demo=True).dashboards
    assert "dash-home" in await dashboards.get_dashboards()
    with pytest.raises(ValueError, match="demo/offline"):
        await dashboards.update_dashboard("dash-home", {"name": "x"})
    assert not backups.exists()
