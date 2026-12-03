"""NeoWiki, the ECHOLOT core (docs/PLAN.md 12h): the user's account, its Schemas, import from a
Schema into a workspace, and writing a run's values back.

The bot password goes only to NeoWiki, from this server: responses carry the user name alone.
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterator

import structlog
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select

from echolot_app.db import NeoWikiWriteback
from echolot_app.deps import CurrentUser, DbSession, State, require_workspace
from echolot_app.neowiki import service
from echolot_app.neowiki.check import describe
from echolot_app.neowiki.client import (
    NeoWikiAuthError,
    NeoWikiError,
    NeoWikiNotFound,
    NeoWikiUnreachable,
)
from echolot_app.schemas import (
    FileOut,
    NeoWikiAccountIn,
    NeoWikiAccountOut,
    NeoWikiImportIn,
    NeoWikiPreviewOut,
    NeoWikiSchemaOut,
    NeoWikiStatusOut,
    NeoWikiWritebackOut,
)

router = APIRouter(prefix="/api", tags=["neowiki"])
workspace_router = APIRouter(
    prefix="/api/workspaces/{workspace_id}",
    tags=["neowiki"],
    dependencies=[Depends(require_workspace)],
)
log = structlog.get_logger(__name__)


@contextlib.contextmanager
def answers() -> Iterator[None]:
    """NeoWiki's and the write-back's refusals as HTTP answers with their message."""
    try:
        yield
    except (service.NeoWikiOff, service.NoAccount, service.WriteBackError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except NeoWikiAuthError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    except NeoWikiNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except (NeoWikiUnreachable, NeoWikiError) as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc


@router.get("/neowiki", response_model=NeoWikiStatusOut)
async def neowiki_status(db: DbSession, user: CurrentUser, state: State) -> NeoWikiStatusOut:
    account = await service.get_account(db, user.id)
    return NeoWikiStatusOut(
        enabled=bool(state.settings.neowiki_url),
        url=state.settings.neowiki_url,
        account=NeoWikiAccountOut.model_validate(account) if account else None,
    )


@router.put("/me/neowiki-account", response_model=NeoWikiAccountOut)
async def save_account(
    body: NeoWikiAccountIn, db: DbSession, user: CurrentUser, state: State
) -> NeoWikiAccountOut:
    """Signs in with the bot password first; stores it only when NeoWiki accepts it."""
    with answers():
        account = await service.save_account(
            state, db, user.id, body.username.strip(), body.password
        )
    return NeoWikiAccountOut.model_validate(account)


@router.post("/me/neowiki-account/test", response_model=NeoWikiAccountOut)
async def test_account(db: DbSession, user: CurrentUser, state: State) -> NeoWikiAccountOut:
    with answers():
        async with service.signed_in(state, db, user.id):
            pass
    account = await service.get_account(db, user.id)
    assert account is not None
    await db.flush()
    await db.refresh(account)
    return NeoWikiAccountOut.model_validate(account)


@router.delete("/me/neowiki-account", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(db: DbSession, user: CurrentUser) -> Response:
    account = await service.get_account(db, user.id)
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No NeoWiki account stored")
    await db.delete(account)
    log.info("neowiki.account_deleted", user_id=str(user.id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/neowiki/schemas", response_model=list[str])
async def schema_names(db: DbSession, user: CurrentUser, state: State) -> list[str]:
    with answers():
        async with service.signed_in(state, db, user.id) as client:
            return sorted(await client.schema_names())


@router.get("/neowiki/schemas/{name}", response_model=NeoWikiSchemaOut)
async def schema(name: str, db: DbSession, user: CurrentUser, state: State) -> NeoWikiSchemaOut:
    with answers():
        async with service.signed_in(state, db, user.id) as client:
            found = await client.schema(name)
    return NeoWikiSchemaOut(
        schema_name=name,
        description=found.description,
        dependent=found.subjects_are_dependent,
        properties=describe(found),
    )


@workspace_router.post(
    "/files/neowiki", response_model=FileOut, status_code=status.HTTP_201_CREATED
)
async def import_from_neowiki(
    workspace_id: uuid.UUID, body: NeoWikiImportIn, db: DbSession, user: CurrentUser, state: State
) -> FileOut:
    """A Schema's Subjects, read with the user's account, as a new input file."""
    with answers():
        record = await service.import_schema(
            state, db, user.id, workspace_id, body.schema_name, body.limit
        )
    return FileOut.model_validate(record)


@workspace_router.post("/runs/{run_id}/neowiki/preview", response_model=NeoWikiPreviewOut)
async def preview_writeback(
    workspace_id: uuid.UUID, run_id: uuid.UUID, body: service.Mapping, db: DbSession, state: State
) -> NeoWikiPreviewOut:
    with answers():
        found = await service.preview(state, db, workspace_id, run_id, body)
    return NeoWikiPreviewOut.model_validate(found)


@workspace_router.post(
    "/runs/{run_id}/neowiki/writes",
    response_model=NeoWikiWritebackOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_writeback(
    workspace_id: uuid.UUID,
    run_id: uuid.UUID,
    body: service.Mapping,
    db: DbSession,
    user: CurrentUser,
    state: State,
) -> NeoWikiWritebackOut:
    """Starts writing in the background; poll the write-back for its progress and report.
    A user's action in the browser, so no approval card (the agent's tool has one)."""
    with answers():
        writeback = await service.start_writeback(state, db, user.id, workspace_id, run_id, body)
    return NeoWikiWritebackOut.model_validate(writeback)


@workspace_router.get("/runs/{run_id}/neowiki/writes", response_model=list[NeoWikiWritebackOut])
async def list_writebacks(
    workspace_id: uuid.UUID, run_id: uuid.UUID, db: DbSession
) -> list[NeoWikiWritebackOut]:
    rows = await db.execute(
        select(NeoWikiWriteback)
        .where(NeoWikiWriteback.workspace_id == workspace_id, NeoWikiWriteback.run_id == run_id)
        .order_by(NeoWikiWriteback.created_at.desc())
    )
    return [NeoWikiWritebackOut.model_validate(w) for w in rows.scalars()]


@workspace_router.get(
    "/runs/{run_id}/neowiki/writes/{writeback_id}", response_model=NeoWikiWritebackOut
)
async def get_writeback(
    workspace_id: uuid.UUID, run_id: uuid.UUID, writeback_id: uuid.UUID, db: DbSession
) -> NeoWikiWritebackOut:
    writeback = await db.get(NeoWikiWriteback, writeback_id)
    if writeback is None or writeback.workspace_id != workspace_id or writeback.run_id != run_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such write-back")
    return NeoWikiWritebackOut.model_validate(writeback)
