"""What a NeoWiki record holds and what an import reads of it (docs/PLAN.md M7.9): a Schema's
whole shape for the agent, and the choice of linked records to read in full."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from echolot_app.agent.contracts import MAX_DATA_CHARS
from echolot_app.neowiki.client import NeoWikiNotFound
from echolot_app.neowiki.models import Schema
from echolot_app.neowiki.records import MAX_STEPS, Follow, normal_path
from echolot_app.neowiki.shape import (
    fitted,
    follow_text,
    schema_shape,
    shape,
    writable_text,
)

from .neowiki_fake import (
    BAROJA,
    BAROJA_BIRTH,
    BAROJA_NAME,
    BAROJA_NOTE,
    DONOSTI,
    GENDER,
    PERSON,
    SPAIN,
    linked_wiki,
)


async def test_the_shape_shows_parts_links_and_what_can_be_written() -> None:
    found = await schema_shape(linked_wiki().client(), "Person")
    assert found["write_back_can_set"] == ["Equivalent"]
    by_name = {p["name"]: p for p in found["properties"]}
    assert by_name["Equivalent"] == {
        "name": "Equivalent",
        "type": "url",
        "required": True,
        "write_back": True,
    }
    # a part of the record, with its fields; its name is the column's, not "Name · Name"
    assert by_name["Name"]["part_of_the_record"] == ["Name"]
    assert by_name["Name"]["fields"] == [{"name": "Name", "type": "text", "required": True}]
    # a link, which the write-back cannot set
    assert by_name["Gender"]["links_to"] == ["Gender Types"]
    assert "write_back" not in by_name["Gender"]
    # a link inside a part, by the column an import gives it
    (location,) = by_name["Birth"]["fields"]
    assert location["column"] == "Birth · Location of Birth"
    assert location["links_to"] == ["Place"]
    # every link by the path neowiki_import's follow names, and once per Schema what reading
    # such a record in full adds
    assert found["links"] == {"Gender": ["Gender Types"], "Birth · Location of Birth": ["Place"]}
    assert found["linked_records"] == {
        "Gender Types": ["URL (url)"],
        "Place": ["Equivalent (url)", "Located in (→ Place)"],
    }


async def test_a_shape_needs_the_schema_but_not_every_target() -> None:
    wiki = linked_wiki()
    wiki.schemas["Person"]["propertyDefinitions"]["Gender"]["targetSchemas"] = ["Gone Types"]
    found = await schema_shape(wiki.client(), "Person")
    gender = next(p for p in found["properties"] if p["name"] == "Gender")
    assert gender["links_to"] == ["Gone Types"] and "Gone Types" not in found["linked_records"]
    with pytest.raises(NeoWikiNotFound):
        await schema_shape(wiki.client(), "Gone")


def test_a_shape_too_long_for_the_agent_leaves_out_descriptions_then_linked_records() -> None:
    described = {"type": "text", "description": "x" * 150}
    found = {
        "schema": "Big",
        "properties": [{"name": f"P{i}", **described} for i in range(9)],
        "linked_records": {"Other": ["URL (url)"] * 40},
    }
    assert fitted(found, 100_000) == found
    without_descriptions = fitted(found, 1_000)
    assert without_descriptions["left_out"] == ["descriptions"]
    assert all("description" not in p for p in without_descriptions["properties"])
    assert without_descriptions["linked_records"] == found["linked_records"]
    smallest = fitted(found, 300)
    assert smallest["left_out"] == ["descriptions", "linked_records"]
    assert "linked_records" not in smallest


def test_the_workspace_block_names_what_can_be_written_and_what_was_read() -> None:
    assert writable_text(PERSON) == "Equivalent (url)"
    assert writable_text({"propertyDefinitions": {"Name": {"type": "relation"}}}) == (
        "nothing in this Schema"
    )
    assert follow_text(["*"]) == "every link one step away"
    assert follow_text(["*", "Member of Group · Location"]) == (
        "every link one step away, and Member of Group · Location"
    )
    assert follow_text(["Gender", "Birth · Location of Birth"]) == (
        "Gender, Birth · Location of Birth"
    )
    # a file imported before imports read linked records
    assert follow_text(None) == follow_text([]) == "none (their labels only)"


def test_which_links_an_import_reads() -> None:
    every = Follow.of(None)
    assert every.listed() == ["*"]
    assert every.opens("Gender", 0) and every.opens("Birth · Location of Birth", 0)
    assert not every.opens("Birth · Location of Birth · Located in", 1)  # one step only
    assert not Follow.of([]).opens("Gender", 0)
    chosen = Follow.of(["Member of Group > Location ", "", "Gender"])
    assert chosen.listed() == ["Gender", "Member of Group · Location"]
    # a chosen path reads the links on its way, and no others
    assert chosen.opens("Member of Group", 0) and chosen.opens("Member of Group · Location", 1)
    assert not chosen.opens("Member of Group · Founder", 1) and not chosen.opens("Birth", 0)
    assert not chosen.opens("Gender", MAX_STEPS)
    assert normal_path(" Birth·Location of Birth ") == "Birth · Location of Birth"


async def test_a_subject_with_its_relations() -> None:
    client = linked_wiki().client()
    found = await client.subject_with_relations(BAROJA)
    # his parts, what they and he point to; not what San Sebastián, on its own page, points to
    assert set(found) == {BAROJA, BAROJA_NAME, BAROJA_NOTE, BAROJA_BIRTH, GENDER, DONOSTI}
    assert SPAIN not in found
    assert found[BAROJA_BIRTH].page_id == found[BAROJA].page_id
    assert found[DONOSTI].page_id != found[BAROJA].page_id
    assert found[DONOSTI].label == "San Sebastián"
    with pytest.raises(NeoWikiNotFound):
        await client.subject_with_relations("sGoneSubjectAb1")


T23 = os.environ.get("ECHOLOT_T23_SCHEMAS")


@pytest.mark.skipif(not T23, reason="set ECHOLOT_T23_SCHEMAS to the schemas/ of a T2.3 checkout")
def test_echolots_schemas_have_a_shape() -> None:
    """ECHOLOT's Schemas (ECHOLOT-ECCCH/echolot-T2.3-semantic-interoperability, schemas/): each
    has a shape; a Person's write-back can set its Equivalent alone."""
    schemas = {
        path.stem: Schema.model_validate(json.loads(path.read_text(encoding="utf-8")))
        for path in sorted(Path(T23 or ".").glob("*.json"))
    }
    assert len(schemas) >= 72
    for name in schemas:
        found = shape(name, schemas)
        assert len(found["properties"]) == len(schemas[name].property_definitions), name
        # the agent gets it whole: a tool's answer is cut short past MAX_DATA_CHARS
        assert len(json.dumps(found, default=str, ensure_ascii=False)) < MAX_DATA_CHARS - 500
    person = shape("Person", schemas)
    assert person["write_back_can_set"] == ["Equivalent"]
    assert {"Gender", "Nationality", "Birth · Location of Birth"} <= set(person["links"])
