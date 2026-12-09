---
name: homey-schedules
description: Build, change, inspect and debug Homey Pro Schedules (beta) and Logic variables with the homey MCP server. Use when the user wants something kept in a state during a time window on certain weekdays (lights in the evening, heating on weekdays, blinds during the day), asks about their schedules, wants a schedule condition on presence, a variable, zone activity or a sensor, or wants to read, create, change or delete a Logic variable.
---

# Homey Schedules and variables

Tools come from the `homey` MCP server in this repo. The data model, units and three full examples are in [reference/schedule-format.md](reference/schedule-format.md). Read it before you write your first schedule.

## Schedule or Flow?

- **Schedule**: *keep* targets in a state between a start and an end on chosen weekdays. "Weekdays from sunset until 23:00 keep the living room lights at 60%."
- **Flow** (advanced flow, see the `homey-advanced-flows` skill): *react* to an event. "When motion is detected, turn on the light."
- A Schedule acts only at its start, its end, or when one of its conditions changes. You, the user or a Flow can override it in between, and it will not correct that until its next start, end or condition change.
- When the user's wish is a window ("from … until …", "during …", "every weekday evening"), suggest a Schedule. When it starts with "when …" or "if … happens", it is a Flow.

## Ground rules

- **Validate before writing.** `create_schedule`, `update_schedule` and `set_schedule_target_default_state` default to `dry_run=true`. Fix every error, show the user a short summary in plain words, then call again with `dry_run=false`.
- **New schedules start disabled.** Only pass `enable=true`, or call `set_schedule_enabled(..., true)`, when the user asked for it.
- **One schedule per device.** A device can be in only one schedule. If it is taken, offer to add an event to that schedule instead.
- **`events` replaces the whole list.** On update, `get_schedule` first, keep every event's `id` and every event you want to keep, and send the full list back.
- **Default states are shared.** A target's default state applies to *all* schedules on it. Say so before setting one.
- **Deleting needs the exact name.** Confirm with the user first. Deleting an active schedule can apply its end state and the shared default state right away.
- **`simulate_schedule` moves the clock of every schedule in the house.** It only exists with `SCHEDULES_ALLOW_DEBUG_TIME=true`. Ask the user before every call.
- **Variables:** `set_variable` writes right away and flows may react. `delete_variable` is refused while a flow or schedule uses it; only use `force=true` after the user agreed to break those.
- **Errors tell you what to do.** "lacks the homey.schedule scope" means the user needs a new API key with all scopes. "not available on this Homey" means firmware below 13.5.5.

## Building a schedule

1. **Write the plan in plain words**: which targets, which days, from when until when, what state, which conditions. Agree on it with the user.
2. **Find the targets** with `get_schedule_targets` (filters: `type`, `class_group`, `zone`). It lists `homey:device:<id>` URIs with their setable capabilities and `homey:variable:<id>` URIs.
3. **Find condition ids** when needed: `get_variables` for logic conditions, `get_zones` for zone activity. Presence conditions usually use `{"type": "all"}` users.
4. **Check existing schedules** with `get_schedules`, so you don't put a device in a second schedule.
5. **Build the schedule** (see the reference), then `create_schedule(schedule, dry_run=true)`. Repeat until there are no errors; mention the warnings to the user.
6. **Create** with `dry_run=false` after the user has seen the summary. It is stored disabled.
7. **Verify** with `get_schedule(<new id>)`.
8. **Enable only when asked**, with `set_schedule_enabled(schedule_id, true)`.

## Local dumps and raw API (Claude Code only)

```bash
uv run python scripts/schedlab.py list      # all schedules        -> ref/schedules/
uv run python scripts/schedlab.py targets   # stored targets       -> ref/scheduletargets/
uv run python scripts/schedlab.py vars      # all logic variables  -> ref/variables/
uv run python scripts/schedlab.py log       # scheduler debug log
```

`ref/` is git-ignored: never copy real ids from it into tracked files. `schedlab.py create|update|delete|time set` skip validation and `time set` moves the shared scheduler clock: use the MCP tools for real work.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `already in schedule '…'` | The device belongs to another schedule. Add an event there, or remove it from that schedule first. |
| `capability … cannot be set` | It is a sensor value. Pick a setable capability from `get_schedule_targets`. |
| `… is not in targetUris` | Every key in an event's `state` must also be listed in `targetUris`. |
| `offset must be whole minutes` | Offsets, random, keepFor and matchFor are whole minutes, -120..120. |
| Schedule enabled but nothing happens | It only acts at start, end or a condition change. Check the days and the conditions, and that no other schedule or flow overrides it. |
