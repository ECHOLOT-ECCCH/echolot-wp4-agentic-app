"""NeoWiki Subjects as the workbench's records (docs/PLAN.md M7.4).

One record per main Subject: its label, each Statement as plain values (one value when the
property takes one, a list when it takes several), and a relation to a Subject on the same page
(a dependent Name or Statement, say) as that Subject's own values, so a script sees a Person's
names and descriptions. A relation to a Subject elsewhere stays its ID. ``_neowiki`` keeps where
the record came from and the Subject's own values as they were read, which the write-back
compares with NeoWiki's before changing anything.
"""

from __future__ import annotations

from typing import Any

from echolot_app.neowiki.models import PageSubjects, Schema, Statement, Subject, SubjectSummary

# how deep relations to Subjects on the same page are followed
MAX_DEPTH = 2


def import_record(
    main: Subject, page: PageSubjects, schemas: dict[str, Schema], summary: SubjectSummary
) -> dict[str, Any]:
    record: dict[str, Any] = {"label": main.label}
    record |= flatten(main, page, schemas)
    record["_neowiki"] = {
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


def flatten(
    subject: Subject, page: PageSubjects, schemas: dict[str, Schema], depth: int = 0
) -> dict[str, Any]:
    schema = schemas.get(subject.schema_name)
    out: dict[str, Any] = {}
    for name, statement in subject.statements.items():
        definition = schema.property_definitions.get(name) if schema else None
        multiple = definition.is_multiple if definition else True
        if statement.property_type == "relation":
            items: list[Any] = []
            for relation in statement.relations():
                target = page.subjects.get(relation.target)
                if target is not None and target.id != subject.id and depth < MAX_DEPTH:
                    items.append(flatten(target, page, schemas, depth + 1))
                else:
                    items.append({"id": relation.target})
            out[name] = items if multiple or len(items) != 1 else items[0]
        elif isinstance(statement.value, list):
            parts = [p if isinstance(p, str) else p.model_dump() for p in statement.value]
            out[name] = parts if multiple else (parts[0] if parts else None)
        else:
            out[name] = statement.value
    return out


def raw(statement: Statement | None) -> Any:
    """A Statement's value as NeoWiki sends it, for comparing two readings."""
    if statement is None:
        return None
    return statement.wire()["value"]
