"""Where a write-back puts values in NeoWiki (docs/PLAN.md M7.11 to M7.13): the workspace's
mapping, kept in versions like the script, one row per field of the record.

A row names a field by its path in the record, as the record view and the Schema's shape give it
("Equivalent", "Birth · Location of Birth", a Person's "Name"). It says:
- where the value comes from: a template over the run's output columns and the record's own
  fields (``http://www.wikidata.org/entity/{qid}``), or fixed text;
- what happens when the field holds a value (keep it, replace it, add to it) and when the value
  comes out empty (skip, or remove what the field holds).

The script works out the values by the rules agreed with the user; the mapping says only where
they go, so each can be checked without reading the other.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from echolot_app.db import Author, NeoWikiMapping
from echolot_app.neowiki.models import STRING_LIST_TYPES, PropertyDefinition, Schema, Statement
from echolot_app.neowiki.records import LABEL, PATH, normal_path

MAX_ROWS = 100
_PLACEHOLDER = re.compile(r"\{([^{}]+)\}")
_MONOLINGUAL = re.compile(
    r"^(?P<text>.*?)\s*(?:\((?P<a>[A-Za-z-]{2,12})\)|@(?P<b>[A-Za-z-]{2,12}))$"
)
_TRUE, _FALSE = {"true", "yes", "1"}, {"false", "no", "0"}


class MappingError(ValueError):
    """A mapping that does not fit the Schema, the run, or a record's values."""


class MappingRow(BaseModel):
    """One field of the record and where its value comes from."""

    model_config = ConfigDict(extra="forbid")

    field: str = Field(
        min_length=1,
        max_length=500,
        description='The field by its path in the record: "Equivalent", "Birth · Location of '
        'Birth", or a Person\'s "Name" (its Name part\'s value).',
    )
    value: str = Field(
        default="",
        max_length=2000,
        description="The value: a template with {names} of the run's output columns or of the "
        'record\'s fields, e.g. "http://www.wikidata.org/entity/{qid}", or fixed text. Empty '
        "where a name is empty.",
    )
    if_set: Literal["keep", "replace", "add"] = Field(
        default="keep",
        description="When the field already holds another value: keep it, replace it, or add "
        "the new value to it (a field that takes several values).",
    )
    if_empty: Literal["skip", "remove"] = Field(
        default="skip",
        description="When the value comes out empty: leave the field alone, or remove what it "
        "holds.",
    )
    # a link to records on other pages (docs/PLAN.md M7.12)
    target: str | None = Field(
        default=None,
        max_length=255,
        description="For a link that can point to records of several Schemas: which one.",
    )
    find_by: str = Field(
        default=LABEL,
        max_length=255,
        description='For a link: how the record it points to is found, by its name ("Label") or '
        'by one of its fields ("Equivalent"); the value is what that name or field holds.',
    )
    if_none: Literal["skip", "create"] = Field(
        default="skip",
        description="For a link: when no record is found, leave the field alone, or create the "
        "record (once, however many records ask for it).",
    )
    create: dict[str, str] = Field(
        default_factory=dict,
        description="For a link that creates its record: the new record's values by field, as "
        'templates; "Label" is its name (the value itself when it is found by name).',
    )

    # a part of the record (docs/PLAN.md M7.13)
    fields: dict[str, str] = Field(
        default_factory=dict,
        description="For a part (an Identifier, a Name): its fields' values, as templates; a "
        "field that links to another record names it by its name.",
    )
    match: list[str] = Field(
        default_factory=list,
        description='For a part: the fields that pick the part the record has ("Identifier '
        'Type"); none matching, the part is added.',
    )

    def stored(self) -> dict[str, Any]:
        """The row as kept and shown: the field, its value and what to do when it holds one or
        comes out empty, and a link's or a part's options when it uses them."""
        found = self.model_dump()
        link = {"target", "find_by", "if_none", "create", "fields", "match"}
        defaults = MappingRow(field=self.field).model_dump()
        return {k: v for k, v in found.items() if k not in link or v != defaults[k]}


class MappingIn(BaseModel):
    """A new version of the workspace's mapping."""

    schema_name: str = Field(min_length=1, max_length=255)
    rows: list[MappingRow] = Field(min_length=1, max_length=MAX_ROWS)
    note: str | None = Field(default=None, max_length=2000)


@dataclass(frozen=True)
class Step:
    """A part on the way to a field: the relation that holds it, and the part's Schema."""

    property: str
    schema: str


@dataclass(frozen=True)
class Target:
    """Where a row's field is: the parts on the way from the record, and the property of the
    Subject that holds it; for a link, the Schema of the records it points to."""

    field: str
    kind: Literal["value", "link", "part"]
    steps: tuple[Step, ...]
    schema: str
    property: str
    definition: PropertyDefinition
    linked: str | None = None
    # a part's Schema and its fields the row sets (docs/PLAN.md M7.13)
    part: str | None = None
    part_fields: tuple[tuple[str, PropertyDefinition], ...] = ()


def resolve(
    field: str, schema_name: str, schemas: dict[str, Schema], *, as_part: bool = False
) -> Target:
    """The field a row names, found in the Schema and the Schemas of its parts; with
    ``as_part``, a part named like its one field is the part, not that field."""
    segments = [s for s in normal_path(field).split(PATH) if s]
    if not segments:
        raise MappingError("names no field")
    steps: list[Step] = []
    current = schema_name
    for i, segment in enumerate(segments):
        schema = schemas.get(current)
        if schema is None:
            raise MappingError(f"the Schema {current} is not known")
        definition = schema.property_definitions.get(segment)
        if definition is None:
            raise MappingError(f"{current} has no field {segment!r}")
        last = i == len(segments) - 1
        if definition.type != "relation":
            if not last:
                raise MappingError(f"{segment} is a value of {current}, not a part")
            return Target(field, "value", tuple(steps), current, segment, definition)
        parts = [t for t in definition.target_schemas if _dependent(schemas.get(t))]
        if not parts:
            if not last:
                raise MappingError(
                    f"{segment} links to records on other pages: a mapping writes their own "
                    "values when their Schema is imported and mapped"
                )
            return Target(field, "link", tuple(steps), current, segment, definition)
        if len(parts) > 1:
            raise MappingError(f"{segment} holds parts of several Schemas: {', '.join(parts)}")
        inner = schemas[parts[0]].property_definitions.get(segment)
        if last:
            # a part named like its one field is that field: a Person's "Name" is its Name's name
            if not as_part and inner is not None and inner.type != "relation":
                step = Step(segment, parts[0])
                return Target(field, "value", (*steps, step), parts[0], segment, inner)
            return Target(field, "part", tuple(steps), current, segment, definition, part=parts[0])
        steps.append(Step(segment, parts[0]))
        current = parts[0]
    raise MappingError("names no field")  # pragma: no cover - the loop returns


def check_rows(
    rows: list[MappingRow], schema_name: str, schemas: dict[str, Schema]
) -> list[Target]:
    """Each row's field, checked against the Schemas; every problem in one message."""
    targets: list[Target] = []
    problems: list[str] = []
    seen: dict[tuple[tuple[Step, ...], str], int] = {}
    for i, row in enumerate(rows, start=1):
        try:
            target = resolve(row.field, schema_name, schemas, as_part=bool(row.fields))
        except MappingError as exc:
            problems.append(f"row {i} ({row.field}): {exc}")
            continue
        if target.kind == "link":
            found = _check_link(row, target, schemas)
            if isinstance(found, str):
                problems.append(f"row {i} ({row.field}): {found}")
            else:
                target = found
        elif target.kind == "part":
            found = _check_part(row, target, schemas)
            if isinstance(found, str):
                problems.append(f"row {i} ({row.field}): {found}")
            else:
                target = found
        elif row.create or row.if_none == "create" or row.find_by != LABEL or row.target:
            problems.append(f"row {i} ({row.field}): only a link finds or creates records")
        if target.kind != "part" and (row.fields or row.match):
            problems.append(f"row {i} ({row.field}): only a part has fields to set")
        if target.kind != "part" and not row.value.strip() and row.if_empty != "remove":
            problems.append(f"row {i} ({row.field}): no value, and nothing to remove")
        key = (target.steps, target.property)
        if key in seen:
            problems.append(f"row {i} ({row.field}): the same field as row {seen[key]}")
        seen.setdefault(key, i)
        targets.append(target)
    if problems:
        raise MappingError("; ".join(problems))
    return targets


def _check_part(row: MappingRow, target: Target, schemas: dict[str, Schema]) -> Target | str:
    """The part's fields the row sets: its values, and its links (found by name)."""
    assert target.part is not None
    if not row.fields:
        return f"{target.property} holds parts: give the part's fields"
    if row.value.strip() or row.create or row.if_none == "create" or row.find_by != LABEL:
        return "a part's values go in fields"
    schema = schemas[target.part]
    found: list[tuple[str, PropertyDefinition]] = []
    for name in row.fields:
        definition = schema.property_definitions.get(name)
        if definition is None:
            return f"{target.part} has no field {name!r}"
        if definition.type == "relation":
            parts = [t for t in definition.target_schemas if _dependent(schemas.get(t))]
            if parts:
                return f"{name} holds parts of its own: map them in rows of their own"
            if len(definition.target_schemas) != 1:
                return f"{name} links to records of several Schemas"
        found.append((name, definition))
    unknown = [m for m in row.match if m not in row.fields]
    if unknown:
        return f"match names fields the row does not set: {', '.join(unknown)}"
    return replace(target, part_fields=tuple(found))


def _check_link(row: MappingRow, target: Target, schemas: dict[str, Schema]) -> Target | str:
    """The linked Schema, the field its records are found by, and those a new one gets."""
    allowed = target.definition.target_schemas
    linked = row.target or (allowed[0] if len(allowed) == 1 else None)
    if linked is None:
        return f"links to records of {', '.join(allowed) or 'any Schema'}: say which in target"
    if allowed and linked not in allowed:
        return f"links to {', '.join(allowed)}, not {linked}"
    schema = schemas.get(linked)
    if schema is None:
        return f"the Schema {linked} is not known"
    for name, what in [
        (row.find_by, "find its records by"),
        *((k, "create them with") for k in row.create),
    ]:
        if name == LABEL:
            continue
        definition = schema.property_definitions.get(name)
        if definition is None or definition.type == "relation":
            return f"{linked} has no field {name!r} to {what}"
    if row.if_none == "create" and row.find_by != LABEL and LABEL not in row.create:
        return "a record it creates needs its name: give create a Label"
    return replace(target, linked=linked)


def check_names(rows: list[MappingRow], columns: list[str], paths: list[str]) -> None:
    """Every name in the templates is one of the run's output columns or a field of its
    records."""
    known = set(columns) | set(paths)
    templates = [t for row in rows for t in (row.value, *row.create.values(), *row.fields.values())]
    names = {n for template in templates for n in names_in(template)}
    unknown = sorted(n for n in names if n not in known and normal_path(n) not in known)
    if unknown:
        raise MappingError(
            "no output column or field named "
            + ", ".join(f"{{{n}}}" for n in unknown)
            + f"; the run's output columns are {', '.join(columns) or 'none'}"
        )


def names_in(template: str) -> list[str]:
    return [m.strip() for m in _PLACEHOLDER.findall(template)]


def fill(template: str, lookup: Callable[[str], Any]) -> list[str]:
    """The values a template gives for one record: none when any of its names is empty, several
    when one name holds several."""
    names = names_in(template)
    if not names:
        return [template.strip()] if template.strip() else []
    found: dict[str, list[str]] = {}
    for name in names:
        texts = _texts(lookup(name), name)
        if not texts:
            return []
        found[name] = texts
    several = [n for n, v in found.items() if len(v) > 1]
    if len(several) > 1:
        raise MappingError(f"{{{several[0]}}} and {{{several[1]}}} both hold several values")
    one = {n: v[0] for n, v in found.items()}
    if not several:
        return [_render(template, one)]
    return [_render(template, one | {several[0]: text}) for text in found[several[0]]]


def statement_for(definition: PropertyDefinition, texts: list[str]) -> Statement:
    """The Statement that holds these values, in the property's type."""
    kind = definition.type
    if kind == "select":
        by_label = {o.label: o.id for o in definition.options if o.label}
        texts = [by_label.get(t, t) for t in texts]
    if kind in STRING_LIST_TYPES:
        return Statement.of(kind, texts)
    if kind == "number":
        if len(texts) != 1:
            raise MappingError("a number takes one value")
        try:
            number = float(texts[0].replace(",", "."))
        except ValueError as exc:
            raise MappingError(f"{texts[0]!r} is not a number") from exc
        return Statement.of("number", int(number) if number.is_integer() else number)
    if kind == "boolean":
        if len(texts) != 1 or texts[0].lower() not in _TRUE | _FALSE:
            raise MappingError("a yes/no value takes one of yes, no, true, false")
        return Statement.of("boolean", texts[0].lower() in _TRUE)
    if kind == "monolingualText":
        parts = []
        for text in texts:
            match = _MONOLINGUAL.match(text)
            if match is None or not match["text"]:
                raise MappingError(f"{text!r} needs its language, as in 'Bilbao (eu)'")
            parts.append({"text": match["text"], "language": match["a"] or match["b"]})
        return Statement.of("monolingualText", parts)
    raise MappingError(f"writing a {kind} value is not supported")


def texts_of(raw: Any, kind: str) -> list[str]:
    """A value as NeoWiki stores it, as the texts a template gives, for comparing."""
    if raw is None or raw == []:
        return []
    if kind == "number" and isinstance(raw, int | float):
        return [str(int(raw)) if float(raw).is_integer() else str(raw)]
    if kind == "boolean":
        return ["true" if raw else "false"]
    if kind == "monolingualText" and isinstance(raw, list):
        return [f"{p.get('text')} ({p.get('language')})" for p in raw if isinstance(p, dict)]
    if isinstance(raw, list):
        return [p if isinstance(p, str) else json.dumps(p, ensure_ascii=False) for p in raw]
    return [str(raw)]


# -- versions -------------------------------------------------------------------------------------


async def get_mapping(
    db: AsyncSession, workspace_id: uuid.UUID, version: int | None = None
) -> NeoWikiMapping | None:
    """A version of the workspace's mapping, the latest without one."""
    query = select(NeoWikiMapping).where(NeoWikiMapping.workspace_id == workspace_id)
    if version is not None:
        query = query.where(NeoWikiMapping.version == version)
    return (await db.execute(query.order_by(NeoWikiMapping.version.desc()).limit(1))).scalar()


async def save_mapping(
    db: AsyncSession, workspace_id: uuid.UUID, data: MappingIn, author: Author
) -> NeoWikiMapping:
    """A new version; check it against the Schemas first (``check_rows``)."""
    latest = await db.scalar(
        select(func.max(NeoWikiMapping.version)).where(NeoWikiMapping.workspace_id == workspace_id)
    )
    mapping = NeoWikiMapping(
        workspace_id=workspace_id,
        version=(latest or 0) + 1,
        schema_name=data.schema_name,
        rows=[row.stored() for row in data.rows],
        note=data.note,
        author=author.value,
    )
    db.add(mapping)
    await db.flush()
    await db.refresh(mapping)
    return mapping


def _dependent(schema: Schema | None) -> bool:
    return schema is not None and schema.subjects_are_dependent


def _texts(value: Any, name: str) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, bool):
        return ["true" if value else "false"]
    if isinstance(value, int | float):
        return [str(int(value)) if float(value).is_integer() else str(value)]
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [t for item in value for t in _texts(item, name)]
    raise MappingError(f"{{{name}}} holds an object, not a value")


def _render(template: str, values: dict[str, str]) -> str:
    return _PLACEHOLDER.sub(lambda m: values[m.group(1).strip()], template).strip()
