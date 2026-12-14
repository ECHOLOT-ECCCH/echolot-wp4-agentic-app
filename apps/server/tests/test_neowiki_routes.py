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
from echolot_app.db import File, FileKind, NeoWikiAccount, NeoWikiWriteback, Run, Script
from echolot_app.neowiki.writeback import mark_interrupted
from echolot_app.routers.files import store_upload
from echolot_app.settings import Settings
from echolot_app.state import AppState

from .conftest import Workspace, upload
from .neowiki_fake import (
    BAROJA,
    BAROJA_BIRTH,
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

ENTITY = "http://www.wikidata.org/entity/{qid}"
RECORD = "https://wiki.example.org/wiki/Special:Subject/"  # the fake's own address form
EQUIVALENT = {"field": "Equivalent", "value": ENTITY}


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


async def save_mapping(
    client: httpx.AsyncClient, wid: uuid.UUID, *rows: dict[str, Any], schema: str = "Person"
) -> httpx.Response:
    return await client.post(
        f"/api/workspaces/{wid}/neowiki/mappings",
        json={"schema_name": schema, "rows": list(rows), "note": "a test"},
    )


async def mapped(client: httpx.AsyncClient, wid: uuid.UUID, *rows: dict[str, Any]) -> int:
    saved = await save_mapping(client, wid, *rows)
    assert saved.status_code == 201, saved.text
    return int(saved.json()["version"])


async def preview_of(
    client: httpx.AsyncClient, wid: uuid.UUID, run_id: uuid.UUID, version: int | None = None
) -> httpx.Response:
    return await client.post(
        f"/api/workspaces/{wid}/runs/{run_id}/neowiki/preview", json={"mapping_version": version}
    )


async def write_back(
    client: httpx.AsyncClient,
    state: AppState,
    wid: uuid.UUID,
    run_id: uuid.UUID,
    version: int | None = None,
) -> dict[str, Any]:
    started = await client.post(
        f"/api/workspaces/{wid}/runs/{run_id}/neowiki/writes", json={"mapping_version": version}
    )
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
    assert person["dependent"] is False
    assert {"name": "Equivalent", "type": "url", "required": True} in person["properties"]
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


async def test_a_mapping_is_kept_in_versions_and_checked_against_the_schema(
    client: httpx.AsyncClient, state: AppState, workspace: Workspace
) -> None:
    use(state, linked_wiki())
    base = f"/api/workspaces/{workspace.id}/neowiki/mappings"
    no_account = await save_mapping(client, workspace.id, EQUIVALENT)
    assert no_account.status_code == 409 and "bot password" in no_account.json()["detail"]
    await sign_up(client)
    first = (await save_mapping(client, workspace.id, EQUIVALENT)).json()
    assert (first["version"], first["schema_name"], first["author"]) == (1, "Person", "user")
    assert first["rows"] == [
        {"field": "Equivalent", "value": ENTITY, "if_set": "keep", "if_empty": "skip"}
    ]
    # a part's field: a Person's Name is its Name part's name; a part's part's field by path
    name = {"field": "Name", "value": "{name}", "if_set": "replace"}
    second = await save_mapping(client, workspace.id, EQUIVALENT, name)
    assert second.status_code == 201 and second.json()["version"] == 2
    listed = (await client.get(base)).json()
    assert [m["version"] for m in listed] == [2, 1]
    assert (await client.get(f"{base}/1")).json()["rows"] == first["rows"]
    assert (await client.get(f"{base}/9")).status_code == 404

    refused = await save_mapping(
        client,
        workspace.id,
        {"field": "Born", "value": "x"},
        {"field": "Gender", "value": "male"},
        {"field": "Gender · URL", "value": "x"},
        {"field": "Birth", "value": "x"},
        {"field": "Equivalent", "value": ""},
        EQUIVALENT,
        EQUIVALENT,
    )
    assert refused.status_code == 422
    detail = refused.json()["detail"]
    assert "row 1 (Born): Person has no field 'Born'" in detail
    assert "row 2 (Gender)" not in detail  # a link, found by its name
    assert "row 3 (Gender · URL): Gender links to records on other pages" in detail
    assert "row 4 (Birth): Birth holds parts: give the part's fields" in detail
    assert "row 5 (Equivalent): no value, and nothing to remove" in detail
    assert "row 7 (Equivalent): the same field as row 5" in detail
    assert [m["version"] for m in (await client.get(base)).json()] == [2, 1]


async def test_a_write_back_writes_by_the_mapping_once(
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
    no_mapping = await preview_of(client, workspace.id, run_id)
    assert no_mapping.status_code == 409 and "No mapping yet" in no_mapping.json()["detail"]
    version = await mapped(client, workspace.id, EQUIVALENT)

    preview = (await preview_of(client, workspace.id, run_id)).json()
    assert (preview["schema_name"], preview["mapping_version"], preview["records"]) == (
        "Person",
        version,
        2,
    )
    assert preview["counts"] == {"write": 1, "same": 1}
    assert preview["rules"] == [{"field": "Equivalent", "counts": {"write": 1, "same": 1}}]
    [first, *_] = preview["examples"]
    [change] = first["changes"]
    assert (change["subject"], change["property"], change["after"]) == (
        BAROJA,
        "Equivalent",
        ["http://www.wikidata.org/entity/Q220980"],
    )
    # the record to mark the change on: each Subject with its ID, not its Statements as read
    assert first["record"]["_neowiki"]["subject"] == BAROJA
    assert "statements" not in first["record"]["_neowiki"]
    assert wiki.writes == []  # a preview writes nothing

    done = await write_back(client, state, workspace.id, run_id)
    assert done["status"] == "done" and done["counts"] == {"written": 1, "same": 1}
    assert done["mapping"]["version"] == version
    [write] = wiki.writes
    assert write["subject"] == BAROJA and write["property"] == "Equivalent"
    assert write["statement"] == {
        "propertyType": "url",
        "value": ["http://www.wikidata.org/entity/Q220980"],
    }
    assert write["comment"] == f"ECHOLOT workbench: mapping v{version}, run {str(run_id)[:8]}"
    lines = {
        line["subject"]: line for line in await report(client, workspace.id, done["report_file_id"])
    }
    assert lines[BAROJA]["outcome"] == "written"
    assert lines[BAROJA]["after"] == "http://www.wikidata.org/entity/Q220980"
    assert lines[BAROJA]["diff_url"].startswith(f"{BASE}/index.php?diff=")
    assert lines[BAROJA]["record_url"] == f"{RECORD}{BAROJA}"
    assert lines[UNAMUNO]["outcome"] == "same"

    again = await write_back(client, state, workspace.id, run_id)
    assert again["counts"] == {"same": 2} and len(wiki.writes) == 1  # nothing new


async def test_a_parts_value_is_written_to_the_part_and_an_empty_value_can_remove(
    client: httpx.AsyncClient, state: AppState, wiki: FakeNeoWiki, workspace: Workspace
) -> None:
    wiki.schemas["Person"]["propertyDefinitions"]["Nickname"] = {"type": "text"}
    wiki.extend(UNAMUNO, {"Nickname": {"propertyType": "text", "value": ["Don Miguel"]}})
    await sign_up(client)
    file = await import_persons(client, workspace.id)
    rows = await subject_rows(client, workspace.id, file["id"])
    run_id = await finished_run(
        state,
        workspace.id,
        file["id"],
        {
            rows[BAROJA]: {"name": "Pío Baroja y Nessi", "note": None, "nick": "x"},
            rows[UNAMUNO]: {"name": "Miguel de Unamuno", "note": "", "nick": None},
        },
    )
    version = await mapped(
        client,
        workspace.id,
        {"field": "Name", "value": "{name}", "if_set": "replace"},
        {"field": "Statement", "value": "{note}", "if_empty": "remove"},
        {"field": "Nickname", "value": "{nick}", "if_empty": "remove"},
    )
    preview = (await preview_of(client, workspace.id, run_id, version)).json()
    assert preview["rules"] == [
        # Unamuno has no Name: his record gets one, with his name in it
        {"field": "Name", "counts": {"replace": 1, "add": 1}},
        # the Statement's text is required: removing it is refused; Unamuno has none to remove
        {"field": "Statement", "counts": {"same": 1, "refused": 1}},
        {"field": "Nickname", "counts": {"write": 1, "remove": 1}},
    ]

    done = await write_back(client, state, workspace.id, run_id, version)
    assert done["counts"] == {
        "written": 1,
        "replaced": 1,
        "added": 1,
        "removed": 1,
        "same": 1,
        "refused": 1,
    }
    _, name = wiki.find(BAROJA_NAME) or (0, {})
    assert name["statements"]["Name"]["value"] == ["Pío Baroja y Nessi"]
    _, unamuno = wiki.find(UNAMUNO) or (0, {})
    assert "Nickname" not in unamuno["statements"]
    # the new Name: a part on his page, his record pointing to it
    [new_name] = [r["target"] for r in unamuno["statements"]["Name"]["value"]]
    _, part = wiki.find(new_name) or (0, {})
    assert (part["schema"], part["host"]) == ("Name", UNAMUNO)
    assert part["statements"]["Name"]["value"] == ["Miguel de Unamuno"]
    removal = next(w for w in wiki.writes if w["statement"] is None)
    assert (removal["subject"], removal["property"]) == (UNAMUNO, "Nickname")
    lines = await report(client, workspace.id, done["report_file_id"])
    refused = next(line for line in lines if line["outcome"] == "refused")
    assert (refused["field"], refused["violations"]) == ("Statement", "required")
    added = next(line for line in lines if line["outcome"] == "added")
    assert (added["field"], added["reason"]) == ("Name", "adds a Name to the record")


async def test_what_a_mapping_keeps_replaces_or_refuses(
    client: httpx.AsyncClient, state: AppState, wiki: FakeNeoWiki, workspace: Workspace
) -> None:
    wiki.schemas["Person"]["propertyDefinitions"]["Nickname"] = {"type": "text"}
    await sign_up(client)
    file = await import_persons(client, workspace.id)
    rows = await subject_rows(client, workspace.id, file["id"])
    # the rule accepted nothing for Baroja; Unamuno already has another link in NeoWiki
    run_id = await finished_run(
        state,
        workspace.id,
        file["id"],
        {rows[BAROJA]: {"qid": None, "why": "no candidate"}, rows[UNAMUNO]: {"qid": "Q1"}},
    )

    async def outcomes(row: dict[str, Any]) -> dict[str, tuple[str, str]]:
        version = await mapped(client, workspace.id, row)
        found = (await preview_of(client, workspace.id, run_id, version)).json()
        return {
            c["title"]: (c["outcome"], c["reason"])
            for example in found["examples"]
            for c in example["changes"]
        }

    kept = await outcomes(EQUIVALENT)
    assert kept["Pío Baroja"] == ("no_value", f"no value for {ENTITY}")
    assert kept["Miguel de Unamuno"] == (
        "different",
        "NeoWiki has http://www.wikidata.org/entity/Q185085",
    )
    replaced = await outcomes({**EQUIVALENT, "if_set": "replace"})
    assert replaced["Miguel de Unamuno"] == ("replace", "")
    # Equivalent takes one value: adding to it keeps what it has
    added = await outcomes({**EQUIVALENT, "if_set": "add"})
    assert added["Miguel de Unamuno"][0] == "different"
    assert added["Miguel de Unamuno"][1].startswith("Equivalent takes one value")
    # a QID alone is not a URL: refused by the Schema's rules
    bare = await outcomes({"field": "Equivalent", "value": "{qid}", "if_set": "replace"})
    assert bare["Miguel de Unamuno"] == ("refused", "the Schema's rules: invalid-url")
    # a name that is neither an output column nor a field of the records
    version = await mapped(client, workspace.id, {"field": "Equivalent", "value": "{qid_maybe}"})
    unknown = await preview_of(client, workspace.id, run_id, version)
    assert unknown.status_code == 409
    assert unknown.json()["detail"].startswith("no output column or field named {qid_maybe}")
    # the record's own fields fill a template too
    own = await mapped(client, workspace.id, {"field": "Nickname", "value": "Don {Label}"})
    found = (await preview_of(client, workspace.id, run_id, own)).json()
    assert {c["title"]: c["outcome"] for e in found["examples"] for c in e["changes"]} == {
        "Pío Baroja": "write",
        "Miguel de Unamuno": "write",
    }
    afters = {c["after"][0] for e in found["examples"] for c in e["changes"]}
    assert afters == {"Don Pío Baroja", "Don Miguel de Unamuno"}


async def test_a_link_is_found_by_name_or_by_a_field_and_created_once_when_missing(
    client: httpx.AsyncClient, state: AppState, workspace: Workspace
) -> None:
    linked = linked_wiki()
    linked.extend(
        UNAMUNO,
        {"Birth": {"propertyType": "relation", "value": [{"target": "sUnamunoBirth12"}]}},
        {"id": "sUnamunoBirth12", "schema": "Birth", "host": UNAMUNO, "statements": {}},
    )
    use(state, linked)
    await sign_up(client)
    file = await import_persons(client, workspace.id)
    rows = await subject_rows(client, workspace.id, file["id"])
    barcelona = {"birthplace": "Q1492", "place": "Barcelona"}
    run_id = await finished_run(
        state,
        workspace.id,
        file["id"],
        {
            rows[BAROJA]: {**barcelona, "gender": "female"},
            rows[UNAMUNO]: {**barcelona, "gender": "male"},
        },
    )
    place = {
        "field": "Birth · Location of Birth",
        "value": "http://www.wikidata.org/entity/{birthplace}",
        "find_by": "Equivalent",
        "if_none": "create",
        "create": {"Label": "{place}"},
        "if_set": "replace",
    }
    gender = {"field": "Gender", "value": "{gender}", "if_set": "replace"}
    no_name = await save_mapping(
        client, workspace.id, {**place, "create": {}}, {"field": "Gender", "value": "x"}
    )
    assert no_name.status_code == 422
    assert "give create a Label" in no_name.json()["detail"]
    version = await mapped(client, workspace.id, place, gender)

    preview = (await preview_of(client, workspace.id, run_id, version)).json()
    # one Place is created; the second record links to it
    assert preview["rules"] == [
        {"field": "Birth · Location of Birth", "counts": {"write": 1, "create": 1}},
        {"field": "Gender", "counts": {"same": 1, "not_found": 1}},
    ]
    changes = {(c["title"], c["field"]): c for e in preview["examples"] for c in e["changes"]}
    baroja_place = changes[("Pío Baroja", "Birth · Location of Birth")]
    assert (baroja_place["before"], baroja_place["after"]) == (["San Sebastián"], ["Barcelona"])
    assert baroja_place["reason"] == "creates Place 'Barcelona'"
    assert changes[("Pío Baroja", "Gender")]["reason"] == "no Gender Types record with Label female"
    assert linked.writes == []  # finding records reads, the preview writes nothing

    done = await write_back(client, state, workspace.id, run_id, version)
    # the second record finds the Place the first one created
    assert done["counts"] == {"written": 1, "created": 1, "same": 1, "not_found": 1}
    made = [w for w in linked.writes if w.get("created")]
    assert [w["created"] for w in made] == [{"schema": "Place", "label": "Barcelona"}]
    new_id = made[0]["subject"]
    _, new_place = linked.find(new_id) or (0, {})
    assert new_place["statements"]["Equivalent"]["value"] == [
        "http://www.wikidata.org/entity/Q1492"
    ]
    for birth in (BAROJA_BIRTH, "sUnamunoBirth12"):
        _, part = linked.find(birth) or (0, {})
        assert [r["target"] for r in part["statements"]["Location of Birth"]["value"]] == [new_id]

    # again: NeoWiki links to the records already, though the import does not say so
    again = await write_back(client, state, workspace.id, run_id, version)
    assert again["counts"] == {"same": 3, "not_found": 1}
    assert len([w for w in linked.writes if w.get("created")]) == 1

    # two records by one name: which one is meant is not guessed
    linked.add_page(
        "male (another)",
        {"id": "sGenderManAbc13", "label": "male", "schema": "Gender Types", "statements": {}},
    )
    twice = (await preview_of(client, workspace.id, run_id, version)).json()
    assert twice["rules"][1]["counts"] == {"not_found": 1, "refused": 1}


async def test_a_part_is_picked_by_its_matching_fields_added_updated_or_removed(
    client: httpx.AsyncClient, state: AppState, workspace: Workspace
) -> None:
    linked = linked_wiki()
    linked.add_schema(
        "Identifier",
        {
            "subjectsAreDependent": True,
            "propertyDefinitions": {
                "Identifier": {"type": "text", "required": True},
                "Identifier Type": {"type": "relation", "targetSchemas": ["Identifier Types"]},
            },
        },
    )
    linked.add_schema("Identifier Types", {"propertyDefinitions": {"URL": {"type": "url"}}})
    linked.schemas["Person"]["propertyDefinitions"]["Identifier"] = {
        "type": "relation",
        "targetSchemas": ["Identifier"],
        "multiple": True,
    }
    viaf, gnd = "sViafTypeAbcde1", "sGndTypeAbcdef1"
    for subject_id, name in ((viaf, "VIAF"), (gnd, "GND")):
        linked.add_page(name, {"id": subject_id, "label": name, "schema": "Identifier Types"})
    linked.extend(
        BAROJA,
        {"Identifier": {"propertyType": "relation", "value": [{"target": "sBarojaViafAb12"}]}},
        {
            "id": "sBarojaViafAb12",
            "schema": "Identifier",
            "host": BAROJA,
            "statements": {
                "Identifier": {"propertyType": "text", "value": ["111"]},
                "Identifier Type": {"propertyType": "relation", "value": [{"target": viaf}]},
            },
        },
    )
    use(state, linked)
    await sign_up(client)
    file = await import_persons(client, workspace.id)
    rows = await subject_rows(client, workspace.id, file["id"])
    run_id = await finished_run(
        state,
        workspace.id,
        file["id"],
        {
            rows[BAROJA]: {"viaf": "71394592", "gnd": "118652508"},
            rows[UNAMUNO]: {"viaf": "", "gnd": "118627813"},
        },
    )
    by_type = {"field": "Identifier", "match": ["Identifier Type"], "if_set": "replace"}
    version = await mapped(
        client,
        workspace.id,
        {
            **by_type,
            "fields": {"Identifier": "{viaf}", "Identifier Type": "VIAF"},
            "if_empty": "remove",
        },
    )
    gnd_row = {**by_type, "fields": {"Identifier": "{gnd}", "Identifier Type": "GND"}}
    preview = (await preview_of(client, workspace.id, run_id, version)).json()
    # Baroja's VIAF is replaced; Unamuno has none to remove
    assert preview["rules"][0]["counts"] == {"replace": 1, "same": 1}
    changes = {c["title"]: c for e in preview["examples"] for c in e["changes"]}
    assert changes["Pío Baroja"]["before"] == ["Identifier: 111", "Identifier Type: VIAF"]
    assert changes["Pío Baroja"]["after"] == ["Identifier: 71394592", "Identifier Type: VIAF"]

    done = await write_back(client, state, workspace.id, run_id, version)
    assert done["counts"] == {"replaced": 1, "same": 1}
    _, part = linked.find("sBarojaViafAb12") or (0, {})
    assert part["statements"]["Identifier"]["value"] == ["71394592"]

    # a GND for each: added as a new part, written with the record in one revision
    gnd_version = await mapped(client, workspace.id, gnd_row)
    done = await write_back(client, state, workspace.id, run_id, gnd_version)
    assert done["counts"] == {"added": 2}
    # again from the same import: NeoWiki has the parts now
    again = await write_back(client, state, workspace.id, run_id, gnd_version)
    assert again["counts"] == {"same": 2}
    _, unamuno = linked.find(UNAMUNO) or (0, {})
    [new] = [r["target"] for r in unamuno["statements"]["Identifier"]["value"]]
    _, part = linked.find(new) or (0, {})
    assert part["statements"]["Identifier"]["value"] == ["118627813"]
    assert [r["target"] for r in part["statements"]["Identifier Type"]["value"]] == [gnd]
    replaced = [w for w in linked.writes if w.get("replaced")]
    assert len(replaced) == 2
    assert replaced[0]["replaced"]["dependentSubjects"][0]["schema"] == "Identifier"
    # Baroja keeps his VIAF next to the new GND
    _, baroja = linked.find(BAROJA) or (0, {})
    assert len(baroja["statements"]["Identifier"]["value"]) == 2

    # an empty VIAF removes Baroja's: NeoWiki drops a part nothing points to
    file2 = await import_persons(client, workspace.id)
    remove_run = await finished_run(
        state,
        workspace.id,
        file2["id"],
        {(await subject_rows(client, workspace.id, file2["id"]))[BAROJA]: {"viaf": None}},
    )
    done = await write_back(client, state, workspace.id, remove_run, version)
    assert done["counts"] == {"removed": 1}
    assert linked.find("sBarojaViafAb12") is None
    _, baroja = linked.find(BAROJA) or (0, {})
    assert len(baroja["statements"]["Identifier"]["value"]) == 1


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
    version = await mapped(client, workspace.id, EQUIVALENT)
    run_id = await finished_run(state, workspace.id, file["id"], {rows[BAROJA]: {"qid": "Q220980"}})
    _, baroja = strict.find(BAROJA) or (0, {})
    baroja["statements"]["Equivalent"] = {
        "propertyType": "url",
        "value": ["https://example.org/someone"],
    }
    done = await write_back(client, state, workspace.id, run_id, version)
    assert done["counts"] == {"conflict": 1} and strict.writes == []

    del baroja["statements"]["Equivalent"]
    other = await finished_run(state, workspace.id, file["id"], {rows[BAROJA]: {"qid": "Q666"}})
    done = await write_back(client, state, workspace.id, other, version)
    assert done["counts"] == {"refused": 1} and strict.writes == []
    lines = await report(client, workspace.id, done["report_file_id"])
    refused = next(line for line in lines if line["outcome"] == "refused")
    assert refused["reason"] == "NeoWiki's dry run: unique"


async def test_a_write_back_needs_a_run_over_trees_and_a_mapping_for_its_schema(
    client: httpx.AsyncClient, state: AppState, wiki: FakeNeoWiki, workspace: Workspace
) -> None:
    await sign_up(client)
    csv_id = await upload(client, workspace.id, "people.csv", b"name\nAna\n")
    csv_run = await finished_run(state, workspace.id, csv_id, {0: {}})
    refused = await preview_of(client, workspace.id, csv_run)
    assert refused.status_code == 409 and "did not come from NeoWiki" in refused.json()["detail"]
    file = await import_persons(client, workspace.id)
    run_id = await finished_run(state, workspace.id, file["id"], {0: {"name": "x"}})
    names = await save_mapping(client, workspace.id, {"field": "Name", "value": "x"}, schema="Name")
    assert names.status_code == 201
    other_schema = await preview_of(client, workspace.id, run_id)
    assert other_schema.status_code == 409
    assert other_schema.json()["detail"] == (
        "Mapping version 1 is for Name; this run's records are Person"
    )
    missing = await client.post(
        f"/api/workspaces/{workspace.id}/runs/{run_id}/neowiki/writes", json={"mapping_version": 9}
    )
    assert missing.status_code == 409 and missing.json()["detail"] == "The mapping has no version 9"
    # a file imported before records were trees
    async with state.db.session_factory() as db:
        stored = await db.get(File, uuid.UUID(file["id"]))
        assert stored is not None
        stored.meta = {**stored.meta, "neowiki": {**stored.meta["neowiki"], "records": None}}
        await db.commit()
    await mapped(client, workspace.id, EQUIVALENT)
    flat = await preview_of(client, workspace.id, run_id)
    assert flat.status_code == 409 and "import the records again" in flat.json()["detail"]


async def test_write_backs_cut_off_by_a_restart_end_as_failed(
    client: httpx.AsyncClient, state: AppState, wiki: FakeNeoWiki, workspace: Workspace
) -> None:
    await sign_up(client)
    file = await import_persons(client, workspace.id)
    run_id = await finished_run(state, workspace.id, file["id"], {0: {}})
    async with state.db.session_factory() as db:
        db.add(
            NeoWikiWriteback(
                workspace_id=workspace.id,
                run_id=run_id,
                mapping={"version": 1, "schema_name": "Person", "rows": [EQUIVALENT]},
                status="running",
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
