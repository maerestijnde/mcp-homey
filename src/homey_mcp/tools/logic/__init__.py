import json
from typing import Any, Dict, List

from mcp.types import TextContent, Tool

from ...client import HomeyAPIClient


def _text(text: str) -> List[TextContent]:
    return [TextContent(type="text", text=text)]


class LogicTools:
    def __init__(self, homey_client: HomeyAPIClient):
        self.homey_client = homey_client
        self.logic = homey_client.logic

    def get_tools(self) -> List[Tool]:
        """Return the logic variable tools (used for the tool count; descriptions live in server.py)."""
        any_value = {"type": ["string", "number", "boolean"]}
        return [
            Tool(
                name="get_variables",
                description="List logic variables",
                inputSchema={"type": "object", "properties": {"type": {"type": "string"}}},
            ),
            Tool(
                name="get_variable",
                description="Get one logic variable",
                inputSchema={
                    "type": "object",
                    "properties": {"variable_id": {"type": "string"}},
                    "required": ["variable_id"],
                },
            ),
            Tool(
                name="create_variable",
                description="Create a logic variable",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "type": {"type": "string"},
                        "value": any_value,
                        "dry_run": {"type": "boolean", "default": True},
                    },
                    "required": ["name", "type", "value"],
                },
            ),
            Tool(
                name="set_variable",
                description="Set a logic variable's value",
                inputSchema={
                    "type": "object",
                    "properties": {"variable_id": {"type": "string"}, "value": any_value},
                    "required": ["variable_id", "value"],
                },
            ),
            Tool(
                name="delete_variable",
                description="Delete a logic variable",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "variable_id": {"type": "string"},
                        "confirm_name": {"type": "string"},
                        "force": {"type": "boolean", "default": False},
                    },
                    "required": ["variable_id", "confirm_name"],
                },
            ),
        ]

    async def handle_get_variables(self, arguments: Dict[str, Any]) -> List[TextContent]:
        try:
            wanted = arguments.get("type")
            variables = sorted(
                (await self.logic.get_variables()).values(), key=lambda v: str(v.get("name"))
            )
            lines = [
                f"- {v.get('name')} ({v.get('type')}) = {json.dumps(v.get('value'), ensure_ascii=False)}  [id: {v.get('id')}]"
                for v in variables
                if not wanted or v.get("type") == wanted
            ]
            return _text(f"🔣 {len(lines)} logic variables\n" + "\n".join(lines))
        except Exception as e:
            return _text(f"❌ Error getting variables: {e}")

    async def handle_get_variable(self, arguments: Dict[str, Any]) -> List[TextContent]:
        try:
            variable = await self.logic.get_variable(arguments["variable_id"])
            return _text(json.dumps(variable, indent=2, ensure_ascii=False))
        except Exception as e:
            return _text(f"❌ Error getting variable: {e}")

    async def handle_create_variable(self, arguments: Dict[str, Any]) -> List[TextContent]:
        try:
            result = await self.logic.create_variable(
                arguments["name"],
                arguments["type"],
                arguments.get("value"),
                dry_run=arguments.get("dry_run", True),
            )
            if result.get("dry_run"):
                return _text(
                    "🧪 Dry run OK, nothing sent to Homey. Call again with dry_run=false to apply.\n\n"
                    + json.dumps(result["payload"], indent=2, ensure_ascii=False)
                )
            return _text(
                f"✅ Variable '{result.get('name')}' created (id: {result.get('id')}, "
                f"type: {result.get('type')}, value: {json.dumps(result.get('value'))})"
            )
        except Exception as e:
            return _text(f"❌ Error creating variable: {e}")

    async def handle_set_variable(self, arguments: Dict[str, Any]) -> List[TextContent]:
        try:
            variable_id = arguments["variable_id"]
            await self.logic.update_variable(variable_id, {"value": arguments.get("value")})
            # read back: the PUT response shape is not guaranteed
            variable = await self.logic.get_variable(variable_id)
            return _text(
                f"✅ Variable '{variable.get('name')}' = {json.dumps(variable.get('value'))}"
            )
        except Exception as e:
            return _text(f"❌ Error setting variable: {e}")

    async def find_variable_usage(self, variable_id: str) -> List[str]:
        """Names of flows and schedules that mention the variable id anywhere (card args, droptokens,
        schedule conditions and targets)."""
        where = []
        sources = [
            ("advanced flow", self.homey_client.get_advanced_flows),
            ("flow", self.homey_client.get_flows),
        ]
        # a Homey without Schedules (old firmware) has no schedules to check
        if (await self.homey_client.schedules.is_available())[0]:
            sources.append(("schedule", self.homey_client.schedules.get_schedules))
        for kind, fetch in sources:
            for item in (await fetch()).values():
                if variable_id in json.dumps(item):
                    where.append(f"{kind} '{item.get('name')}'")
        return where

    async def handle_delete_variable(self, arguments: Dict[str, Any]) -> List[TextContent]:
        try:
            variable_id = arguments["variable_id"]
            variable = await self.logic.get_variable(variable_id)
            if variable.get("name") != arguments.get("confirm_name"):
                return _text(
                    f"❌ Not deleted: confirm_name must be exactly '{variable.get('name')}'"
                )
            used_in = await self.find_variable_usage(variable_id)
            if used_in and not arguments.get("force"):
                return _text(
                    f"❌ Not deleted: '{variable.get('name')}' is used in "
                    + ", ".join(used_in)
                    + ". Deleting it breaks those. Ask the user, then call again with force=true."
                )
            await self.logic.delete_variable(variable_id)
            note = f" (was used in {', '.join(used_in)})" if used_in else ""
            return _text(f"✅ Variable '{variable.get('name')}' deleted{note}")
        except Exception as e:
            return _text(f"❌ Error deleting variable: {e}")
