"""NeoWiki Subjects as the workbench's records (docs/PLAN.md M7.4, M7.9, M7.10): one record per
main Subject, a tree a person can read (``echolot_app.tree``).

- **Its own values** as plain text, several in one value separated by "; ".
- **Parts:** a relation to Subjects on the same page (a dependent Name, Statement or Birth: parts
  of the record) holds them as nested records, with their own values and parts.
- **Links:** a relation to records on other pages holds each as a nested record with its
  ``Label``. When the import reads the linked record in full (``Follow``), its values and parts
  are there too.
- **"NeoWiki record":** a link to the record's Special:Subject page, where NeoWiki shows it in
  full.

``_neowiki`` on every Subject says which it is (ID, Schema; ``link`` for a linked record). On the
record and its parts it keeps the Statements as they were read, for the write-back to compare
against. The record view, the tables and the CSV export leave it out; scripts find it in the
record.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from echolot_app.neowiki.models import Schema, Statement, Subject, SubjectSummary
from echolot_app.tree import LABEL, PATH, SEPARATOR, label_column

HIDDEN = "_neowiki"
RECORD = "NeoWiki record"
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
    """One record as read so far: its tree, and the linked records it still needs."""

    node: dict[str, Any] = field(default_factory=dict)
    # linked records to read in full
    to_read: set[str] = field(default_factory=set)
    # linked records shown by their label, not read yet
    to_label: set[str] = field(default_factory=set)


class Reader:
    """Builds the records of an import from the Subjects NeoWiki gave: those on the records'
    pages, the linked records read in full, and those read only for their label."""

    def __init__(self, schemas: dict[str, Schema], follow: Follow) -> None:
        self.schemas = schemas
        self.follow = follow
        self.known: dict[str, Subject] = {}
        # records whose parts are known: the main Subjects, and the linked records read in full
        self.full: set[str] = set()
        # linked records NeoWiki would not give: they keep their ID as their label
        self.failed: set[str] = set()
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
        walk.node = self._node(main, main.page_id, [], 0, 0, frozenset({main.id}), walk)
        return walk

    def unused(self) -> list[str]:
        """The chosen paths no record links through."""
        return sorted(self.follow.paths - self.used - {ALL})

    def _node(
        self,
        subject: Subject,
        page_id: int | None,
        prefix: list[str],
        depth: int,
        steps: int,
        seen: frozenset[str],
        walk: Walk,
    ) -> dict[str, Any]:
        """The Subject's values in the Schema's order: its own as text, its parts and its links
        as nested records. ``prefix`` is its path, which ``Follow`` names links by."""
        schema = self.schemas.get(subject.schema_name)
        order = list(schema.property_definitions) if schema else []
        names = [n for n in order if n in subject.statements]
        names += [n for n in subject.statements if n not in order]
        node: dict[str, Any] = {}
        for name in names:
            statement = subject.statements[name]
            path = prefix if prefix and prefix[-1] == name else [*prefix, name]
            column = PATH.join(path)
            if statement.property_type != "relation":
                texts = _texts(statement)
                if texts:
                    node[name] = SEPARATOR.join(texts)
                continue
            items: list[dict[str, Any]] = []
            for relation in statement.relations():
                target = self.known.get(relation.target)
                if target is not None and page_id is not None and target.page_id == page_id:
                    # a part of the record, on its page
                    if target.id in seen or depth >= MAX_DEPTH:
                        items.append(self._reference(relation.target, link=False))
                        continue
                    inside = seen | {target.id}
                    part = self._node(target, page_id, path, depth + 1, steps, inside, walk)
                    part[HIDDEN] = _origin(target)
                    items.append(part)
                    continue
                # a record on another page: its label, and its values when it is read in full
                linked = self._reference(relation.target, link=True)
                items.append(linked)
                if target is None and relation.target not in self.failed:
                    walk.to_label.add(relation.target)
                if relation.target in seen or not self.follow.opens(column, steps):
                    continue
                if column in self.follow.paths:
                    self.used.add(column)
                if target is not None and relation.target in self.full:
                    inside = seen | {target.id}
                    values = self._node(target, target.page_id, path, 0, steps + 1, inside, walk)
                    linked |= {k: v for k, v in values.items() if k != LABEL}
                    linked[HIDDEN] = linked.pop(HIDDEN)  # the bookkeeping last
                elif relation.target not in self.failed:
                    walk.to_read.add(relation.target)
            if items:
                node[name] = items
        return node

    def _reference(self, subject_id: str, *, link: bool) -> dict[str, Any]:
        """A Subject by its label, and which it is."""
        found = self.known.get(subject_id)
        hidden: dict[str, Any] = {"subject": subject_id}
        if found is not None:
            hidden["schema"] = found.schema_name
        if link:
            hidden["link"] = True
        if subject_id in self.failed:
            hidden["unreadable"] = True
        return {LABEL: self._label(subject_id), HIDDEN: hidden}

    def _label(self, subject_id: str) -> str:
        found = self.known.get(subject_id)
        return (found.label or found.display_name if found else None) or subject_id


def import_record(
    main: Subject, summary: SubjectSummary, reader: Reader, record_url: str
) -> dict[str, Any]:
    node = reader.walk(main).node
    label = LABEL if LABEL not in node else f"{LABEL} (NeoWiki)"
    record: dict[str, Any] = {label: main.label or main.display_name or ""}
    record |= node
    record[RECORD] = record_url
    record[HIDDEN] = {
        **_origin(main),
        "page_id": summary.page_id,
        "page_title": summary.page_title,
        "last_edited": summary.last_edited,
    }
    return record


def _origin(subject: Subject) -> dict[str, Any]:
    """A Subject of the record (the record itself or a part): which it is, and its Statements as
    they were read, links included."""
    return {
        "subject": subject.id,
        "schema": subject.schema_name,
        "statements": {name: raw(statement) for name, statement in subject.statements.items()},
    }


def ordered_columns(columns: list[str], schema: Schema) -> list[str]:
    """The file's columns in reading order: the label, the properties in the Schema's order (a
    path by its first property), the link to the record last; never ``_neowiki``."""
    label = f"{LABEL} (NeoWiki)" if f"{LABEL} (NeoWiki)" in columns else LABEL
    order = {name: i for i, name in enumerate(schema.property_definitions)}
    middle = [c for c in columns if c not in (label, RECORD, HIDDEN)]
    middle.sort(key=lambda c: (order.get(c.split(PATH)[0], len(order)), columns.index(c)))
    return [c for c in (label,) if c in columns] + middle + [c for c in (RECORD,) if c in columns]


def default_list_columns(paths: list[str], schema: Schema, count: int = 3) -> list[str]:
    """The fields the record list shows until someone chooses others: the record's own values
    first (where reconciliation's URIs go), then the first of the rest, in the Schema's order."""
    candidates = [p for p in paths if p != RECORD and label_column([p]) is None]
    own = [
        p
        for p in candidates
        if (d := schema.property_definitions.get(p)) is not None and d.type != "relation"
    ]
    return (own + [p for p in candidates if p not in own])[:count]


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
