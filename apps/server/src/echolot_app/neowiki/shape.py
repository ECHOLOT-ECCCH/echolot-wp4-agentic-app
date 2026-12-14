"""A Schema's whole shape, for the agent and the browser (docs/PLAN.md M7.9).

A NeoWiki record holds few values of its own. Most of it lies in two other places:
- its parts: Subjects of dependent Schemas on its page (a Person's Name, Statement, Birth);
- its links to records on other pages (Gender, Place, Organization).

The shape lists the Schema's properties in its order, each with the column an import gives it
where that differs from its name:
- a part with its fields;
- a link with the Schemas it points to.
Each Schema a link points to is listed once, with its own fields: what reading such a record in
full adds, under the link's column ("Gender" adds "Gender · URL").

A write-back's mapping (``mapping.py``) can write any of these fields: the record's own values,
its parts and its links (docs/PLAN.md M7.11 to M7.13).
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from echolot_app.neowiki.client import NeoWikiClient, NeoWikiNotFound
from echolot_app.neowiki.models import PropertyDefinition, Schema
from echolot_app.neowiki.records import ALL, MAX_DEPTH, PATH

DESCRIPTION_CHARS = 160
# how many Schemas are read at once
CONCURRENCY = 8


async def schema_shape(client: NeoWikiClient, name: str) -> dict[str, Any]:
    """Reads the Schema and the Schemas its parts and links point to, and gives its shape."""
    return shape(name, await read_schemas(client, name))


async def read_schemas(client: NeoWikiClient, name: str) -> dict[str, Schema]:
    """The Schema, the Schemas of its parts (and their parts), and those its links point to;
    one the wiki does not have is left out. The Schema itself must exist."""
    schemas: dict[str, Schema | None] = {name: await client.schema(name)}
    explored: set[str] = set()
    frontier = [name]
    for _ in range(MAX_DEPTH + 1):
        wanted = sorted({t for s in frontier for t in _targets(schemas.get(s))} - schemas.keys())
        schemas |= await _read(client, wanted)
        explored |= set(frontier)
        # parts are read further, to list their fields; a linked record lists its own fields only
        frontier = sorted(
            {t for s in frontier for t in _targets(schemas.get(s)) if _is_part(schemas.get(t))}
            - explored
        )
        if not frontier:
            break
    return {k: v for k, v in schemas.items() if v is not None}


def shape(name: str, schemas: dict[str, Schema]) -> dict[str, Any]:
    schema = schemas[name]
    properties = _entries(name, schemas, [], 0, frozenset({name}), top=True)
    links: dict[str, list[str]] = {}
    _links(properties, links)
    linked = sorted({t for targets in links.values() for t in targets} - {name})
    return {
        "schema": name,
        "description": schema.description,
        "dependent": schema.subjects_are_dependent,
        "properties": properties,
        # every link's column, what an import's ``follow`` names, and the Schemas it points to
        "links": links,
        # what reading a linked record of each Schema in full adds, under the link's column
        "linked_records": {t: _fields(schemas[t]) for t in linked if t in schemas},
    }


def fitted(found: dict[str, Any], limit: int) -> dict[str, Any]:
    """The shape within ``limit`` characters of JSON, for the agent: if it is longer, without the
    properties' descriptions, then without ``linked_records``, saying what it left out."""
    left_out: list[str] = []
    for part in ("descriptions", "linked_records"):
        if len(json.dumps(found, default=str, ensure_ascii=False)) <= limit:
            break
        if part == "descriptions":
            found = {**found, "properties": [_without_description(p) for p in found["properties"]]}
        else:
            found = {k: v for k, v in found.items() if k != part}
        left_out.append(part)
    return {**found, "left_out": left_out} if left_out else found


def _without_description(entry: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in entry.items() if k != "description"}


def follow_text(paths: list[str] | None) -> str:
    """For the workspace block: which linked records an import read in full. A file imported
    before imports read them (no ``follow``) has their labels only."""
    chosen = [p for p in paths or [] if p != ALL]
    if not paths:
        return "none (their labels only)"
    if ALL in paths:
        return "every link one step away" + (f", and {', '.join(chosen)}" if chosen else "")
    return ", ".join(chosen)


def _entries(
    name: str,
    schemas: dict[str, Schema],
    prefix: list[str],
    depth: int,
    seen: frozenset[str],
    *,
    top: bool = False,
) -> list[dict[str, Any]]:
    schema = schemas.get(name)
    if schema is None:
        return []
    out = []
    for prop, d in schema.property_definitions.items():
        path = prefix if prefix and prefix[-1] == prop else [*prefix, prop]
        entry: dict[str, Any] = {"name": prop, "type": d.type}
        if PATH.join(path) != prop:
            entry["column"] = PATH.join(path)
        if d.is_required:
            entry["required"] = True
        if d.is_multiple:
            entry["multiple"] = True
        if d.options:
            entry["options"] = [o.id for o in d.options]
        if top and d.description:
            entry["description"] = d.description[:DESCRIPTION_CHARS]
        if d.type == "relation":
            parts = [t for t in d.target_schemas if _is_part(schemas.get(t))]
            links = [t for t in d.target_schemas if t not in parts]
            if parts:
                entry["part_of_the_record"] = parts
                if depth < MAX_DEPTH:
                    entry["fields"] = [
                        f
                        for t in parts
                        if t not in seen
                        for f in _entries(t, schemas, path, depth + 1, seen | {t})
                    ]
            if links:
                entry["links_to"] = links
        out.append(entry)
    return out


def _fields(schema: Schema) -> list[str]:
    """A linked Schema's own fields, one level: "URL (url)", "Name (→ Name)"."""
    return [f"{prop} ({_kind(d)})" for prop, d in schema.property_definitions.items()]


def _kind(d: PropertyDefinition) -> str:
    if d.type == "relation" and d.target_schemas:
        return "→ " + ", ".join(d.target_schemas)
    return d.type


def _links(entries: list[dict[str, Any]], out: dict[str, list[str]]) -> None:
    for entry in entries:
        if "links_to" in entry:
            out[entry.get("column", entry["name"])] = entry["links_to"]
        _links(entry.get("fields", []), out)


def _targets(schema: Schema | None) -> set[str]:
    if schema is None:
        return set()
    return {t for d in schema.property_definitions.values() for t in d.target_schemas}


def _is_part(schema: Schema | None) -> bool:
    return schema is not None and schema.subjects_are_dependent


async def _read(client: NeoWikiClient, names: list[str]) -> dict[str, Schema | None]:
    """The Schemas by name, a few at a time; one the wiki does not have is ``None``."""
    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(name: str) -> Schema | None:
        async with gate:
            try:
                return await client.schema(name)
            except NeoWikiNotFound:
                return None

    found = await asyncio.gather(*(one(n) for n in names))
    return dict(zip(names, found, strict=True))
