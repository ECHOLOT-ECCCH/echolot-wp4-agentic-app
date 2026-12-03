"""Dependencies injected into every tool call."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from echolot_app.runs.executor import Executor
from echolot_app.settings import Settings
from echolot_app.storage import LocalStorage

if TYPE_CHECKING:
    from echolot_app.state import AppState


@dataclass
class WorkspaceContext:
    id: uuid.UUID
    name: str
    description: str | None = None


@dataclass
class AgentDeps:
    workspace: WorkspaceContext
    session_factory: async_sessionmaker[AsyncSession]
    storage: LocalStorage
    settings: Settings
    executor: Executor
    conversation_id: uuid.UUID | None = None
    # the app's state, for tools that reach beyond the workspace (NeoWiki, docs/PLAN.md M7.6)
    app: AppState | None = None

    def session(self) -> AsyncSession:
        """A fresh database session; tools commit their own work."""
        return self.session_factory()
