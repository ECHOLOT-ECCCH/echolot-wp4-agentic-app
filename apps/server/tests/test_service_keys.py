"""Users' own keys for outside services (docs/PLAN.md 7.11): stored encrypted, shown only as a
hint, fetched by the runner once per run or call (7.3) and sent only to the services that
services.toml maps them to (7.7); the agent sees only whether each is there."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest
from sqlalchemy import select

from echolot_app.agent.agent import workspace_block
from echolot_app.db import RunStatus, ServiceCall, ServiceKey
from echolot_app.runs.tokens import new_token
from echolot_app.service_keys import SERVICE_KEYS, ServiceKeyKind
from echolot_app.state import AppState

from .conftest import Live, Workspace, add_user, api_client, sign_in

SECRET = "wikifier-NOTAREALKEY-9876"


async def test_service_keys_are_listed_with_the_users_state(client: httpx.AsyncClient) -> None:
    listed = (await client.get("/api/me/service-keys")).json()
    assert [k["name"] for k in listed] == ["wikifier", "hitz"]
    wikifier = listed[0]
    assert wikifier["label"] == "Wikifier" and not wikifier["has_key"]
    assert wikifier["used_for"] == "ECHOLOT's wikifier algorithm"
    assert wikifier["key_url"].startswith("https://")


async def test_a_saved_service_key_is_encrypted_and_never_returned(
    client: httpx.AsyncClient, state: AppState, app: object
) -> None:
    blank = await client.put("/api/me/service-keys/wikifier", json={"api_key": " "})
    assert blank.status_code == 422
    unknown = await client.put("/api/me/service-keys/nope", json={"api_key": "x"})
    assert unknown.status_code == 404
    saved = await client.put("/api/me/service-keys/wikifier", json={"api_key": f" {SECRET} "})
    assert saved.status_code == 200
    assert SECRET not in saved.text
    assert saved.json()["has_key"] and saved.json()["key_hint"] == "…9876"
    assert SECRET not in (await client.get("/api/me/service-keys")).text
    async with state.db.session() as db:
        [row] = (await db.execute(select(ServiceKey))).scalars()
    assert SECRET not in row.encrypted_key
    assert state.secret_box.decrypt(row.encrypted_key) == SECRET

    # another user sees none of it
    await add_user(state, "bob@example.org")
    async with api_client(app) as bob:  # type: ignore[arg-type]
        await sign_in(bob, "bob@example.org")
        assert not (await bob.get("/api/me/service-keys")).json()[0]["has_key"]
        assert (await bob.delete("/api/me/service-keys/wikifier")).status_code == 404

    replaced = await client.put("/api/me/service-keys/wikifier", json={"api_key": "other-key-1111"})
    assert replaced.json()["key_hint"] == "…1111"
    assert (await client.delete("/api/me/service-keys/wikifier")).status_code == 204
    assert not (await client.get("/api/me/service-keys")).json()[0]["has_key"]


async def test_the_agent_sees_only_whether_each_key_is_there(
    client: httpx.AsyncClient, workspace: Workspace
) -> None:
    await client.put("/api/me/service-keys/hitz", json={"api_key": SECRET})
    block = await workspace_block(workspace.deps)
    assert (
        "- The user's service keys (Settings → Keys): "
        "Wikifier for ECHOLOT's wikifier algorithm: missing; "
        "HiTZ for ECHOLOT's llm_based algorithm (Latxa, run by HiTZ): added"
    ) in block
    assert SECRET not in block


async def _call(live: Live, service: str) -> tuple[uuid.UUID, str]:
    token, hashed = new_token()
    async with live.state.db.session() as db:
        call = ServiceCall(
            workspace_id=uuid.UUID(live.workspace_id),
            service=service,
            request={"method": "GET", "path": "/", "params": {}, "body": None},
            status=RunStatus.QUEUED.value,
            executor="local",
            token_hash=hashed,
        )
        db.add(call)
        await db.commit()
        return call.id, token


async def test_the_runner_gets_a_calls_keys_once_and_only_for_its_service(live: Live) -> None:
    await live.client.put("/api/me/service-keys/wikifier", json={"api_key": SECRET})
    await live.client.put("/api/me/service-keys/hitz", json={"api_key": "hitz-key-5555"})

    call_id, token = await _call(live, "echolot")
    url = f"/runner/calls/{call_id}/keys"
    assert (await live.client.get(url)).status_code == 404
    assert (await live.client.get(url, headers={"Authorization": "Bearer x"})).status_code == 404
    right = {"Authorization": f"Bearer {token}"}
    first = await live.client.get(url, headers=right)
    assert first.status_code == 200
    assert first.headers["cache-control"] == "no-store"
    assert first.json() == {"keys": {"wikifier": SECRET, "hitz": "hitz-key-5555"}}
    # once: a second request, even with the token, gets nothing
    assert (await live.client.get(url, headers=right)).status_code == 404
    async with live.state.db.session() as db:
        call = await db.get(ServiceCall, call_id)
        assert call is not None and call.keys_sent_at is not None
        stored = (await db.execute(select(ServiceKey))).scalars().all()
        assert all(key.last_used_at is not None for key in stored)

    # a service that uses none of the keys gets none
    other_id, other_token = await _call(live, "upper")
    other = await live.client.get(
        f"/runner/calls/{other_id}/keys", headers={"Authorization": f"Bearer {other_token}"}
    )
    assert other.json() == {"keys": {}}


KEYED = """
def process(record, ctx):
    return {"key": ctx.service("upper").get("/").get("key", "")}
"""


async def test_a_run_sends_the_owners_key_to_the_service_that_takes_it(
    live: Live, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(
        SERVICE_KEYS,
        "fake",
        ServiceKeyKind("fake", "Fake", ("upper",), "the fake service", "https://fake.test"),
    )
    services = live.settings.local_services_file
    services.write_text(
        services.read_text(encoding="utf-8") + 'user_keys = { fake = "X-Fake-Key" }\n',
        encoding="utf-8",
    )
    await live.script(KEYED)

    without = await live.wait((await live.run(limit=2))["id"])
    assert without["status"] == "done"

    await live.client.put("/api/me/service-keys/fake", json={"api_key": "fake-key-4242"})
    run = await live.wait((await live.run(limit=2))["id"])
    assert run["status"] == "done"
    rows = (
        await live.client.get(f"/api/workspaces/{live.workspace_id}/runs/{run['id']}/rows")
    ).json()["rows"]
    assert [row["output"]["key"] for row in rows] == ["fake-key-4242", "fake-key-4242"]
    first = (
        await live.client.get(f"/api/workspaces/{live.workspace_id}/runs/{without['id']}/rows")
    ).json()["rows"]
    assert [row["output"]["key"] for row in first] == ["", ""]
    # the key is not in the runner's parameters, only the URL to fetch it once
    params = json.loads((live.settings.data_dir / "runner" / run["id"] / "params.json").read_text())
    assert params["keys_url"].endswith(f"/runner/runs/{run['id']}/keys")
    assert "fake-key-4242" not in json.dumps(params)
