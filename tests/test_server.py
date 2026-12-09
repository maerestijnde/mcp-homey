import pytest

from homey_mcp.server import get_server


def test_server_creation():
    """Test dat de server correct wordt aangemaakt."""
    server = get_server()
    assert server is not None
    assert hasattr(server, "name")
    assert server.name == "Homey Integration Server"


def test_import_modules():
    """Test dat alle modules correct importeren."""
    from homey_mcp.config import get_config
    from homey_mcp.homey_client import HomeyAPIClient
    from homey_mcp.tools import DeviceControlTools, FlowManagementTools

    # Test dat configuratie werkt
    config = get_config()
    assert config.log_level == "DEBUG"

    # Test dat classes bestaan
    assert DeviceControlTools is not None
    assert FlowManagementTools is not None
    assert HomeyAPIClient is not None


@pytest.mark.parametrize(
    "flags, has_schedules, has_simulate",
    [
        ({}, True, False),
        ({"schedules_allow_debug_time": True}, True, True),
        ({"schedules_enabled": False, "schedules_allow_debug_time": True}, False, False),
    ],
)
async def test_schedule_tools_follow_feature_flags(flags, has_schedules, has_simulate):
    from mcp.server.fastmcp import FastMCP

    from homey_mcp.config import HomeyMCPConfig
    from homey_mcp.server import register_schedule_tools

    server = FastMCP("test")
    register_schedule_tools(server, HomeyMCPConfig(**flags))
    names = {tool.name for tool in await server.list_tools()}
    assert ("create_schedule" in names) is has_schedules
    assert ("simulate_schedule" in names) is has_simulate


async def test_logic_tools_always_registered():
    names = {tool.name for tool in await get_server().list_tools()}
    assert {"get_variables", "get_variable", "create_variable", "set_variable", "delete_variable"} <= names
