"""NeoWiki for the routes and the agent (docs/PLAN.md 12h): the user's account, import from a
Schema, and writing a run's values back.

The app talks to NeoWiki, never the runner (M6.1): scripts do not see the wiki or the account.
A write-back changes one Statement per Subject, under the account of the user who started it,
and only after three checks per row: the property still holds what the import read (no edit in
between), the per-record check (``check.RecordCheck``), and NeoWiki's own dry run. NeoWiki 0.1.1
stores a write even when it reports errors, so these checks are the gate (DECISIONS 2026-12-03).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Iterable
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Literal

import anyio
import httpx
import structlog
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from echolot_app import tree
from echolot_app.crypto import SecretBoxError
from echolot_app.db import File, FileKind, NeoWikiAccount, NeoWikiWriteback, Run, utcnow
from echolot_app.neowiki.check import RecordCheck
from echolot_app.neowiki.client import NeoWikiClient, NeoWikiError, NeoWikiNotFound
from echolot_app.neowiki.models import (
    PageSubjects,
    PropertyDefinition,
    Schema,
    Statement,
    Subject,
    SubjectSummary,
)
from echolot_app.neowiki.records import (
    HIDDEN,
    LABEL,
    MAX_STEPS,
    RECORD,
    Follow,
    Reader,
    default_list_columns,
    import_record,
    ordered_columns,
    raw,
)
from echolot_app.neowiki.shape import WRITABLE_TYPES
from echolot_app.runs.service import records_reader, result_rows

if TYPE_CHECKING:  # the state builds the agent, whose tools use this module
    from echolot_app.state import AppState

log = structlog.get_logger(__name__)

MAX_IMPORT = 5000


class NeoWikiOff(Exception):
    def __init__(self) -> None:
        super().__init__("NeoWiki is not set up on this server (ECHO_NEOWIKI_URL)")


class NoAccount(Exception):
    def __init__(self, detail: str = "") -> None:
        super().__init__(detail or "Add your NeoWiki bot password in Settings → Keys first")


class WriteBackError(Exception):
    """A write-back that cannot start: the run, its input or the mapping does not fit."""


# -- the account ------------------------------------------------------------------------------


async def get_account(db: AsyncSession, user_id: uuid.UUID) -> NeoWikiAccount | None:
    rows = await db.execute(select(NeoWikiAccount).where(NeoWikiAccount.user_id == user_id))
    return rows.scalar_one_or_none()


def new_client(state: AppState) -> NeoWikiClient:
    url = state.settings.neowiki_url
    if not url:
        raise NeoWikiOff()
    if state.neowiki_transport is not None:
        http = httpx.AsyncClient(timeout=30, transport=state.neowiki_transport)
        return NeoWikiClient(url, http=http, retry_wait_s=0)
    return NeoWikiClient(url)


async def save_account(
    state: AppState, db: AsyncSession, user_id: uuid.UUID, username: str, password: str
) -> NeoWikiAccount:
    """Stores the bot password once NeoWiki has accepted it."""
    client = new_client(state)
    try:
        await client.login(username, password)
    finally:
        await client.aclose()
    account = await get_account(db, user_id)
    if account is None:
        account = NeoWikiAccount(user_id=user_id)
        db.add(account)
    account.username = username
    account.encrypted_password = state.secret_box.encrypt(password)
    account.last_used_at = utcnow()
    await db.flush()
    await db.refresh(account)
    log.info("neowiki.account_saved", user_id=str(user_id))
    return account


@contextlib.asynccontextmanager
async def signed_in(
    state: AppState, db: AsyncSession, user_id: uuid.UUID | None
) -> AsyncIterator[NeoWikiClient]:
    """A client signed in with the user's own bot password."""
    account = await get_account(db, user_id) if user_id else None
    if account is None:
        raise NoAccount()
    try:
        password = state.secret_box.decrypt(account.encrypted_password)
    except SecretBoxError as exc:
        raise NoAccount(
            "The stored NeoWiki password can no longer be read: enter it again"
        ) from exc
    client = new_client(state)
    try:
        await client.login(account.username, password)
        account.last_used_at = utcnow()
        yield client
    finally:
        await client.aclose()


# -- import -----------------------------------------------------------------------------------


class NoSubjects(NeoWikiNotFound):
    pass


async def import_schema(
    state: AppState,
    db: AsyncSession,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    schema_name: str,
    limit: int,
    follow: list[str] | None = None,
) -> File:
    """Reads a Schema's Subjects (newest first, at most ``limit``) into a new input file.

    Each record comes with its parts, and with the linked records that ``follow`` names, read in
    full: by default every link one step away (``records.Follow``). That costs about what reading
    their labels did, one request per linked record: NeoWiki gives a record with its parts and
    its links' labels in one answer.
    """
    from echolot_app.routers.files import store_upload  # the routers import this module

    limit = max(1, min(limit, MAX_IMPORT))
    mains: list[tuple[SubjectSummary, Subject]] = []
    problems: Counter[tuple[str, str, str]] = Counter()
    wanting = 0
    complete = True
    async with signed_in(state, db, user_id) as client:
        schema = await client.schema(schema_name)
        schemas: dict[str, Schema] = {schema_name: schema}
        reader = Reader(schemas, Follow.of(follow))
        check = RecordCheck(schema)
        async for summary in client.subjects(schema_name):
            if len(mains) >= limit:
                complete = False
                break
            page = await client.page_subjects(summary.page_id)
            main = page.subjects.get(summary.id)
            if main is None:
                continue
            reader.add(_on_page(page), full=main.id)
            await _read_schemas(client, schemas, page.subjects.values())
            mains.append((summary, main))
            found = check(main.statements)
            wanting += bool(found)
            problems.update((v.property_name or "", v.code, v.severity) for v in found)
        linked = await _read_linked(client, reader, [reader.known[main.id] for _, main in mains])
        urls = {main.id: await client.record_url(main.id) for _, main in mains}
        wiki, account = client.url, client.user
    records = [
        import_record(reader.known[main.id], summary, reader, urls[main.id])
        for summary, main in mains
    ]
    if not records:
        raise NoSubjects(f"NeoWiki has no Subjects of the Schema {schema_name!r}")
    # where a person opens any of the Subjects: the record's address with another ID in it
    first = mains[0][1].id
    subject_url = urls[first].replace(first, "{id}")
    paths = ordered_columns(tree.paths(records), schema)

    body = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records).encode()
    name = f"neowiki-{_slug(schema_name)}-{utcnow():%Y-%m-%d-%H%M}.jsonl"
    file = await store_upload(
        db, state.storage, workspace_id, name, _chunks(body), "application/x-ndjson"
    )
    file.meta = {
        **file.meta,
        # the record keeps _neowiki for the write-back; the views and the export leave it out
        "columns": ordered_columns(list(file.meta.get("columns") or []), schema),
        "hidden_columns": [HIDDEN],
        "nested": True,
        "paths": paths,
        "list_columns": default_list_columns(paths, schema),
        "neowiki": {
            "wiki": wiki,
            "schema": schema_name,
            "account": account,
            "imported_at": utcnow().isoformat(),
            "count": len(records),
            "complete": complete,
            # records as trees (M7.10); a file imported before holds flat records
            "records": "tree",
            "subject_url": subject_url,
            "follow": reader.follow.listed(),
            "linked": {
                "read": linked,
                "unreadable": len(reader.failed),
                "unused_paths": reader.unused(),
            },
            "schema_definition": schema.model_dump(mode="json", by_alias=True, exclude_none=True),
            # every Schema the records' Subjects are of, for checking a change to any of them
            "schemas": {
                name: found.model_dump(mode="json", by_alias=True, exclude_none=True)
                for name, found in sorted(schemas.items())
            },
            "check": {
                "records_wanting": wanting,
                "violations": [
                    {"property": p, "code": c, "severity": s, "records": n}
                    for (p, c, s), n in problems.most_common()
                ],
            },
        },
    }
    await db.flush()
    log.info(
        "neowiki.imported",
        schema=schema_name,
        records=len(records),
        linked=linked,
        file_id=str(file.id),
    )
    return file


async def _read_linked(client: NeoWikiClient, reader: Reader, mains: list[Subject]) -> int:
    """Reads the linked records that the records need, one step further each round, then the
    labels of the links left. Answers how many linked records it read in full."""
    read = 0
    for _ in range(MAX_STEPS):
        wanted: set[str] = set().union(*(reader.walk(main).to_read for main in mains))
        wanted -= reader.full | reader.failed
        if not wanted:
            break
        for target in sorted(wanted):
            try:
                found = await client.subject_with_relations(target)
            except NeoWikiError:
                reader.failed.add(target)
                continue
            reader.add(found.values(), full=target)
            await _read_schemas(client, reader.schemas, found.values())
            read += 1
    # the labels of the linked records not read in full, each read once
    labels: set[str] = set().union(*(reader.walk(main).to_label for main in mains))
    for target in sorted(labels):
        try:
            reader.add([await client.subject(target)])
        except NeoWikiError:
            reader.failed.add(target)
    return read


async def _read_schemas(
    client: NeoWikiClient, schemas: dict[str, Schema], subjects: Iterable[Subject]
) -> None:
    """The Schemas of these Subjects, for their properties' order; an unknown one is empty."""
    for subject in subjects:
        if subject.schema_name not in schemas:
            try:
                schemas[subject.schema_name] = await client.schema(subject.schema_name)
            except NeoWikiNotFound:
                schemas[subject.schema_name] = Schema.model_validate({})


def _on_page(page: PageSubjects) -> list[Subject]:
    """The page's Subjects, each knowing its page."""
    return [
        s if s.page_id is not None else s.model_copy(update={"page_id": page.page_id})
        for s in page.subjects.values()
    ]


# -- write-back -------------------------------------------------------------------------------

Outcome = Literal[
    "write", "written", "same", "different", "conflict", "refused", "no_value", "missing", "failed"
]


class Mapping(BaseModel):
    """Which property gets which value: a run's output column, where the script put the value
    the user and the agent agreed on (a rule, not a review per row), written through
    ``template`` (``{value}``), e.g. ``http://www.wikidata.org/entity/{value}`` for a QID."""

    property: str = Field(min_length=1, max_length=255)
    column: str = Field(min_length=1, max_length=255)
    template: str = Field(default="{value}", max_length=500)
    replace: bool = False


@dataclass
class RowPlan:
    row: int
    subject: str | None
    page_id: int | None
    title: str | None
    value: str | None = None
    imported: Any = None
    outcome: Outcome = "missing"
    reason: str = ""
    violations: list[dict[str, Any]] = field(default_factory=list)
    record_url: str | None = None
    diff_url: str | None = None


def definition_for(schema: Schema, mapping: Mapping) -> PropertyDefinition:
    definition = schema.property_definitions.get(mapping.property)
    if definition is None:
        raise WriteBackError(f"The Schema has no property {mapping.property!r}")
    if definition.type not in WRITABLE_TYPES:
        raise WriteBackError(f"Writing {definition.type} properties is not supported yet")
    if "{value}" not in mapping.template:
        raise WriteBackError("The template needs {value} where the column's value goes")
    return definition


def plan_row(
    row: dict[str, Any], mapping: Mapping, definition: PropertyDefinition, check: RecordCheck
) -> RowPlan:
    """What a write-back would do with one result row, as of the import (no request)."""
    origin = row["input"].get("_neowiki") or {}
    plan = RowPlan(
        row=int(row["row"]),
        subject=origin.get("subject"),
        page_id=origin.get("page_id"),
        title=origin.get("page_title") or row["input"].get(LABEL),
        record_url=row["input"].get(RECORD),
    )
    if not plan.subject:
        plan.reason = "the record has no NeoWiki Subject"
        return plan
    value, why = _source_value(row, mapping)
    if value is None:
        plan.outcome, plan.reason = "no_value", why
        return plan
    plan.value = mapping.template.replace("{value}", value)
    plan.imported = (origin.get("statements") or {}).get(mapping.property)
    parts = _parts(plan.imported)
    if plan.value in parts:
        plan.outcome, plan.reason = "same", "NeoWiki already has this value"
        return plan
    if parts and not definition.is_multiple and not mapping.replace:
        plan.outcome, plan.reason = "different", f"NeoWiki has {', '.join(parts)}"
        return plan
    try:
        statement = proposed_statement(definition, plan.imported, plan.value, mapping.replace)
    except ValueError:
        plan.outcome, plan.reason = "refused", f"{plan.value!r} is not a {definition.type}"
        return plan
    found = [v for v in check({mapping.property: statement}) if v.property_name == mapping.property]
    if found:
        plan.outcome = "refused"
        plan.reason = "the Schema's rules: " + ", ".join(sorted({v.code for v in found}))
        plan.violations = [v.model_dump(by_alias=True) for v in found]
        return plan
    plan.outcome = "write"
    return plan


def proposed_statement(
    definition: PropertyDefinition, imported: Any, value: str, replace: bool
) -> Statement:
    """The Statement to write: the value alone, or added to the others when the property takes
    several and they are not to be replaced."""
    if definition.type == "number":
        return Statement.of("number", float(value))
    parts = _parts(imported) if definition.is_multiple and not replace else []
    return Statement.of(definition.type, [*parts, value] if value not in parts else parts)


async def preview(
    state: AppState, db: AsyncSession, workspace_id: uuid.UUID, run_id: uuid.UUID, mapping: Mapping
) -> dict[str, Any]:
    """The rows a write-back would write, skip and why, as of the import: no request to NeoWiki.
    The write itself checks every row again against NeoWiki before changing it."""
    run, input_file, result = await _run_files(db, workspace_id, run_id)
    origin = input_file.meta["neowiki"]
    schema = Schema.model_validate(origin.get("schema_definition") or {})
    definition = definition_for(schema, mapping)
    check = RecordCheck(schema)
    plans = [
        plan_row(r, mapping, definition, check)
        for r in await _rows(state, db, run, input_file, result)
    ]
    return {
        "wiki": origin.get("wiki"),
        "schema_name": origin.get("schema"),
        "property": mapping.property,
        "property_type": definition.type,
        "total": len(plans),
        "counts": dict(Counter(p.outcome for p in plans)),
        "examples": [asdict(p) for p in _examples(plans)],
    }


async def start_writeback(
    state: AppState,
    db: AsyncSession,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    run_id: uuid.UUID,
    mapping: Mapping,
) -> NeoWikiWriteback:
    """Checks what can be checked at once, then writes in the background."""
    run, input_file, _ = await _run_files(db, workspace_id, run_id)
    definition_for(
        Schema.model_validate(input_file.meta["neowiki"].get("schema_definition") or {}), mapping
    )
    if not state.settings.neowiki_url:
        raise NeoWikiOff()
    if await get_account(db, user_id) is None:
        raise NoAccount()
    running = await db.execute(
        select(NeoWikiWriteback.id).where(
            NeoWikiWriteback.run_id == run.id, NeoWikiWriteback.status == "running"
        )
    )
    if running.first() is not None:
        raise WriteBackError("A write-back of this run is still going on")
    writeback = NeoWikiWriteback(
        workspace_id=workspace_id, run_id=run.id, user_id=user_id, mapping=mapping.model_dump()
    )
    db.add(writeback)
    await db.commit()  # the background task reads it from its own session
    task = asyncio.create_task(run_writeback(state, writeback.id))
    state.tasks.add(task)
    task.add_done_callback(state.tasks.discard)
    return writeback


async def run_writeback(state: AppState, writeback_id: uuid.UUID) -> None:
    async with state.db.session_factory() as db:
        writeback = await db.get(NeoWikiWriteback, writeback_id)
        if writeback is None:
            return
        try:
            await _write(state, db, writeback)
            writeback.status = "done"
        except (NeoWikiOff, NoAccount, NeoWikiError, WriteBackError) as exc:
            writeback.status, writeback.error = "failed", str(exc)
        except Exception as exc:  # the job must end in a state the browser can show
            log.exception("neowiki.writeback_crashed", writeback_id=str(writeback_id))
            writeback.status, writeback.error = "failed", f"Unexpected error ({type(exc).__name__})"
        writeback.finished_at = utcnow()
        await db.commit()
        log.info(
            "neowiki.writeback_ended",
            id=str(writeback_id),
            status=writeback.status,
            counts=writeback.counts,
        )


async def mark_interrupted(state: AppState) -> None:
    """Write-backs the app was running when it stopped: they end as failed (running one again
    writes only what is still missing)."""
    async with state.db.session_factory() as db:
        await db.execute(
            update(NeoWikiWriteback)
            .where(NeoWikiWriteback.status == "running")
            .values(status="failed", error="Interrupted: the app restarted", finished_at=utcnow())
        )
        await db.commit()


async def _write(state: AppState, db: AsyncSession, writeback: NeoWikiWriteback) -> None:
    from echolot_app.routers.files import store_upload  # the routers import this module

    run, input_file, result = await _run_files(db, writeback.workspace_id, writeback.run_id)
    mapping = Mapping.model_validate(writeback.mapping)
    rows = await _rows(state, db, run, input_file, result)
    comment = (
        f"ECHOLOT workbench: {mapping.property} from run {str(run.id)[:8]}, column {mapping.column}"
    )
    plans: list[RowPlan] = []
    async with signed_in(state, db, writeback.user_id) as client:
        schema = await client.schema(input_file.meta["neowiki"]["schema"])  # as it is now
        definition = definition_for(schema, mapping)
        check = RecordCheck(schema)
        writeback.total = len(rows)
        await db.commit()
        for row in rows:
            plan = plan_row(row, mapping, definition, check)
            if plan.outcome == "write":
                await _write_row(client, plan, mapping, definition, comment)
                await asyncio.sleep(state.neowiki_pace_s)
            plans.append(plan)
            writeback.done = len(plans)
            writeback.counts = dict(Counter(p.outcome for p in plans))
            if len(plans) % 10 == 0:
                await db.commit()
    lines = "".join(json.dumps(asdict(p), ensure_ascii=False) + "\n" for p in plans)
    name = f"neowiki-write-back-{str(run.id)[:8]}-{utcnow():%Y-%m-%d-%H%M}.jsonl"
    report = await store_upload(
        db,
        state.storage,
        writeback.workspace_id,
        name,
        _chunks(lines.encode()),
        "application/x-ndjson",
        kind=FileKind.EXPORT,
    )
    report.meta = {**report.meta, "neowiki_writeback": str(writeback.id)}
    writeback.report_file_id = report.id


async def _write_row(
    client: NeoWikiClient,
    plan: RowPlan,
    mapping: Mapping,
    definition: PropertyDefinition,
    comment: str,
) -> None:
    assert plan.subject is not None and plan.value is not None
    try:
        current = await client.subject(plan.subject)
        live = raw(current.statements.get(mapping.property))
        if live != plan.imported:
            if plan.value in _parts(live):
                plan.outcome, plan.reason = "same", "NeoWiki already has this value"
            else:
                plan.outcome, plan.reason = "conflict", "changed in NeoWiki since the import"
            return
        statement = proposed_statement(definition, plan.imported, plan.value, mapping.replace)
        statements = {**current.statements, mapping.property: statement}
        found = [
            v
            for v in await client.validate(plan.subject, statements)
            if v.property_name == mapping.property
        ]
        if found:
            plan.outcome = "refused"
            plan.reason = "NeoWiki's dry run: " + ", ".join(sorted({v.code for v in found}))
            plan.violations = [v.model_dump(by_alias=True) for v in found]
            return
        await client.set_statement(plan.subject, mapping.property, statement, comment=comment)
        plan.outcome, plan.reason = "written", ""
        if plan.page_id is not None:
            plan.diff_url = (
                f"{client.url}/index.php?diff={await client.page_revision(plan.page_id)}"
            )
    except NeoWikiError as exc:
        plan.outcome, plan.reason = "failed", str(exc)


async def _run_files(
    db: AsyncSession, workspace_id: uuid.UUID, run_id: uuid.UUID
) -> tuple[Run, File, File]:
    run = await db.get(Run, run_id)
    if run is None or run.workspace_id != workspace_id:
        raise WriteBackError("No such run")
    input_file = await db.get(File, run.input_file_id)
    if input_file is None or not input_file.meta.get("neowiki"):
        raise WriteBackError("This run's input did not come from NeoWiki")
    result = await db.get(File, run.result_file_id) if run.result_file_id else None
    if result is None:
        raise WriteBackError("The run has no results yet")
    return run, input_file, result


async def _rows(
    state: AppState, db: AsyncSession, run: Run, input_file: File, result: File
) -> list[dict[str, Any]]:
    def load() -> list[dict[str, Any]]:
        total = records_reader(state.storage, result).record_count
        return result_rows(state.storage, input_file, result, 0, max(total, 1))[1]

    return await anyio.to_thread.run_sync(load)


def _source_value(row: dict[str, Any], mapping: Mapping) -> tuple[str | None, str]:
    if row.get("status") == "error":
        return None, "the script failed on this record"
    value = (row.get("output") or {}).get(mapping.column)
    if value is None or value == "" or isinstance(value, list | dict):
        return None, f"no single value in {mapping.column}"
    return str(value), ""


def _parts(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(p) for p in value]
    return [str(value)]


def _examples(plans: list[RowPlan], per_outcome: int = 3, most: int = 20) -> list[RowPlan]:
    seen: Counter[str] = Counter()
    picked = []
    for plan in plans:
        if seen[plan.outcome] < per_outcome:
            seen[plan.outcome] += 1
            picked.append(plan)
    return picked[:most]


async def _chunks(body: bytes) -> AsyncIterator[bytes]:
    yield body


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower() or "schema"
