"""NeoWiki Subjects as the workbench's records (docs/PLAN.md M7.4, M7.9), readable as a table.

One record per main Subject, in plain text: its label, then one column per property in the
Schema's order, several values in one cell separated by "; ".

- **Parts:** a relation to a Subject on the same page (a dependent Name, Statement or Birth: a
  part of the record) shows that Subject's values in columns named by the path ("Birth · Timespan
  · Start"). A part that repeats its parent's name is left out, so a Person's "Name" is its Name's
  name.
- **Links:** a relation to a record on another page shows that record's label. When the import
  reads the linked record in full (``Follow``), its values and parts follow in columns under the
  link's path ("Gender · URL", "Member of Group · Name").
- **"NeoWiki record":** a link to the record's Special:Subject page, where NeoWiki shows it in
  full.

``_neowiki`` keeps where the record came from, and the Subject's own values as they were read, for
the write-back. It is left out of the file's columns, so the table, the run view and the CSV export
do not show it; scripts and the write-back still find it in the record.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from echolot_app.neowiki.models import Schema, Statement, Subject, SubjectSummary

HIDDEN = "_neowiki"
LABEL = "Label"
RECORD = "NeoWiki record"
SEPARATOR = "; "
PATH = " · "
# how deep relations to Subjects on the same page (parts of parts) are followed
MAX_DEPTH = 3
# in ``Follow``: every link one step away from the record's page
ALL = "*"
# how many links to records on other pages a chosen path may cross
MAX_STEPS = 3
_STEP = re.compile(r"\s*[·>]\s*")


@dataclass(frozen=True)
class Follow:
    """Which linked records an import reads in full.

    - Links are named by their column path: "Gender", "Birth · Location of Birth", or
      "Member of Group · Location" through a linked record.
    - ``*`` stands for every link one step away from the record's page.
    - A chosen path also reads the links on its way.
    - Any other link keeps only its label.
    """

    paths: frozenset[str] = frozenset({ALL})

    @classmethod
    def of(cls, paths: Iterable[str] | None) -> Follow:
        """``None`` is the default, every link one step away; ``[]`` reads none."""
        if paths is None:
            return cls()
        return cls(frozenset(found for p in paths if (found := normal_path(p))))

    def opens(self, path: str, steps: int) -> bool:
        """Whether the link at ``path``, ``steps`` links away from the record, is read in full."""
        if steps >= MAX_STEPS:
            return False
        if ALL in self.paths and steps == 0:
            return True
        return path in self.paths or any(p.startswith(path + PATH) for p in self.paths)

    def listed(self) -> list[str]:
        """The paths as stored with the file: ``*`` first, then the chosen ones."""
        return sorted(self.paths, key=lambda p: (p != ALL, p))


def normal_path(path: str) -> str:
    """A column path written with "·" or ">" between its parts, spaced as the columns are."""
    return PATH.join(part for part in _STEP.split(path.strip()) if part)


@dataclass
class Walk:
    """One record as read so far: its columns, and the linked records it still needs."""

    columns: dict[str, list[str]] = field(default_factory=dict)
    # linked records to read in full
    to_read: set[str] = field(default_factory=set)
    # linked records shown by their label, not read yet
    to_label: set[str] = field(default_factory=set)


class Reader:
    """Builds the records of an import from the Subjects NeoWiki gave: those on the records'
    pages, and those of the linked records read in full."""

    def __init__(self, schemas: dict[str, Schema], follow: Follow) -> None:
        self.schemas = schemas
        self.follow = follow
        self.known: dict[str, Subject] = {}
        # records whose parts are known: the main Subjects, and the linked records read in full
        self.full: set[str] = set()
        # linked records NeoWiki would not give: they keep their ID as their label
        self.failed: set[str] = set()
        # the labels of linked records read only for their label
        self.labels: dict[str, str] = {}
        # the chosen paths some record links through
        self.used: set[str] = set()

    def add(self, subjects: Iterable[Subject], *, full: str | None = None) -> None:
        """Subjects as NeoWiki gave them, each with its page; the first reading of one stays."""
        for subject in subjects:
            self.known.setdefault(subject.id, subject)
        if full is not None:
            self.full.add(full)

    def walk(self, main: Subject) -> Walk:
        walk = Walk()
        self._walk(main, main.page_id, [], 0, 0, frozenset({main.id}), walk)
        return walk

    def unused(self) -> list[str]:
        """The chosen paths no record links through."""
        return sorted(self.follow.paths - self.used - {ALL})

    def _walk(
        self,
        subject: Subject,
        page_id: int | None,
        prefix: list[str],
        depth: int,
        steps: int,
        seen: frozenset[str],
        walk: Walk,
    ) -> None:
        schema = self.schemas.get(subject.schema_name)
        order = list(schema.property_definitions) if schema else []
        names = [n for n in order if n in subject.statements]
        names += [n for n in subject.statements if n not in order]
        for name in names:
            statement = subject.statements[name]
            path = prefix if prefix and prefix[-1] == name else [*prefix, name]
            column = PATH.join(path)
            if statement.property_type != "relation":
                walk.columns.setdefault(column, []).extend(_texts(statement))
                continue
            for relation in statement.relations():
                target = self.known.get(relation.target)
                if target is not None and page_id is not None and target.page_id == page_id:
                    # a part of the record, on its page
                    inside = seen | {target.id}
                    if target.id not in seen and depth < MAX_DEPTH:
                        self._walk(target, page_id, path, depth + 1, steps, inside, walk)
                    else:
                        walk.columns.setdefault(column, []).append(self._label(relation.target))
                    continue
                # a record on another page: its label, and its values when it is read in full
                walk.columns.setdefault(column, []).append(self._label(relation.target))
                if target is None and relation.target not in self.labels.keys() | self.failed:
                    walk.to_label.add(relation.target)
                if relation.target in seen or not self.follow.opens(column, steps):
                    continue
                if column in self.follow.paths:
                    self.used.add(column)
                if target is not None and relation.target in self.full:
                    self._walk(target, target.page_id, path, 0, steps + 1, seen | {target.id}, walk)
                elif relation.target not in self.failed:
                    walk.to_read.add(relation.target)

    def _label(self, subject_id: str) -> str:
        if subject_id in self.labels:
            return self.labels[subject_id]
        found = self.known.get(subject_id)
        return (found.label or found.display_name if found else None) or subject_id


def import_record(
    main: Subject, summary: SubjectSummary, reader: Reader, record_url: str
) -> dict[str, Any]:
    columns = reader.walk(main).columns
    label = LABEL if LABEL not in columns else f"{LABEL} (NeoWiki)"
    record: dict[str, Any] = {label: main.label or main.display_name or ""}
    record |= {name: SEPARATOR.join(parts) if parts else None for name, parts in columns.items()}
    record[RECORD] = record_url
    record[HIDDEN] = {
        "subject": main.id,
        "schema": main.schema_name,
        "page_id": summary.page_id,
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
    path by its first property), the link to the record last; never ``_neowiki``."""
    label = f"{LABEL} (NeoWiki)" if f"{LABEL} (NeoWiki)" in columns else LABEL
    order = {name: i for i, name in enumerate(schema.property_definitions)}
    middle = [c for c in columns if c not in (label, RECORD, HIDDEN)]
    middle.sort(key=lambda c: (order.get(c.split(PATH)[0], len(order)), columns.index(c)))
    return [c for c in (label,) if c in columns] + middle + [c for c in (RECORD,) if c in columns]


def raw(statement: Statement | None) -> Any:
    """A Statement's value as NeoWiki sends it, for comparing two readings."""
    if statement is None:
        return None
    return statement.wire()["value"]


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
