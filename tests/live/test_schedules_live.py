"""Opt-in tests against the real Homey: make test-live (sets HOMEY_LIVE_TESTS=1).

Everything they create is named '[mcp-test] ...' and removed again, also after a failure.
The schedule test needs HOMEY_TEST_TARGET_URI (e.g. homey:device:<id> of a lamp you do not mind);
its events leave the target alone (empty state), so enabling it briefly changes nothing.
"""

import os

import pytest

from homey_mcp.client import HomeyAPIClient
from homey_mcp.config import get_config

PREFIX = "[mcp-test]"
TARGET = os.environ.get("HOMEY_TEST_TARGET_URI")

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("HOMEY_LIVE_TESTS") != "1", reason="set HOMEY_LIVE_TESTS=1 (make test-live)"
    ),
]


@pytest.fixture
async def homey():
    config = get_config()
    assert not (config.offline_mode or config.demo_mode), "live tests need a real Homey"
    client = HomeyAPIClient(config)
    await client.connect()
    try:
        yield client
    finally:
        await cleanup(client)
        await client.disconnect()


async def cleanup(client: HomeyAPIClient) -> None:
    for schedule_id, schedule in (await client.schedules.get_schedules()).items():
        if str(schedule.get("name", "")).startswith(PREFIX):
            await client.schedules.delete_schedule(schedule_id)
    for variable_id, variable in (await client.logic.get_variables()).items():
        if str(variable.get("name", "")).startswith(PREFIX):
            await client.logic.delete_variable(variable_id)


async def test_reads(homey):
    assert (await homey.schedules.is_available())[0]
    await homey.schedules.get_state()
    assert isinstance(await homey.schedules.get_schedules(), dict)
    assert isinstance(await homey.schedules.get_schedule_targets(), dict)
    assert isinstance(await homey.logic.get_variables(), dict)


async def test_variable_roundtrip(homey):
    created = await homey.logic.create_variable(f"{PREFIX} flag", "boolean", False)
    for value in (True, False):
        await homey.logic.update_variable(created["id"], {"value": value})
        assert (await homey.logic.get_variable(created["id"]))["value"] is value
    await homey.logic.delete_variable(created["id"])
    assert created["id"] not in await homey.logic.get_variables()


def _test_schedule(start: str) -> dict:
    return {
        "name": f"{PREFIX} schedule",
        "target": {"type": "device"},
        "targetUris": [TARGET],
        "events": [
            {
                "days": ["sunday"],
                "start": {"type": "time", "time": start},
                "end": {"type": "time", "time": "03:30"},
                "conditions": None,
                "state": {TARGET: {}},
            }
        ],
    }


@pytest.mark.skipif(not TARGET, reason="set HOMEY_TEST_TARGET_URI to a device you do not mind")
async def test_schedule_roundtrip(homey):
    created = (await homey.schedules.create_schedule(_test_schedule("03:00")))["schedule"]
    assert created["enabled"] is False
    schedule_id = created["id"]
    events = (await homey.schedules.get_schedule(schedule_id))["events"]
    events[0]["start"] = {"type": "time", "time": "03:10"}
    await homey.schedules.update_schedule(schedule_id, {"events": events})
    assert (await homey.schedules.get_schedule(schedule_id))["events"][0]["start"][
        "time"
    ] == "03:10"
    for enabled in (True, False):
        await homey.schedules.update_schedule(schedule_id, {"enabled": enabled})
        assert (await homey.schedules.get_schedule(schedule_id))["enabled"] is enabled
    await homey.schedules.delete_schedule(schedule_id)
    assert schedule_id not in await homey.schedules.get_schedules()


@pytest.mark.live_debugtime
@pytest.mark.skipif(
    not (TARGET and get_config().schedules_allow_debug_time),
    reason="needs HOMEY_TEST_TARGET_URI and SCHEDULES_ALLOW_DEBUG_TIME=true",
)
async def test_simulate_resets_clock(homey):
    created = (await homey.schedules.create_schedule(_test_schedule("03:00")))["schedule"]
    result = await homey.schedules.simulate(
        created["id"], "2026-12-13T03:05:00+01:00", settle_seconds=1
    )
    assert TARGET in result["states"]
    assert await homey.schedules.get_debug_time() is None
