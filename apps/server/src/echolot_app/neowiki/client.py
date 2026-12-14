"""An async client for NeoWiki's REST API v0 and the bits of MediaWiki's action API it needs.

One client per job (an import, a write-back): it signs in with the user's bot password and keeps
that session's cookies and CSRF token. Reads work without signing in where the wiki allows them.
Every answer goes through the models in ``neowiki.models``; a NeoWiki that answers in another
shape raises ``NeoWikiError`` with what it said. The password is never logged or kept.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ValidationError

from echolot_app.neowiki.models import (
    CreatedSubject,
    PageSubjects,
    Schema,
    Statement,
    Subject,
    SubjectLabel,
    SubjectList,
    SubjectSummary,
    Violation,
    WriteResult,
)

USER_AGENT = "ECHOLOT-workbench (+https://github.com/ECHOLOT-ECCCH/echolot-wp4-agentic-app)"
REST = "/rest.php/neowiki/v0"
# MediaWiki's answer for a session without an edit token
_ANONYMOUS_TOKEN = "+\\"


class NeoWikiError(Exception):
    """NeoWiki refused, failed or answered unexpectedly; the message is for the user."""


class NeoWikiUnreachable(NeoWikiError):
    pass


class NeoWikiAuthError(NeoWikiError):
    pass


class NeoWikiNotFound(NeoWikiError):
    pass


class NeoWikiClient:
    def __init__(
        self,
        url: str,
        *,
        http: httpx.AsyncClient | None = None,
        retries: int = 6,
        retry_wait_s: float = 10.0,
    ) -> None:
        """``url`` is the folder of the wiki's ``api.php`` and ``rest.php``, such as
        ``https://wiki.example.org/w``."""
        self.url = url.rstrip("/")
        self._http = http or httpx.AsyncClient(timeout=30)
        self._http.headers["User-Agent"] = USER_AGENT
        self._retries = retries
        self._retry_wait_s = retry_wait_s
        self._csrf: str | None = None
        self._article_path: str | None = None
        self.user: str | None = None

    async def aclose(self) -> None:
        await self._http.aclose()

    # -- signing in ---------------------------------------------------------------------------

    async def login(self, username: str, password: str) -> str:
        """Signs in with a bot password (``Name@bot``) and gets the session's edit token.
        Returns the account name the wiki reports."""
        tokens = await self._action({"action": "query", "meta": "tokens", "type": "login"})
        login_token = _dig(tokens, "query", "tokens", "logintoken")
        answer = await self._action(
            {"action": "login", "lgname": username, "lgpassword": password, "lgtoken": login_token},
            post=True,
        )
        result = answer.get("login", {}) if isinstance(answer, dict) else {}
        if result.get("result") != "Success":
            reason = result.get("reason") or result.get("result") or "no reason given"
            raise NeoWikiAuthError(f"NeoWiki refused the sign-in: {_text(reason)}")
        csrf = _dig(
            await self._action({"action": "query", "meta": "tokens"}),
            "query",
            "tokens",
            "csrftoken",
        )
        if not isinstance(csrf, str) or csrf in ("", _ANONYMOUS_TOKEN):
            raise NeoWikiAuthError("NeoWiki signed the account in but gave it no edit token")
        self._csrf = csrf
        self.user = str(result.get("lgusername") or username)
        return self.user

    # -- reading ------------------------------------------------------------------------------

    async def schema_names(self) -> list[str]:
        names: list[str] = []
        cursor: str | None = None
        while True:
            data = await self._rest("GET", "/schemas", params=_page(50, cursor))
            items = data.get("schemas") if isinstance(data, dict) else None
            if not isinstance(items, list):
                raise NeoWikiError("NeoWiki's list of Schemas did not have the expected shape")
            names += [
                str(item["name"]) for item in items if isinstance(item, dict) and "name" in item
            ]
            cursor = data.get("nextCursor")
            if not cursor:
                return names

    async def schema(self, name: str) -> Schema:
        data = await self._rest("GET", f"/schema/{_seg(name)}")
        found = data.get("schema") if isinstance(data, dict) else None
        if found is None:  # 0.1.1 answers 200 {"schema": null} for an unknown Schema
            raise NeoWikiNotFound(f"NeoWiki has no Schema named {name!r}")
        return _parse(Schema, found, f"the Schema {name!r}")

    async def subjects(self, schema: str, *, page_size: int = 50) -> AsyncIterator[SubjectSummary]:
        """The Subjects of a Schema, newest first, fetched page by page."""
        cursor: str | None = None
        while True:
            params = {"schema": schema, **_page(page_size, cursor)}
            data = _parse(
                SubjectList,
                await self._rest("GET", "/subjects", params=params),
                "a list of Subjects",
            )
            for summary in data.subjects:
                yield summary
            cursor = data.next_cursor
            if not cursor or not data.subjects:
                return

    async def subject(self, subject_id: str) -> Subject:
        """The Subject as stored now (``latest``), with its page."""
        data = await self._rest(
            "GET", f"/subject/{_seg(subject_id)}", params={"latest": 1, "expand": "page"}
        )
        found = data.get("subjects", {}).get(subject_id) if isinstance(data, dict) else None
        if not found:
            raise NeoWikiNotFound(f"NeoWiki has no Subject {subject_id}")
        return _parse(Subject, found, f"the Subject {subject_id}")

    async def subject_with_relations(self, subject_id: str) -> dict[str, Subject]:
        """The Subject as the wiki publishes it, each with its page, together with:
        - the Subjects it points to;
        - for those that are its parts (dependent Subjects), what they point to in turn.

        One request gives a linked record in full, and the labels of what it links to. 0.1.1
        does not combine ``expand=relations`` with ``latest``.
        """
        data = await self._rest(
            "GET", f"/subject/{_seg(subject_id)}", params={"expand": "page|relations"}
        )
        found = data.get("subjects") if isinstance(data, dict) else None
        if not isinstance(found, dict) or not found.get(subject_id):
            raise NeoWikiNotFound(f"NeoWiki has no Subject {subject_id}")
        return {sid: _parse(Subject, s, f"the Subject {sid}") for sid, s in found.items() if s}

    async def page_subjects(self, page_id: int) -> PageSubjects:
        """Every Subject on a page: the main one and the others, dependent ones included."""
        data = await self._rest("GET", f"/page/{page_id}/subjects")
        return _parse(PageSubjects, data, f"the Subjects of page {page_id}")

    async def page_revision(self, page_id: int) -> int:
        """The page's current revision, from MediaWiki's action API (NeoWiki 0.1.1's answers
        carry none)."""
        data = await self._action(
            {"action": "query", "prop": "revisions", "pageids": str(page_id), "rvprop": "ids"}
        )
        pages = _dig(data, "query", "pages")
        page = pages[0] if isinstance(pages, list) and pages else None
        revisions = page.get("revisions") if isinstance(page, dict) else None
        if not revisions:
            raise NeoWikiNotFound(f"NeoWiki has no page {page_id}")
        return int(revisions[0]["revid"])

    async def record_url(self, subject_id: str) -> str:
        """Where a person opens the record in NeoWiki: its Special:Subject page, in the wiki's
        own address form (``https://wiki.example.org/wiki/Special:Subject/s…``)."""
        if self._article_path is None:
            general = _dig(
                await self._action({"action": "query", "meta": "siteinfo", "siprop": "general"}),
                "query",
                "general",
            )
            server, path = str(general.get("server") or ""), str(general.get("articlepath") or "")
            if server.startswith("//"):
                server = "https:" + server
            fallback = self.url + "/index.php?title=$1"
            self._article_path = server + path if server and "$1" in path else fallback
        return self._article_path.replace("$1", quote(f"Special:Subject/{subject_id}", safe="/:"))

    # -- checking and writing -----------------------------------------------------------------

    async def validate(
        self, subject_id: str, statements: dict[str, Statement], label: str | None = None
    ) -> list[Violation]:
        """NeoWiki's dry run: the violations the Subject would have with these Statements (all of
        its Statements, not only the changed ones). Nothing is saved."""
        body: dict[str, Any] = {"statements": {k: v.wire() for k, v in statements.items()}}
        if label is not None:
            body["label"] = label
        data = await self._rest("POST", f"/subject/{_seg(subject_id)}/validate", json=body)
        raw = data.get("violations") if isinstance(data, dict) else None
        if not isinstance(raw, list):
            raise NeoWikiError("NeoWiki's dry run did not answer with a list of violations")
        return [_parse(Violation, v, "a violation") for v in raw]

    async def set_statement(
        self, subject_id: str, property_name: str, statement: Statement, *, comment: str
    ) -> WriteResult:
        """Writes one Statement, leaving the Subject's label and other Statements as they are.
        The edit is the signed-in account's, with ``comment`` as its summary."""
        if self._csrf is None:
            raise NeoWikiAuthError("Sign in to NeoWiki before writing to it")
        data = await self._rest(
            "PUT",
            f"/subject/{_seg(subject_id)}/statements/{_seg(property_name)}",
            json={"statement": statement.wire(), "comment": comment},
        )
        return _parse(WriteResult, data, "the answer to a write")

    async def find_labels(self, search: str, schema: str, *, limit: int = 50) -> list[SubjectLabel]:
        """Records of a Schema whose name starts with ``search`` (NeoWiki's label search; parts
        have no name and are never found)."""
        data = await self._rest(
            "GET", "/subject-labels", params={"search": search, "schema": schema, "limit": limit}
        )
        if not isinstance(data, list):
            raise NeoWikiError("NeoWiki's label search did not answer with a list")
        return [_parse(SubjectLabel, found, "a found record") for found in data]

    async def create_record(
        self,
        schema: str,
        label: str,
        statements: dict[str, Statement],
        *,
        comment: str,
    ) -> CreatedSubject:
        """A new record on a page of its own, titled by its label."""
        if self._csrf is None:
            raise NeoWikiAuthError("Sign in to NeoWiki before writing to it")
        data = await self._rest(
            "POST",
            "/subjects",
            json={
                "schema": schema,
                "label": label,
                "statements": {k: v.wire() for k, v in statements.items()},
                "comment": comment,
            },
        )
        return _parse(CreatedSubject, data, "the answer to creating a record")

    async def mint_ids(self, count: int) -> list[str]:
        """New Subject IDs, for parts written together with their record."""
        data = await self._rest("POST", "/subject-ids", json={"count": count})
        found = data.get("subjectIds") if isinstance(data, dict) else None
        if not isinstance(found, list) or len(found) != count:
            raise NeoWikiError("NeoWiki did not mint the Subject IDs asked for")
        return [str(i) for i in found]

    async def validate_new(self, schema: str, statements: dict[str, Statement]) -> list[Violation]:
        """NeoWiki's dry run for a Subject not made yet, such as a new part."""
        body = {"schema": schema, "statements": {k: v.wire() for k, v in statements.items()}}
        data = await self._rest("POST", "/subject/validate", json=body)
        raw = data.get("violations") if isinstance(data, dict) else None
        if not isinstance(raw, list):
            raise NeoWikiError("NeoWiki's dry run did not answer with a list of violations")
        return [_parse(Violation, v, "a violation") for v in raw]

    async def replace_subject(
        self,
        subject_id: str,
        label: str | None,
        statements: dict[str, Statement],
        dependents: list[dict[str, Any]],
        *,
        comment: str,
    ) -> WriteResult:
        """The Subject's label and all its Statements, with new parts (``dependents``: ``id``,
        ``schema``, ``statements``) in the same revision. A Statement left out is deleted."""
        if self._csrf is None:
            raise NeoWikiAuthError("Sign in to NeoWiki before writing to it")
        body: dict[str, Any] = {
            "statements": {k: v.wire() for k, v in statements.items()},
            "dependentSubjects": dependents,
            "comment": comment,
        }
        if label:
            body["label"] = label
        data = await self._rest("PUT", f"/subject/{_seg(subject_id)}", json=body)
        return _parse(WriteResult, data, "the answer to writing a record with its parts")

    async def remove_statement(
        self, subject_id: str, property_name: str, *, comment: str
    ) -> WriteResult:
        """Removes one Statement, leaving the Subject's label and other Statements as they are."""
        if self._csrf is None:
            raise NeoWikiAuthError("Sign in to NeoWiki before writing to it")
        data = await self._rest(
            "DELETE",
            f"/subject/{_seg(subject_id)}/statements/{_seg(property_name)}",
            json={"comment": comment},
        )
        return _parse(WriteResult, data, "the answer to removing a Statement")

    # -- transport ----------------------------------------------------------------------------

    async def _rest(
        self, method: str, path: str, *, params: dict[str, Any] | None = None, json: Any = None
    ) -> Any:
        headers = {"X-CSRF-TOKEN": self._csrf} if method != "GET" and self._csrf else {}
        response = await self._send(
            method, self.url + REST + path, params=params, json=json, headers=headers
        )
        data = _json(response)
        if response.status_code >= 400:
            message = _message(data) or f"HTTP {response.status_code}"
            if response.status_code in (401, 403):
                raise NeoWikiAuthError(f"NeoWiki refused: {message}")
            if response.status_code == 404:
                raise NeoWikiNotFound(f"NeoWiki found nothing: {message}")
            raise NeoWikiError(f"NeoWiki answered {response.status_code}: {message}")
        return data

    async def _action(self, params: dict[str, str], *, post: bool = False) -> Any:
        query = {**params, "format": "json", "formatversion": "2"}
        url = self.url + "/api.php"
        attempt = 0
        while True:
            if post:
                response = await self._send("POST", url, data=query)
            else:
                response = await self._send("GET", url, params=query)
            data = _json(response)
            error = data.get("error") if isinstance(data, dict) else None
            limited = isinstance(error, dict) and error.get("code") == "ratelimited"
            if limited and attempt < self._retries:
                attempt += 1
                await asyncio.sleep(self._retry_wait_s)
                continue
            if response.status_code >= 400 or isinstance(error, dict):
                message = _text(error.get("info")) if isinstance(error, dict) else None
                raise NeoWikiError(
                    f"NeoWiki's action API answered {response.status_code}: {message or 'an error'}"
                )
            return data

    async def _send(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """One request; on 429 (NeoWiki's rate limit) it waits and tries again."""
        attempt = 0
        while True:
            try:
                response = await self._http.request(method, url, **kwargs)
            except httpx.HTTPError as exc:
                raise NeoWikiUnreachable(f"NeoWiki at {self.url} did not answer ({exc})") from exc
            if response.status_code != 429 or attempt >= self._retries:
                return response
            attempt += 1
            await asyncio.sleep(_retry_after(response, self._retry_wait_s))


def _page(limit: int, cursor: str | None) -> dict[str, Any]:
    return {"limit": limit, **({"cursor": cursor} if cursor else {})}


def _seg(part: str) -> str:
    # a path segment: Schema and property names have spaces, sometimes slashes
    return quote(part, safe="")


def _json(response: httpx.Response) -> Any:
    if not response.content:
        return None
    try:
        return response.json()
    except ValueError as exc:
        raise NeoWikiError(
            f"NeoWiki answered {response.status_code} with something that is not JSON"
        ) from exc


def _message(data: Any) -> str | None:
    if not isinstance(data, dict):
        return None
    translations = data.get("messageTranslations")
    if isinstance(translations, dict) and translations.get("en"):
        return _text(translations["en"])
    for key in ("message", "error", "errorKey"):
        if data.get(key):
            return _text(data[key])
    return None


def _text(value: Any) -> str:
    return " ".join(str(value).split())[:300]


def _dig(data: Any, *keys: str) -> Any:
    for key in keys:
        if not isinstance(data, dict) or key not in data:
            raise NeoWikiError(f"NeoWiki's answer lacks {'.'.join(keys)}")
        data = data[key]
    return data


def _retry_after(response: httpx.Response, default: float) -> float:
    try:
        return max(0.0, float(response.headers.get("Retry-After", default)))
    except ValueError:
        return default


def _parse[M: BaseModel](model: type[M], data: Any, what: str) -> M:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"]) or "the top"
        raise NeoWikiError(
            f"NeoWiki's answer for {what} did not have the expected shape ({where}: {first['msg']})"
        ) from exc
