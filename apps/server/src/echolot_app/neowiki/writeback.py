"""Writing a run's values to NeoWiki by the workspace's mapping (docs/PLAN.md M7.5, M7.11).

For every result row, each row of the mapping gives a change to one field of the record: the
record's own or one of its parts'. A change is sorted first from the import alone (the preview):
- ``write``, ``replace``, ``add``, ``remove``: what it would do;
- ``same``: NeoWiki has the value already;
- ``different``: the field holds another value, which the mapping keeps;
- ``no_value``: the value came out empty and the mapping leaves the field alone;
- ``missing``: the record has no such Subject (no NeoWiki record, no such part);
- ``refused``: the value does not fit the property, or the Schema's rules refuse it.

The write reads each Subject again right before changing it: a value changed since the import is
a ``conflict`` and left alone, NeoWiki's dry run has the last word (``refused``), and what it
writes becomes ``written``, ``replaced``, ``added`` or ``removed``. One Statement per write, under
the account of the user who started it, with an edit summary naming the run and the mapping's
version. Approving the write-back approves the mapping: nothing else limits what it writes
(DECISIONS 2026-12-03).
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import uuid
from collections import Counter
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

import anyio
import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from echolot_app import tree
from echolot_app.db import File, FileKind, NeoWikiMapping, NeoWikiWriteback, Run, utcnow
from echolot_app.neowiki.check import RecordCheck
from echolot_app.neowiki.client import NeoWikiClient, NeoWikiError
from echolot_app.neowiki.links import LinkFinder
from echolot_app.neowiki.mapping import (
    MappingError,
    MappingRow,
    Target,
    check_names,
    check_rows,
    fill,
    get_mapping,
    statement_for,
    texts_of,
)
from echolot_app.neowiki.models import PropertyDefinition, Schema, Statement
from echolot_app.neowiki.records import HIDDEN, LABEL, RECORD, normal_path, raw
from echolot_app.neowiki.service import (
    NeoWikiOff,
    NoAccount,
    WriteBackError,
    get_account,
    signed_in,
)
from echolot_app.neowiki.shape import read_schemas
from echolot_app.runs.service import output_columns, records_reader, result_rows

if TYPE_CHECKING:  # the state builds the agent, whose tools use this module
    from echolot_app.state import AppState

log = structlog.get_logger(__name__)

# what a change would do, and what it did once written
PENDING = {
    "write": "written",
    "replace": "replaced",
    "add": "added",
    "remove": "removed",
    "create": "created",
}
# a link to a record the write-back creates, until it is made
NEW = "new:"
# a value judged from the import: a write-back reads again only what it would change
AT_IMPORT = "NeoWiki had this value when the records were imported"
# the order the counts are told in
OUTCOMES = [
    "write",
    "replace",
    "add",
    "remove",
    "create",
    "written",
    "replaced",
    "added",
    "removed",
    "created",
    "same",
    "different",
    "no_value",
    "missing",
    "not_found",
    "conflict",
    "refused",
    "failed",
]
EXAMPLES_PER_OUTCOME = 2
MAX_EXAMPLES = 8


@dataclass
class Change:
    """One field of one record: what the mapping would write there, or wrote."""

    row: int
    rule: int  # the mapping's row, from 0
    field: str
    title: str | None = None
    record_url: str | None = None
    page_id: int | None = None
    subject: str | None = None
    schema_name: str | None = None
    property: str | None = None
    before: list[str] = dataclasses.field(default_factory=list)
    after: list[str] = dataclasses.field(default_factory=list)
    outcome: str = "missing"
    reason: str = ""
    violations: list[str] = dataclasses.field(default_factory=list)
    diff_url: str | None = None
    # for the write: the value as imported, the Statement to write (none to remove), and the
    # records a link needs created first
    imported: Any = None
    statement: dict[str, Any] | None = None
    creates: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    # a part added, changed or removed (docs/PLAN.md M7.13), and the part's field this change
    # sets when it adds the part on the way to a value
    part: dict[str, Any] | None = None
    part_field: str | None = None

    def pending(self) -> bool:
        """Whether it would write (``property`` is a field here, so this is no property)."""
        return self.outcome in PENDING

    def shown(self) -> dict[str, Any]:
        """The change for the preview, the agent and the browser."""
        found = asdict(self)
        for internal in ("imported", "statement", "creates", "part", "part_field"):
            found.pop(internal)
        return found

    def report_line(self) -> dict[str, Any]:
        """One line of the report, flat, so that it reads as a table."""
        return {
            "row": self.row,
            "title": self.title,
            "field": self.field,
            "before": tree.SEPARATOR.join(self.before) or None,
            "after": tree.SEPARATOR.join(self.after) or None,
            "outcome": self.outcome,
            "reason": self.reason or None,
            "violations": ", ".join(self.violations) or None,
            "subject": self.subject,
            "property": self.property,
            "record_url": self.record_url,
            "diff_url": self.diff_url,
        }


class Planner:
    """The changes a mapping asks of each record, as of the import. Links need ``finder``: the
    records they point to are found in NeoWiki."""

    def __init__(
        self,
        rows: list[MappingRow],
        targets: list[Target],
        schemas: dict[str, Schema],
        finder: LinkFinder | None = None,
        *,
        preview: bool = False,
    ):
        self.rows = rows
        self.targets = targets
        self.schemas = schemas
        self.finder = finder
        self._checks: dict[str, RecordCheck] = {}
        # in a preview, the records a link would create, so that the next records asking for
        # one link to it, as they will when it is written
        self._planned: dict[tuple[str, str, str], str] | None = {} if preview else None

    async def plan(self, result: dict[str, Any]) -> list[Change]:
        record: dict[str, Any] = result.get("input") or {}
        output: dict[str, Any] = result.get("output") or {}
        origin = record.get(HIDDEN) or {}
        flat = tree.flatten(record)

        def lookup(name: str) -> Any:
            return output[name] if name in output else flat.get(normal_path(name))

        changes = []
        for i, (row, target) in enumerate(zip(self.rows, self.targets, strict=True)):
            change = Change(
                row=int(result["row"]),
                rule=i,
                field=row.field,
                title=origin.get("page_title") or record.get(LABEL),
                record_url=record.get(RECORD),
                page_id=origin.get("page_id"),
            )
            changes.append(change)
            if not origin.get("subject"):
                change.reason = "the record has no NeoWiki Subject"
            elif result.get("status") == "error":
                change.outcome, change.reason = "no_value", "the script failed on this record"
            elif target.kind == "part":
                await self._plan_part(change, record, row, target, lookup)
            elif target.kind == "link":
                await self._plan_link(change, record, row, target, lookup)
            else:
                self._plan(change, record, row, target, lookup)
        _merge_new_parts(changes)
        return changes

    def _plan(
        self,
        change: Change,
        record: dict[str, Any],
        row: MappingRow,
        target: Target,
        lookup: Any,
    ) -> None:
        node, why = holder(record, target)
        if node is None:
            node = _new_part(change, record, target, why)
            if node is None:
                return
        origin = node.get(HIDDEN) or {}
        change.subject, change.schema_name, change.property = (
            origin.get("subject"),
            target.schema,
            target.property,
        )
        change.imported = (origin.get("statements") or {}).get(target.property)
        kind = target.definition.type
        change.before = texts_of(change.imported, kind)
        try:
            after = fill(row.value, lookup)
            statement = statement_for(target.definition, after) if after else None
        except MappingError as exc:
            change.outcome, change.reason = "refused", str(exc)
            return
        if statement is None:
            if row.if_empty == "skip":
                change.outcome, change.reason = "no_value", f"no value for {row.value or 'it'}"
            elif change.before:
                change.outcome = "remove"
            else:
                change.outcome, change.reason = "same", "NeoWiki has no value there"
            self._check(change, target, None)
            return
        after = texts_of(statement.wire()["value"], kind)
        before = change.before
        if not before:
            change.outcome = "write"
        elif set(after) == set(before):
            change.outcome, change.reason = "same", AT_IMPORT
        elif row.if_set == "add":
            if set(after) <= set(before):
                change.outcome, change.reason = "same", AT_IMPORT
            elif not target.definition.is_multiple:
                change.outcome = "different"
                has = ", ".join(before)
                change.reason = f"{target.property} takes one value; NeoWiki has {has}"
            else:
                change.outcome = "add"
                after = [*before, *(a for a in after if a not in before)]
                statement = statement_for(target.definition, after)
        elif row.if_set == "replace":
            change.outcome = "replace"
        else:
            change.outcome, change.reason = "different", f"NeoWiki has {', '.join(before)}"
        change.after = after
        self._check(change, target, statement)
        _on_the_way(change, record, target)

    async def _plan_link(
        self,
        change: Change,
        record: dict[str, Any],
        row: MappingRow,
        target: Target,
        lookup: Any,
    ) -> None:
        """A link: the records its value names, found in NeoWiki (or to be created), against
        those the field links to."""
        node, why = holder(record, target)
        if node is None:
            node = _new_part(change, record, target, why)
            if node is None:
                return
        origin = node.get(HIDDEN) or {}
        change.subject, change.schema_name, change.property = (
            origin.get("subject"),
            target.schema,
            target.property,
        )
        change.imported = (origin.get("statements") or {}).get(target.property)
        relations = [r for r in change.imported or [] if isinstance(r, dict) and r.get("target")]
        before = [str(r["target"]) for r in relations]
        names = {
            (n.get(HIDDEN) or {}).get("subject"): n.get(LABEL)
            for n in node.get(target.property) or []
            if isinstance(n, dict)
        }
        change.before = [str(names.get(t) or t) for t in before]
        try:
            wanted = fill(row.value, lookup)
        except MappingError as exc:
            change.outcome, change.reason = "refused", str(exc)
            return
        if not wanted:
            if row.if_empty == "skip":
                change.outcome, change.reason = "no_value", f"no value for {row.value}"
            elif before:
                change.outcome = "remove"
            else:
                change.outcome, change.reason = "same", "NeoWiki links to no record there"
            self._check(change, target, None)
            return
        assert self.finder is not None and target.linked is not None
        found = await self._targets(change, row, target.linked, wanted, lookup)
        if found is None:
            return
        ids, labels = found
        if not before:
            change.outcome, final = "write", ids
        elif set(ids) == set(before):
            change.outcome, change.reason, change.after = "same", AT_IMPORT, change.before
            return
        elif row.if_set == "add":
            if set(ids) <= set(before):
                change.outcome, change.reason, change.after = "same", AT_IMPORT, change.before
                return
            if not target.definition.is_multiple:
                change.outcome = "different"
                change.reason = f"{target.property} links to one record: {', '.join(change.before)}"
                return
            change.outcome, final = "add", [*before, *(i for i in ids if i not in before)]
        elif row.if_set == "replace":
            change.outcome, final = "replace", ids
        else:
            change.outcome = "different"
            change.reason = f"NeoWiki links to {', '.join(change.before)}"
            return
        label_of = dict(zip(ids, labels, strict=True)) | dict(
            zip(before, change.before, strict=True)
        )
        change.after = [label_of.get(i, i) for i in final]
        kept = {str(r["target"]): r for r in relations}
        statement = Statement.of(
            "relation",
            [{"id": kept[i]["id"], "target": i} if i in kept else {"target": i} for i in final],
        )
        if change.creates:
            change.outcome = "create"
            change.reason = "creates " + ", ".join(
                f"{target.linked} '{c['label']}'" for c in change.creates
            )
        self._check(change, target, statement)
        _on_the_way(change, record, target)

    async def _plan_part(
        self,
        change: Change,
        record: dict[str, Any],
        row: MappingRow,
        target: Target,
        lookup: Any,
    ) -> None:
        """A part (an Identifier, a Name): the one the match fields pick, updated; none, a new
        one added; an empty value, the picked one removed."""
        node, why = holder(record, target)
        if node is None:
            change.reason = why
            return
        host = node.get(HIDDEN) or {}
        change.subject, change.schema_name, change.property = (
            host.get("subject"),
            target.schema,
            target.property,
        )
        change.imported = (host.get("statements") or {}).get(target.property)
        fields = dict(target.part_fields)
        try:
            values = {k: v for k, v in ((k, fill(t, lookup)) for k, t in row.fields.items()) if v}
        except MappingError as exc:
            change.outcome, change.reason = "refused", str(exc)
            return
        parts = [
            n
            for n in node.get(target.property) or []
            if isinstance(n, dict) and not (n.get(HIDDEN) or {}).get("link")
        ]
        matched = [
            p
            for p in parts
            if all(_part_texts(p, m, fields[m]) == values.get(m, []) for m in row.match)
        ]
        others = [k for k in row.fields if k not in row.match]
        change.after = [f"{k}: {tree.SEPARATOR.join(v)}" for k, v in values.items()]
        if not any(values.get(k) for k in others or row.fields):
            if row.if_empty == "skip":
                change.outcome, change.reason = "no_value", "no value for the part"
            elif not matched:
                change.outcome, change.reason = "same", f"the record has no such {target.property}"
            elif len(matched) > 1:
                change.outcome = "refused"
                change.reason = f"{len(matched)} {target.property} parts match"
            else:
                change.before = _part_summary(matched[0], fields)
                change.after = []
                change.outcome = "remove"
                change.part = {
                    "action": "remove",
                    "host": change.subject,
                    "relation": target.property,
                    "subject": (matched[0].get(HIDDEN) or {}).get("subject"),
                }
            return
        if row.if_set == "add" and not row.match:
            matched = [
                p
                for p in parts
                if all(_part_texts(p, k, fields[k]) == v for k, v in values.items())
            ]
            if matched:
                change.outcome, change.reason = "same", AT_IMPORT
                return
        if len(matched) > 1:
            change.outcome = "refused"
            change.reason = f"{len(matched)} {target.property} parts match: say which in match"
            return
        statements = await self._part_statements(change, values, fields)
        if statements is None:
            return
        assert target.part is not None
        if not matched or (row.if_set == "add" and not row.match):
            change.outcome = "add"
            change.part = {
                "action": "add",
                "host": change.subject,
                "relation": target.property,
                "schema": target.part,
                "statements": {k: s.wire() for k, s in statements.items()},
            }
            self._check_part(change, target.part, statements, new=True)
            return
        part = matched[0]
        origin = part.get(HIDDEN) or {}
        change.before = _part_summary(part, fields)
        changed = {
            k: s for k, s in statements.items() if _part_texts(part, k, fields[k]) != values[k]
        }
        if not changed:
            change.outcome, change.reason = "same", AT_IMPORT
            return
        if row.if_set == "keep":
            change.outcome = "different"
            change.reason = f"the {target.property} has {'; '.join(change.before)}"
            return
        change.outcome = "replace"
        change.part = {
            "action": "update",
            "subject": origin.get("subject"),
            "schema": target.part,
            "statements": {k: s.wire() for k, s in changed.items()},
            "imported": {k: (origin.get("statements") or {}).get(k) for k in changed},
        }
        self._check_part(change, target.part, changed, new=False)

    async def _part_statements(
        self, change: Change, values: dict[str, list[str]], fields: dict[str, PropertyDefinition]
    ) -> dict[str, Statement] | None:
        """A part's Statements: its values, and its links to the records their names name."""
        statements: dict[str, Statement] = {}
        for name, texts in values.items():
            definition = fields[name]
            if definition.type != "relation":
                try:
                    statements[name] = statement_for(definition, texts)
                except MappingError as exc:
                    change.outcome, change.reason = "refused", f"{name}: {exc}"
                    return None
                continue
            assert self.finder is not None
            linked = definition.target_schemas[0]
            targets = []
            for text in texts:
                found = await self.finder.find(linked, LABEL, text)
                if len(found) != 1:
                    change.outcome = "not_found" if not found else "refused"
                    change.reason = (
                        f"no {linked} record named {text}"
                        if not found
                        else f"{len(found)} {linked} records named {text}"
                    )
                    return None
                targets.append({"target": found[0]})
            statements[name] = Statement.of("relation", targets)
        return statements

    def _check_part(
        self, change: Change, schema_name: str, statements: dict[str, Statement], *, new: bool
    ) -> None:
        """The part Schema's rules: a new part answers for all its fields, a changed one for the
        fields it changes."""
        schema = self.schemas.get(schema_name)
        if schema is None:
            return
        check = self._checks.get(schema_name) or RecordCheck(schema)
        self._checks[schema_name] = check
        found = [v for v in check(statements) if new or v.property_name in statements]
        if found:
            change.outcome = "refused"
            change.violations = sorted({v.code for v in found})
            change.reason = "the Schema's rules: " + ", ".join(
                f"{v.property_name} {v.code}" for v in found
            )
            change.part = None

    async def _targets(
        self, change: Change, row: MappingRow, linked: str, wanted: list[str], lookup: Any
    ) -> tuple[list[str], list[str]] | None:
        """The IDs and names of the records the values name; a record not found is one to
        create, when the row says so."""
        assert self.finder is not None
        ids: list[str] = []
        labels: list[str] = []
        for value in wanted:
            found = await self.finder.find(linked, row.find_by, value)
            if len(found) > 1:
                change.outcome = "refused"
                change.reason = f"{len(found)} {linked} records with {row.find_by} {value}"
                return None
            if found:
                ids.append(found[0])
                labels.append(self.finder.label(found[0]) or value)
                continue
            if row.if_none == "skip":
                change.outcome = "not_found"
                change.reason = f"no {linked} record with {row.find_by} {value}"
                return None
            planned = (linked, row.find_by, value)
            if self._planned is not None and planned in self._planned:
                ids.append(NEW + value)
                labels.append(self._planned[planned])
                continue
            try:
                made = self._new_record(row, linked, value, lookup)
            except MappingError as exc:
                change.outcome, change.reason = "refused", str(exc)
                return None
            change.creates.append(made)
            if self._planned is not None:
                self._planned[planned] = made["label"]
            ids.append(NEW + value)
            labels.append(made["label"])
        return ids, labels

    def _new_record(self, row: MappingRow, linked: str, value: str, lookup: Any) -> dict[str, Any]:
        """What a link's missing record is created with: its name and its values."""
        schema = self.schemas[linked]
        named = fill(row.create.get(LABEL, ""), lookup) if LABEL in row.create else []
        label = named[0] if named else value
        statements: dict[str, Any] = {}
        for name, template in row.create.items():
            if name == LABEL:
                continue
            texts = fill(template, lookup)
            if texts:
                definition = schema.property_definitions[name]
                statements[name] = statement_for(definition, texts).wire()
        if row.find_by != LABEL and row.find_by not in statements:
            definition = schema.property_definitions[row.find_by]
            statements[row.find_by] = statement_for(definition, [value]).wire()
        return {
            "schema": linked,
            "find_by": row.find_by,
            "value": value,
            "label": label,
            "statements": statements,
        }

    def _check(self, change: Change, target: Target, statement: Statement | None) -> None:
        """The Schema's rules for a change that would write: any violation on the field,
        warnings included, refuses it."""
        if not change.pending():
            return
        schema = self.schemas.get(target.schema)
        if schema is None:
            return
        check = self._checks.get(target.schema) or RecordCheck(schema)
        self._checks[target.schema] = check
        statements = {} if statement is None else {target.property: statement}
        found = [v for v in check(statements) if v.property_name == target.property]
        if found:
            change.outcome = "refused"
            change.violations = sorted({v.code for v in found})
            change.reason = "the Schema's rules: " + ", ".join(change.violations)
            return
        change.statement = statement.wire() if statement is not None else None


def holder(record: dict[str, Any], target: Target) -> tuple[dict[str, Any] | None, str]:
    """The Subject of the record that holds the field: the record itself, or the one part on the
    way at each step."""
    node = record
    for step in target.steps:
        parts = [
            n
            for n in node.get(step.property) or []
            if isinstance(n, dict) and not (n.get(HIDDEN) or {}).get("link")
        ]
        if not parts:
            return None, f"the record has no {step.property}"
        if len(parts) > 1:
            return None, f"the record has {len(parts)} parts in {step.property}"
        node = parts[0]
    if not (node.get(HIDDEN) or {}).get("subject"):
        return None, "the record's NeoWiki Subject is not known"
    return node, ""


def _new_part(
    change: Change, record: dict[str, Any], target: Target, why: str
) -> dict[str, Any] | None:
    """For a value whose part the record lacks, the part as it would be added: empty, on the
    record (or the part above it) that would hold it. Only the last part on the way is added."""
    if not target.steps:
        change.reason = why
        return None
    above = dataclasses.replace(target, steps=target.steps[:-1])
    host, _ = holder(record, above)
    step = target.steps[-1]
    if host is None or any(
        isinstance(n, dict) and not (n.get(HIDDEN) or {}).get("link")
        for n in host.get(step.property) or []
    ):
        change.reason = why
        return None
    change.part_field = target.property
    change.part = {
        "action": "add",
        "host": (host.get(HIDDEN) or {}).get("subject"),
        "relation": step.property,
        "schema": step.schema,
        "imported": ((host.get(HIDDEN) or {}).get("statements") or {}).get(step.property),
        "members": [change.rule],
    }
    return {HIDDEN: {"subject": None, "statements": {}}}


def _on_the_way(change: Change, record: dict[str, Any], target: Target) -> None:
    """A value written into a part the record lacks adds that part: the change is about the part
    then, marked on the field that holds it."""
    if change.part is None or change.part.get("action") != "add" or not change.part_field:
        return
    if not change.pending():
        change.part = None
        change.part_field = None
        return
    step = target.steps[-1]
    change.outcome = "add"
    change.reason = f"adds a {step.property} to the record" + (
        f"; {change.reason}" if change.reason else ""
    )
    change.subject = change.part["host"]
    change.property = step.property
    change.imported = change.part.pop("imported")


def _merge_new_parts(changes: list[Change]) -> None:
    """Values for one part the record lacks go into one new part: the first of them adds it,
    with the others' values."""
    leaders: dict[tuple[Any, Any], Change] = {}
    for change in changes:
        part = change.part
        if part is None or part.get("action") != "add" or not change.part_field:
            continue
        key = (part["host"], part["relation"])
        leader = leaders.setdefault(key, change)
        if leader is not change:
            leader.part["members"].append(change.rule)  # type: ignore[index]
            change.part = {"merged_into": leader.rule}


def _part_texts(part: dict[str, Any], name: str, definition: PropertyDefinition) -> list[str]:
    """A part's field as text: its values, or the names of the records it links to."""
    if definition.type == "relation":
        return [
            str(n.get(LABEL))
            for n in part.get(name) or []
            if isinstance(n, dict) and n.get(LABEL) is not None
        ]
    raw_value = ((part.get(HIDDEN) or {}).get("statements") or {}).get(name)
    return texts_of(raw_value, definition.type)


def _part_summary(part: dict[str, Any], fields: dict[str, PropertyDefinition]) -> list[str]:
    return [
        f"{name}: {tree.SEPARATOR.join(texts)}"
        for name, definition in fields.items()
        if (texts := _part_texts(part, name, definition))
    ]


# -- preview and write ----------------------------------------------------------------------------


@dataclass
class Plan:
    run: Run
    input_file: File
    mapping: NeoWikiMapping
    rows: list[MappingRow]
    results: list[dict[str, Any]]


async def preview(
    state: AppState,
    db: AsyncSession,
    workspace_id: uuid.UUID,
    run_id: uuid.UUID,
    version: int | None = None,
    user_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """What a write-back by this version of the mapping (the latest without one) would do, as
    of the import. Only links ask NeoWiki anything, with the user's account: which records
    their values name. The write checks every change again."""
    plan = await _plan(state, db, workspace_id, run_id, version)
    origin = plan.input_file.meta["neowiki"]
    schemas = _imported_schemas(origin)
    targets = _targets(plan, schemas)
    if any(_asks_neowiki(t) for t in targets):
        async with signed_in(state, db, user_id) as client:
            planner = Planner(plan.rows, targets, schemas, LinkFinder(client), preview=True)
            by_record = [await planner.plan(r) for r in plan.results]
    else:
        planner = Planner(plan.rows, targets, schemas)
        by_record = [await planner.plan(r) for r in plan.results]
    records = {r["row"]: r["input"] for r in plan.results}
    changes = [c for found in by_record for c in found]
    return {
        "wiki": origin.get("wiki"),
        "schema_name": plan.mapping.schema_name,
        "mapping_version": plan.mapping.version,
        "rows": [r.stored() for r in plan.rows],
        "records": len(by_record),
        "changes": len(changes),
        "counts": counted(changes),
        "rules": [
            {"field": row.field, "counts": counted([c for c in changes if c.rule == i])}
            for i, row in enumerate(plan.rows)
        ],
        "examples": [
            {
                "row": found[0].row,
                "title": found[0].title,
                "record_url": found[0].record_url,
                "changes": [c.shown() for c in found],
                "record": _shown_record(records.get(found[0].row) or {}),
            }
            for found in _examples(by_record)
        ],
    }


async def start_writeback(
    state: AppState,
    db: AsyncSession,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    run_id: uuid.UUID,
    version: int | None = None,
) -> NeoWikiWriteback:
    """Checks what can be checked at once, then writes in the background."""
    plan = await _plan(state, db, workspace_id, run_id, version)
    _targets(plan, _imported_schemas(plan.input_file.meta["neowiki"]))
    if not state.settings.neowiki_url:
        raise NeoWikiOff()
    if await get_account(db, user_id) is None:
        raise NoAccount()
    running = await db.execute(
        select(NeoWikiWriteback.id).where(
            NeoWikiWriteback.run_id == plan.run.id, NeoWikiWriteback.status == "running"
        )
    )
    if running.first() is not None:
        raise WriteBackError("A write-back of this run is still going on")
    writeback = NeoWikiWriteback(
        workspace_id=workspace_id,
        run_id=plan.run.id,
        user_id=user_id,
        mapping={
            "version": plan.mapping.version,
            "schema_name": plan.mapping.schema_name,
            "rows": [r.stored() for r in plan.rows],
        },
    )
    db.add(writeback)
    await db.commit()  # the background task reads it from its own session
    task = asyncio.create_task(run_writeback(state, writeback.id))
    state.tasks.add(task)
    task.add_done_callback(state.tasks.discard)
    return writeback


async def run_writeback(state: AppState, writeback_id: uuid.UUID) -> None:
    async with state.db.session_factory() as db:
        writeback = await db.get(NeoWikiWriteback, writeback_id)
        if writeback is None:
            return
        try:
            await _write(state, db, writeback)
            writeback.status = "done"
        except (NeoWikiOff, NoAccount, NeoWikiError, WriteBackError, MappingError) as exc:
            writeback.status, writeback.error = "failed", str(exc)
        except Exception as exc:  # the job must end in a state the browser can show
            log.exception("neowiki.writeback_crashed", writeback_id=str(writeback_id))
            writeback.status, writeback.error = "failed", f"Unexpected error ({type(exc).__name__})"
        writeback.finished_at = utcnow()
        await db.commit()
        log.info(
            "neowiki.writeback_ended",
            id=str(writeback_id),
            status=writeback.status,
            counts=writeback.counts,
        )


async def mark_interrupted(state: AppState) -> None:
    """Write-backs the app was running when it stopped: they end as failed (running one again
    writes only what is still missing)."""
    async with state.db.session_factory() as db:
        await db.execute(
            update(NeoWikiWriteback)
            .where(NeoWikiWriteback.status == "running")
            .values(status="failed", error="Interrupted: the app restarted", finished_at=utcnow())
        )
        await db.commit()


async def _write(state: AppState, db: AsyncSession, writeback: NeoWikiWriteback) -> None:
    from echolot_app.routers.files import store_upload  # the routers import this module

    snapshot = writeback.mapping
    plan = await _plan(state, db, writeback.workspace_id, writeback.run_id, snapshot["version"])
    rows = [MappingRow.model_validate(r) for r in snapshot["rows"]]
    comment = f"ECHOLOT workbench: mapping v{snapshot['version']}, run {str(plan.run.id)[:8]}"
    changes: list[Change] = []
    async with signed_in(state, db, writeback.user_id) as client:
        # the Schemas as they are now: NeoWiki's rules for what is written today
        schemas = await read_schemas(client, snapshot["schema_name"])
        finder = LinkFinder(client)
        targets = check_rows(rows, snapshot["schema_name"], schemas)
        planner = Planner(rows, targets, schemas, finder)
        writeback.total = len(plan.results)
        await db.commit()
        for done, result in enumerate(plan.results, start=1):
            found = await planner.plan(result)
            await _write_record(client, finder, found, comment, state.neowiki_pace_s)
            changes += found
            writeback.done = done
            writeback.counts = counted(changes)
            if done % 10 == 0:
                await db.commit()
    lines = "".join(json.dumps(c.report_line(), ensure_ascii=False) + "\n" for c in changes)
    name = f"neowiki-write-back-{str(plan.run.id)[:8]}-{utcnow():%Y-%m-%d-%H%M}.jsonl"
    report = await store_upload(
        db,
        state.storage,
        writeback.workspace_id,
        name,
        _chunks(lines.encode()),
        "application/x-ndjson",
        kind=FileKind.EXPORT,
    )
    report.meta = {**report.meta, "neowiki_writeback": str(writeback.id)}
    writeback.report_file_id = report.id


async def _write_record(
    client: NeoWikiClient,
    finder: LinkFinder,
    changes: list[Change],
    comment: str,
    pace_s: float,
) -> None:
    """The record's pending changes, Subject by Subject: read again, compared with the import,
    dry-run by NeoWiki with all of the Subject's new values, then written one Statement at a
    time."""
    by_subject: dict[str, list[Change]] = {}
    for change in changes:
        if change.pending() and change.subject and change.part is None:
            by_subject.setdefault(change.subject, []).append(change)
    for subject_id, pending in by_subject.items():
        try:
            current = await client.subject(subject_id)
        except NeoWikiError as exc:
            for change in pending:
                change.outcome, change.reason = "failed", str(exc)
            continue
        ready: list[Change] = []
        for change in pending:
            assert change.property is not None
            live = raw(current.statements.get(change.property))
            if live == change.imported:
                ready.append(change)
                continue
            kind = current.statements[change.property].property_type if live else ""
            if _now_so(change, live, kind):
                change.outcome, change.reason = "same", "NeoWiki has this value"
            else:
                change.outcome, change.reason = "conflict", "changed in NeoWiki since the import"
        if not ready:
            continue
        for change in list(ready):
            try:
                await _create_records(finder, change, comment)
            except NeoWikiError as exc:
                change.outcome, change.reason = "failed", f"creating the linked record: {exc}"
                ready.remove(change)
        if not ready:
            continue
        statements = dict(current.statements)
        for change in ready:
            assert change.property is not None
            if change.statement is None:
                statements.pop(change.property, None)
            else:
                statements[change.property] = Statement.model_validate(change.statement)
        try:
            violations = await client.validate(subject_id, statements)
        except NeoWikiError as exc:
            for change in ready:
                change.outcome, change.reason = "failed", str(exc)
            continue
        for change in ready:
            await _write_change(client, change, violations, comment)
            await asyncio.sleep(pace_s)
    # parts last: adding one writes its record whole, as NeoWiki has it after the values above
    for change in changes:
        if change.pending() and change.part and "action" in change.part:
            try:
                await _write_part(client, finder, change, changes, comment)
            except NeoWikiError as exc:
                for member in _members(change, changes):
                    member.outcome, member.reason = "failed", str(exc)
            await asyncio.sleep(pace_s)


def _members(change: Change, changes: list[Change]) -> list[Change]:
    """The changes a part's addition writes: its own, and those merged into it."""
    rules = (change.part or {}).get("members") or [change.rule]
    return [c for c in changes if c.rule in rules]


async def _write_part(
    client: NeoWikiClient,
    finder: LinkFinder,
    change: Change,
    changes: list[Change],
    comment: str,
) -> None:
    """A part added (written with its record in one revision, as NeoWiki wants a part written),
    changed, or removed (NeoWiki removes a part nothing links to)."""
    op = change.part
    assert op is not None
    members = _members(change, changes)

    def done(outcome: str, reason: str | None = None, violations: list[str] | None = None) -> None:
        """Every member's outcome; written, the reason it gave stays ("adds a Birth")."""
        for member in members:
            member.outcome = outcome
            if reason is not None:
                member.reason = reason
            member.violations = violations or []

    if op["action"] == "update":
        current = await client.subject(op["subject"])
        new = {k: Statement.model_validate(v) for k, v in op["statements"].items()}
        if any(raw(current.statements.get(k)) != v for k, v in op["imported"].items()):
            if all(_same(current.statements.get(k), s) for k, s in new.items()):
                done("same", "NeoWiki has this value")
            else:
                done("conflict", "changed in NeoWiki since the import")
            return
        found = [
            v
            for v in await client.validate(op["subject"], {**current.statements, **new})
            if v.property_name in new
        ]
        if found:
            codes = sorted({v.code for v in found})
            done("refused", "NeoWiki's dry run: " + ", ".join(codes), codes)
            return
        for name, statement in new.items():
            await client.set_statement(op["subject"], name, statement, comment=comment)
        done("replaced")
        await _diff(client, members)
        return
    host = await client.subject(op["host"])
    live = raw(host.statements.get(op["relation"]))
    if live != change.imported:
        # a write-back from the same import may have done it already
        if op["action"] == "remove" and not any(
            r.get("target") == op["subject"] for r in live or []
        ):
            done("same", "NeoWiki no longer has this part")
        elif op["action"] == "add" and await _has_part(client, op, _wanted_part(op, members)):
            done("same", "NeoWiki has this part")
        else:
            done("conflict", "changed in NeoWiki since the import")
        return
    if op["action"] == "remove":
        remaining = [r for r in live or [] if r.get("target") != op["subject"]]
        statements = dict(host.statements)
        statements.pop(op["relation"], None)
        if remaining:
            statements[op["relation"]] = Statement.of("relation", remaining)
        found = [
            v
            for v in await client.validate(op["host"], statements)
            if v.property_name == op["relation"]
        ]
        if found:
            codes = sorted({v.code for v in found})
            done("refused", "NeoWiki's dry run: " + ", ".join(codes), codes)
            return
        if remaining:
            relation = Statement.of("relation", remaining)
            await client.set_statement(op["host"], op["relation"], relation, comment=comment)
        else:
            await client.remove_statement(op["host"], op["relation"], comment=comment)
        done("removed")
        await _diff(client, members)
        return
    # a new part: its values, and those of the values that wait for it
    part = {k: Statement.model_validate(v) for k, v in (op.get("statements") or {}).items()}
    for member in members:
        if member.part_field:
            await _create_records(finder, member, comment)
            if member.statement is not None:
                part[member.part_field] = Statement.model_validate(member.statement)
    found = await client.validate_new(op["schema"], part)
    if found:
        codes = sorted({v.code for v in found})
        reason = ", ".join(f"{v.property_name} {v.code}" for v in found)
        done("refused", f"NeoWiki's dry run: {reason}", codes)
        return
    [new_id] = await client.mint_ids(1)
    statements = dict(host.statements)
    statements[op["relation"]] = Statement.of("relation", [*(live or []), {"target": new_id}])
    dependent = {
        "id": new_id,
        "schema": op["schema"],
        "statements": {k: s.wire() for k, s in part.items()},
    }
    await client.replace_subject(op["host"], host.label, statements, [dependent], comment=comment)
    done("added")
    await _diff(client, members)


def _wanted_part(op: dict[str, Any], members: list[Change]) -> dict[str, Statement] | None:
    """The new part's Statements as planned; none when it links to a record still to create."""
    part = {k: Statement.model_validate(v) for k, v in (op.get("statements") or {}).items()}
    for member in members:
        if member.part_field and member.statement is not None:
            if member.creates:
                return None
            part[member.part_field] = Statement.model_validate(member.statement)
    return part


async def _has_part(
    client: NeoWikiClient, op: dict[str, Any], part: dict[str, Statement] | None
) -> bool:
    """Whether the record has, now, a part of the Schema with these values."""
    if part is None:
        return False
    found = await client.subject_with_relations(op["host"])
    host = found.get(op["host"])
    statement = host.statements.get(op["relation"]) if host else None
    parts = [found.get(r.target) for r in (statement.relations() if statement else [])]
    return any(
        existing is not None
        and existing.schema_name == op["schema"]
        and all(_same(existing.statements.get(k), s) for k, s in part.items())
        for existing in parts
    )


def _same(live: Statement | None, wanted: Statement) -> bool:
    """Whether a Statement holds what another would: the same values, or links to the same
    records."""
    if live is None:
        return not wanted.wire()["value"]
    if wanted.property_type == "relation":
        return {r.target for r in live.relations()} == {r.target for r in wanted.relations()}
    kind = wanted.property_type
    return set(texts_of(live.wire()["value"], kind)) == set(texts_of(wanted.wire()["value"], kind))


async def _diff(client: NeoWikiClient, changes: list[Change]) -> None:
    page_id = next((c.page_id for c in changes if c.page_id is not None), None)
    if page_id is not None:
        url = f"{client.url}/index.php?diff={await client.page_revision(page_id)}"
        for change in changes:
            change.diff_url = url


def _now_so(change: Change, live: Any, kind: str) -> bool:
    """Whether NeoWiki has, now, what the change would write: the same values, or links to the
    same records."""
    if change.statement is None:
        return not live
    wanted = change.statement["value"]
    if change.statement.get("propertyType") == "relation":
        now = {r.get("target") for r in live or [] if isinstance(r, dict)}
        return now == {r.get("target") for r in wanted if isinstance(r, dict)}
    return set(texts_of(live, kind)) == set(change.after)


async def _create_records(finder: LinkFinder, change: Change, comment: str) -> None:
    """The records a link points to that do not exist yet, made once each; the link's Statement
    then points at them."""
    made: dict[str, str] = {}
    for new in change.creates:
        statements = {k: Statement.model_validate(v) for k, v in new["statements"].items()}
        made[NEW + new["value"]] = await finder.create(
            new["schema"], new["find_by"], new["value"], new["label"], statements, comment=comment
        )
    if made and change.statement is not None:
        change.statement = {
            **change.statement,
            "value": [
                {**r, "target": made.get(r["target"], r["target"])}
                for r in change.statement["value"]
            ],
        }


async def _write_change(
    client: NeoWikiClient, change: Change, violations: list[Any], comment: str
) -> None:
    assert change.subject is not None and change.property is not None
    found = [v for v in violations if v.property_name == change.property]
    if found:
        change.outcome = "refused"
        change.violations = sorted({v.code for v in found})
        change.reason = "NeoWiki's dry run: " + ", ".join(change.violations)
        return
    try:
        if change.statement is None:
            await client.remove_statement(change.subject, change.property, comment=comment)
        else:
            statement = Statement.model_validate(change.statement)
            await client.set_statement(change.subject, change.property, statement, comment=comment)
        change.outcome, change.reason = PENDING[change.outcome], ""
        if change.page_id is not None:
            revision = await client.page_revision(change.page_id)
            change.diff_url = f"{client.url}/index.php?diff={revision}"
    except NeoWikiError as exc:
        change.outcome, change.reason = "failed", str(exc)


# -- helpers --------------------------------------------------------------------------------------


async def _plan(
    state: AppState,
    db: AsyncSession,
    workspace_id: uuid.UUID,
    run_id: uuid.UUID,
    version: int | None,
) -> Plan:
    run = await db.get(Run, run_id)
    if run is None or run.workspace_id != workspace_id:
        raise WriteBackError("No such run")
    input_file = await db.get(File, run.input_file_id)
    origin = input_file.meta.get("neowiki") if input_file is not None else None
    if input_file is None or not origin:
        raise WriteBackError("This run's input did not come from NeoWiki")
    if origin.get("records") != "tree":
        raise WriteBackError(
            "This file was imported before records were trees: import the records again"
        )
    result = await db.get(File, run.result_file_id) if run.result_file_id else None
    if result is None:
        raise WriteBackError("The run has no results yet")
    mapping = await get_mapping(db, workspace_id, version)
    if mapping is None:
        raise WriteBackError(
            "No mapping yet: say in the Mapping where the run's values go"
            if version is None
            else f"The mapping has no version {version}"
        )
    if mapping.schema_name != origin.get("schema"):
        raise WriteBackError(
            f"Mapping version {mapping.version} is for {mapping.schema_name}; "
            f"this run's records are {origin.get('schema')}"
        )
    rows = [MappingRow.model_validate(r) for r in mapping.rows]
    try:
        check_names(rows, output_columns(result), list(input_file.meta.get("paths") or []))
    except MappingError as exc:
        raise WriteBackError(str(exc)) from exc

    def load() -> list[dict[str, Any]]:
        total = records_reader(state.storage, result).record_count
        return result_rows(state.storage, input_file, result, 0, max(total, 1))[1]

    return Plan(run, input_file, mapping, rows, await anyio.to_thread.run_sync(load))


def _imported_schemas(origin: dict[str, Any]) -> dict[str, Schema]:
    return {
        name: Schema.model_validate(found) for name, found in (origin.get("schemas") or {}).items()
    }


def _targets(plan: Plan, schemas: dict[str, Schema]) -> list[Target]:
    try:
        return check_rows(plan.rows, plan.mapping.schema_name, schemas)
    except MappingError as exc:
        raise WriteBackError(f"Mapping version {plan.mapping.version}: {exc}") from exc


def _asks_neowiki(target: Target) -> bool:
    """Whether a row looks records up: a link, or a part with a field that links to one."""
    return target.kind == "link" or any(d.type == "relation" for _, d in target.part_fields)


def counted(changes: list[Change]) -> dict[str, int]:
    """The changes per outcome, in the order they are told in."""
    found = Counter(c.outcome for c in changes)
    return {k: found[k] for k in [*OUTCOMES, *sorted(set(found) - set(OUTCOMES))] if found[k]}


def _examples(by_record: list[list[Change]]) -> list[list[Change]]:
    """A few records for each outcome, those with something to write first."""
    picked: list[list[Change]] = []
    for outcome in OUTCOMES:
        found = [r for r in by_record if any(c.outcome == outcome for c in r) and r not in picked]
        picked += found[:EXAMPLES_PER_OUTCOME]
    return picked[:MAX_EXAMPLES]


def _shown_record(record: dict[str, Any]) -> dict[str, Any]:
    """The record for the browser to mark the changes on: its tree, each Subject with its ID but
    without its Statements as read."""

    def strip(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: _origin_only(v) if k == HIDDEN else strip(v) for k, v in value.items()}
        if isinstance(value, list):
            return [strip(v) for v in value]
        return value

    return strip(record)


def _origin_only(origin: Any) -> Any:
    if not isinstance(origin, dict):
        return origin
    return {k: v for k, v in origin.items() if k != "statements"}


async def _chunks(body: bytes) -> AsyncIterator[bytes]:
    yield body
