"""Users' own keys for the external services behind the workbench's services (docs/PLAN.md 7.11).

ECHOLOT's ``wikifier`` algorithm calls Wikifier and ``llm_based`` calls HiTZ, each with a key;
every user brings their own, entered in Settings. The runner fetches the keys of a run's owner
once per run (7.3) and adds each to its calls to the services that ``services.toml`` maps it to
(``user_keys``, 7.7). The server never falls back to keys of its own; the agent sees only
whether a key is there.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from echolot_app.crypto import SecretBox, SecretBoxError
from echolot_app.db import ServiceKey, utcnow


@dataclass(frozen=True)
class ServiceKeyKind:
    name: str  # as in services.toml's user_keys
    label: str
    services: tuple[str, ...]  # the services (services/<name>.md) that use it
    used_for: str  # for Settings and the agent
    key_url: str  # where to get one


SERVICE_KEYS: dict[str, ServiceKeyKind] = {
    kind.name: kind
    for kind in (
        ServiceKeyKind(
            name="wikifier",
            label="Wikifier",
            services=("echolot",),
            used_for="ECHOLOT's wikifier algorithm",
            key_url="https://wikifier.org/register.html",
        ),
        ServiceKeyKind(
            name="hitz",
            label="HiTZ",
            services=("echolot",),
            used_for="ECHOLOT's llm_based algorithm (Latxa, run by HiTZ)",
            key_url="https://zerbitzuak.hitz.eus/tresnak",
        ),
    )
}


async def service_keys(db: AsyncSession, user_id: uuid.UUID) -> dict[str, ServiceKey]:
    """The user's stored service keys by name."""
    rows = await db.execute(select(ServiceKey).where(ServiceKey.user_id == user_id))
    return {key.name: key for key in rows.scalars()}


async def keys_for_runner(
    db: AsyncSession, box: SecretBox, user_id: uuid.UUID | None, services: list[str]
) -> dict[str, str]:
    """The owner's keys that the given services use, decrypted for the runner, and their use
    recorded. A key the server can no longer decrypt is left out: the service then says that
    it is missing, and Settings asks for it again."""
    if user_id is None:
        return {}
    wanted = {name for name, kind in SERVICE_KEYS.items() if set(kind.services) & set(services)}
    keys: dict[str, str] = {}
    for name, stored in (await service_keys(db, user_id)).items():
        if name not in wanted:
            continue
        try:
            keys[name] = box.decrypt(stored.encrypted_key)
        except SecretBoxError:
            continue
        stored.last_used_at = utcnow()
    return keys


async def key_status(db: AsyncSession, user_id: uuid.UUID | None) -> dict[str, bool]:
    """Whether the user has each service key: all the agent is told about them."""
    stored = await service_keys(db, user_id) if user_id is not None else {}
    return {name: name in stored for name in SERVICE_KEYS}
