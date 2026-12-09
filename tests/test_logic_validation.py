import pytest

from homey_mcp.client.logic import validate_variable, validate_variable_value


@pytest.mark.parametrize(
    "var_type, value",
    [
        ("boolean", True),
        ("boolean", False),
        ("number", 0),
        ("number", 21.5),
        ("number", -3),
        ("string", ""),
        ("string", "thuis"),
    ],
)
def test_valid_values(var_type, value):
    assert validate_variable_value(var_type, value) == []


@pytest.mark.parametrize(
    "var_type, value",
    [
        ("boolean", "true"),
        ("boolean", 1),
        ("number", True),
        ("number", "5"),
        ("number", None),
        ("string", 5),
        ("string", None),
        ("string", "null"),
        ("string", '"null"'),
    ],
)
def test_wrong_values(var_type, value):
    assert validate_variable_value(var_type, value)


def test_unknown_type():
    assert "type must be one of" in validate_variable_value("integer", 5)[0]


@pytest.mark.parametrize("name", [None, "", "   ", "null", '"null"', 5])
def test_bad_names(name):
    assert "name must be" in validate_variable({"name": name, "type": "boolean", "value": True})[0]


def test_valid_variable():
    assert validate_variable({"name": "vakantie", "type": "boolean", "value": False}) == []
