"""A deliberately small JSON Schema (Draft 2020-12 subset) validator.

Spec v1.1, AM-02. The standard library has no JSON Schema validator, and the
factory must run with no network and no third-party packages. This module
supports exactly the keywords the factory's schemas use, and **fails closed**:
a schema that uses any other keyword is rejected with SchemaError instead of
being half-checked.

Supported keywords:
    $schema, $id, title, description, $comment     (annotations, ignored)
    type, properties, required, additionalProperties (only the value false),
    pattern, minLength, maxLength, minimum, enum, const, if, then, else, not

Semantics follow the specification:
    * keywords that do not apply to the instance's type are ignored;
    * `pattern` uses re.search (patterns are not implicitly anchored);
    * string length is counted in code points;
    * booleans are never numbers, and 1 and true are not equal in enum/const;
    * an integer may be written as 1.0.
"""

from __future__ import annotations

import re
from typing import Any

ANNOTATIONS = {"$schema", "$id", "title", "description", "$comment"}
ASSERTIONS = {
    "type", "properties", "required", "additionalProperties", "pattern", "minLength",
    "maxLength", "minimum", "enum", "const", "if", "then", "else", "not",
}
SUPPORTED = ANNOTATIONS | ASSERTIONS
TYPES = {"object", "array", "string", "integer", "number", "boolean", "null"}


class SchemaError(Exception):
    """The schema itself is invalid or uses an unsupported keyword."""


# ------------------------------------------------------------------ schema check


def check_schema(schema: Any, path: str = "#") -> None:
    """Raise SchemaError unless `schema` uses only supported keywords, correctly."""
    if not isinstance(schema, dict):
        raise SchemaError(f"{path}: a schema must be an object")
    unknown = set(schema) - SUPPORTED
    if unknown:
        raise SchemaError(f"{path}: unsupported keyword(s): {', '.join(sorted(unknown))}")

    if "type" in schema:
        t = schema["type"]
        names = t if isinstance(t, list) else [t]
        if not names or any(n not in TYPES for n in names):
            raise SchemaError(f"{path}/type: invalid type {t!r}")
    if "properties" in schema:
        props = schema["properties"]
        if not isinstance(props, dict):
            raise SchemaError(f"{path}/properties: must be an object")
        for name, sub in props.items():
            check_schema(sub, f"{path}/properties/{name}")
    if "required" in schema:
        req = schema["required"]
        if not isinstance(req, list) or not all(isinstance(r, str) for r in req) or len(set(req)) != len(req):
            raise SchemaError(f"{path}/required: must be a list of unique strings")
    if "additionalProperties" in schema and schema["additionalProperties"] is not False:
        raise SchemaError(f"{path}/additionalProperties: only the value false is supported")
    if "pattern" in schema:
        if not isinstance(schema["pattern"], str):
            raise SchemaError(f"{path}/pattern: must be a string")
        try:
            re.compile(schema["pattern"])
        except re.error as exc:
            raise SchemaError(f"{path}/pattern: {exc}") from exc
    for key in ("minLength", "maxLength"):
        if key in schema:
            v = schema[key]
            if not _is_int(v) or v < 0:
                raise SchemaError(f"{path}/{key}: must be a non-negative integer")
    if "minimum" in schema and not _is_number(schema["minimum"]):
        raise SchemaError(f"{path}/minimum: must be a number")
    if "enum" in schema and (not isinstance(schema["enum"], list) or not schema["enum"]):
        raise SchemaError(f"{path}/enum: must be a non-empty list")
    for key in ("if", "then", "else", "not"):
        if key in schema:
            check_schema(schema[key], f"{path}/{key}")


# -------------------------------------------------------------------- validation


def validate(instance: Any, schema: dict) -> list[str]:
    """Return a list of error strings; empty means valid. Checks the schema first."""
    check_schema(schema)
    errors: list[str] = []
    _validate(instance, schema, "$", errors)
    return errors


def is_valid(instance: Any, schema: dict) -> bool:
    return not validate(instance, schema)


def _validate(inst: Any, schema: dict, path: str, errors: list[str]) -> None:
    if "type" in schema:
        t = schema["type"]
        names = t if isinstance(t, list) else [t]
        if not any(_type_matches(inst, n) for n in names):
            errors.append(f"{path}: expected type {'/'.join(names)}, got {_json_type(inst)}")
            return  # further keywords would only add noise

    if "enum" in schema and not any(_json_equal(inst, v) for v in schema["enum"]):
        errors.append(f"{path}: value not in enum")
    if "const" in schema and not _json_equal(inst, schema["const"]):
        errors.append(f"{path}: value does not equal const")

    if isinstance(inst, str):
        if "minLength" in schema and len(inst) < schema["minLength"]:
            errors.append(f"{path}: shorter than minLength {schema['minLength']}")
        if "maxLength" in schema and len(inst) > schema["maxLength"]:
            errors.append(f"{path}: longer than maxLength {schema['maxLength']}")
        if "pattern" in schema and re.search(schema["pattern"], inst) is None:
            errors.append(f"{path}: does not match pattern {schema['pattern']!r}")

    if _is_number(inst) and "minimum" in schema and inst < schema["minimum"]:
        errors.append(f"{path}: below minimum {schema['minimum']}")

    if isinstance(inst, dict):
        props = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in inst:
                errors.append(f"{path}: missing required property {name!r}")
        for name, value in inst.items():
            if name in props:
                _validate(value, props[name], f"{path}.{name}", errors)
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}: additional property {name!r} is not allowed")

    if "if" in schema:
        probe: list[str] = []
        _validate(inst, schema["if"], path, probe)
        branch = "then" if not probe else "else"
        if branch in schema:
            _validate(inst, schema[branch], path, errors)

    if "not" in schema:
        probe = []
        _validate(inst, schema["not"], path, probe)
        if not probe:
            errors.append(f"{path}: must not match the 'not' schema")


# ------------------------------------------------------------------------ helpers


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _type_matches(v: Any, name: str) -> bool:
    if name == "object":
        return isinstance(v, dict)
    if name == "array":
        return isinstance(v, list)
    if name == "string":
        return isinstance(v, str)
    if name == "boolean":
        return isinstance(v, bool)
    if name == "null":
        return v is None
    if name == "number":
        return _is_number(v)
    if name == "integer":
        return _is_int(v) or (isinstance(v, float) and v.is_integer())
    return False


def _json_type(v: Any) -> str:
    for name in ("null", "boolean", "integer", "number", "string", "array", "object"):
        if _type_matches(v, name):
            return name
    return type(v).__name__


def _json_equal(a: Any, b: Any) -> bool:
    """JSON equality: bools are distinct from numbers; 1 == 1.0; deep for containers."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if _is_number(a) and _is_number(b):
        return a == b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_json_equal(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_json_equal(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b
