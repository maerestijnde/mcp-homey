import copy
import json
from unittest.mock import AsyncMock

import httpx
import pytest
import respx
from test_schedule_validation import CTX, LAMP, VALID

from homey_mcp.client import HomeyAPIClient
from homey_mcp.config import HomeyMCPConfig
from homey_mcp.tools import LogicTools, ScheduleTools

BASE = "http://homey.test"
S = "/api/manager/schedules"


def make_client(demo: bool = False) -> HomeyAPIClient:
    config = HomeyMCPConfig(
        homey_local_address="homey.test",
        homey_local_token="t",
        homey_use_https=False,
        offline_mode=demo,
        demo_mode=demo,
    )
    client = HomeyAPIClient(config)
    client.session = httpx.AsyncClient(base_url=BASE)
    if not demo:
        client.schedules.load_context = AsyncMock(return_value=CTX)
    return client


@pytest.fixture
def homey():
    with respx.mock(base_url=BASE, assert_all_called=False) as mock:
        mock.get(f"{S}/state").respond(200, json=None)
        yield mock


async def test_create_sends_schedule_as_root_body_disabled(homey):
    route = homey.post(f"{S}/schedule").respond(200, json={**VALID, "id": "s1"})
    result = await make_client().schedules.create_schedule(
        {**VALID, "enabled": True, "id": "ignored"}
    )
    body = json.loads(route.calls.last.request.content)
    assert body["name"] == "Evening" and body["enabled"] is False and "id" not in body
    assert result["schedule"]["id"] == "s1"


async def test_create_enable_is_explicit(homey):
    route = homey.post(f"{S}/schedule").respond(200, json=VALID)
    await make_client().schedules.create_schedule(VALID, enable=True)
    assert json.loads(route.calls.last.request.content)["enabled"] is True


async def test_dry_run_and_invalid_send_nothing(homey):
    route = homey.post(f"{S}/schedule")
    schedules = make_client().schedules
    result = await schedules.create_schedule(VALID, dry_run=True)
    assert result["dry_run"] and result["payload"]["enabled"] is False
    with pytest.raises(ValueError, match="unknown device 'nope'"):
        await schedules.create_schedule({**VALID, "targetUris": ["homey:device:nope"]})
    assert route.call_count == 0


async def test_update_merges_validates_and_puts_only_changes(homey):
    homey.get(f"{S}/schedule/s1").respond(200, json={**VALID, "id": "s1"})
    route = homey.put(f"{S}/schedule/s1").respond(200, json={**VALID, "name": "Late"})
    schedules = make_client().schedules
    await schedules.update_schedule("s1", {"name": "Late", "folder": None})
    assert json.loads(route.calls.last.request.content) == {"name": "Late"}
    events = copy.deepcopy(VALID["events"])
    events[0]["state"][LAMP]["capabilities"]["dim"] = 2
    with pytest.raises(ValueError, match="between 0 and 1"):
        await schedules.update_schedule("s1", {"events": events})
    assert route.call_count == 1


async def test_switching_off_skips_validation(homey):
    broken = {**VALID, "id": "s1", "targetUris": ["homey:device:gone"], "events": []}
    homey.get(f"{S}/schedule/s1").respond(200, json=broken)
    route = homey.put(f"{S}/schedule/s1").respond(200, json={**broken, "enabled": False})
    tools = ScheduleTools(make_client())
    text = (await tools.handle_set_schedule_enabled({"schedule_id": "s1", "enabled": False}))[
        0
    ].text
    assert "now disabled" in text and route.call_count == 1
    text = (await tools.handle_set_schedule_enabled({"schedule_id": "s1", "enabled": True}))[0].text
    assert "unknown device 'gone'" in text and route.call_count == 1


async def test_default_state_url_encodes_target_uri(homey):
    route = homey.put(url__regex=r".*/scheduletarget/.*/default-state").respond(200, json={})
    await make_client().schedules.set_target_default_state(LAMP, {"capabilities": {"onoff": False}})
    request = route.calls.last.request
    assert b"/scheduletarget/homey%3Adevice%3Alamp/default-state" in request.url.raw_path
    assert json.loads(request.content) == {"capabilities": {"onoff": False}}


async def test_default_state_is_validated(homey):
    with pytest.raises(ValueError, match="needs true/false"):
        await make_client().schedules.set_target_default_state(LAMP, {"capabilities": {"onoff": 1}})


async def test_missing_firmware_means_unavailable_and_is_cached():
    with respx.mock(base_url=BASE) as mock:
        route = mock.get(f"{S}/state").respond(404, json={"error": "Not Found"})
        schedules = make_client().schedules
        available, reason = await schedules.is_available()
        assert not available and "firmware older than 13.5.5" in reason
        assert (await schedules.is_available()) == (False, reason)
        assert route.call_count == 1
        text = (await ScheduleTools(schedules.client).handle_get_schedules({}))[0].text
        assert "firmware older than 13.5.5" in text


@pytest.mark.parametrize("status", [401, 403])
async def test_missing_scope_is_explained(homey, status):
    homey.get(f"{S}/schedule").respond(status, json={"error": "Missing Scopes"})
    with pytest.raises(ValueError, match="lacks the homey.schedule scope"):
        await make_client().schedules.get_schedules()


async def test_simulate_always_resets_the_clock(homey):
    homey.get(f"{S}/schedule/s1").respond(200, json={**VALID, "id": "s1"})
    set_time = homey.put(f"{S}/debug/time").respond(200, json=None)
    reset = homey.delete(f"{S}/debug/time").respond(200, json=None)
    homey.get("/api/manager/devices/device/lamp").respond(500, json={"error": "boom"})
    with pytest.raises(Exception):
        await make_client().schedules.simulate("s1", "2026-12-10T19:30:00+01:00", settle_seconds=0)
    assert json.loads(set_time.calls.last.request.content) == {
        "dateTime": "2026-12-10T19:30:00+01:00"
    }
    assert reset.call_count == 1


async def test_simulate_rejects_bad_time_before_touching_the_clock(homey):
    set_time = homey.put(f"{S}/debug/time")
    with pytest.raises(ValueError, match="ISO datetime"):
        await make_client().schedules.simulate("s1", "tonight")
    assert set_time.call_count == 0


async def test_delete_needs_exact_name(homey):
    homey.get(f"{S}/schedule/s1").respond(200, json={**VALID, "id": "s1"})
    route = homey.delete(f"{S}/schedule/s1").respond(200)
    tools = ScheduleTools(make_client())
    text = (await tools.handle_delete_schedule({"schedule_id": "s1", "confirm_name": "evening"}))[
        0
    ].text
    assert "must be exactly 'Evening'" in text and route.call_count == 0
    text = (await tools.handle_delete_schedule({"schedule_id": "s1", "confirm_name": "Evening"}))[
        0
    ].text
    assert text.startswith("✅") and route.call_count == 1


async def test_create_tool_defaults_to_dry_run(homey):
    route = homey.post(f"{S}/schedule")
    text = (await ScheduleTools(make_client()).handle_create_schedule({"schedule": VALID}))[0].text
    assert "Dry run OK" in text and route.call_count == 0


async def test_variable_used_in_schedule_blocks_delete(homey):
    homey.get("/api/manager/logic/variable/v-bool").respond(200, json=CTX["variables"]["v-bool"])
    homey.get("/api/manager/flow/advancedflow").respond(200, json={})
    homey.get("/api/manager/flow/flow").respond(200, json={})
    homey.get(f"{S}/schedule").respond(200, json={"s1": {**VALID, "id": "s1"}})
    route = homey.delete("/api/manager/logic/variable/v-bool")
    text = (
        await LogicTools(make_client()).handle_delete_variable(
            {"variable_id": "v-bool", "confirm_name": "vakantie"}
        )
    )[0].text
    assert "schedule 'Evening'" in text and route.call_count == 0


async def test_demo_mode_reads_and_refuses_writes():
    client = make_client(demo=True)
    tools = ScheduleTools(client)
    assert "Lichten avond" in (await tools.handle_get_schedules({}))[0].text
    assert "homey:device:light1" in (await tools.handle_get_schedule_targets({}))[0].text
    text = (await tools.handle_create_schedule({"schedule": VALID, "dry_run": False}))[0].text
    assert "❌" in text  # VALID's devices are not in the demo house
    demo = await client.schedules.get_schedule("schedule-heating-weekdays")
    text = (
        await tools.handle_create_schedule(
            {"schedule": {**demo, "name": "Copy", "targetUris": [], "events": []}, "dry_run": False}
        )
    )[0].text
    assert "disabled in demo/offline mode" in text


async def test_demo_schedules_are_valid_in_the_demo_house():
    from homey_mcp.client.schedules import validate_schedule

    schedules = make_client(demo=True).schedules
    ctx = await schedules.load_context()
    for schedule_id, schedule in ctx["schedules"].items():
        assert validate_schedule(schedule, ctx, schedule_id).errors == [], schedule["name"]


async def test_targets_list_hides_records_without_default_state(homey):
    client = make_client()
    client.get_zones = AsyncMock(return_value={})
    client.get_devices = AsyncMock(return_value={})
    client.logic.get_variables = AsyncMock(return_value={})
    homey.get(f"{S}/scheduletarget").respond(
        200,
        json={
            "t1": {"id": "t1", "targetUri": LAMP, "defaultState": None, "scheduleIds": ["s1"]},
            "t2": {
                "id": "t2",
                "targetUri": "homey:device:thermo",
                "defaultState": {"capabilities": {"onoff": False}},
            },
        },
    )
    text = (await ScheduleTools(client).handle_get_schedule_targets({}))[0].text
    assert "homey:device:thermo" in text and LAMP not in text
