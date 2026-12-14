"""Reading pages in the background (docs/PLAN.md M10.3).

A run reads a list of pages with one version of the setup: a survey (a few pages, what they
hold), a preview (five pages) or all of them. Pages are read a few at a time; each answer is
kept per page under the key of the question (``Setup.reading_key``), so a page already read
with the same question is not sent again, a run that stopped is finished by starting it again,
and changing the setup reads only what the change touches. A page that is the same image as
an earlier one is skipped unless the setup says otherwise; so is a page of a kind the user
asked to leave out, which the model recognises.
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import anyio
import structlog
from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior
from pydantic_ai.models import Model
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from echolot_app import pages
from echolot_app.annotation import reader
from echolot_app.annotation.models import AnnotationNotReady, reading_model
from echolot_app.annotation.setup import Setup, survey_key
from echolot_app.db import AnnotationPage, AnnotationRun, AnnotationSetup, File, utcnow

if TYPE_CHECKING:
    from echolot_app.state import AppState

log = structlog.get_logger(__name__)

SURVEY_PAGES = 3
PREVIEW_PAGES = 5
MAX_PAGES_PER_RUN = 2000
# answers from OpenRouter that end a run: the key, the credit, the model
FATAL_STATUS = {
    401: "OpenRouter refused the key",
    402: "the OpenRouter account has no credit",
    403: "OpenRouter refused the request",
    404: "OpenRouter does not know this model",
}
DONE_STATUSES = ("read", "skipped", "left", "surveyed")


class AnnotationError(Exception):
    """A run cannot start; the message says why."""


@dataclass(frozen=True)
class PageRef:
    file: File
    page: int

    @property
    def size(self) -> tuple[int, int]:
        width, height = self.file.meta["pages"]["sizes"][self.page - 1]
        return int(width), int(height)

    def label(self) -> str:
        count = int(self.file.meta["pages"]["count"])
        return self.file.name if count == 1 else f"{self.file.name}, page {self.page}"


async def page_files(
    db: AsyncSession, workspace_id: uuid.UUID, file_ids: Sequence[str] | None = None
) -> list[File]:
    """The workspace's files of pages that could be read, oldest first (or those named)."""
    rows = (
        await db.execute(
            select(File).where(File.workspace_id == workspace_id).order_by(File.created_at)
        )
    ).scalars()
    found = [f for f in rows if isinstance(f.meta.get("pages"), dict)]
    if file_ids is not None:
        wanted = {str(i) for i in file_ids}
        found = [f for f in found if str(f.id) in wanted]
        missing = wanted - {str(f.id) for f in found}
        if missing:
            raise AnnotationError(f"Not a scan or PDF of this workspace: {', '.join(missing)}")
    return found


def all_pages(files: Sequence[File]) -> list[PageRef]:
    return [PageRef(f, n) for f in files for n in range(1, int(f.meta["pages"]["count"]) + 1)]


def spread(refs: Sequence[PageRef], n: int) -> list[PageRef]:
    """``n`` pages that show the set: the first page of each file, then pages spread evenly."""
    if len(refs) <= n:
        return list(refs)
    chosen: list[PageRef] = []
    for ref in refs:
        if ref.page == 1 and len(chosen) < n:
            chosen.append(ref)
    step = len(refs) / n
    for i in range(n):
        if len(chosen) >= n:
            break
        ref = refs[int(i * step)]
        if ref not in chosen:
            chosen.append(ref)
    order = {id(r): i for i, r in enumerate(refs)}
    return sorted(chosen, key=lambda r: order[id(r)])


def model_id_of(setup: Setup, default_model: str) -> str:
    return setup.model_or(default_model)


def key_of(scope: str, setup: Setup, default_model: str) -> str:
    model_id = model_id_of(setup, default_model)
    return survey_key(model_id) if scope == "survey" else setup.reading_key(model_id)


async def start_run(
    state: AppState,
    db: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID | None,
    setup_row: AnnotationSetup,
    scope: str,
    refs: Sequence[PageRef],
) -> AnnotationRun:
    """Checks what can be checked at once (no run going on, the model and key), then reads in
    the background."""
    if not refs:
        raise AnnotationError("There are no pages to read.")
    if len(refs) > MAX_PAGES_PER_RUN:
        raise AnnotationError(f"At most {MAX_PAGES_PER_RUN} pages in one run.")
    running = await db.scalar(
        select(AnnotationRun.id).where(
            AnnotationRun.workspace_id == workspace_id, AnnotationRun.status == "running"
        )
    )
    if running is not None:
        raise AnnotationError("Pages of this workspace are being read already; wait for it to end.")
    setup = Setup.model_validate(setup_row.setup)
    await reading_model(
        state, db, user_id, model_id_of(setup, state.settings.annotation_model)
    )  # AnnotationNotReady
    run = AnnotationRun(
        workspace_id=workspace_id,
        user_id=user_id,
        setup_version=setup_row.version,
        scope=scope,
        pages=[[str(r.file.id), r.page] for r in refs],
        total=len(refs),
    )
    db.add(run)
    await db.commit()  # the background task reads it from its own session
    task = asyncio.create_task(run_annotation(state, run.id))
    state.tasks.add(task)
    task.add_done_callback(state.tasks.discard)
    return run


async def run_annotation(state: AppState, run_id: uuid.UUID) -> None:
    async with state.db.session_factory() as db:
        run = await db.get(AnnotationRun, run_id)
        if run is None:
            return
        try:
            await _read(state, db, run)
            run.status = "done" if not run.error else "failed"
        except (AnnotationNotReady, AnnotationError) as exc:
            run.status, run.error = "failed", str(exc)
        except Exception as exc:  # the run must end in a state the user can be told
            log.exception("annotation.run_crashed", run_id=str(run_id))
            run.status, run.error = "failed", f"Unexpected error ({type(exc).__name__})"
        run.finished_at = utcnow()
        await db.commit()
        log.info("annotation.run_ended", id=str(run_id), status=run.status, counts=run.counts)


async def mark_interrupted(state: AppState) -> None:
    """Runs going on when the app stopped end as failed; starting one again reads only the
    pages still missing."""
    async with state.db.session_factory() as db:
        await db.execute(
            update(AnnotationRun)
            .where(AnnotationRun.status == "running")
            .values(status="failed", error="Interrupted: the app restarted", finished_at=utcnow())
        )
        await db.commit()


async def _read(state: AppState, db: AsyncSession, run: AnnotationRun) -> None:
    setup_row = (
        await db.execute(
            select(AnnotationSetup).where(
                AnnotationSetup.workspace_id == run.workspace_id,
                AnnotationSetup.version == run.setup_version,
            )
        )
    ).scalar_one()
    setup = Setup.model_validate(setup_row.setup)
    model_id = model_id_of(setup, state.settings.annotation_model)
    key = key_of(run.scope, setup, state.settings.annotation_model)
    model = await reading_model(state, db, run.user_id, model_id)
    await db.commit()
    files = {
        str(f.id): f
        for f in await page_files(db, run.workspace_id, list({p[0] for p in run.pages}))
    }
    refs = [PageRef(files[f], int(n)) for f, n in run.pages if f in files]
    known = {
        (str(p.file_id), p.page): p
        for p in (
            await db.execute(
                select(AnnotationPage).where(
                    AnnotationPage.key == key, AnnotationPage.workspace_id == run.workspace_id
                )
            )
        ).scalars()
    }
    counts: dict[str, int] = {}
    usage = {"tokens_in": 0, "tokens_out": 0}
    lock = asyncio.Lock()
    limit = asyncio.Semaphore(max(1, state.settings.annotation_concurrency))
    stop: list[str] = []

    async def record(ref: PageRef, **values: Any) -> None:
        async with lock:
            row = known.get((str(ref.file.id), ref.page))
            if row is None:
                row = AnnotationPage(
                    workspace_id=run.workspace_id, file_id=ref.file.id, page=ref.page, key=key
                )
                db.add(row)
                known[(str(ref.file.id), ref.page)] = row
            row.model = model_id
            row.reason = None
            for name, value in values.items():
                setattr(row, name, value)
            counts[row.status] = counts.get(row.status, 0) + 1
            usage["tokens_in"] += values.get("tokens_in") or 0
            usage["tokens_out"] += values.get("tokens_out") or 0
            run.done += 1
            run.counts, run.usage = dict(counts), dict(usage)
            await db.commit()

    async def ask(ref: PageRef, png: bytes, sha: str) -> None:
        async with limit:
            if stop:
                return
            try:
                answer = await asyncio.wait_for(
                    _question(model, run.scope, png, setup),
                    state.settings.annotation_page_timeout_s,
                )
            except ModelHTTPError as exc:
                if exc.status_code in FATAL_STATUS:
                    stop.append(f"{FATAL_STATUS[exc.status_code]} ({exc.status_code})")
                    return
                await record(
                    ref,
                    status="failed",
                    reason=f"the model's service answered {exc.status_code}",
                    image_sha256=sha,
                )
                return
            except TimeoutError:
                await record(ref, status="failed", reason="no answer in time", image_sha256=sha)
                return
            except UnexpectedModelBehavior as exc:
                await record(
                    ref,
                    status="failed",
                    reason=f"an answer out of shape: {exc.message[:200]}",
                    image_sha256=sha,
                )
                return
            await record(
                ref,
                image_sha256=sha,
                seconds=answer.seconds,
                tokens_in=answer.tokens_in,
                tokens_out=answer.tokens_out,
                **_outcome(run.scope, answer.output, ref, setup),
            )

    seen: dict[str, PageRef] = {
        p.image_sha256: ref
        for ref in refs
        if (p := known.get((str(ref.file.id), ref.page))) is not None
        and p.image_sha256
        and p.status == "read"
    }
    asks: list[asyncio.Task[None]] = []
    for ref in refs:
        if stop:
            break
        done = known.get((str(ref.file.id), ref.page))
        if done is not None and done.status in DONE_STATUSES and run.scope != "retry":
            await record(ref, status=done.status, reason=done.reason)
            continue
        png = await anyio.to_thread.run_sync(_page_png, state, ref)
        sha = hashlib.sha256(png).hexdigest()
        first = seen.get(sha)
        if (
            first is not None
            and first != ref
            and setup.duplicates == "skip"
            and run.scope != "survey"
        ):
            await record(
                ref,
                status="skipped",
                reason=f"duplicate: the same image as {first.label()}",
                image_sha256=sha,
                reading={},
            )
            continue
        seen.setdefault(sha, ref)
        asks.append(asyncio.create_task(ask(ref, png, sha)))
    await asyncio.gather(*asks)
    if stop:
        run.error = stop[0]


async def _question(model: Model, scope: str, png: bytes, setup: Setup) -> reader.Answer:
    if scope == "survey":
        return await reader.survey_page(model, png)
    return await reader.read_page(model, png, setup)


def _outcome(scope: str, output: Any, ref: PageRef, setup: Setup) -> dict[str, Any]:
    if scope == "survey":
        return {"status": "surveyed", "reading": output.model_dump()}
    reading = reader.stored(output, ref.size)
    left = (output.leave_out or "").strip()
    if left and setup.leave_out:
        return {
            "status": "skipped",
            "reason": f"left out: it looks like {left}",
            "reading": reading,
        }
    return {"status": "read", "reading": reading}


def _page_png(state: AppState, ref: PageRef) -> bytes:
    folder = ref.file.rel_path.rsplit("/", 1)[0]
    return pages.cached_page(
        state.storage.local_path(ref.file.rel_path),
        state.storage.local_path(f"{folder}/pages"),
        str(ref.file.meta["pages"]["kind"]),
        ref.page,
        reader.PAGE_WIDTH,
    )


# --- what was read -----------------------------------------------------------------------------


async def readings(
    db: AsyncSession, workspace_id: uuid.UUID, key: str
) -> dict[tuple[str, int], AnnotationPage]:
    rows = (
        await db.execute(
            select(AnnotationPage).where(
                AnnotationPage.workspace_id == workspace_id, AnnotationPage.key == key
            )
        )
    ).scalars()
    return {(str(p.file_id), p.page): p for p in rows}


async def latest_reading(
    db: AsyncSession, workspace_id: uuid.UUID, file_id: uuid.UUID, page: int, key: str | None
) -> AnnotationPage | None:
    """The page as read with the setup's question, or else its latest reading."""
    query = select(AnnotationPage).where(
        AnnotationPage.workspace_id == workspace_id,
        AnnotationPage.file_id == file_id,
        AnnotationPage.page == page,
        AnnotationPage.status.in_(("read", "skipped", "left")),
    )
    if key is not None:
        found = (await db.execute(query.where(AnnotationPage.key == key))).scalar_one_or_none()
        if found is not None:
            return found
    return (
        await db.execute(query.order_by(AnnotationPage.updated_at.desc()).limit(1))
    ).scalar_one_or_none()


def attention(ref: PageRef, row: AnnotationPage | None) -> str | None:
    """Why a page needs the user's eye, or None."""
    if row is None:
        return "not read yet"
    if row.status == "failed":
        return f"failed: {row.reason}"
    if row.status == "read":
        if not row.reading.get("regions"):
            return f"nothing was read on it ({row.reading.get('page_type') or 'no page type'})"
        if row.reading.get("unclear"):
            return f"partly unclear: {row.reading['unclear']}"
    return None
