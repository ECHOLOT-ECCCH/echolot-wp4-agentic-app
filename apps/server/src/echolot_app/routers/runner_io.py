"""The runner's side of a run (docs/PLAN.md 7.3): input, the owner's service keys (once),
progress, result, with the run's token; and the same for the agent's single service calls under
/runner/calls. Any problem with the id or token answers 404, so the endpoints say nothing to a
guesser."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Header, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from echolot_app.db import File, Run, RunStatus, Script, ServiceCall, Workspace, utcnow
from echolot_app.deps import CurrentSecretBox, DbSession, State
from echolot_app.runs.calls import call_input, store_call_result
from echolot_app.runs.service import input_lines, records_reader, store_result
from echolot_app.runs.tokens import token_matches
from echolot_app.service_keys import keys_for_runner

router = APIRouter(prefix="/runner/runs/{run_id}", tags=["runner"])
calls_router = APIRouter(prefix="/runner/calls/{call_id}", tags=["runner"])


async def authorized_run(db: AsyncSession, run_id: uuid.UUID, authorization: str | None) -> Run:
    run = await db.get(Run, run_id)
    token = authorization.removeprefix("Bearer ").strip() if authorization else None
    if run is None or RunStatus(run.status).is_terminal or not token_matches(token, run.token_hash):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return run


Authorization = Annotated[str | None, Header()]


async def _owner_keys(
    db: AsyncSession,
    box: CurrentSecretBox,
    model: type[Run] | type[ServiceCall],
    item: Run | ServiceCall,
    services: list[str],
) -> JSONResponse:
    """The keys of the workspace owner that ``services`` use, for the runner, the first time
    only: a second request, even with the token, answers 404 (7.3)."""
    claimed = await db.execute(
        update(model)
        .where(model.id == item.id, model.keys_sent_at.is_(None))
        .values(keys_sent_at=utcnow())
    )
    if getattr(claimed, "rowcount", 0) != 1:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    workspace = await db.get(Workspace, item.workspace_id)
    keys = await keys_for_runner(db, box, workspace.owner_id if workspace else None, services)
    await db.commit()
    return JSONResponse({"keys": keys}, headers={"Cache-Control": "no-store"})


@router.get("/input")
async def runner_input(
    run_id: uuid.UUID, db: DbSession, state: State, authorization: Authorization = None
) -> StreamingResponse:
    run = await authorized_run(db, run_id, authorization)
    input_file = await db.get(File, run.input_file_id)
    if input_file is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    reader = records_reader(state.storage, input_file)
    return StreamingResponse(input_lines(reader, run), media_type="application/x-ndjson")


@router.get("/keys")
async def runner_keys(
    run_id: uuid.UUID, db: DbSession, box: CurrentSecretBox, authorization: Authorization = None
) -> JSONResponse:
    run = await authorized_run(db, run_id, authorization)
    script = await db.get(Script, run.script_id)
    return await _owner_keys(db, box, Run, run, list(script.services) if script else [])


@router.post("/progress", status_code=status.HTTP_204_NO_CONTENT)
async def runner_progress(
    run_id: uuid.UUID, body: dict[str, Any], db: DbSession, authorization: Authorization = None
) -> Response:
    run = await authorized_run(db, run_id, authorization)
    progress = {k: int(v) for k, v in body.items() if k in ("done", "total", "ok", "error")}
    run.progress = {**run.progress, **progress}
    if run.status == RunStatus.QUEUED.value:
        run.status = RunStatus.RUNNING.value  # the executor may report it a moment later
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/result", status_code=status.HTTP_204_NO_CONTENT)
async def runner_result(
    run_id: uuid.UUID,
    request: Request,
    db: DbSession,
    state: State,
    authorization: Authorization = None,
) -> Response:
    run = await authorized_run(db, run_id, authorization)
    await store_result(db, state.storage, run, request.stream())
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- the agent's single service calls (service_call) ---------------------------------------------


async def authorized_call(
    db: AsyncSession, call_id: uuid.UUID, authorization: str | None
) -> ServiceCall:
    call = await db.get(ServiceCall, call_id)
    token = authorization.removeprefix("Bearer ").strip() if authorization else None
    if (
        call is None
        or RunStatus(call.status).is_terminal
        or not token_matches(token, call.token_hash)
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return call


@calls_router.get("/input")
async def call_runner_input(
    call_id: uuid.UUID, db: DbSession, authorization: Authorization = None
) -> Response:
    call = await authorized_call(db, call_id, authorization)
    return Response(call_input(call), media_type="application/x-ndjson")


@calls_router.get("/keys")
async def call_runner_keys(
    call_id: uuid.UUID, db: DbSession, box: CurrentSecretBox, authorization: Authorization = None
) -> JSONResponse:
    call = await authorized_call(db, call_id, authorization)
    return await _owner_keys(db, box, ServiceCall, call, [call.service])


@calls_router.post("/progress", status_code=status.HTTP_204_NO_CONTENT)
async def call_runner_progress(
    call_id: uuid.UUID, db: DbSession, authorization: Authorization = None
) -> Response:
    call = await authorized_call(db, call_id, authorization)
    if call.status == RunStatus.QUEUED.value:
        call.status = RunStatus.RUNNING.value
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@calls_router.put("/result", status_code=status.HTTP_204_NO_CONTENT)
async def call_runner_result(
    call_id: uuid.UUID, request: Request, db: DbSession, authorization: Authorization = None
) -> Response:
    call = await authorized_call(db, call_id, authorization)
    await store_call_result(call, request.stream())
    return Response(status_code=status.HTTP_204_NO_CONTENT)
