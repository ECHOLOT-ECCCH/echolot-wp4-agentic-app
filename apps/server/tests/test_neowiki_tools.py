"""The agent's NeoWiki tools (docs/PLAN.md M7.6): Schemas, import, preview and an approved
write-back, with the workspace owner's account."""

from __future__ import annotations

import dataclasses
import uuid

import httpx

from echolot_app.agent.agent import workspace_block
from echolot_app.agent.deps import AgentDeps
from echolot_app.state import AppState

from .conftest import Workspace, call_gated_tool, call_tool
from .neowiki_fake import BAROJA, UNAMUNO, FakeNeoWiki
from .test_neowiki_routes import ENTITY, finished_run, settings, sign_up, subject_rows, wiki

__all__ = ["settings", "wiki"]  # the module's fixtures: the app with a NeoWiki, the fake wiki


def with_app(workspace: Workspace, state: AppState) -> AgentDeps:
    return dataclasses.replace(workspace.deps, app=state)


async def test_without_neowiki_the_tools_say_so(workspace: Workspace) -> None:
    result = await call_tool(workspace.deps, "neowiki_schemas", {})
    assert "not set up" in result["data"]["error"]


async def test_from_import_to_an_approved_write_back(
    client: httpx.AsyncClient, state: AppState, wiki: FakeNeoWiki, workspace: Workspace
) -> None:
    deps = with_app(workspace, state)
    block = await workspace_block(deps)
    assert "the user's bot password there: missing (Settings → Keys)" in block
    missing = await call_tool(deps, "neowiki_schemas", {})
    assert "bot password" in missing["data"]["error"]

    await sign_up(client)
    listed = await call_tool(deps, "neowiki_schemas", {})
    assert listed["data"]["schemas"] == ["Name", "Person", "Statement"]
    person = await call_tool(deps, "neowiki_schemas", {"name": "Person"})
    assert person["summary"] == (
        "Schema Person: 3 properties, 2 part(s) of the record, 0 link(s) to records on other "
        "pages; the write-back can set Equivalent"
    )
    assert person["data"]["write_back_can_set"] == ["Equivalent"]

    imported = await call_tool(deps, "neowiki_import", {"schema": "Person"})
    assert imported["summary"].startswith(
        "Imported 2 Person record(s) from NeoWiki into neowiki-person-"
    )
    assert imported["data"]["check"]["records_wanting"] == 1
    file_id = imported["data"]["file_id"]
    assert imported["data"]["follow"] == ["*"]
    block = await workspace_block(deps)
    assert "from NeoWiki's Schema Person" in block and "bot password there: added" in block
    assert (
        "NeoWiki: the write-back can set Equivalent (url); linked records read in full: every "
        "link one step away"
    ) in block

    rows = await subject_rows(client, workspace.id, file_id)
    run_id = await finished_run(
        state,
        workspace.id,
        file_id,
        {rows[BAROJA]: {"qid": "Q220980"}, rows[UNAMUNO]: {"qid": "Q185085"}},
    )
    args = {"run_id": str(run_id), "property": "Equivalent", "column": "qid", "template": ENTITY}
    preview = await call_tool(deps, "neowiki_preview_write_back", args)
    assert preview["summary"] == (
        "A write-back of Equivalent would do this with 2 rows: 1 to write, 1 already so"
    )

    denied = await call_gated_tool(
        deps, "neowiki_write_back", {**args, "purpose": "add the links"}, approve=False
    )
    assert denied is None and wiki.writes == []

    done = await call_gated_tool(deps, "neowiki_write_back", {**args, "purpose": "add the links"})
    assert done is not None
    assert done["summary"] == "The write-back ended: 1 written, 1 already so"
    assert len(wiki.writes) == 1 and wiki.writes[0]["subject"] == BAROJA
    status = await call_tool(
        deps, "neowiki_write_back_status", {"writeback_id": done["data"]["writeback_id"]}
    )
    assert status["data"]["status"] == "done" and status["data"]["report_file_id"]


async def test_bad_arguments_are_refused_plainly(
    client: httpx.AsyncClient, state: AppState, wiki: FakeNeoWiki, workspace: Workspace
) -> None:
    deps = with_app(workspace, state)
    await sign_up(client)
    not_a_run = await call_tool(
        deps,
        "neowiki_preview_write_back",
        {"run_id": "seven", "property": "Equivalent", "column": "qid"},
    )
    assert "not a run ID" in not_a_run["data"]["error"]
    unknown = await call_tool(
        deps,
        "neowiki_preview_write_back",
        {"run_id": str(uuid.uuid4()), "property": "Equivalent", "column": "qid"},
    )
    assert unknown["data"]["error"] == "No such run"
    no_schema = await call_tool(deps, "neowiki_import", {"schema": "Place"})
    assert "no Schema named 'Place'" in no_schema["data"]["error"]
