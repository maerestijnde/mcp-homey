import json

import httpx
import pytest
import respx
from test_logic_client import BASE, make_client

from homey_mcp.client import dashboards as module
from homey_mcp.client.dashboards import validate_app_widget, validate_changes
from homey_mcp.tools import DashboardTools

D = "/api/manager/dashboards/dashboard"
A = "/api/manager/dashboards/appwidget"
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


APP = "homey:app:test:gauge"
GAUGE = {
    "id": APP,
    "name": "Gauge",
    "ownerName": "Test",
    "devices": {"type": "app", "singular": True},
    "settings": [
        {"id": "style", "type": "dropdown", "values": [{"id": "a"}, {"id": "b"}], "value": "a"},
        {"id": "max", "type": "number", "min": 1, "max": 10, "value": 4, "hint": None},
        {"id": "show", "type": "checkbox", "value": False},
        {"id": "label", "type": "text"},
        {"id": "source", "type": "autocomplete"},
    ],
}
SETTINGS = {"style": "b", "max": 10, "show": True, "label": "x", "source": {"id": "s1"}}


def gauge(settings=SETTINGS, **data):
    return {"appWidgetId": APP, "settings": settings, "deviceIds": ["dev"], **data}


@pytest.mark.parametrize(
    "data", [gauge(), gauge({}), gauge({"style": None, "max": None, "source": None})]
)
def test_app_widget_data_homey_itself_stores_is_valid(data):
    assert validate_app_widget(data, {APP: GAUGE}) == []


@pytest.mark.parametrize(
    "data, expected",
    [
        ({}, "does not exist"),
        (gauge(appWidgetId="homey:app:gone:x"), "does not exist"),
        (gauge([1]), "settings must be an object"),
        (gauge({"nope": 1}), "unknown setting 'nope'"),
        (gauge({"style": "c"}), "must be one of ['a', 'b']"),
        (gauge({"max": 11}), "between 1 and 10"),
        (gauge({"max": True}), "must be a number"),
        (gauge({"show": "yes"}), "true or false"),
        (gauge({"label": 1}), "must be text"),
        (gauge({"source": "s1"}), "whole option object"),
        (gauge(deviceIds=[]), "must list the device"),
        (gauge(deviceIds=["a", "b"]), "exactly one"),
    ],
)
def test_wrong_app_widget_data(data, expected):
    assert expected in "\n".join(validate_app_widget(data, {APP: GAUGE}))


def test_device_on_a_widget_without_devices():
    assert validate_app_widget(gauge(), {APP: {**GAUGE, "devices": None}}) == [
        "this widget takes no deviceIds"
    ]


async def test_update_refuses_a_wrong_app_widget(homey):
    homey.get(A).respond(200, json={APP: GAUGE})
    route = homey.put(f"{D}/d1")
    with pytest.raises(ValueError, match="must be one of"):
        await make_client().dashboards.update_dashboard(
            "d1", columns({"type": "app_webview", "data": gauge({"style": "c"})})
        )
    assert route.call_count == 0


async def test_widget_of_a_removed_app_does_not_block_other_changes(homey):
    old = {"id": W1, "type": "app_webview", "data": {"appWidgetId": "homey:app:gone:x"}}
    homey.get(D).respond(200, json={"d1": {**HOME, **columns(old)}})
    homey.get(A).respond(200, json={})
    update = make_client().dashboards.update_dashboard
    assert await update("d1", columns(old, {"type": "weather"}), dry_run=True)
    with pytest.raises(ValueError, match="does not exist"):
        await update("d1", columns({**old, "data": {**old["data"], "settings": {}}}), dry_run=True)


async def widgets_text(**arguments):
    return (await DashboardTools(make_client()).handle_get_dashboard_widgets(arguments))[0].text


async def test_widgets_list_and_details(homey):
    homey.get(A).respond(200, json={APP: GAUGE})
    text = await widgets_text()
    assert APP in text and "- weather (1x)" in text
    text = await widgets_text(widget=APP)
    default = json.loads(text.split("settings:\n", 1)[1].split("\n\nDevices")[0])
    assert default["data"]["settings"] == {
        "style": "a",
        "max": 4,
        "show": False,
        "label": None,
        "source": None,
    }
    assert validate_app_widget(default["data"], {APP: GAUGE}) == []
    assert W1 in await widgets_text(widget="weather")
    assert "add one in the Homey app" in await widgets_text(widget="nope")


async def test_widget_options(homey):
    homey.get(A).respond(200, json={APP: GAUGE})
    route = homey.get(f"{A}/{APP}/autocomplete").respond(
        200, json=[{"id": f"s{n}"} for n in range(30)]
    )
    text = await widgets_text(widget=APP, setting_id="source", query="temp")
    assert dict(route.calls.last.request.url.params) == {"settingId": "source", "query": "temp"}
    assert "30 options" in text and '{"id": "s24"}' in text and "… 5 more" in text
    assert "those are ['source']" in await widgets_text(widget=APP, setting_id="style")
    assert "needs widget" in await widgets_text(setting_id="source")
