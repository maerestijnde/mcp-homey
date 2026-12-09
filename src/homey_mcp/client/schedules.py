"""Homey Schedules (/api/manager/schedules): BETA API, only in homey-api@4.0.0-beta.2 private typings.

A Schedule keeps targets (devices, variables, ...) in a state between a start and an end on chosen
weekdays. It acts only at start, at end or when a condition changes; manual actions and Flows can
override it in between. The data model may still change, so everything here parses defensively.

Units: offset, random.min/max, keepFor and matchFor are minutes (editor limits -120..120). Offset is
confirmed: the Homey app drew a sunset -15 schedule starting 15 minutes before sunset.
"""

import asyncio
import copy
import itertools
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote

from .logic import is_null_string, raise_for_homey_error, validate_variable_value

SCHEDULES_PATH = "/api/manager/schedules"
SCHEDULE_SCOPE = "homey.schedule"
USERS_PATH = "/api/manager/users/user"
AVAILABILITY_TTL = 300
NOT_AVAILABLE = (
    "Schedules are not available on this Homey: firmware older than 13.5.5 or Schedules not enabled"
)

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
TARGET_TYPES = ("device", "mood", "variable", "user", "homey", "any")
URI_KINDS = {"device": "device", "variable": "variable", "mood": "mood", "user": "user"}
# shortcut: Athom does not publish which device classes fall in a classGroup; mismatches only warn.
CLASS_GROUPS = {
    "light": {"light"},
    "socket": {"socket"},
    "fan": {"fan"},
    "climate": {"thermostat", "heater", "radiator", "airconditioning", "heatpump", "boiler"},
    "windowcoverings": {"windowcoverings", "blinds", "curtain", "sunshade", "awning"},
}
WRITABLE_SCHEDULE_FIELDS = ("name", "folder", "enabled", "target", "targetUris", "events")
CONDITION_KINDS = ("zoneActivity", "presence", "logic", "capabilities")
NUMERIC_OPS = ("gt", "gte", "lt", "lte")
COMPARE_OPS = ("eq", "neq") + NUMERIC_OPS
LIST_OPS = ("in", "notIn")
MAX_MINUTES = 120
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
URI_RE = re.compile(r"^homey:([^:\s]+):([^:\s]+)$")
CAPABILITY_URI_RE = re.compile(r"^homey:device:([^:\s]+):([^:\s]+)$")


@dataclass
class ValidationResult:
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_minutes(value: Any, low: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= MAX_MINUTES


def split_uri(uri: Any) -> Optional[Tuple[str, str]]:
    """'homey:device:abc' -> ('device', 'abc'); None when it is not a target URI."""
    match = URI_RE.match(uri) if isinstance(uri, str) else None
    return (match.group(1), match.group(2)) if match else None


def device_class(device: Dict[str, Any]) -> str:
    return str(device.get("virtualClass") or device.get("class") or "")


def setable_capabilities(device: Dict[str, Any]) -> List[str]:
    caps = device.get("capabilitiesObj") or {}
    return sorted(
        c for c, info in caps.items() if isinstance(info, dict) and info.get("setable") is not False
    )


def _dicts(value: Any, where: str, r: ValidationResult) -> List[Dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list):
        r.errors.append(f"{where} must be a list")
        return []
    items = []
    for i, item in enumerate(value):
        if isinstance(item, dict):
            items.append(item)
        else:
            r.errors.append(f"{where}[{i}] must be an object")
    return items


def _check_capability_value(
    where: str, device: Dict[str, Any], cap: str, value: Any, r: ValidationResult, setting: bool
) -> None:
    caps = device.get("capabilitiesObj") or {}
    info = caps.get(cap)
    if not isinstance(info, dict):
        r.errors.append(
            f"{where}: device '{device.get('name')}' has no capability {cap!r} (has: {', '.join(sorted(caps))})"
        )
        return
    if setting and info.get("setable") is False:
        r.errors.append(f"{where}: capability {cap!r} of '{device.get('name')}' cannot be set")
    ctype = info.get("type")
    if ctype == "boolean" and not isinstance(value, bool):
        r.errors.append(f"{where}: {cap} needs true/false, got {value!r}")
    elif ctype == "number":
        if not _is_number(value):
            r.errors.append(f"{where}: {cap} needs a number, got {value!r}")
        elif (_is_number(info.get("min")) and value < info["min"]) or (
            _is_number(info.get("max")) and value > info["max"]
        ):
            r.errors.append(
                f"{where}: {cap} must be between {info.get('min')} and {info.get('max')}, got {value}"
            )
    elif ctype == "string" and not isinstance(value, str):
        r.errors.append(f"{where}: {cap} needs text, got {value!r}")
    elif ctype == "enum":
        allowed = [v.get("id") for v in info.get("values") or [] if isinstance(v, dict)]
        if allowed and value not in allowed:
            r.errors.append(f"{where}: {cap} must be one of {allowed}, got {value!r}")


def check_state(where: str, uri: str, state: Any, ctx: Dict[str, Any], r: ValidationResult) -> None:
    """Check one target's state; {} means 'leave this target alone'."""
    if not isinstance(state, dict):
        r.errors.append(f"{where} must be an object")
        return
    if not state:
        return
    kind, item_id = split_uri(uri) or ("", "")
    if kind == "device":
        device = (ctx.get("devices") or {}).get(item_id)
        if device is None:
            return  # reported on targetUris
        caps = state.get("capabilities")
        if not isinstance(caps, dict) or not caps:
            r.errors.append(f"{where}: a device state needs capabilities = {{capability: value}}")
            return
        for cap, value in caps.items():
            _check_capability_value(
                f"{where}.capabilities.{cap}", device, cap, value, r, setting=True
            )
        options = state.get("capabilitiesOptions") or {}
        for cap, option in options.items() if isinstance(options, dict) else []:
            if cap not in caps:
                r.errors.append(
                    f"{where}.capabilitiesOptions.{cap}: capability is not in capabilities"
                )
            duration = option.get("duration") if isinstance(option, dict) else None
            if duration is not None and not (
                isinstance(duration, dict)
                and _is_number(duration.get("number"))
                and duration["number"] >= 0
            ):
                r.errors.append(
                    f"{where}.capabilitiesOptions.{cap}.duration needs {{number >= 0, multiplier?: seconds per unit}}"
                )
    elif kind == "variable":
        variable = (ctx.get("variables") or {}).get(item_id)
        if variable is None:
            return
        if "value" not in state:
            r.errors.append(f"{where}: a variable state needs {{value}}")
        else:
            r.errors += [
                f"{where}: {e}"
                for e in validate_variable_value(variable.get("type"), state["value"])
            ]


def _check_time_point(where: str, point: Any, r: ValidationResult) -> None:
    if point is None:
        return
    if not isinstance(point, dict):
        r.errors.append(f"{where} must be an object or null")
        return
    ptype = point.get("type")
    if ptype == "time":
        if not isinstance(point.get("time"), str) or not TIME_RE.match(point["time"]):
            r.errors.append(f"{where}.time must be 'HH:MM' (24h), got {point.get('time')!r}")
        if "offset" in point:
            r.errors.append(f"{where}: offset only exists for sunrise/sunset")
    elif ptype in ("sunrise", "sunset"):
        if "offset" in point and not (
            isinstance(point["offset"], int)
            and not isinstance(point["offset"], bool)
            and abs(point["offset"]) <= MAX_MINUTES
        ):
            r.errors.append(
                f"{where}.offset must be whole minutes between -{MAX_MINUTES} and {MAX_MINUTES}"
            )
    else:
        r.errors.append(f"{where}.type must be time, sunrise or sunset, got {ptype!r}")
        return
    rnd = point.get("random")
    if rnd is None:
        return
    if not (isinstance(rnd, dict) and _is_number(rnd.get("min")) and _is_number(rnd.get("max"))):
        r.errors.append(f"{where}.random needs {{min, max}} in minutes")
    elif rnd["min"] > rnd["max"]:
        r.errors.append(f"{where}.random.min must be <= random.max")
    elif max(abs(rnd["min"]), abs(rnd["max"])) > MAX_MINUTES:
        r.errors.append(f"{where}.random must stay within -{MAX_MINUTES}..{MAX_MINUTES} minutes")


def _check_match(where: str, condition: Dict[str, Any], r: ValidationResult) -> None:
    if condition.get("match") not in (None, "all", "any"):
        r.errors.append(f"{where}.match must be 'all' or 'any'")


def _check_conditions(
    where: str, conditions: Any, ctx: Dict[str, Any], r: ValidationResult
) -> None:
    if conditions is None:
        return
    if not isinstance(conditions, dict):
        r.errors.append(f"{where} must be an object or null")
        return
    unknown = sorted(set(conditions) - set(CONDITION_KINDS))
    if unknown:
        r.errors.append(
            f"{where}: unknown condition kinds {unknown} (allowed: {', '.join(CONDITION_KINDS)})"
        )

    for i, c in enumerate(_dicts(conditions.get("zoneActivity"), f"{where}.zoneActivity", r)):
        w = f"{where}.zoneActivity[{i}]"
        if c.get("zoneId") not in (ctx.get("zones") or {}):
            r.errors.append(f"{w}: unknown zoneId {c.get('zoneId')!r}")
        if not isinstance(c.get("active"), bool):
            r.errors.append(f"{w}.active must be true or false")
        if "keepFor" in c and not _is_minutes(c["keepFor"], 0):
            r.errors.append(f"{w}.keepFor must be whole minutes 0..{MAX_MINUTES}")

    for i, c in enumerate(_dicts(conditions.get("presence"), f"{where}.presence", r)):
        w = f"{where}.presence[{i}]"
        if c.get("property") not in ("present", "asleep"):
            r.errors.append(f"{w}.property must be 'present' or 'asleep'")
        if not isinstance(c.get("value"), bool):
            r.errors.append(f"{w}.value must be true or false")
        users = c.get("users")
        if not isinstance(users, dict) or users.get("type") not in ("all", "selected"):
            r.errors.append(
                f"{w}.users must be {{type: 'all'}} or {{type: 'selected', userIds: [...]}}"
            )
        elif users["type"] == "selected":
            ids = users.get("userIds")
            if not isinstance(ids, list) or not ids:
                r.errors.append(f"{w}.users.userIds must be a non-empty list")
            else:
                r.errors += [
                    f"{w}: unknown userId {u!r}" for u in ids if u not in (ctx.get("users") or {})
                ]
        _check_match(w, c, r)

    for i, c in enumerate(_dicts(conditions.get("logic"), f"{where}.logic", r)):
        w = f"{where}.logic[{i}]"
        variables = c.get("variables")
        ids = (
            variables.get("variableIds")
            if isinstance(variables, dict) and variables.get("type") == "selected"
            else None
        )
        if not isinstance(ids, list) or not ids:
            r.errors.append(f"{w}.variables must be {{type: 'selected', variableIds: [...]}}")
            ids = []
        op, value = c.get("operator", "eq"), c.get("value")
        if op not in COMPARE_OPS + ("contains",):
            r.errors.append(f"{w}.operator must be one of {', '.join(COMPARE_OPS + ('contains',))}")
            continue
        for vid in ids:
            variable = (ctx.get("variables") or {}).get(vid)
            if variable is None:
                r.errors.append(f"{w}: unknown variableId {vid!r}")
                continue
            vtype = variable.get("type")
            if op in NUMERIC_OPS and (vtype != "number" or not _is_number(value)):
                r.errors.append(
                    f"{w}: {op} needs a number variable and a number value ('{variable.get('name')}' is {vtype})"
                )
            elif op == "contains" and (vtype != "string" or not isinstance(value, str)):
                r.errors.append(
                    f"{w}: contains needs a string variable and a text value ('{variable.get('name')}' is {vtype})"
                )
            elif op in ("eq", "neq"):
                r.errors += [
                    f"{w}: {e} ('{variable.get('name')}' is {vtype})"
                    for e in validate_variable_value(vtype, value)
                ]
        _check_match(w, c, r)

    for i, c in enumerate(_dicts(conditions.get("capabilities"), f"{where}.capabilities", r)):
        w = f"{where}.capabilities[{i}]"
        match = (
            CAPABILITY_URI_RE.match(c.get("uri") or "") if isinstance(c.get("uri"), str) else None
        )
        device = (ctx.get("devices") or {}).get(match.group(1)) if match else None
        if not match:
            r.errors.append(f"{w}.uri must be 'homey:device:<device id>:<capability>'")
        elif device is None:
            r.errors.append(f"{w}: unknown device {match.group(1)!r}")
        op = c.get("operator")
        if op in COMPARE_OPS:
            if "values" in c:
                r.errors.append(f"{w}: {op} uses value, not values")
            if op in NUMERIC_OPS and not _is_number(c.get("value")):
                r.errors.append(f"{w}: {op} needs a number value")
            elif device is not None and match:
                _check_capability_value(w, device, match.group(2), c.get("value"), r, setting=False)
        elif op in LIST_OPS:
            values = c.get("values")
            if "value" in c:
                r.errors.append(f"{w}: {op} uses values, not value")
            if (
                not isinstance(values, list)
                or not values
                or not (
                    all(isinstance(v, str) for v in values) or all(_is_number(v) for v in values)
                )
            ):
                r.errors.append(
                    f"{w}.values must be a non-empty list of only strings or only numbers"
                )
            elif (
                device is not None
                and match
                and match.group(2) not in (device.get("capabilitiesObj") or {})
            ):
                r.errors.append(
                    f"{w}: device '{device.get('name')}' has no capability {match.group(2)!r}"
                )
        else:
            r.errors.append(f"{w}.operator must be one of {', '.join(COMPARE_OPS + LIST_OPS)}")
        if c.get("matchFor") is not None and not _is_minutes(c["matchFor"], 0):
            r.errors.append(f"{w}.matchFor must be null or whole minutes 0..{MAX_MINUTES}")


def _minutes_of_day(point: Any) -> Optional[int]:
    if (
        isinstance(point, dict)
        and point.get("type") == "time"
        and TIME_RE.match(str(point.get("time")))
    ):
        hours, minutes = point["time"].split(":")
        return int(hours) * 60 + int(minutes)
    return None


def _intervals(event: Dict[str, Any]) -> List[Tuple[int, int]]:
    # shortcut: only fixed clock times; sunrise/sunset events and the day shift after midnight are ignored
    start, end = _minutes_of_day(event.get("start")), _minutes_of_day(event.get("end"))
    if start is None or end is None or start == end:
        return []
    return [(start, end)] if start < end else [(start, 1440), (0, end)]


def _conflicting(a: Any, b: Any) -> bool:
    if not (isinstance(a, dict) and isinstance(b, dict)):
        return False
    if isinstance(a.get("capabilities"), dict) and isinstance(b.get("capabilities"), dict):
        return any(
            a["capabilities"][c] != b["capabilities"][c]
            for c in set(a["capabilities"]) & set(b["capabilities"])
        )
    return "value" in a and "value" in b and a["value"] != b["value"]


def _check_overlaps(events: List[Dict[str, Any]], r: ValidationResult) -> None:
    """Overlapping events are allowed (Athom); opposite states in the overlap are usually a mistake."""
    for (i, a), (j, b) in itertools.combinations(enumerate(events), 2):
        days = sorted(
            set(a.get("days") or []) & set(b.get("days") or []),
            key=lambda d: DAYS.index(d) if d in DAYS else 9,
        )
        overlap = any(s1 < e2 and s2 < e1 for s1, e1 in _intervals(a) for s2, e2 in _intervals(b))
        if not days or not overlap:
            continue
        states_a, states_b = a.get("state") or {}, b.get("state") or {}
        for uri in sorted(set(states_a) & set(states_b)):
            if _conflicting(states_a[uri], states_b[uri]):
                r.warnings.append(
                    f"events[{i}] and events[{j}] overlap on {', '.join(days)} with a different state for {uri}"
                )


def validate_schedule(
    schedule: Any, ctx: Dict[str, Any], schedule_id: Optional[str] = None
) -> ValidationResult:
    """Every problem with a schedule, checked against the real Homey in ctx (devices, variables,
    zones, users, schedules). Pure: no I/O. Errors block writing; warnings go back to the model."""
    r = ValidationResult()
    if not isinstance(schedule, dict):
        r.errors.append("schedule must be an object")
        return r

    name = schedule.get("name")
    if not isinstance(name, str) or not name.strip() or is_null_string(name):
        r.errors.append("name must be a non-empty string")
    if "enabled" in schedule and not isinstance(schedule["enabled"], bool):
        r.errors.append("enabled must be true or false")

    target = schedule.get("target")
    ttype = target.get("type") if isinstance(target, dict) else None
    class_group = target.get("classGroup") if isinstance(target, dict) else None
    if ttype not in TARGET_TYPES:
        r.errors.append(f"target.type must be one of {', '.join(TARGET_TYPES)}, got {ttype!r}")
    if class_group is not None and (ttype != "device" or class_group not in CLASS_GROUPS):
        r.errors.append(
            f"target.classGroup is only for device targets and must be one of {', '.join(CLASS_GROUPS)}"
        )

    uris = schedule.get("targetUris")
    if not isinstance(uris, list) or not all(isinstance(u, str) for u in uris):
        r.errors.append(
            "targetUris must be a list of target URIs, e.g. ['homey:device:<device id>']"
        )
        uris = []
    if len(set(uris)) != len(uris):
        r.errors.append("targetUris contains duplicates")
    for uri in uris:
        parts = split_uri(uri)
        if not parts:
            r.errors.append(
                f"targetUri {uri!r} must look like homey:<kind>:<id>, e.g. homey:device:<device id>"
            )
            continue
        kind, item_id = parts
        expected = URI_KINDS.get(str(ttype))
        if expected and kind != expected:
            r.errors.append(f"targetUri {uri}: target.type {ttype!r} needs homey:{expected}:<id>")
        known = {"device": "devices", "variable": "variables", "user": "users"}.get(kind)
        if known and item_id not in (ctx.get(known) or {}):
            r.errors.append(f"targetUri {uri}: unknown {kind} {item_id!r}")
        elif kind == "device" and class_group in CLASS_GROUPS:
            device = ctx["devices"][item_id]
            if device_class(device) not in CLASS_GROUPS[class_group]:
                r.warnings.append(
                    f"targetUri {uri}: '{device.get('name')}' is a {device_class(device)}, maybe not in classGroup {class_group}"
                )
        elif not known:
            r.warnings.append(f"targetUri {uri}: {kind} targets are not verified by this server")
    for other_id, other in (ctx.get("schedules") or {}).items():
        if other_id == schedule_id or not isinstance(other, dict):
            continue
        for uri in sorted(set(uris) & set(other.get("targetUris") or [])):
            if uri.startswith("homey:device:"):
                r.errors.append(
                    f"{uri} is already in schedule '{other.get('name')}': a device can belong to only one schedule"
                )

    events = schedule.get("events")
    if not events:
        r.warnings.append("schedule has no events, so it does nothing")
    events = _dicts(events, "events", r)
    for i, event in enumerate(events):
        w = f"events[{i}]"
        days = event.get("days")
        if not isinstance(days, list) or not days:
            r.errors.append(f"{w}.days must be a non-empty list of weekdays (monday..sunday)")
        else:
            bad = [d for d in days if d not in DAYS]
            if bad:
                r.errors.append(f"{w}.days: invalid {bad}, use {', '.join(DAYS)}")
            if len({str(d) for d in days}) != len(days):
                r.errors.append(f"{w}.days contains duplicates")
        if event.get("start") is None and event.get("end") is None:
            r.errors.append(f"{w}: start and end cannot both be null")
        _check_time_point(f"{w}.start", event.get("start"), r)
        _check_time_point(f"{w}.end", event.get("end"), r)
        _check_conditions(f"{w}.conditions", event.get("conditions"), ctx, r)
        for key in ("state", "endState"):
            states = event.get(key)
            if key == "endState" and states is None:
                continue
            if not isinstance(states, dict):
                r.errors.append(f"{w}.{key} must be an object keyed by targetUri")
                continue
            if key == "state" and not states:
                r.warnings.append(f"{w}.state is empty, so this event changes nothing")
            if key == "endState" and states:
                r.warnings.append(
                    f"{w}.endState is set: the Homey app cannot show or edit an event end state"
                )
            for uri, state in states.items():
                if uri not in uris:
                    r.errors.append(f"{w}.{key}: {uri} is not in targetUris")
                else:
                    check_state(f"{w}.{key}[{uri}]", uri, state, ctx, r)
    _check_overlaps(events, r)
    return r


def _invalid(result: ValidationResult) -> ValueError:
    text = "Invalid schedule:\n- " + "\n- ".join(result.errors)
    if result.warnings:
        text += "\nWarnings:\n- " + "\n- ".join(result.warnings)
    return ValueError(text)


# Demo house (offline/demo mode); ids match the demo devices, zones and variables elsewhere.
DEMO_USERS: Dict[str, Dict[str, Any]] = {
    "user-demo": {"id": "user-demo", "name": "Demo User", "present": True, "asleep": False},
}
DEMO_SCHEDULES: Dict[str, Dict[str, Any]] = {
    "schedule-lights-evening": {
        "id": "schedule-lights-evening",
        "name": "Lichten avond",
        "enabled": True,
        "folder": None,
        "target": {"type": "device", "classGroup": "light"},
        "targetUris": ["homey:device:light1", "homey:device:light2"],
        "events": [
            {
                "id": "event-lights-evening",
                "days": [
                    "monday",
                    "tuesday",
                    "wednesday",
                    "thursday",
                    "friday",
                    "saturday",
                    "sunday",
                ],
                "start": {"type": "sunset", "offset": -15, "random": {"min": 0, "max": 10}},
                "end": {"type": "time", "time": "23:00"},
                "conditions": None,
                "state": {
                    "homey:device:light1": {"capabilities": {"onoff": True, "dim": 0.6}},
                    "homey:device:light2": {"capabilities": {"onoff": True, "dim": 0.4}},
                },
                "endState": None,
            }
        ],
    },
    "schedule-heating-weekdays": {
        "id": "schedule-heating-weekdays",
        "name": "Verwarming weekdagen",
        "enabled": False,
        "folder": None,
        "target": {"type": "device", "classGroup": "climate"},
        "targetUris": ["homey:device:thermostat1"],
        "events": [
            {
                "id": "event-heating-weekdays",
                "days": ["monday", "tuesday", "wednesday", "thursday", "friday"],
                "start": {"type": "time", "time": "06:30"},
                "end": {"type": "time", "time": "22:00"},
                "conditions": {
                    "presence": [
                        {
                            "property": "present",
                            "value": True,
                            "users": {"type": "all"},
                            "match": "any",
                        }
                    ],
                    "logic": [
                        {
                            "variables": {"type": "selected", "variableIds": ["var-vakantie"]},
                            "operator": "eq",
                            "value": False,
                        }
                    ],
                },
                "state": {
                    "homey:device:thermostat1": {"capabilities": {"target_temperature": 20.5}}
                },
                "endState": None,
            }
        ],
    },
}
DEMO_TARGETS: Dict[str, Dict[str, Any]] = {
    f"target-{i}": {"id": f"target-{i}", "targetUri": uri, "defaultState": state}
    for i, (uri, state) in enumerate(
        [
            ("homey:device:light1", {"capabilities": {"onoff": False}}),
            ("homey:device:light2", {"capabilities": {"onoff": False}}),
            ("homey:device:thermostat1", {"capabilities": {"target_temperature": 17}}),
            ("homey:variable:var-modus", {"value": "thuis"}),
        ],
        start=1,
    )
}


class SchedulesAPI:
    def __init__(self, client: Any) -> None:
        self.client = client
        self._availability: Optional[Tuple[bool, str]] = None
        self._availability_at = 0.0

    @property
    def _demo(self) -> bool:
        return bool(self.client.config.offline_mode or self.client.config.demo_mode)

    def _refuse_in_demo(self) -> None:
        # a fake success here would hide that nothing reached the Homey
        if self._demo:
            raise ValueError(
                "Schedule writes are disabled in demo/offline mode (Homey not connected?)"
            )

    async def _request(
        self, method: str, path: str, body: Any = None, missing: Optional[str] = None
    ) -> Any:
        response = await self.client.session.request(method, f"{SCHEDULES_PATH}{path}", json=body)
        if response.status_code == 404 and missing:
            raise ValueError(missing)
        raise_for_homey_error(response, SCHEDULE_SCOPE)
        return response.json() if response.content else None

    async def is_available(self) -> Tuple[bool, str]:
        """(True, '') when this Homey has Schedules; otherwise (False, reason). Cached 5 minutes."""
        if self._demo:
            return True, ""
        if self._availability and time.monotonic() - self._availability_at < AVAILABILITY_TTL:
            return self._availability
        try:
            await self._request("GET", "/state", missing=NOT_AVAILABLE)
            result = (True, "")
        except ValueError as e:
            result = (False, str(e))
        self._availability, self._availability_at = result, time.monotonic()
        return result

    async def get_state(self) -> Any:
        return {} if self._demo else await self._request("GET", "/state")

    async def get_schedules(self) -> Dict[str, Any]:
        if self._demo:
            return copy.deepcopy(DEMO_SCHEDULES)
        result: Dict[str, Any] = await self._request("GET", "/schedule")
        return result

    async def get_schedule(self, schedule_id: str) -> Dict[str, Any]:
        if self._demo:
            if schedule_id not in DEMO_SCHEDULES:
                raise ValueError(f"Schedule {schedule_id} not found")
            return copy.deepcopy(DEMO_SCHEDULES[schedule_id])
        result: Dict[str, Any] = await self._request(
            "GET", f"/schedule/{schedule_id}", missing=f"Schedule {schedule_id} not found"
        )
        return result

    async def get_schedule_targets(self) -> Dict[str, Any]:
        """Targets Homey stored (with their shared default state); not every possible target."""
        if self._demo:
            return copy.deepcopy(DEMO_TARGETS)
        result: Dict[str, Any] = await self._request("GET", "/scheduletarget")
        return result

    async def get_schedule_target(self, target_id: str) -> Dict[str, Any]:
        if self._demo:
            if target_id not in DEMO_TARGETS:
                raise ValueError(f"Schedule target {target_id} not found")
            return copy.deepcopy(DEMO_TARGETS[target_id])
        result: Dict[str, Any] = await self._request(
            "GET",
            f"/scheduletarget/{quote(target_id, safe='')}",
            missing=f"Schedule target {target_id} not found",
        )
        return result

    async def get_users(self) -> Dict[str, Any]:
        if self._demo:
            return copy.deepcopy(DEMO_USERS)
        response = await self.client.session.get(USERS_PATH)
        raise_for_homey_error(response, "homey.user")
        result: Dict[str, Any] = response.json()
        return result

    async def load_context(self) -> Dict[str, Any]:
        """The real Homey that validate_schedule checks against."""
        return {
            "devices": await self.client.get_devices(),
            "variables": await self.client.logic.get_variables(),
            "zones": await self.client.get_zones(),
            "users": await self.get_users(),
            "schedules": await self.get_schedules(),
        }

    async def create_schedule(
        self, schedule: Dict[str, Any], dry_run: bool = False, enable: bool = False
    ) -> Dict[str, Any]:
        """Validate and create; new schedules start disabled unless enable=True. Body is the schedule (root)."""
        payload = {k: v for k, v in schedule.items() if k in WRITABLE_SCHEDULE_FIELDS}
        payload["enabled"] = enable
        result = validate_schedule(payload, await self.load_context())
        if result.errors:
            raise _invalid(result)
        if dry_run:
            return {"dry_run": True, "payload": payload, "warnings": result.warnings}
        self._refuse_in_demo()
        created = await self._request("POST", "/schedule", payload)
        return {"dry_run": False, "schedule": created, "warnings": result.warnings}

    async def update_schedule(
        self,
        schedule_id: str,
        changes: Dict[str, Any],
        dry_run: bool = False,
        validate: bool = True,
    ) -> Dict[str, Any]:
        """Merge top-level changes into the current schedule, validate the whole result, PUT only the changes.
        `events` replaces the whole event list."""
        current = await self.get_schedule(schedule_id)
        payload = {
            k: v for k, v in changes.items() if k in WRITABLE_SCHEDULE_FIELDS and v is not None
        }
        if not payload:
            raise ValueError(
                f"Nothing to update: give one of {', '.join(WRITABLE_SCHEDULE_FIELDS)}"
            )
        merged = {**{k: v for k, v in current.items() if k in WRITABLE_SCHEDULE_FIELDS}, **payload}
        result = (
            validate_schedule(merged, await self.load_context(), schedule_id)
            if validate
            else ValidationResult()
        )
        if result.errors:
            raise _invalid(result)
        if dry_run:
            return {
                "dry_run": True,
                "payload": payload,
                "merged": merged,
                "warnings": result.warnings,
            }
        self._refuse_in_demo()
        updated = await self._request(
            "PUT", f"/schedule/{schedule_id}", payload, missing=f"Schedule {schedule_id} not found"
        )
        return {"dry_run": False, "schedule": updated, "warnings": result.warnings}

    async def delete_schedule(self, schedule_id: str) -> bool:
        self._refuse_in_demo()
        await self._request(
            "DELETE", f"/schedule/{schedule_id}", missing=f"Schedule {schedule_id} not found"
        )
        return True

    async def set_target_default_state(
        self, target_uri: str, state: Dict[str, Any], dry_run: bool = False
    ) -> Dict[str, Any]:
        """The default state is shared by ALL schedules on this target."""
        ctx = await self.load_context()
        result = ValidationResult()
        parts = split_uri(target_uri)
        known = (
            {"device": "devices", "variable": "variables", "user": "users"}.get(parts[0])
            if parts
            else None
        )
        if not parts:
            result.errors.append(f"target_uri {target_uri!r} must look like homey:<kind>:<id>")
        elif known and parts[1] not in (ctx.get(known) or {}):
            result.errors.append(f"unknown {parts[0]} {parts[1]!r}")
        else:
            check_state("defaultState", target_uri, state, ctx, result)
        if result.errors:
            raise _invalid(result)
        if dry_run:
            return {"dry_run": True, "payload": state, "warnings": result.warnings}
        self._refuse_in_demo()
        target = await self._request(
            "PUT", f"/scheduletarget/{quote(target_uri, safe='')}/default-state", state
        )
        return {"dry_run": False, "target": target, "warnings": result.warnings}

    async def unset_target_default_state(self, target_uri: str) -> bool:
        self._refuse_in_demo()
        await self._request(
            "DELETE",
            f"/scheduletarget/{quote(target_uri, safe='')}/default-state",
            missing=f"No default state stored for {target_uri}",
        )
        return True

    async def get_debug_time(self) -> Any:
        return await self._request("GET", "/debug/time")

    async def set_debug_time(self, date_time: str) -> Any:
        return await self._request("PUT", "/debug/time", {"dateTime": date_time})

    async def unset_debug_time(self) -> Any:
        return await self._request("DELETE", "/debug/time")

    async def get_debug_log(self) -> Any:
        return await self._request("GET", "/debug/log")

    async def simulate(
        self, schedule_id: str, at: str, settle_seconds: float = 3.0
    ) -> Dict[str, Any]:
        """Move the scheduler clock (affects EVERY schedule in the house) to `at`, read the targets and
        the scheduler log, then always reset the clock."""
        self._refuse_in_demo()
        try:
            datetime.fromisoformat(at)
        except (TypeError, ValueError):
            raise ValueError(
                f"at must be an ISO datetime like 2026-12-10T19:30:00+01:00, got {at!r}"
            ) from None
        schedule = await self.get_schedule(schedule_id)
        try:
            await self.set_debug_time(at)
            await asyncio.sleep(settle_seconds)
            states = {
                uri: await self._read_target(uri, schedule)
                for uri in schedule.get("targetUris") or []
            }
            log = await self.get_debug_log()
        finally:
            await self.unset_debug_time()
        return {"at": at, "enabled": schedule.get("enabled"), "states": states, "log": log}

    async def _read_target(self, uri: str, schedule: Dict[str, Any]) -> Any:
        kind, item_id = split_uri(uri) or ("", "")
        if kind == "variable":
            return (await self.client.logic.get_variable(item_id)).get("value")
        if kind != "device":
            return "not read by this server"
        used: Iterable[str] = {
            cap
            for event in schedule.get("events") or []
            for key in ("state", "endState")
            for cap in ((event.get(key) or {}).get(uri) or {}).get("capabilities") or {}
        }
        caps = (await self.client.get_device(item_id)).get("capabilitiesObj") or {}
        return {cap: (caps.get(cap) or {}).get("value") for cap in sorted(used)}
