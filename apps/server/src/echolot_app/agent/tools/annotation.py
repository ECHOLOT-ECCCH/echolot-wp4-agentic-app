"""Reading scans and PDFs (docs/PLAN.md M10.3, M10.4): the agent guides the user through the
setup in the chat and reads the pages with a vision model on OpenRouter, with the user's key.

Sending pages out is approval-gated: the survey (a few pages, to see what they hold), agreeing
the setup (which also covers the five-page preview) and the full run, and reading failed pages
again. The model never sees a page itself; it sees what the reading model wrote down."""

from __future__ import annotations

import asyncio
import uuid
from collections import Counter
from typing import Any

from pydantic import BaseModel, ValidationError
from pydantic_ai import RunContext, ToolReturn
from pydantic_ai.toolsets import FunctionToolset
from sqlalchemy import select

from echolot_app.agent.contracts import (
    MAX_DATA_CHARS,
    ToolResult,
    UiAction,
    error_result,
    to_tool_return,
)
from echolot_app.agent.deps import AgentDeps
from echolot_app.annotation import jobs
from echolot_app.annotation.jobs import AnnotationError, PageRef
from echolot_app.annotation.models import SUGGESTED, AnnotationNotReady
from echolot_app.annotation.setup import (
    Progress,
    Setup,
    Topic,
    agree,
    get_setup,
    latest_setup,
    progress_of,
    save_setup,
)
from echolot_app.db import AnnotationPage, AnnotationRun, AnnotationSetup, Author, Workspace

annotation_toolset: FunctionToolset[AgentDeps] = FunctionToolset()

WAIT_S = 150.0  # how long the survey, the preview and a small run are waited for
SMALL_RUN = 10  # pages: a run this small is waited for
MAX_TEXT_CHARS = 6000  # of one page's text in annotation_page
MAX_LISTED = 40
OFF = "Reading pages needs the app's state; it is not available here"


class PageArg(BaseModel):
    file_id: str
    page: int = 1


@annotation_toolset.tool
async def annotation_status(ctx: RunContext[AgentDeps]) -> ToolReturn:
    """Where reading the workspace's scans and PDFs stands: the files of pages, the setup's
    latest version (agreed or a draft), how many pages are read, failed, skipped or not read yet
    with it, the last run, and the models that can be chosen."""
    deps = ctx.deps
    if deps.app is None:
        return error_result(OFF)
    async with deps.session() as db:
        files = await jobs.page_files(db, deps.workspace.id)
        row = await latest_setup(db, deps.workspace.id)
        setup = Setup.model_validate(row.setup) if row else Setup()
        key = jobs.key_of("all", setup, deps.app.settings.annotation_model)
        read = await jobs.readings(db, deps.workspace.id, key)
        last = await _last_run(db, deps.workspace.id)
    refs = jobs.all_pages(files)
    counts = Counter(
        (read[(str(r.file.id), r.page)].status if (str(r.file.id), r.page) in read else "not read")
        for r in refs
    )
    data: dict[str, Any] = {
        "files": [
            {"file_id": str(f.id), "name": f.name, "pages": f.meta["pages"]["count"]} for f in files
        ],
        "pages": len(refs),
        "with_the_setup": dict(counts),
        "setup": _setup_data(row, deps.app.settings.annotation_model),
        "last_run": _run_data(last) if last else None,
        "models": [{"id": m, "note": n} for m, n in SUGGESTED],
        "default_model": deps.app.settings.annotation_model,
    }
    summary = f"{len(refs)} page(s) in {len(files)} file(s); " + (
        ", ".join(f"{n} {k}" for k, n in counts.items()) or "nothing to read"
    )
    return to_tool_return(ToolResult(summary=summary, data=data))


@annotation_toolset.tool(requires_approval=True)
async def annotation_survey(
    ctx: RunContext[AgentDeps], file_ids: list[str] | None = None, model: str | None = None
) -> ToolReturn:
    """Look at a few pages (three, spread over the files) to see what they hold: kinds of
    page, typed or handwritten, tables, figures, stamps, languages, scripts, kinds of names,
    condition. The pages go to the model on OpenRouter, with the user's key: the user approves
    that on a card. Do it first, before any question about the setup, so that you ask only
    the questions these pages call for.

    Args:
        file_ids: The scans or PDFs to look at; leave it out for all of the workspace's.
        model: An OpenRouter model id; leave it out for the server's default.
    """
    deps, app = ctx.deps, ctx.deps.app
    if app is None:
        return error_result(OFF)
    try:
        async with deps.session() as db:
            files = await jobs.page_files(db, deps.workspace.id, file_ids)
            row = await latest_setup(db, deps.workspace.id)
            if row is None:
                row = await save_setup(db, deps.workspace.id, Setup(), note="the usual setup")
            if model and model.strip() != Setup.model_validate(row.setup).model.strip():
                draft = Setup.model_validate({**row.setup, "model": model.strip()})
                row = await save_setup(db, deps.workspace.id, draft, note="the model chosen")
            refs = jobs.spread(jobs.all_pages(files), jobs.SURVEY_PAGES)
            run = await jobs.start_run(
                app,
                db,
                workspace_id=deps.workspace.id,
                user_id=await _owner(db, deps),
                setup_row=row,
                scope="survey",
                refs=refs,
            )
            run_id = run.id
    except (AnnotationError, AnnotationNotReady, ValidationError) as exc:
        return error_result(str(exc))
    return await _run_result(deps, run_id, wait=WAIT_S)


@annotation_toolset.tool
async def annotation_setup(
    ctx: RunContext[AgentDeps],
    setup: Setup,
    questions: list[Topic],
    answered: list[Topic] | None = None,
    not_needed: dict[Topic, str] | None = None,
    note: str | None = None,
) -> ToolReturn:
    """Save the setup and where its questions stand; the user sees it fill in, in a panel
    above the chat. Call it right after the survey, with the usual setup, the questions you will
    ask and why the others are not needed; then again after each answer, with the setup changed
    and the topic added to ``answered``. A draft is changed in place; after an agreed version it
    becomes a new version. When every question is answered, ask the user to agree it
    (annotation_agree).

    Args:
        setup: How the pages are read: what the user chose, the usual answer otherwise.
        questions: The topics you ask, only those these pages call for: leave_out (envelopes,
            blank pages), tables, figures (figures and stamps), names; duplicates, positions
            and model only if the user raised them; always instructions last (anything else,
            where you may offer what the survey noticed, e.g. restoring accents).
        answered: The topics the user has answered so far.
        not_needed: For a usual topic you do not ask, why, from the survey (e.g. tables:
            "no tables on the pages").
        note: Why this version, in a few words.
    """
    deps, app = ctx.deps, ctx.deps.app
    if app is None:
        return error_result(OFF)
    progress = Progress(questions=questions, answered=answered or [], not_needed=not_needed or {})
    async with deps.session() as db:
        row = await save_setup(
            db, deps.workspace.id, setup, note=note, author=Author.AGENT, progress=progress
        )
        await db.commit()
        data = _setup_data(row, app.settings.annotation_model) or {}
    view = progress.view(setup, app.settings.annotation_model)
    kind = "agreed" if row.agreed_at else "a draft"
    if view["next"]:
        summary = (
            f"Setup version {row.version} ({kind}): {view['answered']} of {view['questions']} "
            f"answered; ask question {view['number']} of {view['questions']}: {view['next_what']}"
        )
    else:
        summary = (
            f"Setup version {row.version} ({kind}): every question answered; ask the user to "
            "agree it (annotation_agree)"
        )
    return to_tool_return(ToolResult(summary=summary, data=data))


@annotation_toolset.tool(requires_approval=True)
async def annotation_agree(ctx: RunContext[AgentDeps], version: int, purpose: str) -> ToolReturn:
    """Ask the user to agree a version of the setup, on a card that shows it as a short table.
    Agreeing it also lets you read the five pages of the preview with it (annotation_preview)
    without another card.

    Args:
        version: The setup's version, from annotation_setup.
        purpose: One sentence for the card, e.g. "Read the parish registers, names of people
            and places".
    """
    deps, app = ctx.deps, ctx.deps.app
    if app is None:
        return error_result(OFF)
    async with deps.session() as db:
        row = await get_setup(db, deps.workspace.id, version)
        if row is None:
            return error_result(f"there is no setup version {version}")
        agree(row)
        await db.commit()
        data = _setup_data(row, app.settings.annotation_model)
    return to_tool_return(
        ToolResult(summary=f"The user agreed setup version {version}", data=data or {})
    )


@annotation_toolset.tool
async def annotation_preview(
    ctx: RunContext[AgentDeps], pages: list[PageArg] | None = None
) -> ToolReturn:
    """Read five pages with the agreed setup and open the first in the viewer, where the
    regions are drawn over the page. Then tell the user what was read, ask them to look, and
    agree corrections; a changed setup reads them again.

    Args:
        pages: The pages to read; leave it out for five pages spread over the files.
    """
    deps, app = ctx.deps, ctx.deps.app
    if app is None:
        return error_result(OFF)
    try:
        async with deps.session() as db:
            row = await _agreed(db, deps)
            files = await jobs.page_files(db, deps.workspace.id)
            refs = (
                _chosen(files, pages)
                if pages
                else jobs.spread(jobs.all_pages(files), jobs.PREVIEW_PAGES)
            )
            if len(refs) > jobs.PREVIEW_PAGES:
                return error_result(f"a preview reads at most {jobs.PREVIEW_PAGES} pages")
            run = await jobs.start_run(
                app,
                db,
                workspace_id=deps.workspace.id,
                user_id=await _owner(db, deps),
                setup_row=row,
                scope="preview",
                refs=refs,
            )
            run_id = run.id
    except (AnnotationError, AnnotationNotReady) as exc:
        return error_result(str(exc))
    return await _run_result(deps, run_id, wait=WAIT_S)


@annotation_toolset.tool(requires_approval=True)
async def annotation_run(ctx: RunContext[AgentDeps], purpose: str) -> ToolReturn:
    """Read every page with the agreed setup, in the background; pages already read with it
    are not read again. The user approves on a card with the number of pages and the model.
    Propose it only after the preview, once the user is content with it.

    Args:
        purpose: One sentence for the card.
    """
    return await _start(ctx, "all", None)


@annotation_toolset.tool(requires_approval=True)
async def annotation_retry(
    ctx: RunContext[AgentDeps], pages: list[PageArg] | None = None
) -> ToolReturn:
    """Read again pages that failed (or those named), with the agreed setup. To try another
    model, save and agree a setup that names it first.

    Args:
        pages: The pages; leave it out for every page that failed.
    """
    return await _start(ctx, "retry", pages)


@annotation_toolset.tool
async def annotation_needs_attention(ctx: RunContext[AgentDeps]) -> ToolReturn:
    """The pages the user should look at, with the reason: failed, nothing read on them, partly
    unclear, or not read yet with the setup's latest version."""
    deps, app = ctx.deps, ctx.deps.app
    if app is None:
        return error_result(OFF)
    async with deps.session() as db:
        row = await latest_setup(db, deps.workspace.id)
        setup = Setup.model_validate(row.setup) if row else Setup()
        read = await jobs.readings(
            db, deps.workspace.id, jobs.key_of("all", setup, app.settings.annotation_model)
        )
        files = await jobs.page_files(db, deps.workspace.id)
    found = [
        {"file_id": str(r.file.id), "name": r.file.name, "page": r.page, "why": why}
        for r in jobs.all_pages(files)
        if (why := jobs.attention(r, read.get((str(r.file.id), r.page)))) is not None
    ]
    counts = Counter(f["why"].split(":")[0] for f in found)
    summary = (
        f"{len(found)} page(s) need a look: " + ", ".join(f"{n} {k}" for k, n in counts.items())
        if found
        else "No page needs a look"
    )
    actions = (
        [UiAction(type="open_file", file_id=found[0]["file_id"], page=found[0]["page"])]
        if found and found[0]["why"] != "not read yet"
        else []
    )
    return to_tool_return(
        ToolResult(
            summary=summary,
            data={"pages": found[:MAX_LISTED], "more": max(0, len(found) - MAX_LISTED)},
            ui_actions=actions,
        )
    )


@annotation_toolset.tool
async def annotation_page(ctx: RunContext[AgentDeps], file_id: str, page: int = 1) -> ToolReturn:
    """What was read on a page: its regions (kind, how written, text, a table's rows, a
    figure's description), the names found, and what was unclear; and open it in the viewer
    with the regions drawn. Use it to talk about a page with the user.

    Args:
        file_id: A scan or PDF of this workspace.
        page: The page, from 1.
    """
    deps, app = ctx.deps, ctx.deps.app
    if app is None:
        return error_result(OFF)
    found = _uuid(file_id)
    if found is None:
        return error_result(f"{file_id!r} is not a file ID")
    async with deps.session() as db:
        row = await latest_setup(db, deps.workspace.id)
        key = (
            jobs.key_of("all", Setup.model_validate(row.setup), app.settings.annotation_model)
            if row
            else None
        )
        reading = await jobs.latest_reading(db, deps.workspace.id, found, page, key)
    action = UiAction(type="open_file", file_id=file_id, page=page)
    if reading is None:
        return to_tool_return(
            ToolResult(summary=f"Page {page} has not been read yet", ui_actions=[action])
        )
    data: dict[str, Any] = {
        "status": reading.status,
        "reason": reading.reason,
        "model": reading.model,
        "with_the_latest_setup": reading.key == key,
        **_cut(reading.reading),
    }
    regions = len(reading.reading.get("regions", []))
    names = len(reading.reading.get("names", []))
    summary = f"Page {page}: {reading.status}, {regions} region(s), {names} name(s)"
    return to_tool_return(ToolResult(summary=summary, data=data, ui_actions=[action]))


@annotation_toolset.tool
async def annotation_leave(ctx: RunContext[AgentDeps], pages: list[PageArg]) -> ToolReturn:
    """Leave pages out of the results at the user's word (a failed page that is not worth
    another try, a blank page). annotation_retry reads them after all.

    Args:
        pages: The pages to leave out.
    """
    deps, app = ctx.deps, ctx.deps.app
    if app is None:
        return error_result(OFF)
    try:
        async with deps.session() as db:
            row = await latest_setup(db, deps.workspace.id)
            setup = Setup.model_validate(row.setup) if row else Setup()
            key = jobs.key_of("all", setup, app.settings.annotation_model)
            files = await jobs.page_files(db, deps.workspace.id, list({p.file_id for p in pages}))
            refs = _chosen(files, pages)
            read = await jobs.readings(db, deps.workspace.id, key)
            for ref in refs:
                found = read.get((str(ref.file.id), ref.page))
                if found is None:
                    found = AnnotationPage(
                        workspace_id=deps.workspace.id,
                        file_id=ref.file.id,
                        page=ref.page,
                        key=key,
                        model=jobs.model_id_of(setup, app.settings.annotation_model),
                        reading={},
                    )
                    db.add(found)
                found.status, found.reason = "left", "left out by the user"
            await db.commit()
    except AnnotationError as exc:
        return error_result(str(exc))
    return to_tool_return(ToolResult(summary=f"{len(refs)} page(s) left out"))


# --- helpers ----------------------------------------------------------------------------------


async def _start(ctx: RunContext[AgentDeps], scope: str, pages: list[PageArg] | None) -> ToolReturn:
    deps, app = ctx.deps, ctx.deps.app
    if app is None:
        return error_result(OFF)
    try:
        async with deps.session() as db:
            row = await _agreed(db, deps)
            files = await jobs.page_files(db, deps.workspace.id)
            if pages:
                refs = _chosen(files, pages)
            elif scope == "retry":
                setup = Setup.model_validate(row.setup)
                read = await jobs.readings(
                    db, deps.workspace.id, jobs.key_of("all", setup, app.settings.annotation_model)
                )
                refs = [
                    r
                    for r in jobs.all_pages(files)
                    if (p := read.get((str(r.file.id), r.page))) is not None
                    and p.status == "failed"
                ]
                if not refs:
                    return error_result("no page failed")
            else:
                refs = jobs.all_pages(files)
            run = await jobs.start_run(
                app,
                db,
                workspace_id=deps.workspace.id,
                user_id=await _owner(db, deps),
                setup_row=row,
                scope=scope,
                refs=refs,
            )
            run_id, total = run.id, run.total
    except (AnnotationError, AnnotationNotReady) as exc:
        return error_result(str(exc))
    return await _run_result(deps, run_id, wait=WAIT_S if total <= SMALL_RUN else 0)


@annotation_toolset.tool
async def annotation_run_status(ctx: RunContext[AgentDeps], run_id: str) -> ToolReturn:
    """Where a run of reading pages stands: pages done of all, the count per outcome, and the
    tokens used.

    Args:
        run_id: The ID annotation_run or annotation_retry answered with.
    """
    found = _uuid(run_id)
    if found is None:
        return error_result(f"{run_id!r} is not a run ID")
    return await _run_result(ctx.deps, found, wait=0)


async def _run_result(deps: AgentDeps, run_id: uuid.UUID, *, wait: float) -> ToolReturn:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + wait
    while True:
        async with deps.session() as db:
            run = await db.get(AnnotationRun, run_id)
            if run is None or run.workspace_id != deps.workspace.id:
                return error_result("no such run of reading pages in this workspace")
            data = _run_data(run)
            pages = await _survey_or_preview(db, run, deps) if run.status != "running" else []
        if data["status"] != "running" or loop.time() >= deadline:
            break
        await asyncio.sleep(1.0)
    counts = ", ".join(f"{n} {k}" for k, n in data["counts"].items()) or "none yet"
    what = {"survey": "The survey", "preview": "The preview"}.get(data["scope"], "Reading")
    if data["status"] == "running":
        summary = f"{what} is going on: {data['done']} of {data['total']} pages ({counts})"
    elif data["status"] == "failed":
        summary = f"{what} stopped after {data['done']} pages: {data['error']} ({counts})"
    else:
        summary = f"{what} ended: {counts}"
    actions: list[UiAction] = []
    if pages:
        data["pages"] = pages
        if data["scope"] != "survey":
            actions.append(
                UiAction(type="open_file", file_id=pages[0]["file_id"], page=pages[0]["page"])
            )
    return to_tool_return(ToolResult(summary=summary, data=data, ui_actions=actions))


async def _survey_or_preview(db: Any, run: AnnotationRun, deps: AgentDeps) -> list[dict[str, Any]]:
    """What the pages of a survey or a preview hold, for the agent to tell the user."""
    if run.scope not in ("survey", "preview") or deps.app is None:
        return []
    row = await get_setup(db, run.workspace_id, run.setup_version)
    if row is None:
        return []
    key = jobs.key_of(
        run.scope, Setup.model_validate(row.setup), deps.app.settings.annotation_model
    )
    by_page = await jobs.readings(db, run.workspace_id, key)
    out = []
    for file_id, page in run.pages:
        found = by_page.get((file_id, int(page)))
        if found is None:
            continue
        item: dict[str, Any] = {"file_id": file_id, "page": page, "status": found.status}
        if found.reason:
            item["reason"] = found.reason
        if run.scope == "survey":
            item.update(found.reading)
        else:
            reading = found.reading
            regions = reading.get("regions", [])
            item.update(
                page_type=reading.get("page_type"),
                regions=dict(Counter(r["kind"] for r in regions)),
                writing=dict(Counter(r["writing"] for r in regions if r["writing"] != "none")),
                names=[f"{n['kind']}: {n['text']}" for n in reading.get("names", [])][:30],
                unclear=reading.get("unclear") or None,
                first_lines=_first_lines(regions),
            )
        out.append(item)
    return out


def _first_lines(regions: list[dict[str, Any]], n: int = 4) -> list[str]:
    lines: list[str] = []
    for region in regions:
        for line in str(region.get("text", "")).splitlines():
            if line.strip():
                lines.append(line.strip()[:160])
            if len(lines) >= n:
                return lines
    return lines


def _cut(reading: dict[str, Any]) -> dict[str, Any]:
    """A page's reading within what one answer may hold: long texts are shortened."""
    left = MAX_TEXT_CHARS
    regions = []
    for region in reading.get("regions", []):
        item = dict(region)
        text = str(item.get("text", ""))
        if len(text) > left:
            item["text"] = text[: max(0, left)] + " […]"
        left -= len(text)
        if "rows" in item and len(item["rows"]) > 30:
            item["rows"] = [*item["rows"][:30], [f"… {len(region['rows']) - 30} more rows"]]
        regions.append(item)
    out = {**reading, "regions": regions}
    while len(str(out)) > MAX_DATA_CHARS - 1500 and out["regions"]:
        out["regions"] = out["regions"][:-1]
        out["cut"] = "later regions left out; the page holds more"
    return out


def _chosen(files: list[Any], pages: list[PageArg]) -> list[PageRef]:
    by_id = {str(f.id): f for f in files}
    refs = []
    for p in pages:
        file = by_id.get(p.file_id)
        if file is None:
            raise AnnotationError(f"{p.file_id} is not a scan or PDF of this workspace")
        if not 1 <= p.page <= int(file.meta["pages"]["count"]):
            raise AnnotationError(f"{file.name} has no page {p.page}")
        refs.append(PageRef(file, p.page))
    return refs


async def _agreed(db: Any, deps: AgentDeps) -> AnnotationSetup:
    row = await latest_setup(db, deps.workspace.id)
    if row is None:
        raise AnnotationError("There is no setup yet: agree one with the user first.")
    if row.agreed_at is None:
        raise AnnotationError(
            f"Setup version {row.version} is a draft: ask the user to agree it "
            "(annotation_agree) first."
        )
    return row


async def _last_run(db: Any, workspace_id: uuid.UUID) -> AnnotationRun | None:
    return (
        await db.execute(
            select(AnnotationRun)
            .where(AnnotationRun.workspace_id == workspace_id)
            .order_by(AnnotationRun.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


def _setup_data(row: AnnotationSetup | None, default_model: str) -> dict[str, Any] | None:
    if row is None:
        return None
    setup = Setup.model_validate(row.setup)
    return {
        "version": row.version,
        "agreed": row.agreed_at is not None,
        "setup": row.setup,
        "questions": progress_of(row).view(setup, default_model),
        "note": row.note,
    }


def _run_data(run: AnnotationRun) -> dict[str, Any]:
    return {
        "run_id": str(run.id),
        "scope": run.scope,
        "setup_version": run.setup_version,
        "status": run.status,
        "done": run.done,
        "total": run.total,
        "counts": run.counts,
        "tokens": run.usage,
        "error": run.error,
    }


async def _owner(db: Any, deps: AgentDeps) -> uuid.UUID | None:
    workspace = await db.get(Workspace, deps.workspace.id)
    return workspace.owner_id if workspace else None


def _uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None
