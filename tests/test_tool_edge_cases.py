from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from homey_mcp.tools.flow.management import FlowManagementTools
from homey_mcp.tools.insights.device_data import DeviceInsightsTools


def local(minute: int) -> str:
    return f"{datetime.fromisoformat(f'2026-12-18T10:0{minute}:00Z').astimezone():%d/%m %H:%M}"


async def test_boolean_insights_show_recent_values():
    entries = [{"t": f"2026-12-18T10:0{i}:00Z", "v": i % 2 == 0} for i in range(6)]
    client = SimpleNamespace(
        get_device=AsyncMock(return_value={"name": "Lamp", "capabilitiesObj": {"onoff": {"value": True}}}),
        get_insights_logs=AsyncMock(return_value={"d1.onoff": {"uri": "homey:device:d1"}}),
        get_insights_log_entries=AsyncMock(return_value=entries),
    )
    result = await DeviceInsightsTools(client).handle_get_device_insights({"device_id": "d1", "capability": "onoff"})
    assert f"• {local(5)}: Off" in result[0].text
    assert f"• {local(4)}: On" in result[0].text


@pytest.mark.parametrize("handler", ["handle_get_flow", "handle_trigger_flow"])
async def test_unknown_flow_type_is_named_in_the_error(handler: str):
    tools = FlowManagementTools(SimpleNamespace())
    result = await getattr(tools, handler)({"flow_id": "f1", "flow_type": "bogus"})
    assert "Unknown flow_type 'bogus'" in result[0].text
