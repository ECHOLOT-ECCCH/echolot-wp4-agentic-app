"""Records that hold records (docs/PLAN.md M7.10): their paths, flat rows and compact form."""

from __future__ import annotations

import pytest

from echolot_app import tree

PERSON = {
    "Label": "Pío Baroja",
    "Equivalent": "http://www.wikidata.org/entity/Q220980",
    "Name": [{"Name": "Pío Baroja", "_neowiki": {"subject": "s1"}}],
    "Identifier": [
        {"Type": "VIAF", "Value": "71394592"},
        {"Type": "GND", "Value": "118652508"},
    ],
    "Gender": [{"Label": "male", "URL": "http://www.wikidata.org/entity/Q6581097"}],
    "Birth": [
        {
            "Location of Birth": [
                {"Label": "San Sebastián", "Located in": [{"Label": "Spain"}]},
            ],
            "Note": "",
        }
    ],
    "_neowiki": {"subject": "s0"},
}


def test_a_tree_flattens_to_the_paths_a_table_would_give_it() -> None:
    assert tree.flatten(PERSON) == {
        "Label": ["Pío Baroja"],
        "Equivalent": ["http://www.wikidata.org/entity/Q220980"],
        # a field named like the part holding it is the part's path
        "Name": ["Pío Baroja"],
        "Identifier · Type": ["VIAF", "GND"],
        "Identifier · Value": ["71394592", "118652508"],
        # a linked record's label is the link's own path, its fields follow under it
        "Gender": ["male"],
        "Gender · URL": ["http://www.wikidata.org/entity/Q6581097"],
        "Birth · Location of Birth": ["San Sebastián"],
        "Birth · Location of Birth · Located in": ["Spain"],
    }
    flat = tree.flat_text(PERSON)
    assert flat["Identifier · Type"] == "VIAF; GND"
    assert "_neowiki" not in flat and "Birth · Note" not in flat


def test_paths_of_many_records_keep_their_first_order() -> None:
    other = {"Label": "x", "Nickname": "y", "Gender": [{"Label": "female"}]}
    assert tree.paths([other, PERSON])[:4] == ["Label", "Nickname", "Gender", "Equivalent"]
    assert tree.paths([PERSON], limit=2) == ["Label", "Equivalent"]


def test_nested_or_not() -> None:
    assert tree.is_nested(PERSON)
    assert not tree.is_nested({"name": "x", "tags": ["a", "b"], "_neowiki": {"subject": "s"}})
    assert tree.is_nested({"place": {"name": "Bilbao"}})


def test_the_fields_a_record_list_shows() -> None:
    available = ["Label", "Equivalent", "Name", "Gender · URL"]
    assert tree.chosen_columns(available, ["Gender · URL", " Name", "Gender · URL"]) == [
        "Gender · URL",
        "Name",
    ]
    with pytest.raises(ValueError, match="'Nope'"):
        tree.chosen_columns(available, ["Nope"])
    # the label first, then the chosen fields, or the first few when none are chosen
    assert tree.list_columns({"paths": available, "list_columns": ["Name"]}) == ["Label", "Name"]
    assert tree.list_columns({"paths": available}) == [
        "Label",
        "Equivalent",
        "Name",
        "Gender · URL",
    ]
    assert tree.list_columns({"paths": ["a", "b"], "list_columns": []}) == []


def test_the_model_sees_a_record_without_bookkeeping_or_empty_fields() -> None:
    assert tree.compact(PERSON["Birth"]) == [
        {"Location of Birth": [{"Label": "San Sebastián", "Located in": [{"Label": "Spain"}]}]}
    ]
    assert tree.compact({"a": [], "b": {"_c": 1}, "d": None, "e": 0}) == {"e": 0}
