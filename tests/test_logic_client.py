import json

import httpx
import pytest
import respx

from homey_mcp.client import HomeyAPIClient
from homey_mcp.config import HomeyMCPConfig
from homey_mcp.tools import LogicTools

BASE = "http://homey.test"
VAR = "/api/manager/logic/variable"
FLAG = {"id": "v1", "name": "flag", "type": "boolean", "value": False}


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
    return client


@pytest.fixture
def homey():
    with respx.mock(base_url=BASE, assert_all_called=False) as mock:
        yield mock


async def test_create_sends_variable_as_root_body(homey):
    route = homey.post(VAR).respond(200, json={**FLAG, "id": "new"})
    await make_client().logic.create_variable("flag", "boolean", False)
    assert json.loads(route.calls.last.request.content) == {
        "name": "flag",
        "type": "boolean",
        "value": False,
    }


async def test_dry_run_sends_nothing(homey):
    route = homey.post(VAR)
    result = await make_client().logic.create_variable("flag", "boolean", False, dry_run=True)
    assert result["dry_run"] and route.call_count == 0


async def test_invalid_create_sends_nothing(homey):
    route = homey.post(VAR)
    with pytest.raises(ValueError, match="not a valid boolean"):
        await make_client().logic.create_variable("flag", "boolean", "yes")
    assert route.call_count == 0


async def test_update_sends_only_changed_fields(homey):
    homey.get(f"{VAR}/v1").respond(200, json=FLAG)
    route = homey.put(f"{VAR}/v1").respond(200, json={**FLAG, "value": True})
    await make_client().logic.update_variable("v1", {"value": True, "type": "number"})
    assert json.loads(route.calls.last.request.content) == {"value": True}


async def test_update_checks_value_against_existing_type(homey):
    homey.get(f"{VAR}/v1").respond(200, json=FLAG)
    route = homey.put(f"{VAR}/v1")
    with pytest.raises(ValueError, match="not a valid boolean"):
        await make_client().logic.update_variable("v1", {"value": 3})
    assert route.call_count == 0


@pytest.mark.parametrize("status", [401, 403])
async def test_missing_scope_is_explained(homey, status):
    homey.get(VAR).respond(status, json={"error": "Missing Scopes"})
    with pytest.raises(ValueError, match="lacks the homey.logic scope.*Missing Scopes"):
        await make_client().logic.get_variables()


async def test_unknown_variable(homey):
    homey.get(f"{VAR}/nope").respond(404, json={"error": "Not Found"})
    with pytest.raises(ValueError, match="not found"):
        await make_client().logic.get_variable("nope")


async def test_demo_reads_but_refuses_writes():
    logic = make_client(demo=True).logic
    assert {v["name"] for v in (await logic.get_variables()).values()} == {
        "vakantie",
        "doeltemp",
        "modus",
    }
    with pytest.raises(ValueError, match="demo/offline"):
        await logic.create_variable("x", "boolean", True)
    with pytest.raises(ValueError, match="demo/offline"):
        await logic.delete_variable("var-vakantie")


async def test_delete_needs_exact_name(homey):
    homey.get(f"{VAR}/v1").respond(200, json=FLAG)
    route = homey.delete(f"{VAR}/v1")
    text = (
        await LogicTools(make_client()).handle_delete_variable(
            {"variable_id": "v1", "confirm_name": "Flag"}
        )
    )[0].text
    assert "confirm_name must be exactly 'flag'" in text and route.call_count == 0


async def test_delete_refused_while_a_flow_uses_it(homey):
    homey.get(f"{VAR}/v1").respond(200, json=FLAG)
    homey.get("/api/manager/flow/advancedflow").respond(
        200,
        json={
            "f1": {
                "id": "f1",
                "name": "Uses flag",
                "cards": {"c": {"args": {"variable": {"id": "v1"}}}},
            }
        },
    )
    homey.get("/api/manager/flow/flow").respond(200, json={})
    homey.get("/api/manager/schedules/state").respond(404)  # old firmware: no schedules to check
    route = homey.delete(f"{VAR}/v1").respond(200)
    tools = LogicTools(make_client())
    text = (await tools.handle_delete_variable({"variable_id": "v1", "confirm_name": "flag"}))[
        0
    ].text
    assert "advanced flow 'Uses flag'" in text and route.call_count == 0
    text = (
        await tools.handle_delete_variable(
            {"variable_id": "v1", "confirm_name": "flag", "force": True}
        )
    )[0].text
    assert text.startswith("✅") and route.call_count == 1
