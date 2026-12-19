"""Insights and energy against answers in the shape a real Homey Pro sends (firmware of December 2026)."""

from datetime import datetime, timezone

import httpx
import pytest
import respx
from pydantic import SecretStr

from homey_mcp.client import HomeyAPIClient
from homey_mcp.config import HomeyMCPConfig
from homey_mcp.tools.insights import InsightsTools

BASE = "http://homey.test"
URI = "homey:device:d1"
NOW = "2026-12-18T10:00:00.000Z"


def electricity(imported: float, price: float) -> dict:
    return {
        "importedPeriod": imported,
        "exportedPeriod": 0.168,
        "generatedPeriod": 2.6,
        "consumedPeriod": 11.708,
        "batteryChargedPeriod": None,
        "batteryDischargedPeriod": None,
        "importedPrice": price,
        "exportedPrice": None,
        "devices": {
            "consumed": {
                "tv": {"name": "TV", "total": 9, "period": 0.5, "price": 0.15},
                "pump": {"name": "Heat pump", "total": 99, "period": 8.25, "price": 2.5},
                "idle": {"name": "Idle", "total": 0, "period": 0, "price": 0},
            }
        },
    }


def report(**sub_reports: dict) -> dict:
    return {
        "electricity": electricity(15.416, 4.347119),
        "water": {"importedPeriod": 0.244, "importedPrice": None},
        "gas": {"importedPeriod": None, "importedPrice": None},
        "subReports": sub_reports,
    }


@pytest.fixture
def tools() -> InsightsTools:
    config = HomeyMCPConfig(homey_local_address="homey.test", homey_local_token=SecretStr("t"), homey_use_https=False)
    client = HomeyAPIClient(config)
    client.session = httpx.AsyncClient(base_url=BASE)
    return InsightsTools(client)


@pytest.fixture
def homey():
    with respx.mock(base_url=BASE, assert_all_called=False) as mock:
        mock.get("/api/manager/energy/currency").respond(json="EUR")
        mock.get("/api/manager/energy/live").respond(
            json={
                "totalConsumed": {"W": 250.5, "cost": None},
                "totalCumulative": {"W": -4, "cost": None},
                "totalGenerated": {"W": 0, "cost": None},
                "items": [{"type": "zone", "id": "z", "name": "Garage", "values": {"W": 5}}, {"type": "device", "id": "tv", "name": "TV", "values": {"W": 60}}],
            }
        )
        yield mock


def mock_history(homey: respx.Router, capability: str, kind: str, values: list, units: str | None) -> respx.Route:
    log_id = f"{URI}:{capability}"
    homey.get("/api/manager/devices/device/d1").respond(
        json={"id": "d1", "name": "Lamp", "zone": "z", "capabilitiesObj": {capability: {"value": values[-1]}}}
    )
    homey.get("/api/manager/insights/log").respond(
        json=[{"id": log_id, "ownerUri": URI, "ownerId": capability, "ownerName": "Lamp", "type": kind, "units": units, "decimals": None, "lastValue": values[-1]}]
    )
    return homey.get(url__regex=r".*/entry(\?.*)?$").respond(json={"id": log_id, "values": [{"t": NOW, "v": v} for v in values]})


@pytest.mark.parametrize(
    ("period", "resolution"),
    [("1h", "lastHour"), ("6h", "last6Hours"), ("1d", "last24Hours"), ("7d", "last7Days"), ("30d", "last31Days"), ("1y", "thisYear")],
)
async def test_number_history(tools: InsightsTools, homey: respx.Router, period: str, resolution: str):
    route = mock_history(homey, "measure_temperature", "number", [20, None, 22], "°C")
    text = (await tools.device_data.handle_get_device_insights({"device_id": "d1", "capability": "measure_temperature", "period": period}))[0].text
    assert "Average: 21.0 °C" in text and "Current: 22.0 °C" in text
    request = route.calls.last.request
    assert request.url.params["resolution"] == resolution
    assert request.url.path == f"/api/manager/insights/log/{URI}/{URI}:measure_temperature/entry"


async def test_onoff_history(tools: InsightsTools, homey: respx.Router):
    mock_history(homey, "onoff", "boolean", [True, False, True, False, True], None)
    text = (await tools.device_data.handle_get_device_insights({"device_id": "d1", "capability": "onoff"}))[0].text
    assert "On/True: 3 times" in text
    assert f"{datetime.fromisoformat(NOW).astimezone():%d/%m %H:%M}: On" in text


async def test_history_failure_is_reported(tools: InsightsTools, homey: respx.Router):
    mock_history(homey, "onoff", "boolean", [True], None).respond(500)
    text = (await tools.device_data.handle_get_device_insights({"device_id": "d1", "capability": "onoff"}))[0].text
    assert text.startswith("❌") and "500" in text


async def test_unknown_period_is_rejected(tools: InsightsTools, homey: respx.Router):
    mock_history(homey, "onoff", "boolean", [True], None)
    text = (await tools.device_data.handle_get_device_insights({"device_id": "d1", "capability": "onoff", "period": "2w"}))[0].text
    assert text.startswith("❌") and "2w" in text


@pytest.mark.parametrize(("period", "path"), [("1d", "day"), ("7d", "week"), ("30d", "month"), ("1y", "year"), ("2025", "year")])
async def test_energy_report(tools: InsightsTools, homey: respx.Router, period: str, path: str):
    homey.get(f"/api/manager/energy/report/{path}").respond(json=report())
    text = (await tools.energy.handle_get_energy_data({"period": period}))[0].text
    assert "From the grid: 15.4 kWh - €4.35" in text
    assert "Solar: 2.6 kWh" in text
    assert "Water: 0.244 m³" in text
    assert "Gas" not in text and "Battery" not in text and "Idle" not in text
    assert text.index("Heat pump: 8.2 kWh") < text.index("TV: 0.5 kWh")


async def test_energy_shows_live_power(tools: InsightsTools, homey: respx.Router):
    homey.get("/api/manager/energy/report/day").respond(json=report())
    text = (await tools.energy.handle_get_energy_data({"period": "1d"}))[0].text
    assert "Grid: -4 W" in text and "TV: 60 W" in text and "Garage" not in text


async def test_energy_device_filter(tools: InsightsTools, homey: respx.Router):
    homey.get("/api/manager/energy/report/week").respond(json=report())
    text = (await tools.energy.handle_get_energy_data({"period": "7d", "device_filter": ["tv"]}))[0].text
    assert "TV: 0.5 kWh" in text and "Heat pump" not in text


async def test_energy_hour_comes_from_the_day_report(tools: InsightsTools, homey: respx.Router):
    hour = datetime(2026, 12, 18, 14).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    day = homey.get("/api/manager/energy/report/day").respond(json=report(**{hour: {"electricity": {"importedPeriod": 0.8, "importedPrice": 0.25}}}))
    text = (await tools.energy.handle_get_energy_data({"period": "2026-12-18-14"}))[0].text
    assert "From the grid: 0.8 kWh - €0.25" in text
    assert day.calls.last.request.url.params["date"] == "2026-12-18"
    missing = (await tools.energy.handle_get_energy_data({"period": "2026-12-18-15"}))[0].text
    assert missing.startswith("❌") and "2026-12-18-15" in missing


async def test_energy_failure_is_reported(tools: InsightsTools, homey: respx.Router):
    homey.get("/api/manager/energy/report/week").respond(404)
    text = (await tools.energy.handle_get_energy_data({"period": "7d"}))[0].text
    assert text.startswith("❌")


async def test_energy_today_in_live_insights(tools: InsightsTools, homey: respx.Router):
    homey.get("/api/manager/devices/device/").respond(json={})
    homey.get("/api/manager/zones/zone/").respond(json={})
    homey.get("/api/manager/energy/report/day").respond(json=report())
    text = (await tools.live.handle_get_live_insights({"metrics": ["energy_today"]}))[0].text
    assert "15.4 kWh from the grid" in text


async def test_demo_mode_gives_energy_and_history():
    config = HomeyMCPConfig(homey_local_address="homey.test", homey_local_token=SecretStr("t"), demo_mode=True)
    tools = InsightsTools(HomeyAPIClient(config))
    for period in ("1d", "7d", "30d", "1y", "2025", "2026-12-18-14"):
        text = (await tools.energy.handle_get_energy_data({"period": period}))[0].text
        assert "From the grid" in text, text
    text = (await tools.device_data.handle_get_device_insights({"device_id": "light1", "capability": "onoff"}))[0].text
    assert "Data Points" in text
