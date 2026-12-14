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
        self._made = itertools.count(1)

    # -- building a wiki ------------------------------------------------------------------------

    def add_schema(self, name: str, schema: dict[str, Any]) -> None:
        # a copy: a test that changes its wiki's Schema leaves the module's own alone
        self.schemas[name] = copy.deepcopy(schema)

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

    def extend(self, subject_id: str, statements: dict[str, Any], *parts: dict[str, Any]) -> None:
        """More statements for a Subject, and more Subjects on its page (its parts)."""
        found = self.find(subject_id)
        assert found is not None, subject_id
        page_id, subject = found
        for statement in statements.values():
            self._name_relations(statement)
        subject["statements"] |= copy.deepcopy(statements)
        for part in parts:
            stored = copy.deepcopy(part)
            for statement in stored.setdefault("statements", {}).values():
                self._name_relations(statement)
            self.pages[page_id]["subjects"][stored["id"]] = stored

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
        if request.method == "POST" and parts == ["subjects"]:
            return self._create(request)
        if request.method == "GET" and parts == ["subject-labels"]:
            return self._labels(params)
        if request.method == "GET" and parts[0] == "subject" and len(parts) == 2:
            expand = set((params.get("expand") or "").split("|"))
            if params.get("latest") and "relations" in expand:
                message = (
                    "The latest parameter cannot be combined with revisionId or with "
                    "expand=relations."
                )
                return httpx.Response(400, json={"message": message})
            return self._get_subject(
                parts[1], page_fields="page" in expand, relations="relations" in expand
            )
        if request.method == "GET" and parts[0] == "page" and parts[2:] == ["subjects"]:
            return self._page_subjects(int(parts[1]))
        if request.method == "POST" and parts == ["subject-ids"]:
            count = int(_body(request).get("count", 1))
            return httpx.Response(200, json={"subjectIds": [self._mint() for _ in range(count)]})
        if request.method == "POST" and parts == ["subject", "validate"]:
            body = _body(request)
            proposed = {"schema": body.get("schema"), "statements": body.get("statements", {})}
            return httpx.Response(200, json={"violations": self.violations(proposed)})
        if request.method == "PUT" and parts[0] == "subject" and len(parts) == 2:
            return self._replace(request, parts[1])
        if request.method == "POST" and parts[0] == "subject" and parts[2:] == ["validate"]:
            body = _body(request)
            found = self.find(parts[1])
            if found is None:
                return httpx.Response(404, json={"message": f"No Subject {parts[1]}"})
            proposed = {**found[1], "statements": body.get("statements", {})}
            return httpx.Response(200, json={"violations": self.violations(proposed)})
        if request.method == "PUT" and parts[0] == "subject" and len(parts) == 4:
            return self._set_statement(request, parts[1], parts[3])
        if request.method == "DELETE" and parts[0] == "subject" and parts[2:3] == ["statements"]:
            return self._remove_statement(request, parts[1], parts[3])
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

    def _get_subject(
        self, subject_id: str, *, page_fields: bool, relations: bool = False
    ) -> httpx.Response:
        if not _SUBJECT_ID.match(subject_id):
            return httpx.Response(400, json={"message": f"Invalid Subject ID: {subject_id}"})
        found = self.find(subject_id)
        if found is None:
            return httpx.Response(200, json={"requestedId": subject_id, "subjects": {}})
        placed = {subject_id: found[0]}
        if relations:
            self._place_referenced([subject_id], placed)
        views = {
            sid: self._view(page_id, sid, page_fields=page_fields)
            for sid, page_id in placed.items()
        }
        return httpx.Response(200, json={"requestedId": subject_id, "subjects": views})

    def _place_referenced(self, subject_ids: list[str], placed: dict[str, int]) -> None:
        """As 0.1.1's ``expand=relations``: the Subjects these point to, and for those that are
        dependent (parts), what they point to in turn."""
        targets: list[str] = []
        for sid in subject_ids:
            subject = self.pages[placed[sid]]["subjects"][sid]
            for statement in subject["statements"].values():
                if statement.get("propertyType") != "relation":
                    continue
                for relation in statement.get("value", []):
                    target = relation["target"]
                    if target not in placed and target not in targets:
                        targets.append(target)
        dependent: list[str] = []
        for target in targets:
            found = self.find(target)
            if found is None:
                continue
            placed[target] = found[0]
            if "host" in found[1]:
                dependent.append(target)
        if dependent:
            self._place_referenced(dependent, placed)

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
        if statement.get("value") in ([], None):
            subject["statements"].pop(prop, None)
        else:
            subject["statements"][prop] = statement
        self._drop_unreached(page_id)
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

    def _labels(self, params: httpx.QueryParams) -> httpx.Response:
        """Records by the start of their name, as 0.1.1's ``subject-labels``: never parts."""
        search = (params.get("search") or "").casefold()
        schemas = set((params.get("schema") or "").split("|")) - {""}
        found = [
            {"id": s["id"], "label": s.get("label"), "pageTitle": page["title"]}
            for page in self.pages.values()
            for s in page["subjects"].values()
            if "host" not in s
            and s.get("label")
            and s["label"].casefold().startswith(search)
            and (not schemas or s["schema"] in schemas)
        ]
        return httpx.Response(200, json=found[: int(params.get("limit", 50))])

    def _create(self, request: httpx.Request) -> httpx.Response:
        """A record on a page of its own, titled by its label, as 0.1.1's ``POST subjects``."""
        if not self._signed_in(request) or request.headers.get("X-CSRF-TOKEN") != self.csrf:
            return httpx.Response(403, json={"message": "This endpoint requires a CSRF token"})
        body = _body(request)
        label = body.get("label") or ""
        if any(page["title"] == label for page in self.pages.values()):
            return httpx.Response(
                409, json={"message": f"The page {label} exists", "pageTitle": label}
            )
        # NeoWiki's IDs leave out 0, I, O and l
        subject_id = self._mint()
        main = {
            "id": subject_id,
            "label": label,
            "schema": body["schema"],
            "statements": body.get("statements") or {},
        }
        page_id = self.add_page(label, main)
        self.writes.append(
            {
                "subject": subject_id,
                "property": None,
                "statement": None,
                "created": {"schema": body["schema"], "label": label},
                "comment": body.get("comment"),
            }
        )
        return httpx.Response(
            201,
            json={
                "status": "created",
                "subjectId": subject_id,
                "pageId": page_id,
                "pageTitle": label,
                "violations": self.violations(main),
            },
        )

    def _mint(self) -> str:
        # NeoWiki's IDs leave out 0, I, O and l
        return "sMade" + str(next(self._made)).rjust(10, "Z")

    def _replace(self, request: httpx.Request, subject_id: str) -> httpx.Response:
        """A Subject's label and Statements replaced, new parts written with it, as 0.1.1's
        ``PUT subject/{id}``; parts nothing points to any more are removed."""
        if not self._signed_in(request) or request.headers.get("X-CSRF-TOKEN") != self.csrf:
            return httpx.Response(403, json={"message": "This endpoint requires a CSRF token"})
        found = self.find(subject_id)
        if found is None:
            return httpx.Response(404, json={"message": f"No Subject {subject_id}"})
        page_id, subject = found
        body = _body(request)
        subject["statements"] = copy.deepcopy(body.get("statements") or {})
        if body.get("label"):
            subject["label"] = body["label"]
        else:
            subject.pop("label", None)
        for statement in subject["statements"].values():
            self._name_relations(statement)
        for dependent in body.get("dependentSubjects") or []:
            stored = {
                "id": dependent["id"],
                "schema": dependent["schema"],
                "host": subject_id,
                "statements": copy.deepcopy(dependent.get("statements") or {}),
            }
            for statement in stored["statements"].values():
                self._name_relations(statement)
            self.pages[page_id]["subjects"][stored["id"]] = stored
        self._drop_unreached(page_id)
        self.pages[page_id]["revision"] = next(self._revisions)
        self.writes.append(
            {
                "subject": subject_id,
                "property": None,
                "statement": None,
                "replaced": {
                    "statements": body.get("statements"),
                    "dependentSubjects": body.get("dependentSubjects"),
                },
                "comment": body.get("comment"),
            }
        )
        return httpx.Response(
            200,
            json={
                "status": "updated",
                "subjectId": subject_id,
                "violations": self.violations(subject),
                "subject": self._view(page_id, subject_id, page_fields=True),
            },
        )

    def _drop_unreached(self, page_id: int) -> None:
        """As NeoWiki: a part nothing on its page points to is removed."""
        subjects = self.pages[page_id]["subjects"]
        while True:
            targeted = {
                r["target"]
                for s in subjects.values()
                for st in s["statements"].values()
                if st.get("propertyType") == "relation"
                for r in st.get("value", [])
            }
            gone = [sid for sid, s in subjects.items() if "host" in s and sid not in targeted]
            if not gone:
                return
            for sid in gone:
                del subjects[sid]

    def _remove_statement(
        self, request: httpx.Request, subject_id: str, prop: str
    ) -> httpx.Response:
        if not self._signed_in(request) or request.headers.get("X-CSRF-TOKEN") != self.csrf:
            return httpx.Response(403, json={"message": "This endpoint requires a CSRF token"})
        found = self.find(subject_id)
        if found is None:
            return httpx.Response(404, json={"message": f"No Subject {subject_id}"})
        page_id, subject = found
        subject["statements"].pop(prop, None)
        self._drop_unreached(page_id)
        self.pages[page_id]["revision"] = next(self._revisions)
        self.writes.append(
            {
                "subject": subject_id,
                "property": prop,
                "statement": None,
                "comment": _body(request).get("comment"),
            }
        )
        return httpx.Response(
            200,
            json={
                "status": "updated",
                "subjectId": subject_id,
                "violations": self.violations(subject),
                "subject": self._view(page_id, subject_id, page_fields=True),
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


# -- the same wiki with links to records on other pages ------------------------------------------

GENDER = "sGenderManAbc12"
SPAIN = "sSpainCountry12"
DONOSTI = "sDonostiCity123"
BAROJA_BIRTH = "sBarojaBirthAb1"


def _url(qid: str) -> dict[str, Any]:
    return {"propertyType": "url", "value": [f"http://www.wikidata.org/entity/{qid}"]}


def _link(*targets: str) -> dict[str, Any]:
    return {"propertyType": "relation", "value": [{"target": t} for t in targets]}


def linked_wiki(*, enforce: bool = False) -> FakeNeoWiki:
    """``person_wiki`` with links to records on other pages, the way ECHOLOT's Schemas have them.
    - Both Persons' Gender is the Gender Types record "male".
    - Baroja's Birth, a part of his record, has San Sebastián as its Location of Birth.
    - San Sebastián is a Place located in Spain, another Place."""
    wiki = person_wiki(enforce=enforce)
    wiki.schemas["Person"]["propertyDefinitions"] |= {
        "Gender": {"type": "relation", "targetSchemas": ["Gender Types"]},
        "Birth": {"type": "relation", "targetSchemas": ["Birth"]},
    }
    wiki.add_schema("Gender Types", {"propertyDefinitions": {"URL": {"type": "url"}}})
    wiki.add_schema(
        "Birth",
        {
            "subjectsAreDependent": True,
            "propertyDefinitions": {
                "Location of Birth": {"type": "relation", "targetSchemas": ["Place"]}
            },
        },
    )
    wiki.add_schema(
        "Place",
        {
            "propertyDefinitions": {
                "Equivalent": {"type": "url"},
                "Located in": {"type": "relation", "targetSchemas": ["Place"]},
            }
        },
    )
    wiki.add_page(
        "male",
        {
            "id": GENDER,
            "label": "male",
            "schema": "Gender Types",
            "statements": {"URL": _url("Q6581097")},
        },
    )
    wiki.add_page(
        "Spain",
        {
            "id": SPAIN,
            "label": "Spain",
            "schema": "Place",
            "statements": {"Equivalent": _url("Q29")},
        },
    )
    wiki.add_page(
        "San Sebastián",
        {
            "id": DONOSTI,
            "label": "San Sebastián",
            "schema": "Place",
            "statements": {"Equivalent": _url("Q10313"), "Located in": _link(SPAIN)},
        },
    )
    wiki.extend(
        BAROJA,
        {"Gender": _link(GENDER), "Birth": _link(BAROJA_BIRTH)},
        {
            "id": BAROJA_BIRTH,
            "schema": "Birth",
            "host": BAROJA,
            "statements": {"Location of Birth": _link(DONOSTI)},
        },
    )
    wiki.extend(UNAMUNO, {"Gender": _link(GENDER)})
    return wiki
