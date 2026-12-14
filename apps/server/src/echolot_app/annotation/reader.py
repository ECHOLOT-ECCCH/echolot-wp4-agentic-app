"""One page to a vision model, and what comes back (docs/PLAN.md M10.3).

The model gets the page as a PNG and answers in a fixed shape: the page's regions in reading
order, each with its box, its kind, how it is written and its text (a table as rows, a figure
as a description), and the names on the page, each in the region it was read in. A survey asks
less: what kinds of content a page holds, so the agent can ask only the questions the pages
call for.

Boxes come back as ``[ymin, xmin, ymax, xmax]`` on a scale of 0 to 1000 of the page's height
and width (what Gemini and Qwen are trained to give) and are turned into the page's pixels
(``pages``) here; a box that makes no sense is dropped, not guessed.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent, BinaryContent
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings

from echolot_app.annotation.setup import NameKind, Setup

RegionKind = Literal["heading", "text", "table", "figure", "stamp", "marginalia", "other"]
Writing = Literal["typed", "handwritten", "none"]
SCALE = 1000
PAGE_WIDTH = 1600  # the width a page is sent at
MAX_OUTPUT_TOKENS = 12_000


class Region(BaseModel):
    kind: RegionKind
    box_2d: list[int] | None = Field(
        default=None,
        description="[ymin, xmin, ymax, xmax] on a 0-1000 scale of the page's height and width",
    )
    writing: Writing = "none"
    text: str = Field(default="", description="the transcription, lines separated by newlines")
    rows: list[list[str]] = Field(
        default_factory=list, description="a table's rows of cell texts, the header row first"
    )
    description: str = Field(default="", description="what a figure or stamp shows")


class Name(BaseModel):
    kind: NameKind
    text: str = Field(description="exactly as written on the page")
    normal: str = Field(
        default="",
        description="the usual form: a date as YYYY-MM-DD, YYYY-MM or YYYY; a name in usual order",
    )
    region: int = Field(default=-1, description="the index of the region it is in")


class PageReading(BaseModel):
    page_type: str = Field(description="a few words: a letter, a register page, a map, …")
    languages: list[str] = Field(default_factory=list, description="ISO 639-1 codes")
    leave_out: str | None = Field(
        default=None, description="which of the kinds to leave out this page is, if any"
    )
    unclear: str = Field(default="", description="what could not be read, and why")
    regions: list[Region] = Field(default_factory=list)
    names: list[Name] = Field(default_factory=list)


class PageSurvey(BaseModel):
    page_type: str = Field(description="a few words: a letter, a register page, a map, …")
    writing: Literal["typed", "handwritten", "mixed", "none"]
    tables: bool = Field(description="whether the page holds a table")
    figures: bool = Field(description="whether it holds figures, photographs or drawings")
    stamps: bool = Field(description="whether it holds stamps, seals or signatures")
    languages: list[str] = Field(default_factory=list, description="ISO 639-1 codes")
    scripts: list[str] = Field(default_factory=list, description="Latin, Cyrillic, …")
    names: list[NameKind] = Field(
        default_factory=list, description="the kinds of names the page mentions"
    )
    condition: str = Field(description="clear, faded, damaged, cut off, …")
    note: str = Field(default="", description="anything else that matters for reading it")


READ_PROMPT = """\
You read one scanned page of a document for a heritage archive and write down what is on it,
faithfully. Answer only in the required structure.

Regions: the parts of the page in reading order. kind is one of heading, text, table, figure,
stamp, marginalia (a note in a margin or between lines in another hand) or other.
{positions}writing: typed (printed or typewritten), handwritten, or none.
text: the transcription, line by line as on the page, lines separated by newlines. Keep the
spelling, abbreviations, capitals and punctuation of the original: do not translate, modernise,
expand or correct. Write [?] for a word you cannot read, and [...] for a passage.
{tables}
{figures}
Names: {names} named on the page, each once per region it occurs in. text: exactly as written
on the page; normal: its usual form (a date as YYYY-MM-DD, YYYY-MM or YYYY, as far as the page
gives it; a person's name in the usual order); region: the index of its region, from 0.
{no_names}
page_type: what the page is, in a few words (a letter, a register page, a certificate, a map, a
photograph, a blank page, an envelope, …). languages: ISO 639-1 codes of its text.
unclear: what could not be read and why (faded, damaged, cut off), or empty.
{leave_out}{instructions}"""

SURVEY_PROMPT = """\
You look at one scanned page of a document for a heritage archive, to plan how such pages
should be read. Do not transcribe it. Say what kind of page it is, how it is written, whether
it holds tables, figures or stamps, its languages and scripts, which kinds of names it mentions
(person, place, organization, date), its condition, and anything else that matters for
reading it. Answer only in the required structure."""


def read_prompt(setup: Setup) -> str:
    names = setup.names
    return READ_PROMPT.format(
        positions=(
            "box_2d: the region's box as [ymin, xmin, ymax, xmax] on a 0-1000 scale of the "
            "page's height and width.\n"
            if setup.positions
            else "Leave box_2d empty.\n"
        ),
        tables=(
            "A table is one region of kind table: its rows as lists of cell texts, the header row "
            "first, one cell per column (an empty cell as an empty string); leave its text empty."
            if setup.tables == "csv"
            else "A table is one region of kind table, transcribed as text, a row per line."
        ),
        figures=(
            "A figure, photograph or stamp is a region of kind figure or stamp: description says "
            "in one or two sentences what it shows; text holds any words in it."
            if setup.figures == "describe"
            else "Leave out figures, photographs and stamps; transcribe only words in them."
        ),
        names=", ".join({"organization": "organisations"}.get(k, k + "s") for k in names)
        if names
        else "No",
        no_names="" if names else "Leave names empty.\n",
        leave_out=(
            "leave_out: if the page is one of these kinds, which one (as written here), and then "
            "no regions and no names: " + "; ".join(f'"{x}"' for x in setup.leave_out) + ".\n"
            if setup.leave_out
            else "Leave leave_out empty.\n"
        ),
        instructions=(
            f"\nThe person reading these pages asks: {setup.instructions.strip()}\n"
            if setup.instructions.strip()
            else ""
        ),
    )


@dataclass
class Answer:
    output: Any
    seconds: float
    tokens_in: int
    tokens_out: int


async def _ask(
    model: Model, output_type: type[BaseModel], prompt: str, png: bytes, question: str
) -> Answer:
    agent: Agent[None, Any] = Agent(
        model,
        output_type=output_type,
        instructions=prompt,
        retries=1,
        model_settings=ModelSettings(max_tokens=MAX_OUTPUT_TOKENS, temperature=0),
    )
    started = time.monotonic()
    result = await agent.run([question, BinaryContent(data=png, media_type="image/png")])
    usage = result.usage
    return Answer(
        result.output,
        round(time.monotonic() - started, 2),
        usage.input_tokens or 0,
        usage.output_tokens or 0,
    )


async def read_page(model: Model, png: bytes, setup: Setup) -> Answer:
    """The page read by the setup; ``output`` is a ``PageReading``."""
    return await _ask(model, PageReading, read_prompt(setup), png, "Read this page.")


async def survey_page(model: Model, png: bytes) -> Answer:
    """What the page holds; ``output`` is a ``PageSurvey``."""
    return await _ask(model, PageSurvey, SURVEY_PROMPT, png, "Look at this page.")


def pixel_box(box: list[int] | None, size: tuple[int, int]) -> dict[str, int] | None:
    """``[ymin, xmin, ymax, xmax]`` on the 0-1000 scale -> ``{x, y, w, h}`` in the page's
    pixels, or None when it is no box."""
    if not box or len(box) != 4:
        return None
    ymin, xmin, ymax, xmax = (max(0, min(SCALE, int(v))) for v in box)
    if ymax <= ymin or xmax <= xmin:
        return None
    width, height = size
    x, y = round(xmin * width / SCALE), round(ymin * height / SCALE)
    return {
        "x": x,
        "y": y,
        "w": max(1, round(xmax * width / SCALE) - x),
        "h": max(1, round(ymax * height / SCALE) - y),
    }


def stored(reading: PageReading, size: tuple[int, int]) -> dict[str, Any]:
    """The reading as kept: boxes in pixels, names checked against their regions."""
    regions = []
    for region in reading.regions:
        item: dict[str, Any] = {"kind": region.kind, "writing": region.writing}
        box = pixel_box(region.box_2d, size)
        if box:
            item["box"] = box
        for field in ("text", "description"):
            value = getattr(region, field).strip()
            if value:
                item[field] = value
        if region.rows:
            item["rows"] = [[str(c) for c in row] for row in region.rows]
        regions.append(item)
    names = []
    for name in reading.names:
        text = " ".join(name.text.split())
        if len(text) < 2:
            continue
        names.append(
            {
                "kind": name.kind,
                "text": text,
                "normal": " ".join(name.normal.split()) or text,
                "region": name.region if 0 <= name.region < len(regions) else None,
            }
        )
    return {
        "page_type": reading.page_type.strip(),
        "languages": reading.languages,
        "unclear": reading.unclear.strip(),
        "regions": regions,
        "names": names,
    }
