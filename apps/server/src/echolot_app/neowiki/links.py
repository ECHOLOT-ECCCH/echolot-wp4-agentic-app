"""Finding the records a mapping's links point to (docs/PLAN.md M7.12), and making those it
creates.

NeoWiki 0.1.1 finds records by name (``subject-labels``, per Schema), not by a value. A link found
by one of the linked record's fields (``Equivalent``) reads that Schema's records once per
write-back: one request each. A record the write-back creates is created once, however many
records link to it, and is found by the rows after it.
"""

from __future__ import annotations

from echolot_app.neowiki.client import NeoWikiClient
from echolot_app.neowiki.mapping import texts_of
from echolot_app.neowiki.models import Statement
from echolot_app.neowiki.records import LABEL


class LinkFinder:
    def __init__(self, client: NeoWikiClient) -> None:
        self.client = client
        self.labels: dict[str, str] = {}
        self._by_name: dict[tuple[str, str], list[str]] = {}
        self._by_field: dict[tuple[str, str], dict[str, list[str]]] = {}
        self._created: dict[tuple[str, str, str], str] = {}

    async def find(self, schema: str, find_by: str, value: str) -> list[str]:
        """The IDs of the records of ``schema`` whose name, or field ``find_by``, is ``value``."""
        created = self._created.get((schema, find_by, value))
        if created is not None:
            return [created]
        if find_by == LABEL:
            return await self._named(schema, value)
        index = await self._index(schema, find_by)
        return index.get(value, [])

    def label(self, subject_id: str) -> str | None:
        return self.labels.get(subject_id)

    async def create(
        self,
        schema: str,
        find_by: str,
        value: str,
        label: str,
        statements: dict[str, Statement],
        *,
        comment: str,
    ) -> str:
        """The record a link points to, created on a page of its own, once."""
        key = (schema, find_by, value)
        if key not in self._created:
            made = await self.client.create_record(schema, label, statements, comment=comment)
            self._created[key] = made.subject_id
            self.labels[made.subject_id] = label
        return self._created[key]

    async def _named(self, schema: str, name: str) -> list[str]:
        key = (schema, name.casefold())
        if key not in self._by_name:
            found = await self.client.find_labels(name, schema)
            same = [f for f in found if (f.label or "").casefold() == name.casefold()]
            for f in same:
                self.labels[f.id] = f.label or name
            self._by_name[key] = [f.id for f in same]
        return self._by_name[key]

    async def _index(self, schema: str, field: str) -> dict[str, list[str]]:
        key = (schema, field)
        if key not in self._by_field:
            index: dict[str, list[str]] = {}
            async for summary in self.client.subjects(schema):
                subject = await self.client.subject(summary.id)
                self.labels[subject.id] = subject.label or summary.display_name or subject.id
                statement = subject.statements.get(field)
                if statement is None:
                    continue
                for text in texts_of(statement.wire()["value"], statement.property_type):
                    index.setdefault(text, []).append(subject.id)
            self._by_field[key] = index
        return self._by_field[key]
