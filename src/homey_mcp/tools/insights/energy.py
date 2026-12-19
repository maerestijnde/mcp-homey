import re
from datetime import datetime
from typing import Any, Dict, List

from mcp.types import TextContent, Tool

from ...client import HomeyAPIClient

TOP_DEVICES = 5


def format_report(report: Dict[str, Any], currency: str) -> List[str]:
    """Totals of one Homey energy report; values Homey has no data for (null) are left out."""
    elec = report.get("electricity") or {}
    lines = []

    def add(label: str, value: float | None, unit: str, price: float | None = None, digits: int = 1) -> None:
        if value is not None:
            cost = f" - {currency}{price:.2f}" if price is not None else ""
            lines.append(f"• {label}: {value:,.{digits}f} {unit}{cost}")

    add("From the grid", elec.get("importedPeriod"), "kWh", elec.get("importedPrice"))
    add("To the grid", elec.get("exportedPeriod"), "kWh", elec.get("exportedPrice"))
    add("Solar", elec.get("generatedPeriod"), "kWh")
    add("Battery charged", elec.get("batteryChargedPeriod"), "kWh")
    add("Battery discharged", elec.get("batteryDischargedPeriod"), "kWh")
    add("Used by measured devices", elec.get("consumedPeriod"), "kWh")
    for label in ("Gas", "Water"):
        part = report.get(label.lower()) or {}
        add(label, part.get("importedPeriod"), "m³", part.get("importedPrice"), digits=3)
    return lines or ["• No data"]


class EnergyInsightsTools:
    def __init__(self, homey_client: HomeyAPIClient):
        self.homey_client = homey_client

    def get_tools(self) -> List[Tool]:
        """Return energy insights tools."""
        return [
            Tool(
                name="get_energy_data",
                description="Get energy use: 1d (today), 7d (this week), 30d (this month), 1y (this year), one hour (YYYY-MM-DD-HH, last month only) or a year (YYYY).",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "period": {
                            "type": "string",
                            "default": "7d",
                            "description": "1d, 7d, 30d, 1y, a specific hour (2024-01-15-14) or a specific year (2024)"
                        },
                        "device_filter": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Optional: only list these device IDs"
                        },
                        "group_by": {
                            "type": "string",
                            "enum": ["device", "total"],
                            "default": "device",
                            "description": "device lists the biggest consumers, total gives totals only"
                        },
                        "cache": {
                            "type": "string",
                            "description": "Cache control parameter (optional)"
                        }
                    }
                }
            )
        ]

    async def handle_get_energy_data(self, arguments: Dict[str, Any]) -> List[TextContent]:
        """Handler for get_energy_data tool."""
        try:
            period = arguments.get("period", "7d")
            cache = arguments.get("cache")
            only = arguments.get("device_filter")
            per_device = arguments.get("group_by", "device") == "device"
            now = datetime.now()
            client = self.homey_client

            if period == "1d":
                title, report = "Today", await client.get_energy_report_day(now.strftime("%Y-%m-%d"), cache)
            elif period == "7d":
                title, report = "This week", await client.get_energy_report_week(now.strftime("%G-W%V"), cache)
            elif period == "30d":
                title, report = "This month", await client.get_energy_report_month(now.strftime("%Y-%m"), cache)
            elif period == "1y":
                title, report = "This year", await client.get_energy_report_year(str(now.year), cache)
            elif re.fullmatch(r"\d{4}", period):
                title, report = period, await client.get_energy_report_year(period, cache)
            elif re.fullmatch(r"\d{4}-\d{2}-\d{2}-\d{2}", period):
                title, report = period, await client.get_energy_report_hour(period, cache)
            else:
                return [TextContent(type="text", text=f"❌ Unknown period {period!r}: use 1d, 7d, 30d, 1y, YYYY-MM-DD-HH or YYYY")]

            code = await client.get_energy_currency()
            currency = "€" if code == "EUR" else f"{code} "
            lines = [f"🔋 **Energy - {title}**", "", *format_report(report, currency)]

            consumed = ((report.get("electricity") or {}).get("devices") or {}).get("consumed") or {}
            devices = [d for device_id, d in consumed.items() if d.get("period") and (not only or device_id in only)]
            if per_device and devices:
                devices.sort(key=lambda d: d["period"], reverse=True)
                lines += ["", "🔌 **Biggest consumers:**"]
                for d in devices if only else devices[:TOP_DEVICES]:
                    cost = f" - {currency}{d['price']:.2f}" if d.get("price") is not None else ""
                    lines.append(f"• {d.get('name', 'Unknown')}: {d['period']:,.1f} kWh{cost}")

            if period in ("1d", "7d", "30d", "1y"):
                lines += ["", *self._live_lines(await client.get_energy_live_report(), only, per_device)]
            return [TextContent(type="text", text="\n".join(lines))]

        except Exception as e:
            return [TextContent(type="text", text=f"❌ Error getting energy data: {str(e)}")]

    @staticmethod
    def _live_lines(live: Dict[str, Any], only: List[str] | None, per_device: bool) -> List[str]:
        lines = ["⚡ **Right now:**"]
        for label, key in (("Grid", "totalCumulative"), ("Solar", "totalGenerated"), ("Measured devices", "totalConsumed")):
            watts = (live.get(key) or {}).get("W")
            if watts is not None:
                lines.append(f"• {label}: {watts:.0f} W")
        if per_device:
            devices = [
                (item["values"]["W"], item.get("name", "Unknown"))
                for item in live.get("items", [])
                if item.get("type") == "device" and (item.get("values") or {}).get("W") and (not only or item.get("id") in only)
            ]
            lines += [f"  - {name}: {watts:.0f} W" for watts, name in sorted(devices, reverse=True)[:TOP_DEVICES]]
        return lines
