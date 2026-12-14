"""Reading scans and PDFs (docs/PLAN.md M10.3): where it stands, for the approval cards."""

from __future__ import annotations

import uuid
from collections import Counter
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from echolot_app.annotation import jobs
from echolot_app.annotation.setup import Setup, get_setup, progress_of
from echolot_app.deps import CurrentSettings, DbSession, require_workspace

router = APIRouter(
    prefix="/api/workspaces/{workspace_id}/annotation",
    tags=["annotation"],
    dependencies=[Depends(require_workspace)],
)


@router.get("")
async def annotation_state(
    workspace_id: uuid.UUID,
    db: DbSession,
    settings: CurrentSettings,
    version: int | None = Query(default=None, ge=1),
) -> dict[str, Any]:
    """The files of pages, a version of the setup (the latest without ``version``) as a short
    table with where its questions stand, and the pages per outcome with it."""
    row = await get_setup(db, workspace_id, version)
    if version is not None and row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"There is no setup version {version}")
    setup = Setup.model_validate(row.setup) if row else Setup()
    model = jobs.model_id_of(setup, settings.annotation_model)
    read = await jobs.readings(
        db, workspace_id, jobs.key_of("all", setup, settings.annotation_model)
    )
    refs = jobs.all_pages(await jobs.page_files(db, workspace_id))
    counts = Counter(
        read[(str(r.file.id), r.page)].status if (str(r.file.id), r.page) in read else "not read"
        for r in refs
    )
    return {
        "pages": len(refs),
        "counts": dict(counts),
        "model": model,
        "setup": None
        if row is None
        else {
            "version": row.version,
            "agreed": row.agreed_at is not None,
            "table": setup.table(settings.annotation_model),
            "questions": progress_of(row).view(setup, settings.annotation_model),
        },
    }
