"""The per-record check (docs/PLAN.md M7.3): a pydantic model built from a NeoWiki Schema, which
answers with NeoWiki's own codes and severities (its validation codes, documented with NeoWiki).

It follows NeoWiki's rules for the values of each property type, so that an import can say what
its records lack and a write-back can refuse a value early, without a request per record. It
does not know what only the wiki knows (whether a relation's target exists and has the right
Schema, dependent Subjects): NeoWiki's dry run stays the authority before every write.
"""

from __future__ import annotations

import calendar
import re
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, create_model
from pydantic_core import PydanticCustomError

from echolot_app.neowiki.models import (
    STRING_LIST_TYPES,
    Constraint,
    PropertyDefinition,
    Schema,
    Severity,
    Statement,
    Violation,
)

# NeoWiki's web address: http://, https:// or no scheme; a dotted domain name, an IPv4 address,
# an IPv6 address in brackets or localhost; an optional port; any path, query and fragment
# without spaces, control characters, <, >, " or \.
_URL = re.compile(
    r"^(?:https?://)?"
    r"(?:localhost|\[[0-9A-Fa-f:.]+\]|(?:\d{1,3}\.){3}\d{1,3}"
    r"|(?:[^\W_](?:[\w-]*[^\W_])?\.)+[^\W\d_][\w-]*)"
    r"(?::\d{1,5})?"
    r"(?:[/?#][^\s<>\"\\\x00-\x1f\x7f]*)?$"
)
_DATE = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$")


class RecordCheck:
    """The check for one Schema, built once and used for many records."""

    def __init__(self, schema: Schema) -> None:
        self.schema = schema
        self.model = record_model(schema)

    def __call__(self, statements: dict[str, Statement]) -> list[Violation]:
        """What NeoWiki would find wrong with a Subject that has these Statements, as far as
        the values go."""
        known = self.schema.property_definitions
        try:
            self.model.model_validate({k: s for k, s in statements.items() if k in known})
        except ValidationError as exc:
            found: list[Violation] = []
            for error in exc.errors():
                found += (error.get("ctx") or {}).get("violations", [])
            return found
        return []


def check(schema: Schema, statements: dict[str, Statement]) -> list[Violation]:
    return RecordCheck(schema)(statements)


def record_model(schema: Schema, name: str = "NeoWikiRecord") -> type[BaseModel]:
    """A pydantic model with one optional field per property of ``schema`` (under the property's
    name), each checking a Statement the way NeoWiki does."""
    fields: dict[str, Any] = {}
    for i, (prop, definition) in enumerate(schema.property_definitions.items()):
        rule = AfterValidator(_rule(prop, definition))
        # validate_default: a property that is missing must be checked too (``required``)
        fields[f"p{i}"] = (
            Annotated[Statement | None, rule],
            Field(default=None, alias=prop, validate_default=True),
        )
    return create_model(
        name, __config__=ConfigDict(extra="ignore", populate_by_name=False), **fields
    )


def describe(schema: Schema) -> list[dict[str, Any]]:
    """A Schema's properties in short, for the agent and the browser."""
    out = []
    for prop, d in schema.property_definitions.items():
        entry: dict[str, Any] = {"name": prop, "type": d.type}
        if d.is_required:
            entry["required"] = True
        if d.is_multiple:
            entry["multiple"] = True
        if d.target_schemas:
            entry["targets"] = d.target_schemas
        if d.options:
            entry["options"] = [o.id for o in d.options]
        if d.description:
            entry["description"] = d.description[:200]
        out.append(entry)
    return out


def _rule(prop: str, definition: PropertyDefinition) -> Any:
    # the field is always run, so that a missing required property is reported too
    def check_statement(statement: Statement | None) -> Statement | None:
        found = _violations(prop, definition, statement)
        if found:
            raise PydanticCustomError(
                "neowiki",
                "{count} NeoWiki violation(s)",
                {"count": len(found), "violations": found},
            )
        return statement

    return check_statement


def _violations(prop: str, d: PropertyDefinition, statement: Statement | None) -> list[Violation]:
    def v(
        code: str, severity: Severity, args: list[Any] | None = None, index: int | None = None
    ) -> Violation:
        return Violation(
            propertyName=prop, code=code, args=args or [], severity=severity, valuePartIndex=index
        )

    if statement is not None and statement.property_type != d.type:
        # the type the value was written with no longer matches: the only report for it
        return [v("type-mismatch", "error", [statement.property_type, d.type])]
    parts = _parts(statement)
    if not parts:
        return [v("required", _severity(d.required))] if d.is_required else []

    found: list[Violation] = []
    if d.type == "url":
        found += [
            v("invalid-url", "error", index=i) for i, p in enumerate(parts) if not _URL.match(p)
        ]
    if d.type == "date":
        found += [v("invalid-date", "error", index=i) for i, p in enumerate(parts) if not _date(p)]
    if d.type in ("text", "monolingualText"):
        texts = [p if isinstance(p, str) else str(getattr(p, "text", "")) for p in parts]
        for i, text in enumerate(texts):
            length = len(text.strip())
            if not length:
                continue
            if d.min_length is not None and length < int(d.min_length.value):
                found.append(v("min-length", _severity(d.min_length), [d.min_length.value], i))
            if d.max_length is not None and length > int(d.max_length.value):
                found.append(v("max-length", _severity(d.max_length), [d.max_length.value], i))
    unique = d.unique_items is not None and bool(d.unique_items.value)
    if d.type in ("text", "url") and unique and len(set(parts)) != len(parts):
        found.append(v("unique", _severity(d.unique_items)))
    if d.type == "number" and isinstance(statement, Statement):
        number = statement.value
        if d.minimum is not None and number < d.minimum.value:
            found.append(v("min-value", _severity(d.minimum), [d.minimum.value]))
        if d.maximum is not None and number > d.maximum.value:
            found.append(v("max-value", _severity(d.maximum), [d.maximum.value]))
    if d.type == "select" and d.options:
        ids = {o.id for o in d.options}
        found += [
            v("invalid-option", "warning", [p], i) for i, p in enumerate(parts) if p not in ids
        ]
    single = d.multiple is not None and not d.multiple.value
    if d.type in ("select", "relation", "monolingualText") and single and len(parts) > 1:
        found.append(v("single-value-only", _severity(d.multiple)))
    return found


def _parts(statement: Statement | None) -> list[Any]:
    """A Statement's usable parts; none means the property has no value (``required``)."""
    if statement is None:
        return []
    value = statement.value
    if statement.property_type == "relation":
        return [r.target for r in value]
    if statement.property_type in ("number", "boolean"):
        return [] if value is None else [value]
    if isinstance(value, list):
        if statement.property_type in STRING_LIST_TYPES:
            return [p for p in value if isinstance(p, str) and p.strip()]
        return list(value)
    return [value]


def _date(part: str) -> bool:
    match = _DATE.match(part)
    if match is None:
        return False
    year, month, day = match.groups()
    if month is None:
        return True
    if not 1 <= int(month) <= 12:
        return False
    return day is None or 1 <= int(day) <= calendar.monthrange(int(year), int(month))[1]


def _severity(constraint: Constraint | None) -> Severity:
    return constraint.severity if constraint is not None else "warning"
