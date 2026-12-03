"""NeoWiki Subjects as the workbench's records (docs/PLAN.md M7.4), readable as a table.

One record per main Subject, in plain text: its label, then one column per property in the
Schema's order, several values in one cell separated by "; ". A relation to a Subject on the
same page (a dependent Name, Statement or Birth) shows that Subject's values in columns named by
the path ("Birth · Timespan · Start"; a part that repeats its parent's name is left out, so a
Person's "Name" is its Name's name). A relation to a Subject on another page shows that
Subject's label. "NeoWiki page" links to the record's page.

``_neowiki`` keeps where the record came from and the Subject's own values as they were read,
for the write-back. It is left out of the file's columns, so the table, the run view and the CSV
export do not show it; scripts and the write-back still find it in the record.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from echolot_app.neowiki.models import PageSubjects, Schema, Statement, Subject, SubjectSummary

HIDDEN = "_neowiki"
LABEL = "Label"
PAGE = "NeoWiki page"
SEPARATOR = "; "
PATH = " · "
# how deep relations to Subjects on the same page are followed
MAX_DEPTH = 3


def import_record(
    main: Subject,
    page: PageSubjects,
    schemas: dict[str, Schema],
    summary: SubjectSummary,
    labels: dict[str, str],
    wiki: str,
) -> dict[str, Any]:
    columns: dict[str, list[str]] = {}
    _collect(main, page, schemas, labels, [], 0, columns, {main.id})
    label = LABEL if LABEL not in columns else f"{LABEL} (NeoWiki)"
    record: dict[str, Any] = {label: main.label or main.display_name or ""}
    record |= {name: SEPARATOR.join(parts) if parts else None for name, parts in columns.items()}
    record[PAGE] = page_url(wiki, summary.page_title)
    record[HIDDEN] = {
        "subject": main.id,
        "schema": main.schema_name,
        "page_id": page.page_id,
        "page_title": summary.page_title,
        "last_edited": summary.last_edited,
        "statements": {
            name: raw(statement)
            for name, statement in main.statements.items()
            if statement.property_type != "relation"
        },
    }
    return record


def ordered_columns(columns: list[str], schema: Schema) -> list[str]:
    """The file's columns in reading order: the label, the properties in the Schema's order (a
    path by its first property), the link to the page last; never ``_neowiki``."""
    label = f"{LABEL} (NeoWiki)" if f"{LABEL} (NeoWiki)" in columns else LABEL
    order = {name: i for i, name in enumerate(schema.property_definitions)}
    middle = [c for c in columns if c not in (label, PAGE, HIDDEN)]
    middle.sort(key=lambda c: (order.get(c.split(PATH)[0], len(order)), columns.index(c)))
    return [c for c in (label,) if c in columns] + middle + [c for c in (PAGE,) if c in columns]


def targets_elsewhere(subject: Subject, page: PageSubjects, depth: int = 0) -> set[str]:
    """The Subjects on other pages that a record shows the labels of."""
    found: set[str] = set()
    for statement in subject.statements.values():
        for relation in statement.relations():
            target = page.subjects.get(relation.target)
            if target is None:
                found.add(relation.target)
            elif target.id != subject.id and depth < MAX_DEPTH:
                found |= targets_elsewhere(target, page, depth + 1)
    return found


def page_url(wiki: str, title: str) -> str:
    return f"{wiki}/index.php?title={quote(title.replace(' ', '_'), safe='/:()_,')}"


def raw(statement: Statement | None) -> Any:
    """A Statement's value as NeoWiki sends it, for comparing two readings."""
    if statement is None:
        return None
    return statement.wire()["value"]


def _collect(
    subject: Subject,
    page: PageSubjects,
    schemas: dict[str, Schema],
    labels: dict[str, str],
    prefix: list[str],
    depth: int,
    out: dict[str, list[str]],
    seen: set[str],
) -> None:
    schema = schemas.get(subject.schema_name)
    order = list(schema.property_definitions) if schema else []
    names = [n for n in order if n in subject.statements]
    names += [n for n in subject.statements if n not in order]
    for name in names:
        statement = subject.statements[name]
        path = prefix if prefix and prefix[-1] == name else [*prefix, name]
        if statement.property_type != "relation":
            out.setdefault(PATH.join(path), []).extend(_texts(statement))
            continue
        for relation in statement.relations():
            target = page.subjects.get(relation.target)
            if target is not None and target.id not in seen and depth < MAX_DEPTH:
                _collect(target, page, schemas, labels, path, depth + 1, out, seen | {target.id})
            else:
                text = labels.get(relation.target) or (target.label if target else None)
                out.setdefault(PATH.join(path), []).append(text or relation.target)


def _texts(statement: Statement) -> list[str]:
    value = statement.value
    if statement.property_type == "boolean":
        return ["yes" if value else "no"]
    if statement.property_type == "number":
        return [str(int(value)) if float(value).is_integer() else str(value)]
    if statement.property_type == "monolingualText":
        return [f"{part.text} ({part.language})" for part in value]
    if isinstance(value, list):
        return [p.strip() for p in value if isinstance(p, str) and p.strip()]
    return [json.dumps(value, ensure_ascii=False)]
