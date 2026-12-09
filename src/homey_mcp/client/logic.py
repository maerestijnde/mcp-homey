"""Logic variables (/api/manager/logic/variable): stable, public Homey API.

Create and update send the variable object itself as the request body (root), like advanced flows.
"""

import copy
from typing import Any, Dict, List

import httpx

VARIABLE_PATH = "/api/manager/logic/variable"
LOGIC_SCOPE = "homey.logic"
VARIABLE_TYPES = ("boolean", "number", "string")

DEMO_VARIABLES: Dict[str, Dict[str, Any]] = {
    "var-vakantie": {"id": "var-vakantie", "name": "vakantie", "type": "boolean", "value": False},
    "var-doeltemp": {"id": "var-doeltemp", "name": "doeltemp", "type": "number", "value": 20.5},
    "var-modus": {"id": "var-modus", "name": "modus", "type": "string", "value": "thuis"},
}


def is_null_string(value: Any) -> bool:
    """LLMs often send the string "null" when they mean nothing; Homey would store it literally."""
    return isinstance(value, str) and value.strip().strip('"') == "null"


def validate_variable_value(var_type: Any, value: Any) -> List[str]:
    if var_type not in VARIABLE_TYPES:
        return [f"type must be one of {', '.join(VARIABLE_TYPES)}, got {var_type!r}"]
    ok = {
        "boolean": isinstance(value, bool),
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
        "string": isinstance(value, str) and not is_null_string(value),
    }[var_type]
    return [] if ok else [f"value {value!r} is not a valid {var_type}"]


def validate_variable(variable: Dict[str, Any]) -> List[str]:
    """Every problem with a {name, type, value} variable; empty list means it is safe to send."""
    name = variable.get("name")
    errors = []
    if not isinstance(name, str) or not name.strip() or is_null_string(name):
        errors.append("name must be a non-empty string")
    return errors + validate_variable_value(variable.get("type"), variable.get("value"))


def homey_error_text(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text
    if isinstance(body, dict):
        return str(body.get("error_description") or body.get("error") or body)
    return response.text


def raise_for_homey_error(response: httpx.Response, scope: str) -> None:
    """Show Homey's own reason to the model; it is usually the real cause."""
    if response.status_code in (401, 403):
        raise ValueError(
            f"Your API key lacks the {scope} scope — create a new key in my.homey.app with all "
            f"scopes. (Homey: {response.status_code} {homey_error_text(response)})"
        )
    if response.status_code in (400, 404, 409, 422):
        raise ValueError(
            f"Homey rejected the request ({response.status_code}): {homey_error_text(response)}"
        )
    response.raise_for_status()


def raise_if_invalid(what: str, errors: List[str]) -> None:
    if errors:
        raise ValueError(f"Invalid {what}:\n- " + "\n- ".join(errors))


class LogicAPI:
    def __init__(self, client: Any) -> None:
        self.client = client

    @property
    def _demo(self) -> bool:
        return bool(self.client.config.offline_mode or self.client.config.demo_mode)

    def _refuse_in_demo(self) -> None:
        # a fake success here would hide that nothing reached the Homey
        if self._demo:
            raise ValueError(
                "Variable writes are disabled in demo/offline mode (Homey not connected?)"
            )

    async def get_variables(self) -> Dict[str, Any]:
        if self._demo:
            return copy.deepcopy(DEMO_VARIABLES)
        response = await self.client.session.get(VARIABLE_PATH)
        raise_for_homey_error(response, LOGIC_SCOPE)
        result: Dict[str, Any] = response.json()
        return result

    async def get_variable(self, variable_id: str) -> Dict[str, Any]:
        if self._demo:
            if variable_id not in DEMO_VARIABLES:
                raise ValueError(f"Variable {variable_id} not found")
            return dict(DEMO_VARIABLES[variable_id])
        response = await self.client.session.get(f"{VARIABLE_PATH}/{variable_id}")
        if response.status_code == 404:
            raise ValueError(f"Variable {variable_id} not found")
        raise_for_homey_error(response, LOGIC_SCOPE)
        result: Dict[str, Any] = response.json()
        return result

    async def create_variable(
        self, name: str, var_type: str, value: Any, dry_run: bool = False
    ) -> Dict[str, Any]:
        variable = {"name": name, "type": var_type, "value": value}
        raise_if_invalid("variable", validate_variable(variable))
        if dry_run:
            return {"dry_run": True, "payload": variable}
        self._refuse_in_demo()
        response = await self.client.session.post(VARIABLE_PATH, json=variable)
        raise_for_homey_error(response, LOGIC_SCOPE)
        result: Dict[str, Any] = response.json()
        return result

    async def update_variable(
        self, variable_id: str, changes: Dict[str, Any], dry_run: bool = False
    ) -> Dict[str, Any]:
        """Change name and/or value; the type of an existing variable never changes."""
        current = await self.get_variable(variable_id)
        payload = {k: v for k, v in changes.items() if k in ("name", "value")}
        if not payload:
            raise ValueError("Nothing to update: give a name and/or value")
        raise_if_invalid("variable", validate_variable({**current, **payload}))
        if dry_run:
            return {"dry_run": True, "payload": payload}
        self._refuse_in_demo()
        response = await self.client.session.put(f"{VARIABLE_PATH}/{variable_id}", json=payload)
        raise_for_homey_error(response, LOGIC_SCOPE)
        result: Dict[str, Any] = response.json()
        return result

    async def delete_variable(self, variable_id: str) -> bool:
        self._refuse_in_demo()
        response = await self.client.session.delete(f"{VARIABLE_PATH}/{variable_id}")
        if response.status_code == 404:
            raise ValueError(f"Variable {variable_id} not found")
        raise_for_homey_error(response, LOGIC_SCOPE)
        return True
