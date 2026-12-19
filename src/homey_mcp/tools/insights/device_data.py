from datetime import datetime
from typing import Any, Dict, List

from mcp.types import TextContent, Tool

from ...client import HomeyAPIClient

# our periods in Homey's own words; it has no "past 12 months"
PERIODS = {"1h": "lastHour", "6h": "last6Hours", "1d": "last24Hours", "7d": "last7Days", "30d": "last31Days", "1y": "thisYear"}


class DeviceInsightsTools:
    def __init__(self, homey_client: HomeyAPIClient):
        self.homey_client = homey_client

    def get_tools(self) -> List[Tool]:
        """Return device insights tools."""
        return [
            Tool(
                name="get_device_insights",
                description="Get historical data for device capability over a period",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "device_id": {
                            "type": "string",
                            "description": "The device ID"
                        },
                        "capability": {
                            "type": "string", 
                            "description": "Capability name (e.g. measure_temperature, dim, onoff, measure_power)"
                        },
                        "period": {
                            "type": "string",
                            "enum": ["1h", "6h", "1d", "7d", "30d", "1y"],
                            "default": "7d",
                            "description": "Time period (1y = this calendar year); on/off values always give the latest 50 changes"
                        }
                    },
                    "required": ["device_id", "capability"]
                }
            ),
        ]

    async def handle_get_device_insights(self, arguments: Dict[str, Any]) -> List[TextContent]:
        """Handler for get_device_insights tool."""
        try:
            device_id = arguments["device_id"]
            capability = arguments["capability"]
            period = arguments.get("period", "7d")
            if period not in PERIODS:
                return [TextContent(type="text", text=f"❌ Unknown period {period!r}: use {', '.join(PERIODS)}")]

            # First get the device to check if it exists and has the capability
            try:
                device = await self.homey_client.get_device(device_id)
            except ValueError as e:
                return [TextContent(type="text", text=f"❌ {str(e)}")]

            # Check if capability exists on device
            capabilities = device.get("capabilitiesObj", {})
            if capability not in capabilities:
                available_caps = list(capabilities.keys())
                return [TextContent(type="text", text=f"❌ Device {device['name']} doesn't have capability '{capability}'\nAvailable capabilities: {', '.join(available_caps)}")]

            # Get insights logs to find the correct log
            logs = await self.homey_client.get_insights_logs()

            # Find matching log for this device + capability
            log_key = f"{device_id}.{capability}"
            matching_log = logs.get(log_key)

            if not matching_log:
                return [TextContent(type="text", text=f"❌ No insights log found for {device['name']} - {capability}\nThis capability might not have insights logging enabled.")]

            entries = await self.homey_client.get_insights_log_entries(
                uri=matching_log["uri"], log_id=capability, resolution=PERIODS[period]
            )

            if not entries:
                # No historical data, show current value and log info
                current_value = capabilities[capability].get("value")
                last_value = matching_log.get("lastValue")
                units = matching_log.get("units", "")

                response_text = f"📊 **{device['name']} - {capability.replace('_', ' ').title()}**\n\n"
                response_text += f"📅 **Period:** {period}\n"
                response_text += "📈 **Status:** Insights logging enabled, no historical data available\n\n"

                response_text += "📍 **Current Values:**\n"
                if current_value is not None:
                    if isinstance(current_value, bool):
                        response_text += f"• Live value: {'On' if current_value else 'Off'}\n"
                    else:
                        response_text += f"• Live value: {current_value} {units}\n"

                if last_value is not None and last_value != current_value:
                    if isinstance(last_value, bool):
                        response_text += f"• Last logged: {'On' if last_value else 'Off'}\n"
                    else:
                        response_text += f"• Last logged: {last_value} {units}\n"

                response_text += "\n💡 **Note:** This device has insights logging enabled, but no historical entries are available for the requested period. This could mean:\n"
                response_text += "• Data retention period has expired\n"
                response_text += "• Logging was recently enabled\n"
                response_text += "• No data points were recorded in the selected timeframe\n"

                return [TextContent(type="text", text=response_text)]

            # Process historical data for display
            response_text = f"📊 **{device['name']} - {capability.replace('_', ' ').title()}**\n\n"
            response_text += f"📅 **Period:** {period}\n"
            response_text += f"📈 **Data Points:** {len(entries)}\n\n"

            # Calculate statistics
            units = matching_log.get("units") or ""
            decimals = matching_log.get("decimals")
            decimals = 1 if decimals is None else decimals
            values = [entry["v"] for entry in entries if entry["v"] is not None]
            if values:
                if isinstance(values[0], bool):
                    # Boolean capability statistics
                    true_count = sum(1 for v in values if v)
                    false_count = len(values) - true_count
                    true_percentage = (true_count / len(values)) * 100

                    response_text += "🔘 **State Analysis:**\n"
                    response_text += f"• On/True: {true_count} times ({true_percentage:.1f}%)\n"
                    response_text += f"• Off/False: {false_count} times ({100-true_percentage:.1f}%)\n"
                    response_text += f"• Current: {'On' if values[-1] else 'Off'}\n"

                elif isinstance(values[0], (int, float)):
                    # Numeric capability statistics
                    avg_val = sum(values) / len(values)
                    min_val = min(values)
                    max_val = max(values)
                    current_val = values[-1]

                    response_text += "📈 **Statistics:**\n"
                    response_text += f"• Average: {avg_val:.{decimals}f} {units}\n"
                    response_text += f"• Minimum: {min_val:.{decimals}f} {units}\n"
                    response_text += f"• Maximum: {max_val:.{decimals}f} {units}\n"
                    response_text += f"• Current: {current_val:.{decimals}f} {units}\n"

                # Add recent trend (last 5 entries)
                if len(entries) >= 5:
                    recent_entries = entries[-5:]
                    response_text += "\n📉 **Recent Values:**\n"
                    for entry in reversed(recent_entries):
                        timestamp = datetime.fromisoformat(entry["t"].replace("Z", "+00:00"))
                        time_str = timestamp.astimezone().strftime("%d/%m %H:%M")
                        if isinstance(entry["v"], bool):
                            value_str = "On" if entry["v"] else "Off"
                        elif isinstance(entry["v"], (int, float)):
                            value_str = f"{entry['v']:.{decimals}f} {units}"
                        else:
                            value_str = str(entry["v"])
                        response_text += f"• {time_str}: {value_str}\n"

            return [TextContent(type="text", text=response_text)]

        except Exception as e:
            return [TextContent(type="text", text=f"❌ Error getting device insights: {str(e)}")]