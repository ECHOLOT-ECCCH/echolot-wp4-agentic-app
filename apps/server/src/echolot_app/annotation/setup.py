"""How a workspace's pages are read (docs/PLAN.md M10.3, M10.4): the setup the user and the
agent agree on in the chat, kept in versions like the NeoWiki mapping.

The setup takes the place of echolot-annotate's pipeline config, in the user's terms: which
model reads, whether regions get their positions, tables as CSV or text, figures described or
skipped, which kinds of names, duplicates, pages to leave out and one instruction in the user's
words."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from echolot_app.db import AnnotationSetup, Author, utcnow

NameKind = Literal["person", "place", "organization", "date"]
NAME_KINDS: tuple[NameKind, ...] = ("person", "place", "organization", "date")
MAX_INSTRUCTIONS = 600
MAX_LEAVE_OUT = 10


class Setup(BaseModel):
    """One version of the setup. Every field has the usual answer as its default."""

    model: str = Field(
        default="",
        max_length=200,
        description="the OpenRouter model id that reads the pages; empty: the server's default",
    )
    positions: bool = Field(
        default=True, description="whether each region gets its box on the page"
    )
    tables: Literal["csv", "text"] = Field(
        default="csv", description="a table as rows of cells (a CSV) or as plain text"
    )
    figures: Literal["describe", "skip"] = Field(
        default="describe", description="figures, photographs and stamps described in words"
    )
    names: list[NameKind] = Field(
        default_factory=lambda: list(NAME_KINDS), description="the kinds of names to find"
    )
    duplicates: Literal["skip", "read"] = Field(
        default="skip", description="a page that is the same image as an earlier one"
    )
    leave_out: list[str] = Field(
        default_factory=list,
        max_length=MAX_LEAVE_OUT,
        description='kinds of pages not to read, in the user\'s words ("envelopes", "blank pages")',
    )
    instructions: str = Field(
        default="",
        max_length=MAX_INSTRUCTIONS,
        description="one instruction in the user's words, added to what the model is asked",
    )

    @field_validator("names")
    @classmethod
    def _unique_names(cls, value: list[NameKind]) -> list[NameKind]:
        return [k for k in NAME_KINDS if k in value]

    @field_validator("leave_out")
    @classmethod
    def _clean_leave_out(cls, value: list[str]) -> list[str]:
        return [v.strip()[:120] for v in value if v.strip()]

    def model_or(self, default: str) -> str:
        return self.model.strip() or default

    def reading_key(self, model: str) -> str:
        """Names the question a page is asked: a page read with the same key is not read
        again. ``duplicates`` only decides which pages are asked."""
        asked = self.model_dump(exclude={"model", "duplicates"})
        asked["model"] = model
        text = json.dumps(asked, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(text.encode()).hexdigest()[:32]

    def table(self, default_model: str) -> list[dict[str, str]]:
        """The setup as short rows, for the approval card and the user."""
        return [
            {"what": "Model", "choice": f"{self.model_or(default_model)} (on OpenRouter)"},
            {"what": "Positions on the page", "choice": "yes" if self.positions else "no"},
            {"what": "Tables", "choice": "as CSV" if self.tables == "csv" else "as text"},
            {
                "what": "Figures and stamps",
                "choice": "described" if self.figures == "describe" else "skipped",
            },
            {"what": "Names", "choice": ", ".join(self.names) or "none"},
            {
                "what": "Duplicate pages",
                "choice": "skipped" if self.duplicates == "skip" else "read",
            },
            {"what": "Pages to leave out", "choice": "; ".join(self.leave_out) or "none"},
            {"what": "Instruction", "choice": self.instructions or "none"},
        ]


def survey_key(model: str) -> str:
    return hashlib.sha256(f"survey|{model}".encode()).hexdigest()[:32]


async def latest_setup(db: AsyncSession, workspace_id: uuid.UUID) -> AnnotationSetup | None:
    return (
        await db.execute(
            select(AnnotationSetup)
            .where(AnnotationSetup.workspace_id == workspace_id)
            .order_by(AnnotationSetup.version.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def get_setup(
    db: AsyncSession, workspace_id: uuid.UUID, version: int | None = None
) -> AnnotationSetup | None:
    if version is None:
        return await latest_setup(db, workspace_id)
    return (
        await db.execute(
            select(AnnotationSetup).where(
                AnnotationSetup.workspace_id == workspace_id, AnnotationSetup.version == version
            )
        )
    ).scalar_one_or_none()


async def save_setup(
    db: AsyncSession,
    workspace_id: uuid.UUID,
    setup: Setup,
    *,
    note: str | None = None,
    author: Author = Author.AGENT,
) -> AnnotationSetup:
    """A new version; the same setup as the latest gives back the latest."""
    latest = await latest_setup(db, workspace_id)
    stored = setup.model_dump()
    if latest is not None and latest.setup == stored:
        return latest
    version = (
        await db.scalar(
            select(func.max(AnnotationSetup.version)).where(
                AnnotationSetup.workspace_id == workspace_id
            )
        )
        or 0
    ) + 1
    row = AnnotationSetup(
        workspace_id=workspace_id,
        version=version,
        setup=stored,
        note=note,
        author=author.value,
    )
    db.add(row)
    await db.flush()
    return row


def agree(row: AnnotationSetup) -> None:
    if row.agreed_at is None:
        row.agreed_at = utcnow()
