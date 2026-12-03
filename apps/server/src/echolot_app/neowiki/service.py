"""NeoWiki for the routes and the agent (docs/PLAN.md 12h): the user's account, and import
from a Schema. Writing a run's values back is ``writeback.py``.

The app talks to NeoWiki, never the runner (M6.1): scripts do not see the wiki or the account.
"""

from __future__ import annotations

import contextlib
import json
import re
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Iterable
from typing import TYPE_CHECKING

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from echolot_app import tree
from echolot_app.crypto import SecretBoxError
from echolot_app.db import File, NeoWikiAccount, utcnow
from echolot_app.neowiki.check import RecordCheck
from echolot_app.neowiki.client import NeoWikiClient, NeoWikiError, NeoWikiNotFound
from echolot_app.neowiki.models import (
    PageSubjects,
    Schema,
    Subject,
    SubjectSummary,
)
from echolot_app.neowiki.records import (
    HIDDEN,
    MAX_STEPS,
    Follow,
    Reader,
    default_list_columns,
    import_record,
    ordered_columns,
)
from echolot_app.neowiki.shape import read_schemas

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
        # the Schemas the records' parts and links can be of, for a mapping to be checked with
        for name, found in (await read_schemas(client, schema_name)).items():
            schemas.setdefault(name, found)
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


async def _chunks(body: bytes) -> AsyncIterator[bytes]:
    yield body


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower() or "schema"
