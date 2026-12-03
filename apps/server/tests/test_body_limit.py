"""Request bodies are capped before anything parses them (main.py, BodyLimit)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import httpx
from fastapi import FastAPI

from echolot_app.main import MAX_BODY_BYTES, MAX_CONVERSATION_BYTES, body_limit

from .conftest import Workspace, api_client, upload
from .test_chat import new_conversation, user_message

JSON = {"content-type": "application/json"}


def test_the_limit_follows_the_route() -> None:
    some = uuid.uuid4()
    assert body_limit(f"/api/workspaces/{some}/files") is None
    assert body_limit(f"/runner/runs/{some}/result") is None
    assert body_limit(f"/runner/calls/{some}/result") is None
    conversation = f"/api/workspaces/{some}/conversations/{some}"
    assert body_limit(f"{conversation}/chat") == MAX_CONVERSATION_BYTES
    assert body_limit(f"{conversation}/messages") == MAX_CONVERSATION_BYTES
    assert body_limit("/api/auth/login") == MAX_BODY_BYTES
    assert body_limit("/api/auth/registration") == MAX_BODY_BYTES
    assert body_limit(f"/api/workspaces/{some}/scripts") == MAX_BODY_BYTES
    assert body_limit(f"/runner/runs/{some}/progress") == MAX_BODY_BYTES
    assert body_limit(f"/api/workspaces/{some}/files/{some}/result") == MAX_BODY_BYTES


async def test_a_body_declared_too_large_is_refused_unread(anonymous: httpx.AsyncClient) -> None:
    body = b'{"email": "a@example.org", "password": "' + b"x" * MAX_BODY_BYTES + b'"}'
    response = await anonymous.post("/api/auth/login", content=body, headers=JSON)
    assert response.status_code == 413
    assert "larger than 2 MB" in response.json()["detail"]


async def test_a_chunked_body_is_refused_once_it_passes_the_limit(
    anonymous: httpx.AsyncClient,
) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield b'{"email": "a@example.org", "password": "'
        for _ in range(3):
            yield b"x" * MAX_BODY_BYTES
        yield b'"}'

    response = await anonymous.post("/api/auth/login", content=chunks(), headers=JSON)
    assert response.status_code == 413


async def test_a_conversation_may_be_larger(
    client: httpx.AsyncClient, workspace: Workspace
) -> None:
    cid = await new_conversation(client, workspace)
    long = user_message("x" * (MAX_BODY_BYTES + 1))
    base = f"/api/workspaces/{workspace.id}/conversations/{cid}"
    assert (await client.put(f"{base}/messages", json={"messages": [long]})).status_code == 204
    assert (await client.put(f"{base}/messages", json={"nothing": []})).status_code == 422


async def test_a_conversation_is_read_only_after_the_session_check(
    app: FastAPI, client: httpx.AsyncClient, workspace: Workspace
) -> None:
    cid = await new_conversation(client, workspace)
    # read before the check, this body would fail to parse (400); unread, the answer is 401
    unparsable = b"[" * (MAX_BODY_BYTES + 1)
    async with api_client(app) as stranger:
        for route in ("messages", "chat"):
            path = f"/api/workspaces/{workspace.id}/conversations/{cid}/{route}"
            method = "PUT" if route == "messages" else "POST"
            response = await stranger.request(method, path, content=unparsable, headers=JSON)
            assert response.status_code == 401


async def test_uploads_stream_past_it(client: httpx.AsyncClient, workspace: Workspace) -> None:
    await upload(client, workspace.id, "large.txt", b"a line\n" * (MAX_BODY_BYTES // 3))
