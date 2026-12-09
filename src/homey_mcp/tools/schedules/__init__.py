import json
from typing import Any, Awaitable, Callable, Dict, List

from mcp.types import TextContent

from ...client import HomeyAPIClient
from ...client.schedules import CLASS_GROUPS, device_class, setable_capabilities


def _text(text: str) -> List[TextContent]:
    return [TextContent(type="text", text=text)]


def _json(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)


def _point(point: Any) -> str:
    if not isinstance(point, dict):
        return "—"
    text = str(point.get("time") if point.get("type") == "time" else point.get("type"))
    if point.get("offset"):
        text += f"{point['offset']:+}m"
    rnd = point.get("random")
    if isinstance(rnd, dict):
        text += f" (random {rnd.get('min')}..{rnd.get('max')}m)"
    return text


def _warnings(result: Dict[str, Any]) -> str:
    warnings = result.get("warnings") or []
    return "\n\n⚠️ Warnings:\n- " + "\n- ".join(warnings) if warnings else ""


DRY_RUN = "🧪 Dry run OK, nothing sent to Homey. Call again with dry_run=false to apply.\n\n"


class ScheduleTools:
    def __init__(self, homey_client: HomeyAPIClient):
        self.homey_client = homey_client
        self.schedules = homey_client.schedules

    async def _run(self, action: str, work: Callable[[], Awaitable[str]]) -> List[TextContent]:
        """Every schedule tool answers with the reason when this Homey has no (reachable) Schedules."""
        try:
            available, reason = await self.schedules.is_available()
            if not available:
                return _text(f"❌ {reason}")
            return _text(await work())
        except Exception as e:
            return _text(f"❌ Error {action}: {e}")

    async def handle_get_schedules(self, arguments: Dict[str, Any]) -> List[TextContent]:
        async def work() -> str:
            schedules = sorted(
                (await self.schedules.get_schedules()).values(), key=lambda s: str(s.get("name"))
            )
            lines = [f"📅 {len(schedules)} schedules"]
            for s in schedules:
                target = s.get("target") or {}
                kind = "/".join(str(v) for v in (target.get("type"), target.get("classGroup")) if v)
                lines.append(
                    f"- {s.get('name')} [{'enabled' if s.get('enabled') else 'disabled'}] target: {kind}, "
                    f"{len(s.get('targetUris') or [])} targets  [id: {s.get('id')}]"
                )
                for e in s.get("events") or []:
                    days = ",".join(d[:3] for d in e.get("days") or [])
                    extra = " +conditions" if e.get("conditions") else ""
                    lines.append(
                        f"    {days}  {_point(e.get('start'))} → {_point(e.get('end'))}{extra}"
                    )
            return "\n".join(lines)

        return await self._run("getting schedules", work)

    async def handle_get_schedule(self, arguments: Dict[str, Any]) -> List[TextContent]:
        async def work() -> str:
            return _json(await self.schedules.get_schedule(arguments["schedule_id"]))

        return await self._run("getting schedule", work)

    async def handle_get_schedule_targets(self, arguments: Dict[str, Any]) -> List[TextContent]:
        async def work() -> str:
            wanted_type, group = arguments.get("type"), arguments.get("class_group")
            zone_filter = (arguments.get("zone") or "").lower()
            if group and group not in CLASS_GROUPS:
                return f"❌ class_group must be one of {', '.join(CLASS_GROUPS)}"
            zones = await self.homey_client.get_zones()
            lines = [
                "🎯 Schedule targets: put the uri in targetUris and use it as key in each event's state."
            ]
            if wanted_type in (None, "", "device"):
                lines.append("Devices (setable capabilities):")
                for device_id, d in sorted(
                    (await self.homey_client.get_devices()).items(),
                    key=lambda i: str(i[1].get("name")),
                ):
                    zone = str(
                        (zones.get(d.get("zone")) or {}).get("name") or d.get("zoneName") or ""
                    )
                    caps = setable_capabilities(d)
                    if (
                        not caps
                        or (group and device_class(d) not in CLASS_GROUPS[group])
                        or zone_filter not in zone.lower()
                    ):
                        continue
                    lines.append(
                        f"- homey:device:{device_id}  {d.get('name')}  [{device_class(d)}, {zone}]  {', '.join(caps)}"
                    )
            if wanted_type in (None, "", "variable") and not group and not zone_filter:
                lines.append("Variables:")
                for v in sorted(
                    (await self.homey_client.logic.get_variables()).values(),
                    key=lambda v: str(v.get("name")),
                ):
                    lines.append(
                        f"- homey:variable:{v.get('id')}  {v.get('name')} ({v.get('type')})"
                    )
            # Homey stores a target record for every device in a schedule, mostly with defaultState null
            stored = {
                k: t
                for k, t in (await self.schedules.get_schedule_targets()).items()
                if t.get("defaultState")
            }
            if stored:
                lines.append(
                    "Shared default states already stored (apply to every schedule on that target):"
                )
                lines += [
                    f"- {t.get('targetUri')}: {json.dumps(t.get('defaultState'), ensure_ascii=False)}"
                    for t in stored.values()
                ]
            return "\n".join(lines)

        return await self._run("getting schedule targets", work)

    async def handle_create_schedule(self, arguments: Dict[str, Any]) -> List[TextContent]:
        async def work() -> str:
            schedule = arguments.get("schedule")
            if not isinstance(schedule, dict):
                return "❌ schedule must be an object"
            result = await self.schedules.create_schedule(
                schedule,
                dry_run=arguments.get("dry_run", True),
                enable=arguments.get("enable", False),
            )
            if result["dry_run"]:
                return DRY_RUN + _json(result["payload"]) + _warnings(result)
            s = result["schedule"] or {}
            return (
                f"✅ Schedule '{s.get('name')}' created (id: {s.get('id')}, enabled: {s.get('enabled')}). "
                "Ask the user before enabling it." + _warnings(result)
            )

        return await self._run("creating schedule", work)

    async def handle_update_schedule(self, arguments: Dict[str, Any]) -> List[TextContent]:
        async def work() -> str:
            changes = arguments.get("changes")
            if not isinstance(changes, dict):
                return "❌ changes must be an object"
            result = await self.schedules.update_schedule(
                arguments["schedule_id"], changes, dry_run=arguments.get("dry_run", True)
            )
            if result["dry_run"]:
                return DRY_RUN + "Changes sent:\n" + _json(result["payload"]) + _warnings(result)
            s = result["schedule"] or {}
            return (
                f"✅ Schedule '{s.get('name')}' updated (enabled: {s.get('enabled')})"
                + _warnings(result)
            )

        return await self._run("updating schedule", work)

    async def handle_set_schedule_enabled(self, arguments: Dict[str, Any]) -> List[TextContent]:
        async def work() -> str:
            enabled = bool(arguments.get("enabled"))
            # switching off must always work, even for a schedule this server would call invalid
            result = await self.schedules.update_schedule(
                arguments["schedule_id"], {"enabled": enabled}, validate=enabled
            )
            s = result["schedule"] or {}
            return (
                f"✅ Schedule '{s.get('name')}' is now {'enabled' if s.get('enabled') else 'disabled'}"
                + _warnings(result)
            )

        return await self._run("switching schedule", work)

    async def handle_delete_schedule(self, arguments: Dict[str, Any]) -> List[TextContent]:
        async def work() -> str:
            schedule = await self.schedules.get_schedule(arguments["schedule_id"])
            if schedule.get("name") != arguments.get("confirm_name"):
                return f"❌ Not deleted: confirm_name must be exactly '{schedule.get('name')}'"
            await self.schedules.delete_schedule(arguments["schedule_id"])
            return f"✅ Schedule '{schedule.get('name')}' deleted"

        return await self._run("deleting schedule", work)

    async def handle_set_schedule_target_default_state(
        self, arguments: Dict[str, Any]
    ) -> List[TextContent]:
        async def work() -> str:
            state = arguments.get("state")
            if not isinstance(state, dict):
                return "❌ state must be an object"
            result = await self.schedules.set_target_default_state(
                arguments["target_uri"], state, dry_run=arguments.get("dry_run", True)
            )
            if result["dry_run"]:
                return DRY_RUN + _json(result["payload"]) + _warnings(result)
            return (
                f"✅ Default state for {arguments['target_uri']} set (shared by every schedule on it)"
                + _warnings(result)
            )

        return await self._run("setting default state", work)

    async def handle_unset_schedule_target_default_state(
        self, arguments: Dict[str, Any]
    ) -> List[TextContent]:
        async def work() -> str:
            await self.schedules.unset_target_default_state(arguments["target_uri"])
            return f"✅ Default state for {arguments['target_uri']} removed"

        return await self._run("removing default state", work)

    async def handle_simulate_schedule(self, arguments: Dict[str, Any]) -> List[TextContent]:
        async def work() -> str:
            result = await self.schedules.simulate(arguments["schedule_id"], arguments["at"])
            note = (
                ""
                if result.get("enabled")
                else "\nNote: this schedule is disabled, so it did not act.\n"
            )
            return f"🕒 Scheduler clock was at {result['at']} (now reset).{note}\n" + _json(
                {"target_states": result["states"], "scheduler_log": result["log"]}
            )

        return await self._run("simulating schedule", work)
