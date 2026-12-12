import json
from typing import Any, Dict, List

from mcp.types import TextContent, Tool

from ...client import HomeyAPIClient
from ...client.dashboards import widgets_of


def _text(text: str) -> List[TextContent]:
    return [TextContent(type="text", text=text)]


def _widget_lines(label: str, widgets: List[Dict[str, Any]]) -> str:
    return "".join(f"\n{label}: {w.get('type')} {w.get('title') or ''}".rstrip() for w in widgets)


class DashboardTools:
    def __init__(self, homey_client: HomeyAPIClient):
        self.dashboards = homey_client.dashboards

    def get_tools(self) -> List[Tool]:
        """Return the dashboard tools (used for the tool count; descriptions live in server.py)."""
        return [
            Tool(
                name="get_dashboards",
                description="List dashboards, or get one as JSON",
                inputSchema={"type": "object", "properties": {"dashboard_id": {"type": "string"}}},
            ),
            Tool(
                name="update_dashboard",
                description="Update a dashboard",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "dashboard_id": {"type": "string"},
                        "changes": {"type": "object"},
                        "dry_run": {"type": "boolean", "default": True},
                    },
                    "required": ["dashboard_id", "changes"],
                },
            ),
        ]

    async def handle_get_dashboards(self, arguments: Dict[str, Any]) -> List[TextContent]:
        try:
            dashboards = await self.dashboards.get_dashboards()
            wanted = arguments.get("dashboard_id")
            if wanted:
                if wanted not in dashboards:
                    raise ValueError(f"Dashboard {wanted} not found")
                return _text(json.dumps(dashboards[wanted], indent=2, ensure_ascii=False))
            lines = [
                f"- {d.get('name')}: {len(d.get('columns') or [])} columns, "
                f"{len(widgets_of(d))} widgets  [id: {d.get('id')}]"
                for d in sorted(dashboards.values(), key=lambda d: str(d.get("name")))
            ]
            return _text(f"📋 {len(lines)} dashboards\n" + "\n".join(lines))
        except Exception as e:
            return _text(f"❌ Error getting dashboards: {e}")

    async def handle_update_dashboard(self, arguments: Dict[str, Any]) -> List[TextContent]:
        try:
            result = await self.dashboards.update_dashboard(
                arguments["dashboard_id"],
                arguments["changes"],
                dry_run=arguments.get("dry_run", True),
            )
            diff = _widget_lines("➕ added", result["added"])
            diff += _widget_lines("➖ removed", result["removed"])
            if result["unknown_types"]:
                diff += (
                    "\n⚠️ No existing dashboard uses these widget types, and Homey does not check "
                    f"them: {', '.join(result['unknown_types'])}"
                )
            if result["dry_run"]:
                return _text(
                    "🧪 Dry run OK, nothing sent to Homey. Call again with dry_run=false to apply."
                    f"{diff}\n\n{json.dumps(result['payload'], indent=2, ensure_ascii=False)}"
                )
            return _text(
                f"✅ Dashboard '{result['dashboard'].get('name')}' updated{diff}\n"
                f"Previous version: {result['backup']}"
            )
        except Exception as e:
            return _text(f"❌ Error updating dashboard: {e}")
