"""NeoWiki in the app (docs/PLAN.md M7.2 to M7.5): the account, Schemas, import and write-back,
against a NeoWiki 0.1.1 in memory."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select

from echolot_app import tree
from echolot_app.db import FileKind, NeoWikiAccount, NeoWikiWriteback, Run, Script
from echolot_app.neowiki.service import mark_interrupted
from echolot_app.routers.files import store_upload
from echolot_app.settings import Settings
from echolot_app.state import AppState

from .conftest import Workspace, upload
from .neowiki_fake import (
    BAROJA,
    BAROJA_NAME,
    BASE,
    GENDER,
    PASSWORD,
    SPAIN,
    UNAMUNO,
    USER,
    FakeNeoWiki,
    linked_wiki,
    person_wiki,
)

ENTITY = "http://www.wikidata.org/entity/{value}"
RECORD = "https://wiki.example.org/wiki/Special:Subject/"  # the fake's own address form
EQUIVALENT = {"property": "Equivalent", "column": "qid", "template": ENTITY}


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        data_dir=tmp_path / "data",
        model_provider="test",
        model_id="test",
        enable_test_model=True,
        public_url="http://testserver",
        neowiki_url=BASE,
    )


@pytest.fixture
def wiki(state: AppState) -> FakeNeoWiki:
    fake = person_wiki()
    use(state, fake)
    return fake


def use(state: AppState, fake: FakeNeoWiki) -> None:
    state.neowiki_transport = httpx.MockTransport(fake.handler)
    state.neowiki_pace_s = 0


async def sign_up(client: httpx.AsyncClient) -> None:
    response = await client.put(
        "/api/me/neowiki-account", json={"username": USER, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text


async def import_persons(client: httpx.AsyncClient, wid: uuid.UUID, **body: Any) -> dict[str, Any]:
    response = await client.post(
        f"/api/workspaces/{wid}/files/neowiki", json={"schema_name": "Person", **body}
    )
    assert response.status_code == 201, response.text
    return response.json()


async def records(client: httpx.AsyncClient, wid: uuid.UUID, fid: str) -> list[dict[str, Any]]:
    page = await client.get(f"/api/workspaces/{wid}/files/{fid}/records", params={"limit": 50})
    return [r["record"] for r in page.json()["records"]]


async def subject_rows(client: httpx.AsyncClient, wid: uuid.UUID, fid: str) -> dict[str, int]:
    return {r["_neowiki"]["subject"]: i for i, r in enumerate(await records(client, wid, fid))}


async def _chunks(body: bytes) -> AsyncIterator[bytes]:
    yield body


async def finished_run(
    state: AppState,
    wid: uuid.UUID,
    input_file_id: str,
    outputs: dict[int, dict[str, Any]],
) -> uuid.UUID:
    """A run over the file that has ended with these outputs per row: the script's accepted
    value in "qid", say, as an agreed rule decided it."""
    lines = "".join(
        json.dumps({"_row": row, "_status": "ok", "_error": None, "_ms": 5, **out}) + "\n"
        for row, out in outputs.items()
    ).encode()
    async with state.db.session_factory() as db:
        latest = await db.scalar(select(func.max(Script.version)).where(Script.workspace_id == wid))
        script = Script(
            workspace_id=wid,
            version=(latest or 0) + 1,
            code="def process(r, ctx): ...",
            sha256="0" * 64,
            author="user",
        )
        db.add(script)
        await db.flush()
        result = await store_upload(
            db,
            state.storage,
            wid,
            "result.jsonl",
            _chunks(lines),
            "application/x-ndjson",
            kind=FileKind.RESULT,
        )
        run = Run(
            workspace_id=wid,
            script_id=script.id,
            input_file_id=uuid.UUID(input_file_id),
            status="done",
            executor="local",
            submitted_by="user",
            result_file_id=result.id,
        )
        db.add(run)
        await db.commit()
        return run.id


async def write_back(
    client: httpx.AsyncClient,
    state: AppState,
    wid: uuid.UUID,
    run_id: uuid.UUID,
    mapping: dict[str, Any],
) -> dict[str, Any]:
    started = await client.post(f"/api/workspaces/{wid}/runs/{run_id}/neowiki/writes", json=mapping)
    assert started.status_code == 202, started.text
    await asyncio.gather(*state.tasks)
    done = await client.get(
        f"/api/workspaces/{wid}/runs/{run_id}/neowiki/writes/{started.json()['id']}"
    )
    return done.json()


async def report(client: httpx.AsyncClient, wid: uuid.UUID, file_id: str) -> list[dict[str, Any]]:
    return await records(client, wid, file_id)


# -- the account ----------------------------------------------------------------------------------


async def test_the_account_is_checked_stored_encrypted_and_removed(
    client: httpx.AsyncClient, state: AppState, wiki: FakeNeoWiki
) -> None:
    status = (await client.get("/api/neowiki")).json()
    assert status == {"enabled": True, "url": BASE, "account": None}

    refused = await client.put(
        "/api/me/neowiki-account", json={"username": USER, "password": "nope"}
    )
    assert (
        refused.status_code == 400 and "Incorrect username or password" in refused.json()["detail"]
    )

    saved = await client.put(
        "/api/me/neowiki-account", json={"username": USER, "password": PASSWORD}
    )
    assert saved.status_code == 200 and saved.json()["username"] == USER
    assert PASSWORD not in saved.text
    async with state.db.session_factory() as db:
        [stored] = (await db.execute(select(NeoWikiAccount))).scalars().all()
    assert PASSWORD not in stored.encrypted_password
    assert state.secret_box.decrypt(stored.encrypted_password) == PASSWORD
    assert (await client.get("/api/neowiki")).json()["account"]["username"] == USER

    tested = await client.post("/api/me/neowiki-account/test")
    assert tested.status_code == 200 and tested.json()["last_used_at"]

    assert (await client.delete("/api/me/neowiki-account")).status_code == 204
    assert (await client.get("/api/neowiki")).json()["account"] is None
    assert (await client.delete("/api/me/neowiki-account")).status_code == 404


async def test_without_a_wiki_or_an_account_it_says_what_is_missing(
    client: httpx.AsyncClient, state: AppState, wiki: FakeNeoWiki
) -> None:
    no_account = await client.get("/api/neowiki/schemas")
    assert no_account.status_code == 409 and "bot password" in no_account.json()["detail"]
    state.settings.neowiki_url = None
    off = await client.put("/api/me/neowiki-account", json={"username": USER, "password": PASSWORD})
    assert off.status_code == 409 and "ECHO_NEOWIKI_URL" in off.json()["detail"]
    assert (await client.get("/api/neowiki")).json()["enabled"] is False


async def test_schemas_and_their_properties(client: httpx.AsyncClient, wiki: FakeNeoWiki) -> None:
    await sign_up(client)
    assert (await client.get("/api/neowiki/schemas")).json() == ["Name", "Person", "Statement"]
    person = (await client.get("/api/neowiki/schemas/Person")).json()
    assert person["dependent"] is False and person["write_back_can_set"] == ["Equivalent"]
    assert {
        "name": "Equivalent",
        "type": "url",
        "required": True,
        "write_back": True,
    } in person["properties"]
    assert person["links"] == {} and person["linked_records"] == {}
    assert (await client.get("/api/neowiki/schemas/Place")).status_code == 404


# -- import ---------------------------------------------------------------------------------------


async def test_import_reads_subjects_as_trees(
    client: httpx.AsyncClient, wiki: FakeNeoWiki, workspace: Workspace
) -> None:
    await sign_up(client)
    file = await import_persons(client, workspace.id)
    meta, origin = file["meta"], file["meta"]["neowiki"]
    assert file["kind"] == "input" and meta["record_count"] == 2
    assert (origin["schema"], origin["wiki"], origin["count"], origin["complete"]) == (
        "Person",
        BASE,
        2,
        True,
    )
    assert origin["records"] == "tree"
    assert origin["subject_url"] == RECORD + "{id}"
    assert sorted(origin["schemas"]) == ["Name", "Person", "Statement"]
    assert origin["check"] == {
        "records_wanting": 1,
        "violations": [
            {"property": "Equivalent", "code": "required", "severity": "warning", "records": 1}
        ],
    }
    # the record's fields, without the write-back's bookkeeping, and where its values sit
    assert meta["columns"] == ["Label", "Name", "Equivalent", "Statement", "NeoWiki record"]
    assert meta["hidden_columns"] == ["_neowiki"]
    assert meta["nested"] is True
    assert meta["paths"] == ["Label", "Name", "Equivalent", "Statement", "NeoWiki record"]
    # the record's own values first in the list: where reconciliation's URIs go
    assert meta["list_columns"] == ["Equivalent", "Name", "Statement"]
    unamuno, baroja = await records(client, workspace.id, file["id"])
    assert unamuno["Label"] == "Miguel de Unamuno"
    assert unamuno["Equivalent"] == "http://www.wikidata.org/entity/Q185085"
    assert unamuno["NeoWiki record"] == f"{RECORD}{UNAMUNO}"
    # parts are nested records, each with its own bookkeeping
    assert baroja["Name"] == [
        {
            "Name": "Pío Baroja",
            "_neowiki": {
                "subject": BAROJA_NAME,
                "schema": "Name",
                "statements": {"Name": ["Pío Baroja"]},
            },
        }
    ]
    assert tree.flat_text(baroja)["Statement"] == "Spanish novelist."
    assert baroja["NeoWiki record"] == f"{RECORD}{BAROJA}"
    hidden = baroja["_neowiki"]
    assert (hidden["subject"], hidden["schema"], hidden["page_title"]) == (
        BAROJA,
        "Person",
        "Pío Baroja",
    )
    # the record's Statements as read, links included: what the write-back compares with
    assert [r["target"] for r in hidden["statements"]["Name"]] == [BAROJA_NAME]
    assert set(hidden["statements"]) == {"Name", "Statement"}


async def test_import_nests_deeper_parts_and_names_values_by_their_path(
    client: httpx.AsyncClient, wiki: FakeNeoWiki, workspace: Workspace
) -> None:
    wiki.add_schema(
        "Birth",
        {"subjectsAreDependent": True, "propertyDefinitions": {"Timespan": {"type": "relation"}}},
    )
    wiki.add_schema(
        "Timespan",
        {
            "subjectsAreDependent": True,
            "propertyDefinitions": {"Start": {"type": "date"}, "End": {"type": "date"}},
        },
    )
    wiki.add_schema("Organization", {"propertyDefinitions": {}})
    wiki.schemas["Person"]["propertyDefinitions"] |= {
        "Birth": {"type": "relation", "targetSchemas": ["Birth"]},
        "Member of Group": {
            "type": "relation",
            "targetSchemas": ["Organization"],
            "multiple": True,
        },
    }
    wiki.add_page(
        "Real Sociedad Bascongada",
        {"id": "sBascongadaGrp1", "label": "Real Sociedad Bascongada", "schema": "Organization"},
    )
    wiki.add_page(
        "Jorge Oteiza",
        {
            "id": "sJorgePerson123",
            "label": "Jorge Oteiza",
            "schema": "Person",
            "statements": {
                "Name": {
                    "propertyType": "relation",
                    "value": [{"target": "sJorgeNameAbc12"}, {"target": "sJorgeNameAbc13"}],
                },
                "Birth": {"propertyType": "relation", "value": [{"target": "sJorgeBirthAbc1"}]},
                "Member of Group": {
                    "propertyType": "relation",
                    "value": [{"target": "sBascongadaGrp1"}],
                },
            },
        },
        {
            "id": "sJorgeNameAbc12",
            "schema": "Name",
            "host": "sJorgePerson123",
            "statements": {"Name": {"propertyType": "text", "value": ["Jorge Oteiza"]}},
        },
        {
            "id": "sJorgeNameAbc13",
            "schema": "Name",
            "host": "sJorgePerson123",
            "statements": {
                "Name": {"propertyType": "text", "value": ["Jorge Oteiza Enbil", "Oteiza"]}
            },
        },
        {
            "id": "sJorgeBirthAbc1",
            "schema": "Birth",
            "host": "sJorgePerson123",
            "statements": {
                "Timespan": {"propertyType": "relation", "value": [{"target": "sJorgeSpanAbc12"}]}
            },
        },
        {
            "id": "sJorgeSpanAbc12",
            "schema": "Timespan",
            "host": "sJorgeBirthAbc1",
            "statements": {"Start": {"propertyType": "date", "value": ["1908-10-21"]}},
        },
    )
    await sign_up(client)
    file = await import_persons(client, workspace.id)
    oteiza = next(
        r for r in await records(client, workspace.id, file["id"]) if r["Label"] == "Jorge Oteiza"
    )
    # two Names are two parts; a part's several values are one text
    assert [n["Name"] for n in oteiza["Name"]] == ["Jorge Oteiza", "Jorge Oteiza Enbil; Oteiza"]
    assert oteiza["Birth"][0]["Timespan"][0]["Start"] == "1908-10-21"
    assert oteiza["Birth"][0]["Timespan"][0]["_neowiki"]["subject"] == "sJorgeSpanAbc12"
    group = oteiza["Member of Group"][0]
    assert group["Label"] == "Real Sociedad Bascongada"  # its label, not its ID
    assert group["_neowiki"] == {
        "subject": "sBascongadaGrp1",
        "schema": "Organization",
        "link": True,
    }
    # the paths a flat table would give the values
    flat = tree.flat_text(oteiza)
    assert flat["Name"] == "Jorge Oteiza; Jorge Oteiza Enbil; Oteiza"
    assert flat["Birth · Timespan · Start"] == "1908-10-21"
    assert flat["Member of Group"] == "Real Sociedad Bascongada"
    assert "Birth · Timespan · Start" in file["meta"]["paths"]


async def test_import_reads_the_records_it_links_to_one_step_away(
    client: httpx.AsyncClient, state: AppState, workspace: Workspace
) -> None:
    linked = linked_wiki()
    use(state, linked)
    await sign_up(client)
    file = await import_persons(client, workspace.id)
    assert file["meta"]["paths"] == [
        "Label",
        "Name",
        "Equivalent",
        "Statement",
        "Gender",
        "Gender · URL",
        "Birth · Location of Birth",
        "Birth · Location of Birth · Equivalent",
        "Birth · Location of Birth · Located in",
        "NeoWiki record",
    ]
    origin = file["meta"]["neowiki"]
    assert origin["follow"] == ["*"]
    assert origin["linked"] == {"read": 2, "unreadable": 0, "unused_paths": []}
    unamuno, baroja = await records(client, workspace.id, file["id"])
    male = "http://www.wikidata.org/entity/Q6581097"
    assert baroja["Gender"] == [
        {
            "Label": "male",
            "URL": male,
            "_neowiki": {"subject": GENDER, "schema": "Gender Types", "link": True},
        }
    ]
    assert tree.flat_text(unamuno)["Gender · URL"] == male
    place = baroja["Birth"][0]["Location of Birth"][0]
    assert (place["Label"], place["Equivalent"]) == (
        "San Sebastián",
        "http://www.wikidata.org/entity/Q10313",
    )
    # one step only: San Sebastián's own link keeps its label
    assert place["Located in"] == [
        {"Label": "Spain", "_neowiki": {"subject": SPAIN, "schema": "Place", "link": True}}
    ]
    # each linked record is read once, with its parts and its links' labels: no label lookups
    reads = [r.url.params.get("expand") for r in linked.requests if "/subject/" in r.url.path]
    assert reads == ["page|relations", "page|relations"]


async def test_import_reads_the_linked_records_chosen(
    client: httpx.AsyncClient, state: AppState, workspace: Workspace
) -> None:
    use(state, linked_wiki())
    await sign_up(client)
    labels_only = await import_persons(client, workspace.id, follow=[])
    assert labels_only["meta"]["neowiki"]["follow"] == []
    assert "Gender · URL" not in labels_only["meta"]["paths"]
    _, baroja = await records(client, workspace.id, labels_only["id"])
    flat = tree.flat_text(baroja)
    assert (flat["Gender"], flat["Birth · Location of Birth"]) == ("male", "San Sebastián")
    # a label read on its own still says which record it is
    assert baroja["Gender"][0]["_neowiki"] == {
        "subject": GENDER,
        "schema": "Gender Types",
        "link": True,
    }

    deeper = await import_persons(
        client, workspace.id, follow=["Birth > Location of Birth > Located in", "Nickname"]
    )
    origin = deeper["meta"]["neowiki"]
    assert origin["follow"] == ["Birth · Location of Birth · Located in", "Nickname"]
    assert origin["linked"] == {"read": 2, "unreadable": 0, "unused_paths": ["Nickname"]}
    _, baroja = await records(client, workspace.id, deeper["id"])
    flat = tree.flat_text(baroja)
    # the path's links are read, each in its round; Gender, not chosen, keeps its label
    assert flat["Birth · Location of Birth · Equivalent"] == "http://www.wikidata.org/entity/Q10313"
    assert flat["Birth · Location of Birth · Located in · Equivalent"] == (
        "http://www.wikidata.org/entity/Q29"
    )
    assert flat["Gender"] == "male" and "Gender · URL" not in flat


async def test_a_linked_record_neowiki_does_not_give_keeps_its_id(
    client: httpx.AsyncClient, state: AppState, workspace: Workspace
) -> None:
    linked = linked_wiki()
    gone = "sGoneSubjectAb1"
    linked.extend(UNAMUNO, {"Statement": {"propertyType": "relation", "value": [{"target": gone}]}})
    use(state, linked)
    await sign_up(client)
    file = await import_persons(client, workspace.id)
    assert file["meta"]["neowiki"]["linked"] == {"read": 2, "unreadable": 1, "unused_paths": []}
    unamuno, _ = await records(client, workspace.id, file["id"])
    assert unamuno["Statement"] == [
        {"Label": gone, "_neowiki": {"subject": gone, "link": True, "unreadable": True}}
    ]


async def test_a_run_over_trees_shows_each_record_by_its_label_and_chosen_fields(
    client: httpx.AsyncClient, state: AppState, workspace: Workspace
) -> None:
    use(state, linked_wiki())
    await sign_up(client)
    file = await import_persons(client, workspace.id)
    rows = await subject_rows(client, workspace.id, file["id"])
    run_id = await finished_run(state, workspace.id, file["id"], {rows[BAROJA]: {"qid": "Q1"}})
    base = f"/api/workspaces/{workspace.id}"
    chosen = await client.put(
        f"{base}/files/{file['id']}/list-columns", json={"columns": ["Gender · URL"]}
    )
    assert chosen.status_code == 200
    page = (await client.get(f"{base}/runs/{run_id}/rows")).json()
    assert page["input_columns"] == ["Label", "Gender · URL"]
    assert page["rows"][0]["input"] == {
        "Label": "Pío Baroja",
        "Gender · URL": "http://www.wikidata.org/entity/Q6581097",
    }
    # the export flattens each record by every path
    export = await client.get(f"{base}/runs/{run_id}/export")
    header, baroja = export.text.splitlines()
    assert header.startswith("Label,Name,Equivalent,Statement,Gender,Gender · URL,Birth · Location")
    assert "San Sebastián" in baroja and "_neowiki" not in export.text


async def test_import_limits_and_refusals(
    client: httpx.AsyncClient, wiki: FakeNeoWiki, workspace: Workspace
) -> None:
    no_account = await client.post(
        f"/api/workspaces/{workspace.id}/files/neowiki", json={"schema_name": "Person"}
    )
    assert no_account.status_code == 409
    await sign_up(client)
    first = await import_persons(client, workspace.id, limit=1)
    assert first["meta"]["neowiki"]["count"] == 1 and first["meta"]["neowiki"]["complete"] is False
    unknown = await client.post(
        f"/api/workspaces/{workspace.id}/files/neowiki", json={"schema_name": "Place"}
    )
    assert unknown.status_code == 404 and "no Schema named 'Place'" in unknown.json()["detail"]
    empty = await client.post(
        f"/api/workspaces/{workspace.id}/files/neowiki", json={"schema_name": "Statement"}
    )
    assert empty.status_code == 404 and "no Subjects" in empty.json()["detail"]


# -- write-back -----------------------------------------------------------------------------------


async def test_a_write_back_writes_the_accepted_values_once(
    client: httpx.AsyncClient, state: AppState, wiki: FakeNeoWiki, workspace: Workspace
) -> None:
    await sign_up(client)
    file = await import_persons(client, workspace.id)
    rows = await subject_rows(client, workspace.id, file["id"])
    run_id = await finished_run(
        state,
        workspace.id,
        file["id"],
        {rows[BAROJA]: {"qid": "Q220980"}, rows[UNAMUNO]: {"qid": "Q185085"}},
    )
    base = f"/api/workspaces/{workspace.id}/runs/{run_id}/neowiki"

    preview = (await client.post(f"{base}/preview", json=EQUIVALENT)).json()
    assert preview["counts"] == {"write": 1, "same": 1}
    assert (preview["schema_name"], preview["property_type"], preview["total"]) == (
        "Person",
        "url",
        2,
    )
    assert wiki.writes == []  # a preview writes nothing

    done = await write_back(client, state, workspace.id, run_id, EQUIVALENT)
    assert done["status"] == "done" and done["counts"] == {"same": 1, "written": 1}
    [write] = wiki.writes
    assert write["subject"] == BAROJA and write["property"] == "Equivalent"
    assert write["statement"] == {
        "propertyType": "url",
        "value": ["http://www.wikidata.org/entity/Q220980"],
    }
    assert write["comment"].startswith("ECHOLOT workbench: Equivalent from run ")
    assert write["comment"].endswith(", column qid")
    lines = {
        line["subject"]: line for line in await report(client, workspace.id, done["report_file_id"])
    }
    assert lines[BAROJA]["outcome"] == "written"
    assert lines[BAROJA]["diff_url"].startswith(f"{BASE}/index.php?diff=")
    assert lines[BAROJA]["record_url"] == f"{RECORD}{BAROJA}"
    assert lines[UNAMUNO]["outcome"] == "same"

    again = await write_back(client, state, workspace.id, run_id, EQUIVALENT)
    assert again["counts"] == {"same": 2} and len(wiki.writes) == 1  # nothing new


async def test_a_write_back_leaves_what_it_should_not_write(
    client: httpx.AsyncClient, state: AppState, wiki: FakeNeoWiki, workspace: Workspace
) -> None:
    await sign_up(client)
    file = await import_persons(client, workspace.id)
    rows = await subject_rows(client, workspace.id, file["id"])

    def preview_of(run_id: uuid.UUID, mapping: dict[str, Any]) -> Any:
        return client.post(
            f"/api/workspaces/{workspace.id}/runs/{run_id}/neowiki/preview", json=mapping
        )

    # the rule accepted nothing for Baroja; Unamuno already has another link in NeoWiki
    run_id = await finished_run(
        state,
        workspace.id,
        file["id"],
        {rows[BAROJA]: {"qid": None, "why": "no candidate"}, rows[UNAMUNO]: {"qid": "Q1"}},
    )
    preview = (await preview_of(run_id, EQUIVALENT)).json()
    assert preview["counts"] == {"no_value": 1, "different": 1}
    reasons = {e["subject"]: e["reason"] for e in preview["examples"]}
    assert reasons[BAROJA] == "no single value in qid"
    assert reasons[UNAMUNO] == "NeoWiki has http://www.wikidata.org/entity/Q185085"

    # a QID alone is not a URL: refused by the Schema's rules
    bare = await finished_run(state, workspace.id, file["id"], {rows[BAROJA]: {"qid": "Q1"}})
    refused = (await preview_of(bare, {**EQUIVALENT, "template": "{value}"})).json()
    assert refused["counts"] == {"refused": 1}  # the run has a result for Baroja only
    why = {e["outcome"]: e["reason"] for e in refused["examples"]}
    assert why["refused"] == "the Schema's rules: invalid-url"

    # a template without {value}, and a column the run does not have
    no_slot = await preview_of(bare, {**EQUIVALENT, "template": "http://example.org/"})
    assert no_slot.status_code == 409 and "{value}" in no_slot.json()["detail"]
    other = (await preview_of(bare, {**EQUIVALENT, "column": "qid_maybe"})).json()
    assert other["counts"] == {"no_value": 1}


async def test_an_edit_in_between_is_a_conflict_and_the_dry_run_has_the_last_word(
    client: httpx.AsyncClient, state: AppState, workspace: Workspace
) -> None:
    class Strict(FakeNeoWiki):
        def violations(self, subject: dict[str, Any]) -> list[dict[str, Any]]:
            found = super().violations(subject)
            value = subject.get("statements", {}).get("Equivalent", {}).get("value", [])
            if any(v.endswith("/Q666") for v in value):
                found.append(
                    {
                        "propertyName": "Equivalent",
                        "code": "unique",
                        "args": [],
                        "severity": "warning",
                    }
                )
            return found

    wiki = person_wiki()
    strict = Strict()
    strict.schemas, strict.pages = wiki.schemas, wiki.pages
    use(state, strict)
    await sign_up(client)
    file = await import_persons(client, workspace.id)
    rows = await subject_rows(client, workspace.id, file["id"])
    run_id = await finished_run(state, workspace.id, file["id"], {rows[BAROJA]: {"qid": "Q220980"}})
    _, baroja = strict.find(BAROJA) or (0, {})
    baroja["statements"]["Equivalent"] = {
        "propertyType": "url",
        "value": ["https://example.org/someone"],
    }
    done = await write_back(client, state, workspace.id, run_id, EQUIVALENT)
    assert done["counts"] == {"conflict": 1} and strict.writes == []

    del baroja["statements"]["Equivalent"]
    other = await finished_run(state, workspace.id, file["id"], {rows[BAROJA]: {"qid": "Q666"}})
    done = await write_back(client, state, workspace.id, other, EQUIVALENT)
    assert done["counts"] == {"refused": 1} and strict.writes == []
    lines = await report(client, workspace.id, done["report_file_id"])
    refused = next(line for line in lines if line["outcome"] == "refused")
    assert refused["reason"] == "NeoWiki's dry run: unique"


async def test_a_write_back_needs_a_run_over_a_neowiki_file(
    client: httpx.AsyncClient, state: AppState, wiki: FakeNeoWiki, workspace: Workspace
) -> None:
    await sign_up(client)
    csv_id = await upload(client, workspace.id, "people.csv", b"name\nAna\n")
    run_id = await finished_run(state, workspace.id, csv_id, {0: {}})
    refused = await client.post(
        f"/api/workspaces/{workspace.id}/runs/{run_id}/neowiki/preview", json=EQUIVALENT
    )
    assert refused.status_code == 409 and "did not come from NeoWiki" in refused.json()["detail"]
    file = await import_persons(client, workspace.id)
    run_id = await finished_run(state, workspace.id, file["id"], {0: {}})
    unknown = await client.post(
        f"/api/workspaces/{workspace.id}/runs/{run_id}/neowiki/preview",
        json={**EQUIVALENT, "property": "Born"},
    )
    assert unknown.status_code == 409 and "no property 'Born'" in unknown.json()["detail"]
    relation = await client.post(
        f"/api/workspaces/{workspace.id}/runs/{run_id}/neowiki/writes",
        json={**EQUIVALENT, "property": "Name"},
    )
    assert (
        relation.status_code == 409
        and "relation properties is not supported" in relation.json()["detail"]
    )


async def test_write_backs_cut_off_by_a_restart_end_as_failed(
    client: httpx.AsyncClient, state: AppState, wiki: FakeNeoWiki, workspace: Workspace
) -> None:
    await sign_up(client)
    file = await import_persons(client, workspace.id)
    run_id = await finished_run(state, workspace.id, file["id"], {0: {}})
    async with state.db.session_factory() as db:
        db.add(
            NeoWikiWriteback(
                workspace_id=workspace.id, run_id=run_id, mapping=EQUIVALENT, status="running"
            )
        )
        await db.commit()
    await mark_interrupted(state)
    listed = (
        await client.get(f"/api/workspaces/{workspace.id}/runs/{run_id}/neowiki/writes")
    ).json()
    assert [(w["status"], w["error"]) for w in listed] == [
        ("failed", "Interrupted: the app restarted")
    ]
