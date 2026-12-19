import httpx
import pytest
import respx
from pydantic import SecretStr

from homey_mcp.client import HomeyAPIClient
from homey_mcp.config import HomeyMCPConfig

BASE = "http://homey.test"


def make_client() -> HomeyAPIClient:
    config = HomeyMCPConfig(homey_local_address="homey.test", homey_local_token="t", homey_use_https=False)
    client = HomeyAPIClient(config)
    client.session = httpx.AsyncClient(base_url=BASE)
    return client


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0, 0.0), (0.5, 0.5), (1, 1.0), (50, 0.5), (100, 1.0)],
)
def test_dim_range_follows_homey_0_to_1(value: float, expected: float):
    ok, converted, _ = make_client().validate_capability_value("dim", value)
    assert ok and converted == expected


@pytest.mark.parametrize("value", [-0.1, 101])
def test_dim_out_of_range_rejected(value: float):
    ok, _, _ = make_client().validate_capability_value("dim", value)
    assert not ok


@pytest.mark.parametrize(("value", "expected"), [(True, True), (1, True), (0, False), ("off", False)])
def test_onoff_accepts_bool_like(value: object, expected: bool):
    assert make_client().validate_capability_value("onoff", value)[:2] == (True, expected)


@pytest.mark.parametrize("value", [2, -1, 42])
def test_onoff_rejects_other_ints(value: int):
    assert not make_client().validate_capability_value("onoff", value)[0]


async def test_ids_are_path_encoded():
    with respx.mock(base_url=BASE) as mock:
        route = mock.put(url__regex=r".*").respond(200, json={})
        await make_client().set_capability_value("a/../b", "onoff", True)
    assert route.calls.last.request.url.raw_path == b"/api/manager/devices/device/a%2F..%2Fb/capability/onoff/"


async def test_flow_id_is_path_encoded():
    with respx.mock(base_url=BASE) as mock:
        route = mock.post(url__regex=r".*").respond(200, json={})
        await make_client().trigger_flow("x/y?z")
    assert route.calls.last.request.url.raw_path == b"/api/manager/flow/flow/x%2Fy%3Fz/trigger"


def test_token_is_secret():
    config = HomeyMCPConfig(homey_local_token="abc")
    assert isinstance(config.homey_local_token, SecretStr)
    assert "abc" not in repr(config)
