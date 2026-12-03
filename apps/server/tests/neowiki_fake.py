"""A NeoWiki 0.1.1 in memory, behind ``httpx.MockTransport``.

It answers the routes the workbench uses the way 0.1.1 does (checked against a real one on
2026-12-03): writes are stored even when they have error-severity violations unless ``enforce``
is set (``$wgNeoWikiEnforceValidation``, off by default in 0.1.1), an unknown Schema is
``200 {"schema": null}``, answers carry no revision (MediaWiki's action API has it), and a write
needs a signed-in session and its CSRF token.
"""

from __future__ import annotations

import copy
import itertools
import json
import re
import secrets
from typing import Any
from urllib.parse import parse_qs, unquote

import httpx

from echolot_app.neowiki.client import NeoWikiClient

BASE = "https://wiki.example.org/w"
USER = "Tester@workbench"  # a bot password's user name
ACCOUNT = "Tester"  # what the wiki reports after signing in
PASSWORD = "bot-password-for-tests"
_REST = "/w/rest.php/neowiki/v0"
_SUBJECT_ID = re.compile(r"^s[1-9A-HJ-NP-Za-km-z]{14}$")
_URL = re.compile(r"^https?://\S+$")


class FakeNeoWiki:
    def __init__(self, *, enforce: bool = False) -> None:
        self.schemas: dict[str, dict[str, Any]] = {}
        self.pages: dict[int, dict[str, Any]] = {}
        self.requests: list[httpx.Request] = []
        self.writes: list[dict[str, Any]] = []
        self.enforce = enforce
        self.rate_limited = 0  # answer 429 to this many REST requests first
        self.csrf = "fake-csrf-token+\\"
        self._session: str | None = None
        self._page_ids = itertools.count(100)
        self._revisions = itertools.count(1000)
        self._relation_ids = itertools.count(1)

    # -- building a wiki ------------------------------------------------------------------------

    def add_schema(self, name: str, schema: dict[str, Any]) -> None:
        self.schemas[name] = schema

    def add_page(self, title: str, main: dict[str, Any], *others: dict[str, Any]) -> int:
        """A page with a main Subject and others. A Subject with ``"host"`` is dependent on the
        Subject with that ID (on the same page)."""
        page_id = next(self._page_ids)
        subjects = {}
        for subject in (main, *others):
            stored = copy.deepcopy(subject)
            stored.setdefault("statements", {})
            for statement in stored["statements"].values():
                self._name_relations(statement)
            subjects[stored["id"]] = stored
        self.pages[page_id] = {
            "title": title,
            "revision": next(self._revisions),
            "main": main["id"],
            "subjects": subjects,
            "edited": f"2026-12-03T10:{len(self.pages):02d}:00Z",
        }
        return page_id

    def find(self, subject_id: str) -> tuple[int, dict[str, Any]] | None:
        for page_id, page in self.pages.items():
            if subject_id in page["subjects"]:
                return page_id, page["subjects"][subject_id]
        return None

    def client(self, **kwargs: Any) -> NeoWikiClient:
        http = httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
        return NeoWikiClient(BASE, http=http, retry_wait_s=0, **kwargs)

    # -- transport ------------------------------------------------------------------------------

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/w/api.php":
            return self._action(request)
        if path.startswith(_REST):
            if self.rate_limited:
                self.rate_limited -= 1
                return httpx.Response(429, json={"message": "Too many requests"})
            return self._rest(request, path.removeprefix(_REST))
        return httpx.Response(404, text="no such path")

    def _signed_in(self, request: httpx.Request) -> bool:
        return (
            self._session is not None
            and f"fakewiki_session={self._session}" in request.headers.get("cookie", "")
        )

    def _action(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        else:
            form = dict(request.url.params)
        if form.get("action") == "login":
            if form.get("lgname") == USER and form.get("lgpassword") == PASSWORD:
                self._session = secrets.token_hex(8)
                return httpx.Response(
                    200,
                    json={"login": {"result": "Success", "lguserid": 7, "lgusername": ACCOUNT}},
                    headers={"Set-Cookie": f"fakewiki_session={self._session}; Path=/"},
                )
            return httpx.Response(
                200,
                json={
                    "login": {
                        "result": "Failed",
                        "reason": "Incorrect username or password entered. Please try again.",
                    }
                },
            )
        if form.get("meta") == "tokens":
            if form.get("type") == "login":
                return httpx.Response(200, json={"query": {"tokens": {"logintoken": "lt+\\"}}})
            token = self.csrf if self._signed_in(request) else "+\\"
            return httpx.Response(200, json={"query": {"tokens": {"csrftoken": token}}})
        if form.get("meta") == "siteinfo":
            general = {"server": "https://wiki.example.org", "articlepath": "/wiki/$1"}
            return httpx.Response(200, json={"query": {"general": general}})
        if form.get("prop") == "revisions":
            page_id = int(form["pageids"])
            page = self.pages.get(page_id)
            if page is None:
                return httpx.Response(
                    200, json={"query": {"pages": [{"pageid": page_id, "missing": True}]}}
                )
            entry = {
                "pageid": page_id,
                "title": page["title"],
                "revisions": [{"revid": page["revision"]}],
            }
            return httpx.Response(200, json={"query": {"pages": [entry]}})
        return httpx.Response(200, json={"error": {"code": "badvalue", "info": "not in the fake"}})

    def _rest(self, request: httpx.Request, path: str) -> httpx.Response:
        params = request.url.params
        parts = [unquote(p) for p in path.strip("/").split("/")]
        if request.method == "GET" and parts == ["schemas"]:
            names = sorted(self.schemas)
            start, limit = int(params.get("cursor", 0)), int(params.get("limit", 10))
            chunk = names[start : start + limit]
            more = start + limit < len(names)
            return httpx.Response(
                200,
                json={
                    "schemas": [{"name": n} for n in chunk],
                    "nextCursor": str(start + limit) if more else None,
                },
            )
        if request.method == "GET" and parts[0] == "schema" and len(parts) == 2:
            return httpx.Response(200, json={"schema": copy.deepcopy(self.schemas.get(parts[1]))})
        if request.method == "GET" and parts == ["subjects"]:
            return self._list(params)
        if request.method == "GET" and parts[0] == "subject" and len(parts) == 2:
            return self._get_subject(parts[1], expand=params.get("expand") == "page")
        if request.method == "GET" and parts[0] == "page" and parts[2:] == ["subjects"]:
            return self._page_subjects(int(parts[1]))
        if request.method == "POST" and parts[0] == "subject" and parts[2:] == ["validate"]:
            body = _body(request)
            found = self.find(parts[1])
            if found is None:
                return httpx.Response(404, json={"message": f"No Subject {parts[1]}"})
            proposed = {**found[1], "statements": body.get("statements", {})}
            return httpx.Response(200, json={"violations": self.violations(proposed)})
        if request.method == "PUT" and parts[0] == "subject" and len(parts) == 4:
            return self._set_statement(request, parts[1], parts[3])
        return httpx.Response(404, json={"message": f"no route {request.method} {path}"})

    def _list(self, params: httpx.QueryParams) -> httpx.Response:
        schema = params.get("schema")
        mains = [
            (page_id, page, page["subjects"][page["main"]])
            for page_id, page in sorted(self.pages.items(), reverse=True)
            if page["subjects"][page["main"]]["schema"] == schema
        ]
        start, limit = int(params.get("cursor", 0)), int(params.get("limit", 10))
        chunk = mains[start : start + limit]
        more = start + limit < len(mains)
        return httpx.Response(
            200,
            json={
                "subjects": [
                    {
                        "id": s["id"],
                        "displayName": s.get("label") or s["schema"],
                        "displayNameIsGenerated": not s.get("label"),
                        "schema": s["schema"],
                        "pageId": page_id,
                        "pageTitle": page["title"],
                        "lastEdited": page["edited"],
                    }
                    for page_id, page, s in chunk
                ],
                "nextCursor": str(start + limit) if more else None,
            },
        )

    def _get_subject(self, subject_id: str, *, expand: bool) -> httpx.Response:
        if not _SUBJECT_ID.match(subject_id):
            return httpx.Response(400, json={"message": f"Invalid Subject ID: {subject_id}"})
        found = self.find(subject_id)
        if found is None:
            return httpx.Response(200, json={"requestedId": subject_id, "subjects": {}})
        page_id, _subject = found
        view = self._view(page_id, subject_id, page_fields=expand)
        return httpx.Response(200, json={"requestedId": subject_id, "subjects": {subject_id: view}})

    def _page_subjects(self, page_id: int) -> httpx.Response:
        page = self.pages.get(page_id)
        if page is None:
            return httpx.Response(404, json={"message": f"No page {page_id}"})
        views = {sid: self._view(page_id, sid, page_fields=True) for sid in page["subjects"]}
        return httpx.Response(
            200, json={"pageId": page_id, "mainSubjectId": page["main"], "subjects": views}
        )

    def _view(self, page_id: int, subject_id: str, *, page_fields: bool) -> dict[str, Any]:
        page = self.pages[page_id]
        subject = page["subjects"][subject_id]
        view: dict[str, Any] = {
            "id": subject_id,
            "label": subject.get("label"),
            "displayName": subject.get("label") or subject["schema"],
            "displayNameIsGenerated": not subject.get("label"),
            "schema": subject["schema"],
        }
        if "host" in subject:
            host = page["subjects"][subject["host"]]
            view["hostSubject"] = {
                "id": host["id"],
                "displayName": host.get("label"),
                "displayNameIsGenerated": False,
                "schema": host["schema"],
            }
        if page_fields:
            view |= {"pageId": page_id, "pageTitle": page["title"], "pageNamespaceId": 0}
        view["statements"] = copy.deepcopy(subject["statements"])
        return view

    def _set_statement(self, request: httpx.Request, subject_id: str, prop: str) -> httpx.Response:
        if not self._signed_in(request) or request.headers.get("X-CSRF-TOKEN") != self.csrf:
            return httpx.Response(403, json={"message": "This endpoint requires a CSRF token"})
        found = self.find(subject_id)
        if found is None:
            return httpx.Response(404, json={"message": f"No Subject {subject_id}"})
        page_id, subject = found
        body = _body(request)
        statement = body.get("statement")
        if not isinstance(statement, dict) or not isinstance(
            statement.get("value"), list | int | float | bool
        ):
            return httpx.Response(400, json={"message": "The statement is not a Statement object"})
        prior = self.violations(subject)
        proposed = copy.deepcopy(subject)
        proposed["statements"][prop] = copy.deepcopy(statement)
        violations = self.violations(proposed)
        new_errors = [v for v in violations if v["severity"] == "error" and v not in prior]
        if self.enforce and new_errors:
            return httpx.Response(
                422,
                json={
                    "status": "invalid",
                    "message": "The edit has violations",
                    "violations": violations,
                },
            )
        self._name_relations(statement)
        subject["statements"][prop] = statement
        self.pages[page_id]["revision"] = next(self._revisions)
        self.writes.append(
            {
                "subject": subject_id,
                "property": prop,
                "statement": statement,
                "comment": body.get("comment"),
            }
        )
        return httpx.Response(
            200,
            json={
                "status": "updated",
                "subjectId": subject_id,
                "violations": violations,
                "subject": self._view(page_id, subject_id, page_fields=True),
                "schema": self.schemas.get(subject["schema"]),
            },
        )

    # -- checks, as NeoWiki answers them ---------------------------------------------------------

    def violations(self, subject: dict[str, Any]) -> list[dict[str, Any]]:
        schema = self.schemas.get(subject["schema"])
        if schema is None:
            return [
                {
                    "propertyName": None,
                    "code": "schema-not-found",
                    "args": [],
                    "severity": "warning",
                }
            ]
        found: list[dict[str, Any]] = []
        statements = subject.get("statements", {})
        for name, definition in schema.get("propertyDefinitions", {}).items():
            statement = statements.get(name)
            required, severity = _constraint(definition.get("required"))
            if required and (statement is None or statement.get("value") in (None, [], "")):
                found.append(
                    {"propertyName": name, "code": "required", "args": [], "severity": severity}
                )
                continue
            if statement is None:
                continue
            if statement.get("propertyType") != definition["type"]:
                found.append(
                    {"propertyName": name, "code": "type-mismatch", "args": [], "severity": "error"}
                )
                continue
            if definition["type"] == "url":
                for i, value in enumerate(statement.get("value", [])):
                    if not _URL.match(value):
                        found.append(
                            {
                                "propertyName": name,
                                "code": "invalid-url",
                                "args": [],
                                "severity": "error",
                                "valuePartIndex": i,
                            }
                        )
        return found

    def _name_relations(self, statement: dict[str, Any]) -> None:
        if statement.get("propertyType") == "relation":
            for relation in statement.get("value", []):
                relation.setdefault("id", f"r{next(self._relation_ids):014d}")


def _body(request: httpx.Request) -> dict[str, Any]:
    return json.loads(request.content or b"{}")


def _constraint(value: Any) -> tuple[Any, str]:
    if isinstance(value, dict) and "value" in value:
        return value["value"], value.get("severity", "warning")
    return value, "warning"


# -- a small wiki in ECHOLOT's shape ------------------------------------------------------------

PERSON = {
    "description": "An individual human person.",
    "propertyDefinitions": {
        "Name": {
            "type": "relation",
            "required": False,
            "targetSchemas": ["Name"],
            "multiple": True,
        },
        "Equivalent": {"type": "url", "required": True, "multiple": False, "uniqueItems": False},
        "Statement": {
            "type": "relation",
            "required": False,
            "targetSchemas": ["Statement"],
            "multiple": True,
        },
    },
}
NAME = {
    "subjectsAreDependent": True,
    "propertyDefinitions": {"Name": {"type": "text", "required": True, "minLength": 1}},
}
STATEMENT = {
    "subjectsAreDependent": True,
    "propertyDefinitions": {"Statement": {"type": "text", "required": True}},
}

BAROJA = "sBarojaPerson12"
BAROJA_NAME = "sBarojaNameAbc1"
BAROJA_NOTE = "sBarojaNoteAbc1"
UNAMUNO = "sUnamunoPerson1"


def person_wiki(*, enforce: bool = False) -> FakeNeoWiki:
    """Person, Name and Statement as ECHOLOT defines them, and two Persons: Pío Baroja with a
    Name and a Statement and no Equivalent, Miguel de Unamuno with an Equivalent."""
    wiki = FakeNeoWiki(enforce=enforce)
    wiki.add_schema("Person", PERSON)
    wiki.add_schema("Name", NAME)
    wiki.add_schema("Statement", STATEMENT)
    wiki.add_page(
        "Pío Baroja",
        {
            "id": BAROJA,
            "label": "Pío Baroja",
            "schema": "Person",
            "statements": {
                "Name": {"propertyType": "relation", "value": [{"target": BAROJA_NAME}]},
                "Statement": {"propertyType": "relation", "value": [{"target": BAROJA_NOTE}]},
            },
        },
        {
            "id": BAROJA_NAME,
            "schema": "Name",
            "host": BAROJA,
            "statements": {"Name": {"propertyType": "text", "value": ["Pío Baroja"]}},
        },
        {
            "id": BAROJA_NOTE,
            "schema": "Statement",
            "host": BAROJA,
            "statements": {"Statement": {"propertyType": "text", "value": ["Spanish novelist."]}},
        },
    )
    wiki.add_page(
        "Miguel de Unamuno",
        {
            "id": UNAMUNO,
            "label": "Miguel de Unamuno",
            "schema": "Person",
            "statements": {
                "Equivalent": {
                    "propertyType": "url",
                    "value": ["http://www.wikidata.org/entity/Q185085"],
                }
            },
        },
    )
    return wiki
