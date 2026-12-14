"""The NeoWiki client against a NeoWiki 0.1.1 in memory (docs/PLAN.md M7.1)."""

from __future__ import annotations

import json

import httpx
import pytest

from echolot_app.neowiki.client import (
    NeoWikiAuthError,
    NeoWikiClient,
    NeoWikiError,
    NeoWikiNotFound,
    NeoWikiUnreachable,
)
from echolot_app.neowiki.models import Statement

from .neowiki_fake import (
    ACCOUNT,
    BAROJA,
    BAROJA_NAME,
    BAROJA_NOTE,
    BASE,
    PASSWORD,
    UNAMUNO,
    USER,
    FakeNeoWiki,
    person_wiki,
)

WIKIDATA = "http://www.wikidata.org/entity/Q220980"


async def test_sign_in_with_a_bot_password() -> None:
    wiki = person_wiki()
    client = wiki.client()
    assert await client.login(USER, PASSWORD) == ACCOUNT
    assert client.user == ACCOUNT
    login = next(r for r in wiki.requests if r.method == "POST")
    assert PASSWORD not in str(login.url)  # in the form body, never in the address
    assert all(r.headers["User-Agent"].startswith("ECHOLOT-workbench") for r in wiki.requests)


async def test_a_wrong_password_is_refused_with_the_wikis_reason() -> None:
    client = person_wiki().client()
    with pytest.raises(NeoWikiAuthError, match="Incorrect username or password"):
        await client.login(USER, "not the password")


async def test_writing_needs_a_sign_in_first() -> None:
    wiki = person_wiki()
    client = wiki.client()
    with pytest.raises(NeoWikiAuthError, match="Sign in"):
        await client.set_statement(
            BAROJA, "Equivalent", Statement.of("url", [WIKIDATA]), comment="x"
        )
    assert wiki.requests == []


async def test_a_schema_with_its_constraints() -> None:
    wiki = person_wiki()
    wiki.add_schema(
        "Strict",
        {
            "propertyDefinitions": {
                "Year": {"type": "number", "minimum": {"value": 1000, "severity": "error"}}
            }
        },
    )
    client = wiki.client()
    person = await client.schema("Person")
    equivalent = person.property_definitions["Equivalent"]
    assert equivalent.type == "url" and equivalent.is_required and not equivalent.is_multiple
    assert equivalent.required is not None and equivalent.required.severity == "warning"
    assert person.property_definitions["Name"].target_schemas == ["Name"]
    assert (await client.schema("Name")).subjects_are_dependent
    year = (await client.schema("Strict")).property_definitions["Year"]
    assert year.minimum is not None and (year.minimum.value, year.minimum.severity) == (
        1000,
        "error",
    )
    with pytest.raises(NeoWikiNotFound, match="no Schema named 'Place'"):
        await client.schema("Place")


async def test_schema_names_come_page_by_page() -> None:
    wiki = FakeNeoWiki()
    for i in range(60):
        wiki.add_schema(f"Schema {i:02d}", {"propertyDefinitions": {}})
    names = await wiki.client().schema_names()
    assert len(names) == 60 and names[0] == "Schema 00"
    assert sum(1 for r in wiki.requests if r.url.path.endswith("/schemas")) == 2


async def test_the_subjects_of_a_schema_page_by_page() -> None:
    wiki = person_wiki()
    client = wiki.client()
    summaries = [s async for s in client.subjects("Person", page_size=1)]
    assert [s.id for s in summaries] == [UNAMUNO, BAROJA]  # newest first
    assert summaries[1].page_title == "Pío Baroja" and summaries[1].schema_name == "Person"
    assert [s async for s in client.subjects("Place")] == []


async def test_a_subject_and_the_subjects_on_its_page() -> None:
    wiki = person_wiki()
    client = wiki.client()
    baroja = await client.subject(BAROJA)
    assert baroja.label == "Pío Baroja" and baroja.page_title == "Pío Baroja"
    assert [r.target for r in baroja.statements["Name"].relations()] == [BAROJA_NAME]
    assert baroja.page_id is not None
    page = await client.page_subjects(baroja.page_id)
    assert page.main_subject_id == BAROJA
    dependents = {s.id: s for s in page.dependents_of(BAROJA)}
    assert set(dependents) == {BAROJA_NAME, BAROJA_NOTE}
    assert dependents[BAROJA_NAME].statements["Name"].value == ["Pío Baroja"]
    assert await client.page_revision(baroja.page_id) == wiki.pages[baroja.page_id]["revision"]
    with pytest.raises(NeoWikiNotFound):
        await client.subject("sNoSuchSubject1")
    with pytest.raises(NeoWikiError, match="Invalid Subject ID"):
        await client.subject("not-an-id")


async def test_the_dry_run_answers_violations_and_saves_nothing() -> None:
    wiki = person_wiki()
    client = wiki.client()
    page_id, _ = wiki.find(BAROJA) or (0, None)
    revision = wiki.pages[page_id]["revision"]
    current = (await client.subject(BAROJA)).statements

    missing = await client.validate(BAROJA, current)
    assert [(v.property_name, v.code, v.severity) for v in missing] == [
        ("Equivalent", "required", "warning")
    ]
    bare = await client.validate(
        BAROJA, {**current, "Equivalent": Statement.of("url", ["Q220980"])}
    )
    assert [(v.code, v.severity, v.value_part_index) for v in bare] == [("invalid-url", "error", 0)]
    assert (
        await client.validate(BAROJA, {**current, "Equivalent": Statement.of("url", [WIKIDATA])})
        == []
    )
    assert wiki.pages[page_id]["revision"] == revision and wiki.writes == []


async def test_writing_one_statement_leaves_the_others() -> None:
    wiki = person_wiki()
    client = wiki.client()
    await client.login(USER, PASSWORD)
    page_id, _ = wiki.find(BAROJA) or (0, None)
    before = wiki.pages[page_id]["revision"]

    result = await client.set_statement(
        BAROJA, "Equivalent", Statement.of("url", [WIKIDATA]), comment="ECHOLOT workbench, run 1"
    )
    assert result.status == "updated" and result.violations == []
    assert result.subject is not None
    assert result.subject.statements["Equivalent"].value == [WIKIDATA]
    assert set(result.subject.statements) == {"Name", "Statement", "Equivalent"}
    assert wiki.pages[page_id]["revision"] > before
    assert wiki.writes[-1]["comment"] == "ECHOLOT workbench, run 1"
    put = next(r for r in wiki.requests if r.method == "PUT")
    assert put.url.path.endswith("/subject/sBarojaPerson12/statements/Equivalent")
    assert put.headers["X-CSRF-TOKEN"] == wiki.csrf
    assert json.loads(put.content)["statement"] == {"propertyType": "url", "value": [WIKIDATA]}


async def test_without_enforcement_the_wiki_stores_errors_and_reports_them() -> None:
    # NeoWiki 0.1.1's default: the answer lists the violations, the value is stored anyway
    wiki = person_wiki()
    client = wiki.client()
    await client.login(USER, PASSWORD)
    result = await client.set_statement(
        BAROJA, "Equivalent", Statement.of("url", ["not a url"]), comment="x"
    )
    assert [(v.code, v.severity) for v in result.violations] == [("invalid-url", "error")]
    assert wiki.writes and wiki.writes[-1]["statement"]["value"] == ["not a url"]


async def test_with_enforcement_the_wiki_refuses_new_errors() -> None:
    wiki = person_wiki(enforce=True)
    client = wiki.client()
    await client.login(USER, PASSWORD)
    with pytest.raises(NeoWikiError, match="422: The edit has violations"):
        await client.set_statement(
            BAROJA, "Equivalent", Statement.of("url", ["not a url"]), comment="x"
        )
    assert wiki.writes == []


async def test_a_lost_edit_token_is_a_refusal() -> None:
    wiki = person_wiki()
    client = wiki.client()
    await client.login(USER, PASSWORD)
    client._csrf = "stale+\\"  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(NeoWikiAuthError, match="requires a CSRF token"):
        await client.set_statement(
            UNAMUNO, "Equivalent", Statement.of("url", [WIKIDATA]), comment="x"
        )


async def test_the_rate_limit_is_waited_out() -> None:
    wiki = person_wiki()
    wiki.rate_limited = 2
    assert (await wiki.client().schema("Person")).description == "An individual human person."
    wiki.rate_limited = 3
    with pytest.raises(NeoWikiError, match="answered 429"):
        await wiki.client(retries=2).schema("Person")


async def test_an_unreachable_wiki_says_so() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    client = NeoWikiClient(BASE, http=httpx.AsyncClient(transport=httpx.MockTransport(down)))
    with pytest.raises(NeoWikiUnreachable, match=f"NeoWiki at {BASE} did not answer"):
        await client.schema("Person")


async def test_an_answer_of_another_shape_fails_at_the_boundary() -> None:
    wiki = person_wiki()
    page_id, subject = wiki.find(BAROJA) or (0, {})
    subject["statements"]["Name"] = {"propertyType": "relation", "value": BAROJA_NAME}  # not a list
    with pytest.raises(NeoWikiError, match=r"expected shape \(statements\.Name"):
        await wiki.client().subject(BAROJA)
    assert page_id


def test_statements_go_out_as_neowiki_takes_them() -> None:
    relation = Statement.of("relation", [{"target": BAROJA_NAME}])
    assert relation.wire() == {"propertyType": "relation", "value": [{"target": BAROJA_NAME}]}
    assert Statement.of("number", 3).wire() == {"propertyType": "number", "value": 3}
    with pytest.raises(ValueError, match="list of strings"):
        Statement.of("url", WIKIDATA)
    with pytest.raises(ValueError, match="must be a number"):
        Statement.of("number", True)
    assert Statement.of("someFutureType", {"x": 1}).value == {"x": 1}  # kept as it is
