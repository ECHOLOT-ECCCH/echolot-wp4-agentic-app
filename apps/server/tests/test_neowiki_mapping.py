"""The mapping (docs/PLAN.md M7.11): where a row's field is, what a template gives, and the
values a field takes."""

from __future__ import annotations

import pytest

from echolot_app.neowiki.mapping import (
    MappingError,
    MappingRow,
    check_names,
    check_rows,
    fill,
    resolve,
    statement_for,
    texts_of,
)
from echolot_app.neowiki.models import PropertyDefinition, Schema

SCHEMAS = {
    "Person": Schema.model_validate(
        {
            "propertyDefinitions": {
                "Equivalent": {"type": "url"},
                "Name": {"type": "relation", "targetSchemas": ["Name"]},
                "Birth": {"type": "relation", "targetSchemas": ["Birth"]},
                "Gender": {"type": "relation", "targetSchemas": ["Gender Types"]},
            }
        }
    ),
    "Name": Schema.model_validate(
        {"subjectsAreDependent": True, "propertyDefinitions": {"Name": {"type": "text"}}}
    ),
    "Birth": Schema.model_validate(
        {
            "subjectsAreDependent": True,
            "propertyDefinitions": {
                "Date": {"type": "date"},
                "Location of Birth": {"type": "relation", "targetSchemas": ["Place"]},
            },
        }
    ),
    "Gender Types": Schema.model_validate({"propertyDefinitions": {"URL": {"type": "url"}}}),
    "Place": Schema.model_validate({"propertyDefinitions": {"Equivalent": {"type": "url"}}}),
}


def test_a_row_names_a_value_of_the_record_or_of_its_parts() -> None:
    own = resolve("Equivalent", "Person", SCHEMAS)
    assert (own.kind, own.steps, own.schema, own.property) == ("value", (), "Person", "Equivalent")
    # a part named like its one field is that field
    name = resolve("Name", "Person", SCHEMAS)
    assert (name.kind, name.schema, name.property) == ("value", "Name", "Name")
    assert [s.property for s in name.steps] == ["Name"]
    assert resolve("Name > Name", "Person", SCHEMAS).steps == name.steps
    date = resolve("Birth · Date", "Person", SCHEMAS)
    assert (date.kind, date.schema, [s.schema for s in date.steps]) == ("value", "Birth", ["Birth"])
    assert resolve("Birth", "Person", SCHEMAS).kind == "part"
    assert resolve("Birth · Location of Birth", "Person", SCHEMAS).kind == "link"
    assert resolve("Gender", "Person", SCHEMAS).kind == "link"
    with pytest.raises(MappingError, match="links to records on other pages"):
        resolve("Gender · URL", "Person", SCHEMAS)
    with pytest.raises(MappingError, match="Birth has no field 'Place'"):
        resolve("Birth · Place", "Person", SCHEMAS)
    with pytest.raises(MappingError, match="Date is a value of Birth, not a part"):
        resolve("Birth · Date · Year", "Person", SCHEMAS)


def test_rows_are_checked_together() -> None:
    rows = [MappingRow(field="Equivalent", value="{qid}"), MappingRow(field="Birth · Date")]
    with pytest.raises(MappingError) as found:
        check_rows(rows, "Person", SCHEMAS)
    assert str(found.value) == "row 2 (Birth · Date): no value, and nothing to remove"
    remove = MappingRow(field="Birth · Date", if_empty="remove")
    assert [t.property for t in check_rows([rows[0], remove], "Person", SCHEMAS)] == [
        "Equivalent",
        "Date",
    ]
    with pytest.raises(MappingError, match=r"no output column or field named \{qdi\}"):
        check_names([MappingRow(field="Equivalent", value="{qdi}")], ["qid"], ["Label"])
    check_names(
        [MappingRow(field="Equivalent", value="{qid} {Birth>Date}")], ["qid"], ["Birth · Date"]
    )


def test_a_template_gives_none_one_or_several_values() -> None:
    values = {"qid": "Q1", "none": None, "qids": ["Q2", "Q3"], "n": 7, "obj": {"a": 1}}
    lookup = values.get
    entity = "http://www.wikidata.org/entity/{qid}"
    assert fill(entity, lookup) == ["http://www.wikidata.org/entity/Q1"]
    assert fill("{ qid }/{n}", lookup) == ["Q1/7"]
    assert fill("http://www.wikidata.org/entity/{none}", lookup) == []
    assert fill("x{qids}", lookup) == ["xQ2", "xQ3"]
    assert fill("fixed text", lookup) == ["fixed text"] and fill("  ", lookup) == []
    with pytest.raises(MappingError, match="both hold several values"):
        fill("{qids}{qids2}", {"qids": ["a", "b"], "qids2": ["c", "d"]}.get)
    with pytest.raises(MappingError, match="holds an object"):
        fill("{obj}", lookup)


def test_values_take_the_property_s_type() -> None:
    def kind(type_: str, **more: object) -> PropertyDefinition:
        return PropertyDefinition.model_validate({"type": type_, **more})

    assert statement_for(kind("url"), ["http://a"]).wire() == {
        "propertyType": "url",
        "value": ["http://a"],
    }
    assert statement_for(kind("number"), ["1872"]).value == 1872
    assert statement_for(kind("number"), ["2,5"]).value == 2.5
    assert statement_for(kind("boolean"), ["Yes"]).value is True
    select = kind("select", options=[{"id": "m", "label": "male"}, {"id": "f"}])
    assert statement_for(select, ["male", "f"]).value == ["m", "f"]
    words = statement_for(kind("monolingualText"), ["Donostia (eu)", "San Sebastián@es"])
    assert texts_of(words.wire()["value"], "monolingualText") == [
        "Donostia (eu)",
        "San Sebastián (es)",
    ]
    with pytest.raises(MappingError, match="needs its language"):
        statement_for(kind("monolingualText"), ["Donostia"])
    with pytest.raises(MappingError, match="not a number"):
        statement_for(kind("number"), ["many"])
    with pytest.raises(MappingError, match="writing a relation value is not supported"):
        statement_for(kind("relation"), ["x"])
    assert texts_of(1872.0, "number") == ["1872"] and texts_of(None, "url") == []


def test_a_part_row_sets_the_part_s_fields_and_picks_it_by_some() -> None:
    # a copy: the module's Schemas stay as the other tests know them
    schemas = {
        **{name: schema.model_copy(deep=True) for name, schema in SCHEMAS.items()},
        "Identifier": Schema.model_validate(
            {
                "subjectsAreDependent": True,
                "propertyDefinitions": {
                    "Identifier": {"type": "text"},
                    "Identifier Type": {"type": "relation", "targetSchemas": ["Identifier Types"]},
                },
            }
        ),
        "Identifier Types": Schema.model_validate({"propertyDefinitions": {}}),
    }
    schemas["Person"].property_definitions["Identifier"] = PropertyDefinition.model_validate(
        {"type": "relation", "targetSchemas": ["Identifier"]}
    )
    part = MappingRow(
        field="Identifier",
        fields={"Identifier": "{viaf}", "Identifier Type": "VIAF"},
        match=["Identifier Type"],
    )
    [target] = check_rows([part], "Person", schemas)
    assert (target.kind, target.part) == ("part", "Identifier")
    assert [name for name, _ in target.part_fields] == ["Identifier", "Identifier Type"]
    # without fields, a part named like its field is that field
    assert resolve("Identifier", "Person", schemas).kind == "value"

    def problem(row: MappingRow) -> str:
        with pytest.raises(MappingError) as found:
            check_rows([row], "Person", schemas)
        return str(found.value)

    assert problem(MappingRow(field="Birth", value="x")).endswith("give the part's fields")
    assert problem(MappingRow(field="Identifier", fields={"Number": "1"})).endswith(
        "Identifier has no field 'Number'"
    )
    assert problem(part.model_copy(update={"match": ["Source"]})).endswith(
        "match names fields the row does not set: Source"
    )
    assert problem(MappingRow(field="Equivalent", value="x", match=["a"])).endswith(
        "only a part has fields to set"
    )
    assert part.stored()["fields"] == {"Identifier": "{viaf}", "Identifier Type": "VIAF"}
    assert "fields" not in MappingRow(field="Equivalent", value="x").stored()
