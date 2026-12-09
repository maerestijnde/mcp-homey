import copy
import json
import re
from pathlib import Path

import pytest

from homey_mcp.client.schedules import validate_schedule

LAMP = "homey:device:lamp"

CTX = {
    "devices": {
        "lamp": {
            "id": "lamp",
            "name": "Lamp",
            "class": "light",
            "capabilitiesObj": {
                "onoff": {"type": "boolean", "setable": True},
                "dim": {"type": "number", "setable": True, "min": 0, "max": 1},
                "measure_power": {"type": "number", "setable": False},
            },
        },
        "thermo": {
            "id": "thermo",
            "name": "Thermostat",
            "class": "thermostat",
            "capabilitiesObj": {
                "target_temperature": {"type": "number", "setable": True, "min": 5, "max": 30},
            },
        },
        "sensor": {
            "id": "sensor",
            "name": "Sensor",
            "class": "sensor",
            "capabilitiesObj": {
                "measure_luminance": {"type": "number", "setable": False},
            },
        },
        "busy": {
            "id": "busy",
            "name": "Busy lamp",
            "class": "light",
            "capabilitiesObj": {
                "onoff": {"type": "boolean", "setable": True},
            },
        },
    },
    "variables": {
        "v-bool": {"id": "v-bool", "name": "vakantie", "type": "boolean", "value": False},
        "v-num": {"id": "v-num", "name": "doeltemp", "type": "number", "value": 20},
        "v-str": {"id": "v-str", "name": "modus", "type": "string", "value": "thuis"},
    },
    "zones": {"z1": {"id": "z1", "name": "Living"}},
    "users": {"u1": {"id": "u1", "name": "User"}},
    "schedules": {"other": {"id": "other", "name": "Other", "targetUris": ["homey:device:busy"]}},
}

VALID = {
    "name": "Evening",
    "enabled": False,
    "target": {"type": "device", "classGroup": "light"},
    "targetUris": [LAMP],
    "events": [
        {
            "id": "e1",
            "days": ["monday", "friday"],
            "start": {"type": "sunset", "offset": -15, "random": {"min": 0, "max": 10}},
            "end": {"type": "time", "time": "23:00"},
            "conditions": {
                "presence": [
                    {
                        "property": "present",
                        "value": True,
                        "users": {"type": "selected", "userIds": ["u1"]},
                        "match": "any",
                    }
                ],
                "logic": [
                    {
                        "variables": {"type": "selected", "variableIds": ["v-bool"]},
                        "operator": "eq",
                        "value": False,
                    }
                ],
                "zoneActivity": [{"zoneId": "z1", "active": True, "keepFor": 5}],
                "capabilities": [
                    {
                        "uri": "homey:device:sensor:measure_luminance",
                        "operator": "lt",
                        "value": 50,
                        "matchFor": 3,
                    }
                ],
            },
            "state": {
                LAMP: {
                    "capabilities": {"onoff": True, "dim": 0.6},
                    "capabilitiesOptions": {"dim": {"duration": {"number": 5}}},
                }
            },
            "endState": None,
        }
    ],
}


def run(mutate, schedule_id=None):
    schedule = copy.deepcopy(VALID)
    mutate(schedule)
    return validate_schedule(schedule, CTX, schedule_id)


def event(s):
    return s["events"][0]


def cond(s, kind):
    return event(s)["conditions"][kind][0]


def test_valid_schedule_passes():
    result = validate_schedule(VALID, CTX)
    assert result.errors == [] and result.warnings == []


@pytest.mark.parametrize(
    "mutate, expected",
    [
        (lambda s: s.update(name=None), "name must be"),
        (lambda s: s.update(name="null"), "name must be"),
        (lambda s: s.update(enabled="yes"), "enabled must be"),
        (lambda s: s.update(target={"type": "room"}), "target.type must be"),
        (lambda s: s["target"].update(classGroup="tv"), "classGroup"),
        (
            lambda s: s.update(target={"type": "variable", "classGroup": "light"}),
            "classGroup is only for device",
        ),
        (lambda s: s.update(targetUris=LAMP), "targetUris must be a list"),
        (lambda s: s.update(targetUris=["lamp"]), "must look like homey:<kind>:<id>"),
        (lambda s: s.update(targetUris=[LAMP, "homey:device:nope"]), "unknown device 'nope'"),
        (lambda s: s.update(targetUris=[LAMP, "homey:variable:v-num"]), "needs homey:device:<id>"),
        (lambda s: s.update(targetUris=[LAMP, LAMP]), "duplicates"),
        (lambda s: s.update(targetUris=[LAMP, "homey:device:busy"]), "only one schedule"),
        (lambda s: event(s).update(days=[]), "days must be a non-empty list"),
        (lambda s: event(s).update(days=["maandag"]), "invalid ['maandag']"),
        (lambda s: event(s).update(days=["monday", "monday"]), "days contains duplicates"),
        (lambda s: event(s).update(start=None, end=None), "cannot both be null"),
        (lambda s: event(s)["end"].update(time="25:00"), "HH:MM"),
        (lambda s: event(s)["end"].update(time="7:00"), "HH:MM"),
        (lambda s: event(s)["end"].update(offset=5), "offset only exists"),
        (lambda s: event(s)["start"].update(offset=200), "offset must be whole minutes"),
        (lambda s: event(s)["start"].update(offset=1.5), "offset must be whole minutes"),
        (lambda s: event(s)["start"].update(random={"min": 10, "max": 0}), "random.min must be <="),
        (lambda s: event(s)["start"].update(random={"min": 0}), "random needs"),
        (lambda s: event(s)["start"].update(type="noon"), "type must be time, sunrise or sunset"),
        (lambda s: event(s)["state"].update({"homey:device:thermo": {}}), "is not in targetUris"),
        (
            lambda s: event(s)["state"][LAMP]["capabilities"].update(volume_set=0.5),
            "has no capability 'volume_set'",
        ),
        (
            lambda s: event(s)["state"][LAMP]["capabilities"].update(measure_power=5),
            "cannot be set",
        ),
        (lambda s: event(s)["state"][LAMP]["capabilities"].update(dim=1.5), "between 0 and 1"),
        (lambda s: event(s)["state"][LAMP]["capabilities"].update(onoff="on"), "needs true/false"),
        (lambda s: event(s)["state"].update({LAMP: {"onoff": True}}), "needs capabilities"),
        (
            lambda s: event(s)["state"][LAMP]["capabilitiesOptions"].update(light_hue={}),
            "not in capabilities",
        ),
        (
            lambda s: event(s)["state"][LAMP]["capabilitiesOptions"]["dim"].update(
                duration={"number": -1}
            ),
            "duration needs",
        ),
        (lambda s: event(s).update(state="on"), "state must be an object"),
        (
            lambda s: event(s).update(endState={"homey:device:thermo": {}}),
            "endState: homey:device:thermo is not in",
        ),
        (
            lambda s: event(s)["conditions"].update(weather=[]),
            "unknown condition kinds ['weather']",
        ),
        (lambda s: cond(s, "zoneActivity").update(zoneId="nope"), "unknown zoneId"),
        (lambda s: cond(s, "zoneActivity").update(keepFor=500), "keepFor must be"),
        (lambda s: cond(s, "zoneActivity").update(active="yes"), "active must be"),
        (lambda s: cond(s, "presence").update(property="awake"), "property must be"),
        (
            lambda s: cond(s, "presence")["users"].update(userIds=["nobody"]),
            "unknown userId 'nobody'",
        ),
        (lambda s: cond(s, "presence").update(users={"type": "some"}), "users must be"),
        (lambda s: cond(s, "presence").update(match="most"), "match must be"),
        (
            lambda s: cond(s, "logic")["variables"].update(variableIds=["nope"]),
            "unknown variableId 'nope'",
        ),
        (lambda s: cond(s, "logic")["variables"].update(variableIds=[]), "variables must be"),
        (lambda s: cond(s, "logic").update(operator="gt", value=3), "needs a number variable"),
        (lambda s: cond(s, "logic").update(value="false"), "not a valid boolean"),
        (lambda s: cond(s, "logic").update(operator="like"), "operator must be one of"),
        (
            lambda s: cond(s, "logic").update(
                variables={"type": "selected", "variableIds": ["v-str"]},
                operator="contains",
                value=3,
            ),
            "contains needs",
        ),
        (lambda s: cond(s, "capabilities").update(uri="sensor:measure_luminance"), "uri must be"),
        (
            lambda s: cond(s, "capabilities").update(uri="homey:device:nope:onoff"),
            "unknown device 'nope'",
        ),
        (
            lambda s: cond(s, "capabilities").update(uri="homey:device:sensor:measure_co2"),
            "has no capability",
        ),
        (lambda s: cond(s, "capabilities").update(value="dark"), "needs a number value"),
        (
            lambda s: cond(s, "capabilities").update(operator="in", values=[1, "a"]),
            "only strings or only numbers",
        ),
        (
            lambda s: cond(s, "capabilities").update(operator="in", values=[1, 2]),
            "uses values, not value",
        ),
        (lambda s: cond(s, "capabilities").update(operator="between"), "operator must be one of"),
        (lambda s: cond(s, "capabilities").update(matchFor=-1), "matchFor must be"),
    ],
)
def test_broken_schedules_are_rejected(mutate, expected):
    errors = run(mutate).errors
    assert any(expected in e for e in errors), errors


def test_own_targets_do_not_count_as_taken_on_update():
    assert (
        run(
            lambda s: s.update(targetUris=["homey:device:busy"], events=[]), schedule_id="other"
        ).errors
        == []
    )


def test_variable_target():
    schedule = {
        "name": "Temp",
        "target": {"type": "variable"},
        "targetUris": ["homey:variable:v-num"],
        "events": [
            {
                "days": ["sunday"],
                "start": {"type": "time", "time": "07:00"},
                "end": None,
                "state": {"homey:variable:v-num": {"value": 21}},
            }
        ],
    }
    assert validate_schedule(schedule, CTX).errors == []
    schedule["events"][0]["state"]["homey:variable:v-num"]["value"] = "21"
    assert "not a valid number" in validate_schedule(schedule, CTX).errors[0]


def test_in_operator_with_values_is_valid():
    def use_in(s):
        c = cond(s, "capabilities")
        c.pop("value")
        c.update(operator="in", values=[1, 2])

    assert run(use_in).errors == []


@pytest.mark.parametrize(
    "mutate, expected",
    [
        (lambda s: s.update(events=[]), "no events"),
        (lambda s: event(s).update(state={}), "changes nothing"),
        (
            lambda s: event(s).update(endState={LAMP: {"capabilities": {"onoff": False}}}),
            "end state",
        ),
        (
            lambda s: s.update(targetUris=[LAMP, "homey:device:thermo"])
            or event(s)["state"].update(
                {"homey:device:thermo": {"capabilities": {"target_temperature": 20}}}
            ),
            "maybe not in classGroup light",
        ),
        (
            lambda s: s.update(target={"type": "mood"}, targetUris=["homey:mood:m1"], events=[]),
            "not verified",
        ),
    ],
)
def test_warnings_do_not_block(mutate, expected):
    result = run(mutate)
    assert result.errors == [] and any(expected in w for w in result.warnings), result


def _evening(start, end, onoff, days=("monday",)):
    return {
        "days": list(days),
        "start": {"type": "time", "time": start},
        "end": {"type": "time", "time": end},
        "state": {LAMP: {"capabilities": {"onoff": onoff}}},
    }


def test_overlapping_opposite_events_warn():
    result = run(
        lambda s: s.update(
            events=[_evening("18:00", "22:00", True), _evening("21:00", "23:00", False)]
        )
    )
    assert result.errors == [] and any("overlap on monday" in w for w in result.warnings)


@pytest.mark.parametrize(
    "events",
    [
        [
            _evening("18:00", "21:00", True),
            _evening("21:00", "23:00", False),
        ],  # touching, not overlapping
        [_evening("18:00", "22:00", True), _evening("21:00", "23:00", True)],  # same state
        [_evening("18:00", "22:00", True), _evening("21:00", "23:00", False, days=("tuesday",))],
    ],
)
def test_no_overlap_warning(events):
    assert not any("overlap" in w for w in run(lambda s: s.update(events=events)).warnings)


def test_overlap_across_midnight():
    events = [_evening("22:00", "02:00", True), _evening("01:00", "03:00", False)]
    assert any("overlap" in w for w in run(lambda s: s.update(events=events)).warnings)


def test_skill_reference_examples_are_valid():
    reference = (
        Path(__file__).parent.parent / ".claude/skills/homey-schedules/reference/schedule-format.md"
    )
    ids = {
        "<lamp-id>": "lamp",
        "<thermostat-id>": "thermo",
        "<vakantie-id>": "v-bool",
        "<modus-id>": "v-str",
    }
    blocks = re.findall(r"```json\n(.*?)```", reference.read_text(), re.S)
    assert len(blocks) == 3
    for block in blocks:
        for placeholder, real in ids.items():
            block = block.replace(placeholder, real)
        assert validate_schedule(json.loads(block), CTX).errors == []


def test_schedule_as_returned_by_homey_is_valid():
    """Real payload from the first live test (ids anonymized): Homey adds event ids, offset 0 and endState null."""
    real = json.loads((Path(__file__).parent / "fixtures/schedule-from-homey.json").read_text())
    ctx = {
        **CTX,
        "devices": {
            **CTX["devices"],
            "lamp-2": CTX["devices"]["lamp"],
            "lamp-3": CTX["devices"]["lamp"],
        },
    }
    assert validate_schedule(real, ctx, real["id"]).errors == []
