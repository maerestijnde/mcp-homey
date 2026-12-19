import logging
from typing import Any

from mcp.server.fastmcp import FastMCP

from .config import get_config
from .client import HomeyAPIClient
from .tools import DashboardTools, DeviceControlTools, FlowManagementTools
from .tools import InsightsTools, LogicTools, ScheduleTools

# Get logger (logging is configured in __main__.py)
logger = logging.getLogger(__name__)

# Create FastMCP server instance
mcp = FastMCP("Homey Integration Server")

# Set by initialize_server() before any tool can run
homey_client: HomeyAPIClient | None = None
device_tools: DeviceControlTools
flow_tools: FlowManagementTools
insights_tools: InsightsTools
logic_tools: LogicTools
schedule_tools: ScheduleTools
dashboard_tools: DashboardTools


async def initialize_server():
    """Initialize the server and tools."""
    global homey_client, device_tools, flow_tools, insights_tools, logic_tools, schedule_tools
    global dashboard_tools

    logger.info("🚀 Initializing Homey MCP Server...")

    # Setup configuration
    config = get_config()
    logger.info("📋 Configuration loaded:")
    logger.info(f"   - Homey IP: {config.homey_local_address}")
    logger.info(f"   - Offline mode: {config.offline_mode}")
    logger.info(f"   - Demo mode: {config.demo_mode}")

    # Setup Homey client
    homey_client = HomeyAPIClient(config)

    try:
        await homey_client.connect()
    except Exception:
        if config.offline_mode or config.demo_mode:
            logger.warning("⚠️  Homey connection failed, but demo/offline mode active")
        else:
            logger.error("❌ Homey connection failed! Try:")
            logger.error("   1. Check your .env file configuration")
            logger.error(
                "   2. Test manually: curl -H 'Authorization: Bearer TOKEN' http://IP/api/manager/system"
            )
            logger.error("   3. Or use offline mode: OFFLINE_MODE=true")
            raise

    # Setup tools
    device_tools = DeviceControlTools(homey_client)
    flow_tools = FlowManagementTools(homey_client)
    insights_tools = InsightsTools(homey_client)
    logic_tools = LogicTools(homey_client)
    schedule_tools = ScheduleTools(homey_client)
    dashboard_tools = DashboardTools(homey_client)
    schedule_count = register_schedule_tools(mcp, config)

    logger.info("✅ All tools initialized")
    logger.info(f"📊 Total tools available: {len(await mcp.list_tools())}")
    logger.info(f"   • Device Control: {len(device_tools.get_tools())} tools")
    logger.info(f"   • Flow Management: {len(flow_tools.get_tools())} tools")
    logger.info(f"   • Insights: {len(insights_tools.get_tools())} tools")
    logger.info(f"   • Logic variables: {len(logic_tools.get_tools())} tools")
    logger.info(f"   • Dashboards: {len(dashboard_tools.get_tools())} tools")
    logger.info(f"   • Schedules (beta): {schedule_count} tools")


# ================== DEVICE CONTROL TOOLS ==================

@mcp.tool()
async def get_devices() -> str:
    """Get all Homey devices with their current status."""
    try:
        result = await device_tools.handle_get_devices({})
        return result[0].text if result else "No devices found"
    except Exception as e:
        logger.error(f"Error in get_devices: {e}")
        return f"Error getting devices: {str(e)}"


@mcp.tool()
async def control_device(device_id: str, capability: str, value: str | int | float | bool) -> str:
    """Control a Homey device by setting a capability value."""
    try:
        arguments = {"device_id": device_id, "capability": capability, "value": value}
        result = await device_tools.handle_control_device(arguments)
        return result[0].text if result else "No result"
    except Exception as e:
        logger.error(f"Error in control_device: {e}")
        return f"Error controlling device: {str(e)}"


@mcp.tool()
async def get_device_status(device_id: str) -> str:
    """Get the status of a specific device."""
    try:
        arguments = {"device_id": device_id}
        result = await device_tools.handle_get_device_status(arguments)
        return result[0].text if result else "No status found"
    except Exception as e:
        logger.error(f"Error in get_device_status: {e}")
        return f"Error getting device status: {str(e)}"


@mcp.tool()
async def find_devices_by_zone(zone_name: str, device_class: str | None = None) -> str:
    """Find devices in a specific zone."""
    try:
        arguments = {"zone_name": zone_name}
        if device_class:
            arguments["device_class"] = device_class
        result = await device_tools.handle_find_devices_by_zone(arguments)
        return result[0].text if result else "No devices found"
    except Exception as e:
        logger.error(f"Error in find_devices_by_zone: {e}")
        return f"Error searching devices: {str(e)}"


@mcp.tool()
async def control_lights_in_zone(zone_name: str, action: str, brightness: int | None = None) -> str:
    """Control all lights in a zone."""
    try:
        arguments: dict[str, Any] = {"zone_name": zone_name, "action": action}
        if brightness is not None:
            arguments["brightness"] = brightness
        result = await device_tools.lighting.handle_control_lights_in_zone(arguments)
        return result[0].text if result else "No lights found"
    except Exception as e:
        logger.error(f"Error in control_lights_in_zone: {e}")
        return f"Error controlling lights: {str(e)}"


@mcp.tool()
async def get_sensor_readings(zone_name: str, sensor_type: str = "all") -> str:
    """Get sensor readings from a specific zone."""
    try:
        arguments = {"zone_name": zone_name, "sensor_type": sensor_type}
        result = await device_tools.sensors.handle_get_sensor_readings(arguments)
        return result[0].text if result else "No sensor data found"
    except Exception as e:
        logger.error(f"Error in get_sensor_readings: {e}")
        return f"Error getting sensor data: {str(e)}"


@mcp.tool()
async def get_zones() -> str:
    """Get all available zones in Homey."""
    try:
        result = await device_tools.handle_get_zones({})
        return result[0].text if result else "No zones found"
    except Exception as e:
        logger.error(f"Error in get_zones: {e}")
        return f"Error getting zones: {str(e)}"


# ================== UNIFIED FLOW TOOLS ==================

@mcp.tool()
async def get_flows(flow_type: str = "all") -> str:
    """Get all Homey flows. Can retrieve basic flows, advanced flows, or both."""
    try:
        result = await flow_tools.handle_get_flows({"flow_type": flow_type})
        return result[0].text if result else "No flows found"
    except Exception as e:
        logger.error(f"Error in get_flows: {e}")
        return f"Error getting flows: {str(e)}"


@mcp.tool()
async def get_flow(flow_id: str, flow_type: str = "auto") -> str:
    """Get specific flow by ID. Works for both basic and advanced flows."""
    try:
        result = await flow_tools.handle_get_flow({"flow_id": flow_id, "flow_type": flow_type})
        return result[0].text if result else "Flow not found"
    except Exception as e:
        logger.error(f"Error in get_flow: {e}")
        return f"Error getting flow: {str(e)}"


@mcp.tool()
async def trigger_flow(flow_id: str, flow_type: str = "auto") -> str:
    """Trigger a Homey flow. Works for both basic and advanced flows."""
    try:
        arguments = {"flow_id": flow_id, "flow_type": flow_type}
        result = await flow_tools.handle_trigger_flow(arguments)
        return result[0].text if result else "Flow not triggered"
    except Exception as e:
        logger.error(f"Error in trigger_flow: {e}")
        return f"Error triggering flow: {str(e)}"


# ================== FLOW FOLDER TOOLS ==================

@mcp.tool()
async def get_flow_folders() -> str:
    """Get all flow folders for organization."""
    try:
        result = await flow_tools.handle_get_flow_folders({})
        return result[0].text if result else "No flow folders found"
    except Exception as e:
        logger.error(f"Error in get_flow_folders: {e}")
        return f"Error getting flow folders: {str(e)}"


# ================== FLOW CARD TOOLS ==================

@mcp.tool()
async def get_flow_cards(card_type: str = "all", limit: int = 50, offset: int = 0, summary_mode: bool = False, filter_uri: str | None = None, search: str | None = None) -> str:
    """Get available flow cards (triggers, conditions, or actions) for building flows.

    Use `search` (text in id/title, e.g. 'webhook', 'notification', a device id) or `filter_uri`
    (id pattern, e.g. 'homey:device:<device-id>') to narrow the 3000+ cards. The returned `id` is
    the full card id to use in advanced flows.
    """
    try:
        arguments = {
            "card_type": card_type,
            "limit": limit,
            "offset": offset,
            "summary_mode": summary_mode
        }
        if filter_uri:
            arguments["filter_uri"] = filter_uri
        if search:
            arguments["search"] = search
        result = await flow_tools.handle_get_flow_cards(arguments)
        return result[0].text if result else "No flow cards found"
    except Exception as e:
        logger.error(f"Error in get_flow_cards: {e}")
        return f"Error getting flow cards: {str(e)}"


# ================== ADVANCED FLOW BUILDER TOOLS ==================

@mcp.tool()
async def create_advanced_flow(name: str, cards: dict, enabled: bool = False, folder: str | None = None, dry_run: bool = True) -> str:
    """Create an advanced flow. Validated against the Homey's real flow cards; dry_run=true (default) only validates.

    `cards` is an object keyed by a fresh UUID per card. Every card needs `type`, `x`, `y`:
    - trigger / condition / action: `id` = full card id from get_flow_cards (e.g. 'homey:manager:logic:webhook',
      'homey:device:<device-id>:on'), `args` = {arg name: value} for its required args.
    - links: `outputSuccess` (trigger/action/delay/all/any), `outputTrue` / `outputFalse` (condition),
      `outputError` = list of target card UUIDs.
    - builtins: 'start'; 'delay' with args.delay = {"number": "5", "multiplier": 1 (seconds) or 60 (minutes)};
      'all' / 'any' with input = ["<card UUID>::outputTrue", ...]; 'note' with value and color (yellow/red/green/blue).
    Lay cards out left to right (x += 400 per step, y += 150 per branch).

    Example: {"<uuid-1>": {"type": "trigger", "id": "homey:manager:logic:webhook", "args": {"event": "test"},
    "x": 100, "y": 100, "outputSuccess": ["<uuid-2>"]}, "<uuid-2>": {"type": "action",
    "id": "homey:manager:notifications:create_notification", "args": {"text": "hi"}, "x": 500, "y": 100}}
    """
    try:
        result = await flow_tools.handle_create_advanced_flow(
            {"name": name, "cards": cards, "enabled": enabled, "folder": folder, "dry_run": dry_run}
        )
        return result[0].text if result else "Advanced flow not created"
    except Exception as e:
        logger.error(f"Error in create_advanced_flow: {e}")
        return f"Error creating advanced flow: {str(e)}"


@mcp.tool()
async def update_advanced_flow(flow_id: str, name: str | None = None, enabled: bool | None = None, cards: dict | None = None, folder: str | None = None, dry_run: bool = True) -> str:
    """Update an advanced flow. Only given fields change; `cards` replaces ALL cards, so get_flow first and send
    the full edited card set. Same card format as create_advanced_flow. dry_run=true (default) only validates."""
    try:
        result = await flow_tools.handle_update_advanced_flow(
            {"flow_id": flow_id, "name": name, "enabled": enabled, "cards": cards, "folder": folder, "dry_run": dry_run}
        )
        return result[0].text if result else "Advanced flow not updated"
    except Exception as e:
        logger.error(f"Error in update_advanced_flow: {e}")
        return f"Error updating advanced flow: {str(e)}"


@mcp.tool()
async def delete_advanced_flow(flow_id: str, confirm_name: str) -> str:
    """Delete an advanced flow. confirm_name must exactly match the flow's current name."""
    try:
        result = await flow_tools.handle_delete_advanced_flow({"flow_id": flow_id, "confirm_name": confirm_name})
        return result[0].text if result else "Advanced flow not deleted"
    except Exception as e:
        logger.error(f"Error in delete_advanced_flow: {e}")
        return f"Error deleting advanced flow: {str(e)}"


# ================== FLOW TESTING TOOLS ==================

@mcp.tool()
async def run_flow_card_action(uri: str, action_id: str, args: dict | None = None) -> str:
    """Test run a specific flow action."""
    try:
        arguments: dict[str, Any] = {
            "uri": uri,
            "action_id": action_id
        }
        if args:
            arguments["args"] = args
            
        result = await flow_tools.handle_run_flow_card_action(arguments)
        return result[0].text if result else "Flow action test failed"
    except Exception as e:
        logger.error(f"Error in run_flow_card_action: {e}")
        return f"Error running flow action: {str(e)}"


# ================== INSIGHTS TOOLS ==================

@mcp.tool()
async def get_device_insights(device_id: str, capability: str, period: str = "7d") -> str:
    """History of a device capability over 1h, 6h, 1d, 7d, 30d or 1y (this year). On/off values give the latest 50 changes."""
    try:
        arguments = {
            "device_id": device_id, 
            "capability": capability, 
            "period": period
        }
        result = await insights_tools.device_data.handle_get_device_insights(arguments)
        return result[0].text if result else "No insights data found"
    except Exception as e:
        logger.error(f"Error in get_device_insights: {e}")
        return f"Error getting device insights: {str(e)}"


@mcp.tool()
async def get_energy_data(period: str = "7d", device_filter: list | None = None, group_by: str = "device", cache: str | None = None) -> str:
    """Get energy use: 1d (today), 7d (this week), 30d (this month), 1y (this year), one hour (YYYY-MM-DD-HH, last month only)
    or a year (YYYY). group_by: device (lists the biggest consumers) or total."""
    try:
        arguments: dict[str, Any] = {"period": period, "group_by": group_by}
        if device_filter:
            arguments["device_filter"] = device_filter
        if cache:
            arguments["cache"] = cache
        result = await insights_tools.energy.handle_get_energy_data(arguments)
        return result[0].text if result else "No energy data found"
    except Exception as e:
        logger.error(f"Error in get_energy_data: {e}")
        return f"Error getting energy data: {str(e)}"


@mcp.tool()
async def get_live_insights(metrics: list | None = None) -> str:
    """Real-time dashboard data for monitoring."""
    try:
        arguments = {}
        if metrics:
            arguments["metrics"] = metrics
        result = await insights_tools.live.handle_get_live_insights(arguments)
        return result[0].text if result else "No live data available"
    except Exception as e:
        logger.error(f"Error in get_live_insights: {e}")
        return f"Error getting live insights: {str(e)}"


# ================== LOGIC VARIABLE TOOLS ==================

@mcp.tool()
async def get_variables(type: str | None = None) -> str:
    """List Homey logic variables (id, name, type, value). Optional `type` filter: boolean, number or string.
    The id is what flows, schedule logic conditions and set_variable use."""
    return (await logic_tools.handle_get_variables({"type": type}))[0].text


@mcp.tool()
async def get_variable(variable_id: str) -> str:
    """Get one logic variable by id."""
    return (await logic_tools.handle_get_variable({"variable_id": variable_id}))[0].text


@mcp.tool()
async def create_variable(name: str, type: str, value: str | int | float | bool, dry_run: bool = True) -> str:
    """Create a logic variable. `type` is boolean, number or string and `value` must match it
    (true/false, a JSON number, or text). dry_run=true (default) only validates."""
    return (await logic_tools.handle_create_variable(
        {"name": name, "type": type, "value": value, "dry_run": dry_run}))[0].text


@mcp.tool()
async def set_variable(variable_id: str, value: str | int | float | bool) -> str:
    """Set a logic variable's value right away (like control_device). The value must match the
    variable's type. Flows and schedules that watch this variable will react to the change."""
    return (await logic_tools.handle_set_variable({"variable_id": variable_id, "value": value}))[0].text


@mcp.tool()
async def delete_variable(variable_id: str, confirm_name: str, force: bool = False) -> str:
    """Delete a logic variable. confirm_name must exactly match its name. Refused while a flow
    uses it, unless force=true: only after the user agreed to break those flows."""
    return (await logic_tools.handle_delete_variable(
        {"variable_id": variable_id, "confirm_name": confirm_name, "force": force}))[0].text


# ================== DASHBOARD TOOLS ==================

@mcp.tool()
async def get_dashboards(dashboard_id: str | None = None) -> str:
    """List Homey dashboards (name, id, size), or with `dashboard_id` one dashboard as full JSON
    (columns with widgets). Read the full JSON before update_dashboard."""
    return (await dashboard_tools.handle_get_dashboards({"dashboard_id": dashboard_id}))[0].text


@mcp.tool()
async def get_dashboard_widgets(widget: str | None = None, setting_id: str | None = None, query: str = "") -> str:
    """Find out which widgets can go on a Homey dashboard and what `data` they need.
    - no arguments: all widgets of installed apps, plus the built-in types already in use
    - widget = app widget id: its settings with allowed values, and a ready-to-edit widget with defaults
    - widget = built-in type (e.g. 'web_frame'): examples from existing dashboards, the only source there is
    - widget + setting_id: the options of an 'autocomplete' setting (`query` filters)"""
    return (await dashboard_tools.handle_get_dashboard_widgets(
        {"widget": widget, "setting_id": setting_id, "query": query}))[0].text


@mcp.tool()
async def update_dashboard(dashboard_id: str, changes: dict, dry_run: bool = True) -> str:
    """Update a Homey dashboard. `changes` holds `name` and/or `columns`. `columns` REPLACES everything on
    the dashboard: get_dashboards(dashboard_id) first, edit that list and send all of it back, with the
    existing ids. dry_run=true (default) only validates and lists added/removed widgets.

    columns = [{"id"?, "widgets": [{"id"?, "type", "title"?, "titleHidden"?, "data": {...}}]}]; leave `id`
    out for a new column or widget. Get the format of `type` and `data` from get_dashboard_widgets. Settings of
    new or changed app widgets are checked; the `data` of built-in widgets is checked by nobody, so copy an
    existing one. A real update first saves the old version to a local file."""
    return (await dashboard_tools.handle_update_dashboard(
        {"dashboard_id": dashboard_id, "changes": changes, "dry_run": dry_run}))[0].text


# ================== SCHEDULE TOOLS (BETA) ==================
# Registered in initialize_server() only when SCHEDULES_ENABLED; simulate_schedule also needs
# SCHEDULES_ALLOW_DEBUG_TIME because it moves the clock of every schedule in the house.

SCHEDULE_VS_FLOW = (
    "A Schedule KEEPS targets in a state between a start and an end on chosen weekdays; a Flow REACTS "
    "to an event. Use a Schedule for 'from X until Y keep Z', a Flow for 'when X happens, do Y'."
)


async def get_schedules() -> str:
    """List Homey Schedules (beta): name, enabled, target, and per event the days and start → end."""
    return (await schedule_tools.handle_get_schedules({}))[0].text


async def get_schedule(schedule_id: str) -> str:
    """Get one schedule as full JSON (targets, events with ids, conditions, states)."""
    return (await schedule_tools.handle_get_schedule({"schedule_id": schedule_id}))[0].text


async def get_schedule_targets(type: str | None = None, class_group: str | None = None, zone: str | None = None) -> str:
    """Find target URIs for a schedule: devices (homey:device:<id>) with their setable capabilities, and
    logic variables (homey:variable:<id>), plus shared default states already stored. Filters: type
    (device | variable), class_group (light | socket | fan | climate | windowcoverings), zone (name part)."""
    return (await schedule_tools.handle_get_schedule_targets(
        {"type": type, "class_group": class_group, "zone": zone}))[0].text


async def create_schedule(schedule: dict, dry_run: bool = True, enable: bool = False) -> str:
    """Create a Homey Schedule (beta). Validated against this Homey; dry_run=true (default) only validates.
    New schedules are created DISABLED; pass enable=true only after the user asked for it.

    A schedule acts only at its start, its end, or when a condition changes: manual actions and Flows can
    override it in between. Each device can belong to only one schedule.

    schedule = {"name", "target": {"type": "device", "classGroup"?: "light"|"socket"|"fan"|"climate"|
    "windowcoverings"} or {"type": "variable"}, "targetUris": [uris from get_schedule_targets], "events": [{
      "days": ["monday".."sunday"],
      "start" / "end": {"type": "time", "time": "HH:MM"} or {"type": "sunrise"|"sunset", "offset"?: minutes
        -120..120} (both may add "random": {"min", "max"} in minutes), or null (one of them, not both),
      "conditions"?: {"presence": [{"property": "present"|"asleep", "value": bool, "users": {"type": "all"}}],
        "logic": [{"variables": {"type": "selected", "variableIds": [id]}, "operator": "eq"|"neq"|"gt"|"gte"|
          "lt"|"lte"|"contains", "value": ...}],
        "zoneActivity": [{"zoneId", "active": bool, "keepFor"?: minutes}],
        "capabilities": [{"uri": "homey:device:<id>:<capability>", "operator": "gt"|"lt"|..., "value",
          "matchFor"?: minutes}]} or null,
      "state": {"<targetUri>": {"capabilities": {"onoff": true, "dim": 0.6}}} (variable: {"value": ...};
        {} = leave this target alone)}]}

    Example: {"name": "Living room evening", "target": {"type": "device", "classGroup": "light"},
    "targetUris": ["homey:device:<id>"], "events": [{"days": ["monday", "tuesday", "wednesday",
    "thursday", "friday"], "start": {"type": "sunset", "random": {"min": 0, "max": 10}},
    "end": {"type": "time", "time": "23:00"}, "conditions": null,
    "state": {"homey:device:<id>": {"capabilities": {"onoff": true, "dim": 0.6}}}}]}
    """
    return (await schedule_tools.handle_create_schedule(
        {"schedule": schedule, "dry_run": dry_run, "enable": enable}))[0].text


async def update_schedule(schedule_id: str, changes: dict, dry_run: bool = True) -> str:
    """Update a schedule (beta): `changes` holds top-level fields (name, enabled, target, targetUris, events,
    folder). `events` REPLACES the whole list: get_schedule first, keep the event ids and every event you
    want to keep. The full result is validated; dry_run=true (default) only validates."""
    return (await schedule_tools.handle_update_schedule(
        {"schedule_id": schedule_id, "changes": changes, "dry_run": dry_run}))[0].text


async def set_schedule_enabled(schedule_id: str, enabled: bool) -> str:
    """Switch a schedule on or off right away. Only enable when the user asked for it."""
    return (await schedule_tools.handle_set_schedule_enabled(
        {"schedule_id": schedule_id, "enabled": enabled}))[0].text


async def delete_schedule(schedule_id: str, confirm_name: str) -> str:
    """Delete a schedule. confirm_name must exactly match its name. Deleting an active schedule can
    apply its end state and the targets' shared default state."""
    return (await schedule_tools.handle_delete_schedule(
        {"schedule_id": schedule_id, "confirm_name": confirm_name}))[0].text


async def set_schedule_target_default_state(target_uri: str, state: dict, dry_run: bool = True) -> str:
    """Set the default state of a schedule target: the state it falls back to outside its events.
    It is SHARED by ALL schedules on that target. State format as in create_schedule, e.g.
    {"capabilities": {"onoff": false}}. dry_run=true (default) only validates."""
    return (await schedule_tools.handle_set_schedule_target_default_state(
        {"target_uri": target_uri, "state": state, "dry_run": dry_run}))[0].text


async def unset_schedule_target_default_state(target_uri: str) -> str:
    """Remove the shared default state of a schedule target (affects all schedules on it)."""
    return (await schedule_tools.handle_unset_schedule_target_default_state({"target_uri": target_uri}))[0].text


async def simulate_schedule(schedule_id: str, at: str) -> str:
    """Test a schedule by moving the scheduler clock to `at` (ISO datetime, e.g. 2026-12-10T19:30:00+01:00),
    reading its targets and the scheduler log, then resetting the clock. WARNING: the clock is shared, so
    EVERY enabled schedule in the house acts as if it were `at`. Ask the user before each call."""
    return (await schedule_tools.handle_simulate_schedule({"schedule_id": schedule_id, "at": at}))[0].text


for _tool in (get_schedules, get_schedule, get_schedule_targets, create_schedule):
    _tool.__doc__ = f"{_tool.__doc__}\n\n{SCHEDULE_VS_FLOW}"


def register_schedule_tools(server: FastMCP, config) -> int:
    """Add the schedule tools allowed by the feature flags; returns how many."""
    if not config.schedules_enabled:
        return 0
    tools = [get_schedules, get_schedule, get_schedule_targets, create_schedule, update_schedule,
             set_schedule_enabled, delete_schedule, set_schedule_target_default_state,
             unset_schedule_target_default_state]
    if config.schedules_allow_debug_time:
        tools.append(simulate_schedule)
    for tool in tools:
        server.add_tool(tool)
    return len(tools)


async def cleanup():
    """Cleanup resources."""
    global homey_client
    if homey_client:
        await homey_client.disconnect()
    logger.info("Homey MCP Server stopped")


async def main():
    """Main entry point."""
    try:
        logger.info("🚀 Starting Homey MCP Server main()")
        await initialize_server()
        logger.info("✅ Server initialized, starting stdio...")

        # Use stdio async to avoid event loop conflicts
        await mcp.run_stdio_async()

    except Exception as e:
        logger.error(f"❌ Error in main(): {e}")
        import traceback
        logger.error(traceback.format_exc())
        raise
    finally:
        await cleanup()


def get_server():
    """Get server instance."""
    return mcp
