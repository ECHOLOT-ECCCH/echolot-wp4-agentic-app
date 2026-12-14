"""Which model reads the pages, with whose key (docs/PLAN.md M10.3).

Pages are read by a vision model on OpenRouter, with the OpenRouter key the user keeps in
Settings, or with the server's key when the server's own model is on OpenRouter. The key goes
only into the model object built here, as for the agent's model (PLAN 7.11).
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from pydantic_ai.models import Model
from sqlalchemy.ext.asyncio import AsyncSession

from echolot_app.agent.models import build_model
from echolot_app.crypto import SecretBoxError
from echolot_app.db import User, utcnow
from echolot_app.user_models import user_key

if TYPE_CHECKING:
    from echolot_app.state import AppState

PROVIDER = "openrouter"

# Vision models on OpenRouter that are offered by name (all take images and answer in a fixed
# structure; checked against OpenRouter's public list on 2026-12-14). Any other id works too.
SUGGESTED: tuple[tuple[str, str], ...] = (
    ("google/gemini-3.7-flash", "closed weights; good at boxes on the page"),
    ("qwen/qwen3.8-27b", "open weights"),
    ("qwen/qwen3-vl-30b-a3b-instruct", "open weights, cheaper"),
    ("mistralai/mistral-small-2603", "closed weights, cheaper"),
)


class AnnotationNotReady(Exception):
    """Pages cannot be read for this user; the message says what to do."""


async def reading_model(
    state: AppState, db: AsyncSession, user_id: uuid.UUID | None, model_id: str
) -> Model:
    """The model that reads pages for this user. Raises AnnotationNotReady."""
    if state.annotation_model is not None:  # tests
        return state.annotation_model
    user = await db.get(User, user_id) if user_id else None
    if user is None:
        raise AnnotationNotReady("The workspace has no owner to read the pages for.")
    api_key: str | None = None
    key = await user_key(db, user, PROVIDER)
    if key is not None and key.encrypted_key:
        try:
            api_key = state.secret_box.decrypt(key.encrypted_key)
        except SecretBoxError as exc:
            raise AnnotationNotReady(
                "Your OpenRouter key can no longer be read (the server's secret changed). "
                "Enter it again in Settings."
            ) from exc
        key.last_used_at = utcnow()
    elif state.settings.model_provider == PROVIDER and state.settings.model_api_key:
        api_key = state.settings.model_api_key.get_secret_value()
    if not api_key:
        raise AnnotationNotReady(
            "Reading pages needs an OpenRouter key: add one in Settings → Keys "
            "(https://openrouter.ai/keys)."
        )
    try:
        return build_model(PROVIDER, model_id, api_key, app_url=state.settings.public_url)
    except ValueError as exc:
        raise AnnotationNotReady(str(exc)) from exc
