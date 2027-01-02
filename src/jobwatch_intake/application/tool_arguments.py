"""Layer: application.
Role: Check the arguments of a write against the input schema of its tool, before it is called.
It knows the schema words the Jobwatch tools use and refuses a type it does not know.
Depends on: the standard library.
"""

from __future__ import annotations

from typing import Any, Mapping

_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "array": (list,),
    "object": (dict,),
    "null": (type(None),),
}


def _fits(schema: Mapping[str, Any], value: Any) -> bool:
    if "anyOf" in schema:
        return any(_fits(option, value) for option in schema["anyOf"])
    kind = schema.get("type")
    if kind is not None:
        expected = _TYPES.get(kind) if isinstance(kind, str) else None
        if expected is None or not isinstance(value, expected):
            return False
        if isinstance(value, bool) and kind != "boolean":
            return False
    if "enum" in schema and value not in schema["enum"]:
        return False
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            return False
        if len(value) > schema.get("maxLength", len(value)):
            return False
    return True


def argument_problem(schema: Mapping[str, Any], arguments: Mapping[str, Any]) -> str:
    """"" when the arguments fit. The text names parameters, never their values."""
    properties = schema.get("properties", {})
    missing = sorted(set(schema.get("required", ())) - set(arguments))
    if missing:
        return f"the tool needs {', '.join(missing)}"
    if set(arguments) - set(properties):
        return "the tool does not take every one of these parameters"
    for name, value in arguments.items():
        if not _fits(properties[name], value):
            return f"{name} does not fit the tool's input schema"
    return ""
