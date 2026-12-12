"""Homey dashboards (/api/manager/dashboards/dashboard): dashboard -> columns[] -> widgets[].

Athom documents `columns` only as "array". Measured on a real Homey (December 2026): column and widget
ids must be UUIDs, a PUT with `columns` replaces all columns, and Homey happily stores a widget without
a type, with an unknown type or with a duplicate id. So those are checked here.
"""

import copy
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Set
from uuid import UUID, uuid4

from .logic import is_null_string, raise_for_homey_error, raise_if_invalid

DASHBOARD_PATH = "/api/manager/dashboards/dashboard"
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

        new = {**current, **payload}
        old_ids = {w["id"] for w in widgets_of(current)}
        new_ids = {w["id"] for w in widgets_of(new)}
        # Athom publishes no list of widget types, so the ones in use are the only reference
        known_types = {w.get("type") for d in dashboards.values() for w in widgets_of(d)}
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
