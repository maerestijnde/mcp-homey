# Schedule format

Source: `homey-api@4.0.0-beta.2`, private typings (`CreateScheduleOptions`), plus the limits of Athom's own schedule editor. This is a **beta** API and can still change.

## Schedule

```text
{
  "name": "…",                       # required by this server
  "enabled": false,                  # forced false on create unless enable=true
  "folder": null,
  "target": {"type": "device", "classGroup"?: "light"|"socket"|"fan"|"climate"|"windowcoverings"}
          | {"type": "variable"} | {"type": "mood"} | {"type": "user"} | {"type": "homey"} | {"type": "any"},
  "targetUris": ["homey:device:<id>", …],   # device: homey:device:<id>, variable: homey:variable:<id>
  "events": [Event, …]
}
```

A device can belong to only **one** schedule.

## Event

```text
{
  "id": "…",                         # keep it when you update
  "days": ["monday", …, "sunday"],   # at least one, no duplicates
  "start": TimePoint | null,         # not both null
  "end":   TimePoint | null,
  "conditions": {…} | null,          # all listed conditions must hold
  "state":    {"<targetUri>": State},
  "endState": {"<targetUri>": State} | null   # the Homey app cannot show this: prefer null
}
```

### TimePoint

```text
{"type": "time", "time": "HH:MM"}                    # 24h
{"type": "sunrise" | "sunset", "offset": -120..120}  # offset optional
either may add "random": {"min": -120..120, "max": -120..120}   # min <= max
```

### Conditions

```text
"presence":     [{"property": "present"|"asleep", "value": bool,
                  "users": {"type": "all"} | {"type": "selected", "userIds": [id]}, "match"?: "all"|"any"}]
"logic":        [{"variables": {"type": "selected", "variableIds": [id]},
                  "operator": "eq"|"neq" (default eq, any type) | "gt"|"gte"|"lt"|"lte" (numbers)
                            | "contains" (text), "value": …, "match"?: "all"|"any"}]
"zoneActivity": [{"zoneId": id, "active": bool, "keepFor"?: 0..120}]
"capabilities": [{"uri": "homey:device:<id>:<capability>", "operator": "eq"|"neq"|"gt"|"gte"|"lt"|"lte",
                  "value": …, "matchFor"?: 0..120 | null}
               | {"uri": …, "operator": "in"|"notIn", "values": [only strings or only numbers], "matchFor"?: …}]
```

Athom's editor only offers `gt`/`lt` on `measure_temperature` and `measure_luminance` for capability conditions, one logic condition and one zone. The API accepts more; the app may not be able to show it.

### State

```text
device:   {"capabilities": {"onoff": true, "dim": 0.6},
           "capabilitiesOptions"?: {"dim": {"enabled"?: bool, "duration"?: {"number": 5, "multiplier"?: 1}}}}
variable: {"value": …}             # same type as the variable
{}                                 # leave this target alone
```

Capability values follow the device: `dim`, `light_*`, `windowcoverings_set` are 0..1, `target_temperature` in °C. Only setable capabilities can be used. `duration.multiplier` is seconds per unit (default 1).

## Units

`offset`, `random.min/max`, `keepFor` and `matchFor` are **minutes**. For `offset` this is confirmed: the Homey app drew a schedule with sunset offset -15 as starting 15 minutes before sunset. The other three share the -120..120 limits in Athom's editor and are assumed to be minutes too; the typings give no unit.

## Examples

Lights on weekday evenings, from sunset (up to 10 minutes random) until 23:00:

```json
{
  "name": "Living room evening",
  "target": {"type": "device", "classGroup": "light"},
  "targetUris": ["homey:device:<lamp-id>"],
  "events": [{
    "days": ["monday", "tuesday", "wednesday", "thursday", "friday"],
    "start": {"type": "sunset", "random": {"min": 0, "max": 10}},
    "end": {"type": "time", "time": "23:00"},
    "conditions": null,
    "state": {"homey:device:<lamp-id>": {"capabilities": {"onoff": true, "dim": 0.6}}}
  }]
}
```

Heating on weekdays, only when someone is home and the `vakantie` variable is false:

```json
{
  "name": "Heating weekdays",
  "target": {"type": "device", "classGroup": "climate"},
  "targetUris": ["homey:device:<thermostat-id>"],
  "events": [{
    "days": ["monday", "tuesday", "wednesday", "thursday", "friday"],
    "start": {"type": "time", "time": "06:30"},
    "end": {"type": "time", "time": "22:00"},
    "conditions": {
      "presence": [{"property": "present", "value": true, "users": {"type": "all"}, "match": "any"}],
      "logic": [{"variables": {"type": "selected", "variableIds": ["<vakantie-id>"]}, "operator": "eq", "value": false}]
    },
    "state": {"homey:device:<thermostat-id>": {"capabilities": {"target_temperature": 20.5}}}
  }]
}
```

A variable as target, set to "nacht" from 23:00 to 06:30 every day:

```json
{
  "name": "Night mode",
  "target": {"type": "variable"},
  "targetUris": ["homey:variable:<modus-id>"],
  "events": [{
    "days": ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"],
    "start": {"type": "time", "time": "23:00"},
    "end": {"type": "time", "time": "06:30"},
    "conditions": null,
    "state": {"homey:variable:<modus-id>": {"value": "nacht"}}
  }]
}
```
