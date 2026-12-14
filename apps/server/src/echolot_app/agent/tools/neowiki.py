"""NeoWiki, the ECHOLOT core (docs/PLAN.md M7.6, M7.11): its Schemas, import into the workspace,
the mapping that says where a run's values go, and writing them back. The tools act with the
workspace owner's own NeoWiki account; the password never reaches the model. Writing is
approval-gated: it changes a shared wiki, and approving it approves the mapping."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError
from pydantic_ai import RunContext, ToolReturn
from pydantic_ai.toolsets import FunctionToolset

from echolot_app.agent.contracts import (
    MAX_DATA_CHARS,
    ToolResult,
    UiAction,
    error_result,
    to_tool_return,
)
from echolot_app.agent.deps import AgentDeps
from echolot_app.db import Author, NeoWikiMapping, NeoWikiWriteback, Workspace
from echolot_app.neowiki import mapping as mapping_store
from echolot_app.neowiki import service, writeback
from echolot_app.neowiki.client import NeoWikiError
from echolot_app.neowiki.mapping import MappingError, MappingIn, MappingRow, check_rows
from echolot_app.neowiki.shape import fitted, read_schemas, schema_shape

if TYPE_CHECKING:
    from echolot_app.state import AppState

neowiki_toolset: FunctionToolset[AgentDeps] = FunctionToolset()

# how long neowiki_write_back waits for a small write-back to end before it answers
WAIT_FOR_WRITE_S = 120.0
OUTCOMES = {
    "write": "to write",
    "replace": "to replace",
    "add": "to add",
    "remove": "to remove",
    "create": "to create (a linked record)",
    "written": "written",
    "replaced": "replaced",
    "added": "added",
    "removed": "removed",
    "created": "created (a linked record)",
    "same": "already so",
    "different": "holding another value, kept",
    "no_value": "no value",
    "missing": "not in the record",
    "not_found": "no such linked record",
    "conflict": "changed in NeoWiki since the import",
    "refused": "refused",
    "failed": "failed",
}


@neowiki_toolset.tool
async def neowiki_schemas(ctx: RunContext[AgentDeps], name: str | None = None) -> ToolReturn:
    """List NeoWiki's Schemas, or describe one in full, which you do before you tell the user
    what its records hold, propose what to import, or draft a mapping. For each property: its
    type, whether it is required or takes several values, and the path an import gives it. Also:
    - the parts of the record (Subjects on its page, such as a Person's Name), with their fields;
    - the links to records on other pages (`links`, by column path, what neowiki_import's
      `follow` names);
    - for each Schema they point to, the fields that reading such a record in full adds
      (`linked_records`), in columns under the link's path ("Gender" adds "Gender · URL").
    A property's column is its name unless the entry says otherwise.

    Args:
        name: A Schema's name to describe; leave it out to list them all.
    """
    deps, app = ctx.deps, _app(ctx)
    if app is None:
        return error_result(OFF)
    try:
        async with deps.session() as db:
            owner = await _owner(db, deps)
            async with service.signed_in(app, db, owner) as client:
                if name is None:
                    names = sorted(await client.schema_names())
                    await db.commit()
                    return to_tool_return(
                        ToolResult(
                            summary=f"{len(names)} Schema(s) in NeoWiki", data={"schemas": names}
                        )
                    )
                # within what a tool's answer may hold, so that it is not cut short
                data = fitted(await schema_shape(client, name.strip()), MAX_DATA_CHARS - 500)
            await db.commit()
    except _REFUSALS as exc:
        return error_result(str(exc))
    parts = sum(1 for p in data["properties"] if "part_of_the_record" in p)
    summary = (
        f"Schema {data['schema']}: {len(data['properties'])} properties, {parts} part(s) of the "
        f"record, {len(data['links'])} link(s) to records on other pages"
    )
    return to_tool_return(ToolResult(summary=summary, data=data))


@neowiki_toolset.tool
async def neowiki_import(
    ctx: RunContext[AgentDeps], schema: str, limit: int = 1000, follow: list[str] | None = None
) -> ToolReturn:
    """Read a Schema's Subjects from NeoWiki into a new input file of this workspace (newest
    first, at most `limit`). It only reads, with the user's own account. Each record is a tree:
    - "Label", then the record's properties in the Schema's order;
    - its own values as text, several separated by "; ";
    - its parts (Subjects on its page, a Person's "Name", "Birth") as lists of nested records;
    - each link to a record on another page as a nested record with its "Label", and, when that
      record is read in full, its values ("Gender": [{"Label": "male", "URL": …}]);
    - "NeoWiki record", a link to where NeoWiki shows the record in full;
    - `_neowiki` on each Subject says which it is. Scripts leave it alone; the write-back
      needs it.
    The file tools name the values by path ("Birth · Location of Birth", "Gender · URL"). The
    answer says what the records lack by the Schema's rules.

    Args:
        schema: The Schema's name, e.g. "Person".
        limit: At most this many records (up to 5,000).
        follow: Which linked records to read in full, by the link's column path as
            neowiki_schemas gives it, e.g. ["Gender", "Birth · Location of Birth"]; a path
            through a linked record ("Member of Group · Location") reads the links on its way.
            "*" stands for every link one step away from the record. Leave it out for "*"
            alone; [] reads none, keeping only their labels.
    """
    deps, app = ctx.deps, _app(ctx)
    if app is None:
        return error_result(OFF)
    try:
        async with deps.session() as db:
            owner = await _owner(db, deps)
            if owner is None:
                return error_result("the workspace has no owner whose account could read NeoWiki")
            record = await service.import_schema(
                app, db, owner, deps.workspace.id, schema.strip(), limit, follow
            )
            await db.commit()
    except _REFUSALS as exc:
        return error_result(str(exc))
    origin = record.meta["neowiki"]
    more = "" if origin["complete"] else f" (the first {origin['count']:,}; the Schema has more)"
    linked = origin["linked"]
    summary = (
        f"Imported {origin['count']:,} {schema} record(s) from NeoWiki into {record.name}{more}, "
        f"with {linked['read']:,} linked record(s) read in full"
    )
    data = {
        "file_id": str(record.id),
        "name": record.name,
        "records": origin["count"],
        "complete": origin["complete"],
        "paths": record.meta.get("paths"),
        "follow": origin["follow"],
        "linked": linked,
        "check": origin["check"],
    }
    action = UiAction(type="open_file", file_id=str(record.id))
    return to_tool_return(ToolResult(summary=summary, data=data, ui_actions=[action]))


@neowiki_toolset.tool
async def mapping_read(ctx: RunContext[AgentDeps], version: int | None = None) -> ToolReturn:
    """The workspace's mapping, which says where a write-back puts the run's values in NeoWiki
    (the latest version, or the one asked for), and open it for the user. The user may have
    edited it.

    Args:
        version: A version; leave it out for the latest.
    """
    async with ctx.deps.session() as db:
        found = await mapping_store.get_mapping(db, ctx.deps.workspace.id, version)
    if found is None:
        which = "no mapping yet" if version is None else f"no version {version} of the mapping"
        return error_result(f"{which}; draft one with mapping_write")
    data = _mapping_data(found)
    who = "you" if found.author == "agent" else "the user"
    summary = (
        f"Mapping version {found.version} for {found.schema_name}, by {who}: "
        f"{len(found.rows)} row(s)"
    )
    action = UiAction(type="open_mapping", mapping_version=found.version)
    return to_tool_return(ToolResult(summary=summary, data=data, ui_actions=[action]))


@neowiki_toolset.tool
async def mapping_write(
    ctx: RunContext[AgentDeps], schema: str, rows: list[MappingRow], note: str
) -> ToolReturn:
    """Store a new version of the workspace's mapping, which says where a write-back puts the
    run's values in NeoWiki, and open it for the user. Each row is one field of the record, by
    its path as neowiki_schemas gives it: the record's own values and its parts' fields (a
    Person's "Name" is its Name part's name). The value is a template over the run's output
    columns and the record's fields, e.g. "http://www.wikidata.org/entity/{qid}" for a QID in
    a URL such as Equivalent, or fixed text. Say for each row what happens when the field holds
    another value (keep, replace, add) and when the value comes out empty (skip, remove). A
    link (Gender, "Birth · Location of Birth") points to a record found by its name, or by one
    of its fields (find_by "Equivalent", the value its URI); if_none "create" makes a missing
    one, once, with the values in create ("Label" at least). A part (an Identifier) takes its
    fields in fields (a field linking to a record names it by its name) and the fields that pick
    the part the record has in match: picked, it is updated; none, a part is added; empty, it is
    removed. A value for a part the record lacks adds the part. The rows are checked against
    the Schema. Write it from what the user agreed, explain each row, and change it when the
    user asks.

    Args:
        schema: The Schema of the records, e.g. "Person".
        rows: The fields and where their values come from.
        note: One sentence on what changed, for the version list.
    """
    deps, app = ctx.deps, _app(ctx)
    if app is None:
        return error_result(OFF)
    try:
        data = MappingIn(schema_name=schema.strip(), rows=rows, note=note.strip() or None)
    except ValidationError as exc:
        return error_result(f"the mapping is not valid: {exc.errors()[0]['msg']}")
    try:
        async with deps.session() as db:
            owner = await _owner(db, deps)
            async with service.signed_in(app, db, owner) as client:
                schemas = await read_schemas(client, data.schema_name)
            check_rows(data.rows, data.schema_name, schemas)
            saved = await mapping_store.save_mapping(db, deps.workspace.id, data, Author.AGENT)
            await db.commit()
    except MappingError as exc:
        return error_result(f"the mapping does not fit {schema}: {exc}")
    except _REFUSALS as exc:
        return error_result(str(exc))
    summary = f"Saved mapping version {saved.version} for {saved.schema_name}: {len(rows)} row(s)"
    action = UiAction(type="open_mapping", mapping_version=saved.version)
    return to_tool_return(
        ToolResult(summary=summary, data=_mapping_data(saved), ui_actions=[action])
    )


@neowiki_toolset.tool
async def neowiki_preview_write_back(
    ctx: RunContext[AgentDeps], run_id: str, mapping_version: int | None = None
) -> ToolReturn:
    """What writing a run's values to NeoWiki by the mapping would do, without writing anything:
    for each row of the mapping, how many values it would write, replace, add or remove, how
    many links would need a record created or find none, how many NeoWiki has already, keeps,
    or refuses and why; and a few records with their changes. Links are looked up in NeoWiki.
    Use it before neowiki_write_back and tell the user the counts. It works from the import; the
    write checks every change against NeoWiki again.

    Args:
        run_id: A finished run over a file imported from NeoWiki.
        mapping_version: A version of the mapping; leave it out for the latest.
    """
    deps, app = ctx.deps, _app(ctx)
    if app is None:
        return error_result(OFF)
    run = _uuid(run_id)
    if run is None:
        return error_result(f"{run_id!r} is not a run ID")
    try:
        async with deps.session() as db:
            owner = await _owner(db, deps)
            found = await writeback.preview(app, db, deps.workspace.id, run, mapping_version, owner)
    except _REFUSALS as exc:
        return error_result(str(exc))
    summary = (
        f"A write-back by mapping version {found['mapping_version']} would do this with "
        f"{found['records']} record(s): {_counts(found['counts']) or 'nothing'}"
    )
    data = _fitted_preview(found)
    return to_tool_return(
        ToolResult(
            summary=summary, data=data, ui_actions=[UiAction(type="open_run", run_id=run_id)]
        )
    )


@neowiki_toolset.tool(requires_approval=True)
async def neowiki_write_back(
    ctx: RunContext[AgentDeps], run_id: str, purpose: str, mapping_version: int | None = None
) -> ToolReturn:
    """Write a run's values to NeoWiki by the mapping, under the user's own account, with an
    edit summary naming the run and the mapping's version. Every change is read again first,
    compared with the import, and dry-run by NeoWiki; one changed in NeoWiki since the import,
    or refused, is left alone. The user approves on a card that shows the mapping and what it
    would do: approving it approves the mapping, and nothing else limits what it writes
    (values replaced or removed included). Propose it only once the user has agreed the rules
    and the mapping and seen their results on a sample, after neowiki_preview_write_back. It
    runs in the background; a small one ends before this answers, a large one goes on (see
    neowiki_write_back_status).

    Args:
        run_id: A finished run over a file imported from NeoWiki.
        purpose: One sentence for the approval card, e.g. "Add the Wikidata links we agreed on".
        mapping_version: A version of the mapping; leave it out for the latest.
    """
    deps, app = ctx.deps, _app(ctx)
    if app is None:
        return error_result(OFF)
    run = _uuid(run_id)
    if run is None:
        return error_result(f"{run_id!r} is not a run ID")
    try:
        async with deps.session() as db:
            owner = await _owner(db, deps)
            if owner is None:
                return error_result("the workspace has no owner to write as")
            started = await writeback.start_writeback(
                app, db, owner, deps.workspace.id, run, mapping_version
            )
            writeback_id = started.id
    except _REFUSALS as exc:
        return error_result(str(exc))
    return await _status_result(deps, writeback_id, wait=WAIT_FOR_WRITE_S)


@neowiki_toolset.tool
async def neowiki_write_back_status(ctx: RunContext[AgentDeps], writeback_id: str) -> ToolReturn:
    """Where a write-back stands: running or ended, rows done, and the count per outcome.

    Args:
        writeback_id: The ID neowiki_write_back answered with.
    """
    deps, app = ctx.deps, _app(ctx)
    if app is None:
        return error_result(OFF)
    found = _uuid(writeback_id)
    if found is None:
        return error_result(f"{writeback_id!r} is not a write-back ID")
    return await _status_result(deps, found, wait=0)


async def _status_result(deps: AgentDeps, writeback_id: uuid.UUID, *, wait: float) -> ToolReturn:
    deadline = asyncio.get_running_loop().time() + wait
    while True:
        async with deps.session() as db:
            writeback = await db.get(NeoWikiWriteback, writeback_id)
            if writeback is None or writeback.workspace_id != deps.workspace.id:
                return error_result("no such write-back in this workspace")
            data: dict[str, Any] = {
                "writeback_id": str(writeback.id),
                "status": writeback.status,
                "done": writeback.done,
                "total": writeback.total,
                "counts": writeback.counts,
                "report_file_id": str(writeback.report_file_id)
                if writeback.report_file_id
                else None,
                "error": writeback.error,
            }
        if data["status"] != "running" or asyncio.get_running_loop().time() >= deadline:
            break
        await asyncio.sleep(1.0)
    counts = _counts(data["counts"]) or "no rows yet"
    if data["status"] == "running":
        summary = (
            f"The write-back is still going: {data['done']} of {data['total']} rows ({counts})"
        )
    elif data["status"] == "failed":
        summary = f"The write-back failed after {data['done']} rows: {data['error']} ({counts})"
    else:
        summary = f"The write-back ended: {counts}"
    actions = (
        [UiAction(type="open_file", file_id=data["report_file_id"])]
        if data["report_file_id"]
        else []
    )
    return to_tool_return(ToolResult(summary=summary, data=data, ui_actions=actions))


def _counts(counts: dict[str, int]) -> str:
    """The counts per outcome in a fixed order: to write, written, already so, …"""
    order = [*OUTCOMES, *(k for k in counts if k not in OUTCOMES)]
    return ", ".join(f"{counts[k]} {OUTCOMES.get(k, k)}" for k in order if counts.get(k))


_REFUSALS = (
    service.NeoWikiOff,
    service.NoAccount,
    service.WriteBackError,
    MappingError,
    NeoWikiError,
)
LIMIT = MAX_DATA_CHARS - 500


OFF = "NeoWiki is not set up on this server (ECHO_NEOWIKI_URL)"


def _app(ctx: RunContext[AgentDeps]) -> AppState | None:
    if ctx.deps.app is None or not ctx.deps.settings.neowiki_url:
        return None
    return ctx.deps.app


async def _owner(db: Any, deps: AgentDeps) -> uuid.UUID | None:
    workspace = await db.get(Workspace, deps.workspace.id)
    return workspace.owner_id if workspace else None


def _mapping_data(found: NeoWikiMapping) -> dict[str, Any]:
    return {
        "version": found.version,
        "schema": found.schema_name,
        "rows": found.rows,
        "note": found.note,
        "author": found.author,
    }


def _fitted_preview(found: dict[str, Any]) -> dict[str, Any]:
    """The preview for the model: the counts, and the example records' changes without their
    trees, as many as fit a tool's answer."""
    data = {k: v for k, v in found.items() if k != "examples"}
    examples = [
        {k: v for k, v in example.items() if k != "record"} for example in found["examples"]
    ]
    while examples and len(json.dumps({**data, "examples": examples}, default=str)) > LIMIT:
        examples.pop()
    return {**data, "examples": examples}


def _uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value.strip())
    except ValueError:
        return None
