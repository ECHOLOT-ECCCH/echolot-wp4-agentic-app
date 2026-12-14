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
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from echolot_app.db import AnnotationSetup, Author, utcnow

NameKind = Literal["person", "place", "organization", "date"]
Topic = Literal[
    "leave_out", "tables", "figures", "names", "duplicates", "positions", "model", "instructions"
]
# The setup's questions in the order they are asked (PLAN M10.4); the last one takes anything
# else in the user's words.
TOPICS: tuple[Topic, ...] = (
    "leave_out",
    "tables",
    "figures",
    "names",
    "duplicates",
    "positions",
    "model",
    "instructions",
)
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
        """The setup as short rows in the order of the questions, for the cards and the user."""
        choices: dict[Topic, str] = {
            "leave_out": "; ".join(self.leave_out) or "none",
            "tables": "as CSV" if self.tables == "csv" else "as text",
            "figures": "described" if self.figures == "describe" else "skipped",
            "names": ", ".join(self.names) or "none",
            "duplicates": "skipped" if self.duplicates == "skip" else "read",
            "positions": "yes" if self.positions else "no",
            "model": f"{self.model_or(default_model)} (on OpenRouter)",
            "instructions": self.instructions or "none",
        }
        return [{"topic": t, "what": TOPIC_TITLES[t], "choice": choices[t]} for t in TOPICS]


TOPIC_TITLES: dict[Topic, str] = {
    "leave_out": "Pages to leave out",
    "tables": "Tables",
    "figures": "Figures and stamps",
    "names": "Names",
    "duplicates": "Duplicate pages",
    "positions": "Positions on the page",
    "model": "Model",
    "instructions": "Anything else",
}


class Progress(BaseModel):
    """Where the setup's questions stand: the ones the agent asks (only those the pages call
    for), the ones the user has answered, and why the others are not asked."""

    questions: list[Topic] = Field(default_factory=list)
    answered: list[Topic] = Field(default_factory=list)
    not_needed: dict[Topic, str] = Field(default_factory=dict)

    @field_validator("questions", "answered")
    @classmethod
    def _in_order(cls, value: list[Topic]) -> list[Topic]:
        return [t for t in TOPICS if t in value]

    @field_validator("not_needed")
    @classmethod
    def _short(cls, value: dict[Topic, str]) -> dict[Topic, str]:
        return {t: why.strip()[:160] for t, why in value.items()}

    def next(self) -> Topic | None:
        return next((t for t in self.questions if t not in self.answered), None)

    def view(self, setup: Setup, default_model: str) -> dict[str, Any]:
        """The setup's rows, each with how it was settled, and the question asked next."""
        upcoming = self.next()
        rows = []
        for row in setup.table(default_model):
            topic: Topic = row["topic"]  # type: ignore[assignment]
            if topic in self.answered:
                state, why = "chosen", None
            elif topic == upcoming:
                state, why = "asking", None
            elif topic in self.questions:
                state, why = "to ask", None
            elif topic in self.not_needed:
                state, why = "not needed", self.not_needed[topic]
            else:
                state, why = "usual", None
            rows.append({**row, "state": state, **({"why": why} if why else {})})
        asked = [t for t in self.questions if t in self.answered]
        return {
            "rows": rows,
            "questions": len(self.questions),
            "answered": len(asked),
            "next": upcoming,
            "next_what": TOPIC_TITLES[upcoming] if upcoming else None,
            "number": len(asked) + 1 if upcoming else None,
        }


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
    progress: Progress | None = None,
) -> AnnotationSetup:
    """The setup saved: a draft (not agreed yet) is changed in place, so that the answers to
    the setup's questions fill in one version; after an agreed version, a new version. The same
    setup as an agreed latest gives back the latest."""
    latest = await latest_setup(db, workspace_id)
    stored = setup.model_dump()
    if latest is not None and latest.agreed_at is None:
        latest.setup = stored
        if progress is not None:
            latest.progress = progress.model_dump()
        if note:
            latest.note = note
        await db.flush()
        return latest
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
        progress=(progress or Progress()).model_dump(),
    )
    db.add(row)
    await db.flush()
    return row


def progress_of(row: AnnotationSetup) -> Progress:
    return Progress.model_validate(row.progress or {})


def agree(row: AnnotationSetup) -> None:
    if row.agreed_at is None:
        row.agreed_at = utcnow()
