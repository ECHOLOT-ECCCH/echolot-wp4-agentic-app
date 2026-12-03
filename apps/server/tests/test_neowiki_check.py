"""The per-record check (docs/PLAN.md M7.3): NeoWiki's codes and severities from a Schema."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from echolot_app.neowiki.check import RecordCheck, check, describe
from echolot_app.neowiki.models import Schema, Statement

PERSONISH = Schema.model_validate(
    {
        "propertyDefinitions": {
            "Equivalent": {"type": "url", "required": True},
            "Name": {
                "type": "text",
                "required": {"value": True, "severity": "error"},
                "maxLength": 5,
                "uniqueItems": True,
                "multiple": True,
            },
            "Born": {"type": "date"},
            "Kind": {"type": "select", "options": [{"id": "a"}], "multiple": False},
            "Age": {"type": "number", "minimum": 0, "maximum": {"value": 150, "severity": "error"}},
            "Member": {"type": "relation", "targetSchemas": ["Organization"], "multiple": False},
        }
    }
)


def found(statements: dict[str, Statement]) -> list[tuple[str | None, str, str, int | None]]:
    return [
        (v.property_name, v.code, v.severity, v.value_part_index)
        for v in check(PERSONISH, statements)
    ]


def test_missing_required_properties_with_their_severity() -> None:
    assert found({}) == [
        ("Equivalent", "required", "warning", None),
        ("Name", "required", "error", None),
    ]
    blank = {"Equivalent": Statement.of("url", []), "Name": Statement.of("text", ["  "])}
    assert found(blank) == found({})


def test_values_are_checked_the_way_neowiki_does() -> None:
    assert found(
        {
            "Equivalent": Statement.of(
                "url",
                [
                    "Q1",
                    "https://www.wikidata.org/entity/Q1",
                    "example.org/x",
                    "http://localhost:8080/a",
                ],
            ),
            "Name": Statement.of("text", ["Ana", "Too long", "Ana"]),
            "Born": Statement.of("date", ["2025-02-30", "1984", "1984-07", "84"]),
            "Kind": Statement.of("select", ["a", "b"]),
            "Age": Statement.of("number", 200),
            "Member": Statement.of("relation", [{"target": "sOne"}, {"target": "sTwo"}]),
        }
    ) == [
        ("Equivalent", "invalid-url", "error", 0),
        ("Name", "max-length", "warning", 1),
        ("Name", "unique", "warning", None),
        ("Born", "invalid-date", "error", 0),
        ("Born", "invalid-date", "error", 3),
        ("Kind", "invalid-option", "warning", 1),
        ("Kind", "single-value-only", "warning", None),
        ("Age", "max-value", "error", None),
        ("Member", "single-value-only", "warning", None),
    ]


def test_a_type_mismatch_is_the_only_report_for_its_property() -> None:
    statements = {
        "Equivalent": Statement.of("text", ["not even a url"]),
        "Name": Statement.of("text", ["Ana"]),
    }
    assert found(statements) == [("Equivalent", "type-mismatch", "error", None)]


def test_a_good_record_passes_and_unknown_properties_are_left_alone() -> None:
    statements = {
        "Equivalent": Statement.of("url", ["http://www.wikidata.org/entity/Q220980"]),
        "Name": Statement.of("text", ["Pío"]),
        "Nickname": Statement.of("text", ["not in the Schema"]),
    }
    assert RecordCheck(PERSONISH)(statements) == []


def test_describe_gives_the_agent_a_short_schema() -> None:
    first, second = describe(PERSONISH)[:2]
    assert first == {"name": "Equivalent", "type": "url", "required": True}
    assert second == {"name": "Name", "type": "text", "required": True, "multiple": True}


T23 = os.environ.get("ECHOLOT_T23_SCHEMAS")


@pytest.mark.skipif(not T23, reason="set ECHOLOT_T23_SCHEMAS to the schemas/ of a T2.3 checkout")
def test_echolots_schemas_load_and_check() -> None:
    """ECHOLOT's Schemas (ECHOLOT-ECCCH/echolot-T2.3-semantic-interoperability, schemas/):
    every one loads and builds its check; an empty record lacks exactly the required ones."""
    paths = sorted(Path(T23 or ".").glob("*.json"))
    assert len(paths) >= 72
    for path in paths:
        schema = Schema.model_validate(json.loads(path.read_text(encoding="utf-8")))
        required = {name for name, d in schema.property_definitions.items() if d.is_required}
        missing = {v.property_name for v in RecordCheck(schema)({}) if v.code == "required"}
        assert missing == required, path.name
