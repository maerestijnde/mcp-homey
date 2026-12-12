# Changelog

## Unreleased

Lives on the `feat/schedules-and-logic` branch until Homey Schedules leaves beta.

### Added

- Logic variable tools: `get_variables`, `get_variable`, `create_variable` (dry run by default), `set_variable` and `delete_variable` (exact name, refused while a flow or schedule uses the variable).
- Dashboard tools: `get_dashboards`, `get_dashboard_widgets` (app widgets with their settings and choices, examples of built-in ones) and `update_dashboard` (dry run by default, checks app widget settings, lists added and removed widgets, saves the old version in `ref/dashboards/` before writing).
- Homey Schedules tools (beta, firmware 13.5.5+): `get_schedules`, `get_schedule`, `get_schedule_targets`, `create_schedule`, `update_schedule`, `set_schedule_enabled`, `delete_schedule`, `set_schedule_target_default_state` and `unset_schedule_target_default_state`. Every schedule is validated against the real Homey, writes are dry runs by default and new schedules start disabled.
- `simulate_schedule`, only with `SCHEDULES_ALLOW_DEBUG_TIME=true`, because it moves the scheduler clock of the whole house.
- `SCHEDULES_ENABLED` and `SCHEDULES_ALLOW_DEBUG_TIME` settings.
- Clear errors for API keys without the `homey.schedule` / `homey.logic` scope and for Homeys without Schedules.
- `homey-schedules` Claude skill, `scripts/schedlab.py`, `scripts/check_sdk_schedules.sh` and opt-in live tests (`make test-live`).
