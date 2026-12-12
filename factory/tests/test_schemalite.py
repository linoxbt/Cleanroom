"""Phase 0: schemalite (AM-02) and the ticket schema (AM-01)."""

from __future__ import annotations

import json

import pytest

import schemalite as sl
from conftest import FACTORY

SCHEMA = json.loads((FACTORY / "schema" / "ticket.schema.json").read_text())

BASE = {"ticket_id": "T-1-1", "milestone": 1, "clause_ref": "R-1.2", "clause_quote": "q",
        "behavior_class": "idempotency", "observed": "o", "severity": "major", "level": 1,
        "attempt": 1}

TICKET_CASES = [
    ("level 1 minimal", BASE, True),
    ("level 1 with example", {**BASE, "example": "x"}, False),
    ("level 2 without example", {**BASE, "level": 2}, False),
    ("level 2 with example", {**BASE, "level": 2, "example": "x"}, True),
    ("stamped", {**BASE, "stamp": "WARDEN-OK v1 " + "a" * 64}, True),
    ("bad stamp", {**BASE, "stamp": "WARDEN-OK v1 zz"}, False),
    ("additional property", {**BASE, "foo": 1}, False),
    ("empty quote", {**BASE, "clause_quote": ""}, False),
    ("quote too long", {**BASE, "clause_quote": "q" * 601}, False),
    ("bad ticket id", {**BASE, "ticket_id": "T-1"}, False),
    ("milestone zero", {**BASE, "milestone": 0}, False),
    ("milestone bool", {**BASE, "milestone": True}, False),
    ("level true is not 1", {**BASE, "level": True}, False),
    ("unknown class", {**BASE, "behavior_class": "vibes"}, False),
    ("ruling ok", {**BASE, "ruling": "RL-3"}, True),
    ("ruling bad", {**BASE, "ruling": "R-3"}, False),
    ("missing observed", {k: v for k, v in BASE.items() if k != "observed"}, False),
    ("not an object", [BASE], False),
    ("integer as float", {**BASE, "attempt": 2.0}, True),
]


@pytest.mark.parametrize("name,ticket,expected", TICKET_CASES, ids=[c[0] for c in TICKET_CASES])
def test_ticket_schema(name, ticket, expected):
    assert sl.is_valid(ticket, SCHEMA) is expected, sl.validate(ticket, SCHEMA)


@pytest.mark.parametrize("name,ticket,expected", TICKET_CASES, ids=[c[0] for c in TICKET_CASES])
def test_cross_check_with_reference_validator(name, ticket, expected):
    jsonschema = pytest.importorskip("jsonschema")
    ref = jsonschema.Draft202012Validator(SCHEMA).is_valid(ticket)
    assert ref is sl.is_valid(ticket, SCHEMA) is expected


def test_fails_closed_on_unknown_keyword():
    with pytest.raises(sl.SchemaError, match="unsupported keyword"):
        sl.validate({}, {"type": "object", "patternProperties": {}})
    with pytest.raises(sl.SchemaError, match="unsupported keyword"):
        sl.validate({}, {"properties": {"a": {"format": "email"}}})


def test_additional_properties_only_false():
    with pytest.raises(sl.SchemaError):
        sl.check_schema({"additionalProperties": True})
    with pytest.raises(sl.SchemaError):
        sl.check_schema({"additionalProperties": {"type": "string"}})


def test_bad_schema_values():
    for bad in ({"type": "thing"}, {"required": "a"}, {"pattern": "("}, {"minLength": -1},
                {"enum": []}, {"minimum": "1"}, {"not": []}):
        with pytest.raises(sl.SchemaError):
            sl.check_schema(bad)


def test_keywords_ignore_other_types():
    assert sl.is_valid(5, {"minLength": 3, "pattern": "^a$", "required": ["x"]})
    assert sl.is_valid("abc", {"minimum": 10})


def test_pattern_is_search_not_match():
    assert sl.is_valid("xxabc", {"pattern": "abc"})
    assert not sl.is_valid("xxabc", {"pattern": "^abc"})


def test_length_counts_code_points():
    assert sl.is_valid("ééé", {"maxLength": 3})


def test_json_equality_rules():
    assert sl.is_valid(1.0, {"const": 1})
    assert not sl.is_valid(True, {"enum": [1]})
    assert not sl.is_valid(1, {"enum": [True]})
    assert sl.is_valid({"a": [1, 2]}, {"const": {"a": [1, 2]}})


def test_type_list_and_not():
    assert sl.is_valid(None, {"type": ["string", "null"]})
    assert not sl.is_valid("x", {"not": {"type": "string"}})
