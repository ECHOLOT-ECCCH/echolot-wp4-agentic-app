"""The user's own keys for external services (docs/PLAN.md 7.11): Wikifier and HiTZ, which
ECHOLOT's algorithms call. A stored key never leaves the server except to the runner for the
user's own runs (7.3): responses carry only a hint of its last characters."""

from __future__ import annotations

import structlog
from fastapi import APIRouter, HTTPException, Response, status

from echolot_app.crypto import key_hint
from echolot_app.db import ServiceKey
from echolot_app.deps import CurrentSecretBox, CurrentUser, DbSession
from echolot_app.schemas import ServiceKeyIn, ServiceKeyOut
from echolot_app.service_keys import SERVICE_KEYS, ServiceKeyKind, service_keys

router = APIRouter(prefix="/api", tags=["service keys"])
log = structlog.get_logger(__name__)


def _kind(name: str) -> ServiceKeyKind:
    kind = SERVICE_KEYS.get(name)
    if kind is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown service key")
    return kind


def _out(kind: ServiceKeyKind, key: ServiceKey | None) -> ServiceKeyOut:
    return ServiceKeyOut(
        name=kind.name,
        label=kind.label,
        used_for=kind.used_for,
        key_url=kind.key_url,
        has_key=key is not None,
        key_hint=key.key_hint if key else "",
        key_updated_at=key.updated_at if key else None,
        key_last_used_at=key.last_used_at if key else None,
    )


@router.get("/me/service-keys", response_model=list[ServiceKeyOut])
async def list_service_keys(db: DbSession, user: CurrentUser) -> list[ServiceKeyOut]:
    stored = await service_keys(db, user.id)
    return [_out(kind, stored.get(name)) for name, kind in SERVICE_KEYS.items()]


@router.put("/me/service-keys/{name}", response_model=ServiceKeyOut)
async def save_service_key(
    name: str, body: ServiceKeyIn, db: DbSession, user: CurrentUser, box: CurrentSecretBox
) -> ServiceKeyOut:
    kind = _kind(name)
    api_key = body.api_key.strip()
    if not api_key:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Enter the key")
    key = (await service_keys(db, user.id)).get(name)
    if key is None:
        key = ServiceKey(user_id=user.id, name=name)
        db.add(key)
    key.encrypted_key = box.encrypt(api_key)
    key.key_hint = key_hint(api_key)
    key.last_used_at = None
    await db.flush()
    await db.refresh(key)
    log.info("service_keys.saved", user_id=str(user.id), name=name)
    return _out(kind, key)


@router.delete("/me/service-keys/{name}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_service_key(name: str, db: DbSession, user: CurrentUser) -> Response:
    _kind(name)
    key = (await service_keys(db, user.id)).get(name)
    if key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No key stored for this service")
    await db.delete(key)
    log.info("service_keys.deleted", user_id=str(user.id), name=name)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
