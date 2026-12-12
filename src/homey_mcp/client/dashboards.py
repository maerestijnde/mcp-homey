"""Homey dashboards (/api/manager/dashboards/dashboard): dashboard -> columns[] -> widgets[].

Athom documents `columns` only as "array". Measured on a real Homey (December 2026): column and widget
ids must be UUIDs, a PUT with `columns` replaces all columns, and Homey happily stores a widget without
a type, with an unknown type or with a duplicate id. So those are checked here.

Widgets from apps have type "app_webview" and data {appWidgetId, settings, deviceIds?}. Homey describes
their settings (/appwidget) but does not enforce them. Built-in widgets are described nowhere.
"""

import copy
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Set
from urllib.parse import quote
from uuid import UUID, uuid4

from .logic import is_null_string, raise_for_homey_error, raise_if_invalid

DASHBOARD_PATH = "/api/manager/dashboards/dashboard"
APP_WIDGET_PATH = "/api/manager/dashboards/appwidget"
APP_WIDGET_TYPE = "app_webview"
DASHBOARD_SCOPE = "homey.dashboard"
BACKUP_DIR = Path(__file__).parents[3] / "ref" / "dashboards"  # ref/ is in .gitignore

DEMO_DASHBOARDS: Dict[str, Dict[str, Any]] = {
    "dash-home": {
        "id": "dash-home",
        "name": "Home",
        "columns": [
            {
                "id": "5f0c8a52-3d0e-4d4b-9f0e-2f4f3f1c7a01",
                "widgets": [
                    {
                        "id": "5f0c8a52-3d0e-4d4b-9f0e-2f4f3f1c7a02",
                        "type": "weather",
                        "data": {},
                    }
                ],
            }
        ],
    }
}


def widgets_of(dashboard: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [w for column in dashboard.get("columns") or [] for w in column.get("widgets") or []]


def _is_uuid(value: Any) -> bool:
    try:
        return isinstance(value, str) and str(UUID(value)) == value.lower()
    except ValueError:
        return False


def validate_changes(changes: Dict[str, Any]) -> List[str]:
    """Every problem with {name?, columns?}; empty list means it is safe to send."""
    errors = [f"unknown field {key!r}" for key in changes if key not in ("name", "columns")]
    if not changes:
        errors.append("nothing to update: give name and/or columns")
    if "name" in changes:
        name = changes["name"]
        if not isinstance(name, str) or not name.strip() or is_null_string(name):
            errors.append("name must be a non-empty string")
    if "columns" not in changes:
        return errors
    if not isinstance(changes["columns"], list):
        return errors + ["columns must be a list"]

    seen: Set[str] = set()

    def check_id(where: str, item: Dict[str, Any]) -> None:
        if not _is_uuid(item.get("id")):
            errors.append(f"{where}.id must be a UUID (leave it out for a new one)")
        elif item["id"].lower() in seen:
            errors.append(f"{where}.id {item['id']} is used twice")
        else:
            seen.add(item["id"].lower())

    for c, column in enumerate(changes["columns"]):
        where = f"columns[{c}]"
        if not isinstance(column, dict) or not isinstance(column.get("widgets"), list):
            errors.append(f"{where} must be an object with a widgets list")
            continue
        check_id(where, column)
        for w, widget in enumerate(column["widgets"]):
            where = f"columns[{c}].widgets[{w}]"
            if not isinstance(widget, dict):
                errors.append(f"{where} must be an object")
                continue
            check_id(where, widget)
            if not isinstance(widget.get("type"), str) or not widget["type"].strip():
                errors.append(f"{where}.type must be a non-empty string")
            if not isinstance(widget.get("data", {}), dict):
                errors.append(f"{where}.data must be an object")
    return errors


def _setting_error(setting: Dict[str, Any], value: Any) -> str:
    """What is wrong with the value of one app widget setting; empty when it is fine."""
    kind = setting.get("type")
    if value is None:  # the Homey app stores null for a setting that was left empty
        return ""
    if kind == "dropdown":
        options = [option["id"] for option in setting.get("values") or []]
        return "" if value in options else f"must be one of {options}"
    if kind == "checkbox":
        return "" if isinstance(value, bool) else "must be true or false"
    if kind == "text":
        return "" if isinstance(value, str) else "must be text"
    if kind == "autocomplete":
        return "" if isinstance(value, dict) else "must be one whole option object"
    if kind == "number":
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return "must be a number"
        low, high = setting.get("min"), setting.get("max")
        if (low is not None and value < low) or (high is not None and value > high):
            return f"must be between {low} and {high}"
    return ""


def validate_app_widget(data: Dict[str, Any], app_widgets: Dict[str, Any]) -> List[str]:
    """Every problem with the data of an app widget, checked against Homey's own description."""
    spec = app_widgets.get(str(data.get("appWidgetId")))
    if spec is None:
        return [f"appWidgetId {data.get('appWidgetId')!r} does not exist on this Homey"]
    errors = []
    values = data.get("settings") or {}
    if not isinstance(values, dict):
        return ["settings must be an object"]
    settings = {s["id"]: s for s in spec.get("settings") or []}
    for key, value in values.items():
        if key not in settings:
            errors.append(f"unknown setting {key!r}, expected one of {list(settings)}")
        elif problem := _setting_error(settings[key], value):
            errors.append(f"setting {key!r} {problem}, got {value!r}")
    device_ids = data.get("deviceIds")
    if spec.get("devices"):
        if not isinstance(device_ids, list) or not device_ids:
            errors.append("deviceIds must list the device to show")
        elif spec["devices"].get("singular") and len(device_ids) != 1:
            errors.append("deviceIds must hold exactly one device")
    elif device_ids:
        errors.append("this widget takes no deviceIds")
    return errors


def with_new_ids(changes: Dict[str, Any]) -> Dict[str, Any]:
    """Copy of the changes where every column and widget without an id gets a fresh one."""
    changes = copy.deepcopy(changes)
    columns = changes.get("columns")
    for column in columns if isinstance(columns, list) else []:
        if not isinstance(column, dict):
            continue
        column.setdefault("id", str(uuid4()))
        widgets = column.get("widgets")
        for widget in widgets if isinstance(widgets, list) else []:
            if isinstance(widget, dict):
                widget.setdefault("id", str(uuid4()))
    return changes


class DashboardsAPI:
    def __init__(self, client: Any) -> None:
        self.client = client

    @property
    def _demo(self) -> bool:
        return bool(self.client.config.offline_mode or self.client.config.demo_mode)

    async def get_dashboards(self) -> Dict[str, Any]:
        if self._demo:
            return copy.deepcopy(DEMO_DASHBOARDS)
        response = await self.client.session.get(DASHBOARD_PATH)
        raise_for_homey_error(response, f"{DASHBOARD_SCOPE}.readonly")
        result: Dict[str, Any] = response.json()
        return result

    async def get_app_widgets(self) -> Dict[str, Any]:
        if self._demo:
            return {}
        response = await self.client.session.get(APP_WIDGET_PATH)
        raise_for_homey_error(response, f"{DASHBOARD_SCOPE}.readonly")
        result: Dict[str, Any] = response.json()
        return result

    async def get_app_widget_options(
        self, widget_id: str, setting_id: str, query: str = ""
    ) -> List[Dict[str, Any]]:
        """The options the app offers for an autocomplete setting."""
        spec = (await self.get_app_widgets()).get(widget_id)
        if spec is None:
            raise ValueError(f"App widget {widget_id} not found")
        choices = [s["id"] for s in spec.get("settings") or [] if s["type"] == "autocomplete"]
        if setting_id not in choices:
            raise ValueError(f"{setting_id!r} is not an autocomplete setting; those are {choices}")
        response = await self.client.session.get(
            f"{APP_WIDGET_PATH}/{quote(widget_id, safe=':')}/autocomplete",
            params={"settingId": setting_id, "query": query},
        )
        raise_for_homey_error(response, f"{DASHBOARD_SCOPE}.readonly")
        result: List[Dict[str, Any]] = response.json()
        return result

    async def _check_app_widgets(self, current: Dict[str, Any], payload: Dict[str, Any]) -> None:
        # unchanged widgets are skipped: one of a removed app must not block every other change
        old_data = {w["id"]: w.get("data") for w in widgets_of(current)}
        changed = [
            w
            for w in widgets_of(payload)
            if w["type"] == APP_WIDGET_TYPE
            and (w["id"] not in old_data or w.get("data") != old_data[w["id"]])
        ]
        if not changed:
            return
        app_widgets = await self.get_app_widgets()
        raise_if_invalid(
            "app widget",
            [
                f"widget {w['id']}: {error}"
                for w in changed
                for error in validate_app_widget(w.get("data") or {}, app_widgets)
            ],
        )

    async def update_dashboard(
        self, dashboard_id: str, changes: Dict[str, Any], dry_run: bool = False
    ) -> Dict[str, Any]:
        """Change name and/or columns. Saves the current dashboard to BACKUP_DIR before writing."""
        dashboards = await self.get_dashboards()
        if dashboard_id not in dashboards:
            raise ValueError(f"Dashboard {dashboard_id} not found")
        current = dashboards[dashboard_id]
        payload = with_new_ids(changes)
        raise_if_invalid("dashboard", validate_changes(payload))
        await self._check_app_widgets(current, payload)

        new = {**current, **payload}
        old_ids = {w["id"] for w in widgets_of(current)}
        new_ids = {w["id"] for w in widgets_of(new)}
        # Athom publishes no list of widget types, so the ones in use are the only reference
        known_types = {w.get("type") for d in dashboards.values() for w in widgets_of(d)}
        known_types.add(APP_WIDGET_TYPE)
        result: Dict[str, Any] = {
            "dry_run": dry_run,
            "payload": payload,
            "added": [w for w in widgets_of(new) if w["id"] not in old_ids],
            "removed": [w for w in widgets_of(current) if w["id"] not in new_ids],
            "unknown_types": sorted({w["type"] for w in widgets_of(payload)} - known_types),
        }
        if dry_run:
            return result
        if self._demo:
            raise ValueError(
                "Dashboard writes are disabled in demo/offline mode (Homey not connected?)"
            )
        # id comes from Homey's own list, so it is safe in a file name
        backup = BACKUP_DIR / f"{dashboard_id}.{datetime.now():%Y-%m-%d-%H%M%S-%f}.json"
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8")
        response = await self.client.session.put(f"{DASHBOARD_PATH}/{dashboard_id}", json=payload)
        raise_for_homey_error(response, DASHBOARD_SCOPE)
        return {**result, "dashboard": response.json(), "backup": str(backup)}
