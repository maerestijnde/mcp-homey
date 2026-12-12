import json
from typing import Any, Dict, List

from mcp.types import TextContent, Tool

from ...client import HomeyAPIClient
from ...client.dashboards import APP_WIDGET_TYPE, widgets_of

MAX_OPTIONS = 25  # one DataVista setting offers hundreds
MAX_EXAMPLES = 3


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
                name="get_dashboard_widgets",
                description="List or describe dashboard widgets",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "widget": {"type": "string"},
                        "setting_id": {"type": "string"},
                        "query": {"type": "string"},
                    },
                },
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

    async def handle_get_dashboard_widgets(self, arguments: Dict[str, Any]) -> List[TextContent]:
        try:
            widget, setting_id = arguments.get("widget"), arguments.get("setting_id")
            if setting_id:
                if not widget:
                    raise ValueError("setting_id needs widget: the id of the app widget")
                return await self._options(widget, setting_id, arguments.get("query") or "")
            app_widgets = await self.dashboards.get_app_widgets()
            if widget in app_widgets:
                return _text(self._describe(app_widgets[widget]))
            examples: Dict[str, List[Dict[str, Any]]] = {}
            for dashboard in (await self.dashboards.get_dashboards()).values():
                for w in widgets_of(dashboard):
                    if w.get("type") != APP_WIDGET_TYPE:
                        examples.setdefault(str(w.get("type")), []).append(w)
            if widget:
                if widget not in examples:
                    raise ValueError(
                        f"{widget!r} is no app widget and no dashboard uses it. Homey does not "
                        "describe built-in widgets: let the user add one in the Homey app first."
                    )
                return _text(
                    f"Built-in widget '{widget}'. Homey does not describe its data; examples from "
                    "existing dashboards:\n\n"
                    + json.dumps(examples[widget][:MAX_EXAMPLES], indent=2, ensure_ascii=False)
                )
            apps = [
                f"- {w.get('ownerName')}: {w.get('name')}  [{w.get('id')}]"
                for w in sorted(app_widgets.values(), key=lambda w: str(w.get("id")))
            ]
            builtin = [f"- {t} ({len(found)}x)" for t, found in sorted(examples.items())]
            return _text(
                f"🧩 {len(apps)} app widgets\n"
                + "\n".join(apps)
                + f"\n\n🏠 {len(builtin)} built-in types in use (Homey has more, but lists them "
                "nowhere)\n" + "\n".join(builtin)
            )
        except Exception as e:
            return _text(f"❌ Error getting dashboard widgets: {e}")

    def _describe(self, spec: Dict[str, Any]) -> str:
        settings = spec.get("settings") or []
        data: Dict[str, Any] = {
            "appWidgetId": spec["id"],
            "settings": {s["id"]: s.get("value") for s in settings},
        }
        if spec.get("devices"):
            data["deviceIds"] = ["<device id>"]
        described = [{k: v for k, v in s.items() if v is not None} for s in settings]
        return (
            f"{spec.get('ownerName')}: {spec.get('name')}\n\nWidget with the default settings:\n"
            + json.dumps({"type": APP_WIDGET_TYPE, "data": data}, indent=2, ensure_ascii=False)
            + f"\n\nDevices: {json.dumps(spec.get('devices'))}\nSettings:\n"
            + "\n".join(json.dumps(s, ensure_ascii=False) for s in described)
        )

    async def _options(self, widget_id: str, setting_id: str, query: str) -> List[TextContent]:
        options = await self.dashboards.get_app_widget_options(widget_id, setting_id, query)
        shown = [json.dumps(o, ensure_ascii=False) for o in options[:MAX_OPTIONS]]
        more = len(options) - len(shown)
        return _text(
            f"{len(options)} options for '{setting_id}'; use one whole object as the value\n"
            + "\n".join(shown)
            + (f"\n… {more} more, narrow it down with query" if more else "")
        )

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
