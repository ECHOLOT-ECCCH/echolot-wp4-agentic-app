"""NeoWiki, the ECHOLOT core (docs/PLAN.md M7.6): its Schemas, import into the workspace, and
writing a run's values back. The tools act with the workspace owner's own NeoWiki account; the
password never reaches the model. Writing is approval-gated: it changes a shared wiki."""

from __future__ import annotations

import asyncio
import uuid
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError
from pydantic_ai import RunContext, ToolReturn
from pydantic_ai.toolsets import FunctionToolset

from echolot_app.agent.contracts import ToolResult, UiAction, error_result, to_tool_return
from echolot_app.agent.deps import AgentDeps
from echolot_app.db import NeoWikiWriteback, Workspace
from echolot_app.neowiki import service
from echolot_app.neowiki.check import describe
from echolot_app.neowiki.client import NeoWikiError

if TYPE_CHECKING:
    from echolot_app.state import AppState

neowiki_toolset: FunctionToolset[AgentDeps] = FunctionToolset()

# how long neowiki_write_back waits for a small write-back to end before it answers
WAIT_FOR_WRITE_S = 120.0
OUTCOMES = {
    "write": "to write",
    "written": "written",
    "same": "already so",
    "different": "holds another value",
    "conflict": "changed in NeoWiki since the import",
    "refused": "refused",
    "no_value": "no value",
    "missing": "no NeoWiki record",
    "failed": "failed",
}


@neowiki_toolset.tool
async def neowiki_schemas(ctx: RunContext[AgentDeps], name: str | None = None) -> ToolReturn:
    """List NeoWiki's Schemas, or describe one: its properties with their type, whether they are
    required or take several values, and which Schemas a relation points to.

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
                schema = await client.schema(name.strip())
            await db.commit()
    except _REFUSALS as exc:
        return error_result(str(exc))
    data = {
        "schema": name,
        "description": schema.description,
        "dependent": schema.subjects_are_dependent,
        "properties": describe(schema),
    }
    return to_tool_return(
        ToolResult(
            summary=f"Schema {name}: {len(schema.property_definitions)} properties", data=data
        )
    )


@neowiki_toolset.tool
async def neowiki_import(ctx: RunContext[AgentDeps], schema: str, limit: int = 1000) -> ToolReturn:
    """Read a Schema's Subjects from NeoWiki into a new input file of this workspace (newest
    first, at most `limit`). It only reads, with the user's own account. Each record is plain
    text: "Label", one column per property (several values in one cell, separated by "; "), the
    values of the Subjects on its page that it points to in columns named by the path (a
    Person's "Name" and "Statement"; "Birth · Timespan · Start"), labels for Subjects on other
    pages, and "NeoWiki record", a link to where NeoWiki shows the record in full. `_neowiki`,
    hidden from the table, says where it came from: scripts leave it alone, the write-back needs
    it. The answer says what the records lack by the Schema's rules.

    Args:
        schema: The Schema's name, e.g. "Person".
        limit: At most this many records (up to 5,000).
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
                app, db, owner, deps.workspace.id, schema.strip(), limit
            )
            await db.commit()
    except _REFUSALS as exc:
        return error_result(str(exc))
    origin = record.meta["neowiki"]
    more = "" if origin["complete"] else f" (the first {origin['count']:,}; the Schema has more)"
    summary = (
        f"Imported {origin['count']:,} {schema} record(s) from NeoWiki into {record.name}{more}"
    )
    data = {
        "file_id": str(record.id),
        "name": record.name,
        "records": origin["count"],
        "complete": origin["complete"],
        "columns": record.meta.get("columns"),
        "check": origin["check"],
    }
    action = UiAction(type="open_file", file_id=str(record.id))
    return to_tool_return(ToolResult(summary=summary, data=data, ui_actions=[action]))


@neowiki_toolset.tool
async def neowiki_preview_write_back(
    ctx: RunContext[AgentDeps],
    run_id: str,
    property: str,
    column: str,
    template: str = "{value}",
    replace: bool = False,
) -> ToolReturn:
    """What writing a run's values back to NeoWiki would do, without writing anything: for each
    row, the value and whether it would be written, is already there, would replace another
    value, or is refused, and why. Use it before neowiki_write_back and tell the user the
    counts. It works from the import; the write checks every row against NeoWiki again.

    Args:
        run_id: A finished run over a file imported from NeoWiki.
        property: The Schema property to set, e.g. "Equivalent".
        column: The run's output column that holds each record's value, as the script decided
            it by the rule agreed with the user (empty where nothing is to be written).
        template: How the value is written, with {value}, e.g.
            "http://www.wikidata.org/entity/{value}" when the column holds QIDs and the property
            is a URL such as Equivalent.
        replace: Replace a value NeoWiki already has, only when the user asks for it.
    """
    deps, app = ctx.deps, _app(ctx)
    if app is None:
        return error_result(OFF)
    mapping, run = _mapping(property, column, template, replace), _uuid(run_id)
    if mapping is None:
        return error_result("the property, column or template is not valid")
    if run is None:
        return error_result(f"{run_id!r} is not a run ID")
    try:
        async with deps.session() as db:
            found = await service.preview(app, db, deps.workspace.id, run, mapping)
    except _REFUSALS as exc:
        return error_result(str(exc))
    counts = _counts(found["counts"])
    summary = f"A write-back of {property} would do this with {found['total']} rows: {counts}"
    return to_tool_return(
        ToolResult(
            summary=summary, data=found, ui_actions=[UiAction(type="open_run", run_id=run_id)]
        )
    )


@neowiki_toolset.tool(requires_approval=True)
async def neowiki_write_back(
    ctx: RunContext[AgentDeps],
    run_id: str,
    property: str,
    column: str,
    purpose: str,
    template: str = "{value}",
    replace: bool = False,
) -> ToolReturn:
    """Write a run's values to NeoWiki: one value per Subject, under the user's own account,
    with an edit summary naming the run. Every row is read again first, checked, and dry-run by
    NeoWiki; rows changed in NeoWiki since the import, or refused, are left alone. The user
    approves on a card; a write-back changes a wiki other people use, so propose it only once
    the user has agreed the rule that filled the column and seen its results on a sample, after
    neowiki_preview_write_back. It runs in the background; a small one ends before this
    answers, a large one goes on (see neowiki_write_back_status).

    Args:
        run_id: A finished run over a file imported from NeoWiki.
        property: The Schema property to set, e.g. "Equivalent".
        column: The run's output column that holds each record's value.
        purpose: One sentence for the approval card, e.g. "Add the Wikidata links we agreed on".
        template: How the value is written, with {value}.
        replace: Replace a value NeoWiki already has, only when the user asked for it.
    """
    deps, app = ctx.deps, _app(ctx)
    if app is None:
        return error_result(OFF)
    mapping, run = _mapping(property, column, template, replace), _uuid(run_id)
    if mapping is None:
        return error_result("the property, column or template is not valid")
    if run is None:
        return error_result(f"{run_id!r} is not a run ID")
    try:
        async with deps.session() as db:
            owner = await _owner(db, deps)
            if owner is None:
                return error_result("the workspace has no owner to write as")
            writeback = await service.start_writeback(
                app, db, owner, deps.workspace.id, run, mapping
            )
            writeback_id = writeback.id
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


_REFUSALS = (service.NeoWikiOff, service.NoAccount, service.WriteBackError, NeoWikiError)


OFF = "NeoWiki is not set up on this server (ECHO_NEOWIKI_URL)"


def _app(ctx: RunContext[AgentDeps]) -> AppState | None:
    if ctx.deps.app is None or not ctx.deps.settings.neowiki_url:
        return None
    return ctx.deps.app


async def _owner(db: Any, deps: AgentDeps) -> uuid.UUID | None:
    workspace = await db.get(Workspace, deps.workspace.id)
    return workspace.owner_id if workspace else None


def _mapping(property: str, column: str, template: str, replace: bool) -> service.Mapping | None:
    fields = {"property": property, "column": column, "template": template}
    try:
        return service.Mapping.model_validate({**fields, "replace": replace})
    except ValidationError:
        return None


def _uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value.strip())
    except ValueError:
        return None
