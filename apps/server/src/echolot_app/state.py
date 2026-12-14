"""Per-process application state, created in the lifespan and read through dependencies."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import httpx
from pydantic_ai.models import Model

from echolot_app.agent.catalog import ModelCatalog
from echolot_app.agent.runtime import AgentRuntime, PydanticAIRuntime
from echolot_app.auth import LoginLimiter
from echolot_app.crypto import SecretBox
from echolot_app.db import Database
from echolot_app.mail import Mailer, build_mailer
from echolot_app.runs.executor import Executor
from echolot_app.runs.local import LocalExecutor
from echolot_app.runs.poller import Poller
from echolot_app.runs.prefect import PrefectExecutor
from echolot_app.settings import Settings
from echolot_app.storage import LocalStorage


@dataclass
class AppState:
    settings: Settings
    db: Database
    storage: LocalStorage
    runtime: AgentRuntime
    executor: Executor
    poller: Poller
    secret_box: SecretBox
    catalog: ModelCatalog
    login_limiter: LoginLimiter
    # requests for an account (docs/PLAN.md 7.12): every attempt counts, not only failures
    registration_limiter: LoginLimiter
    mailer: Mailer
    # NeoWiki (docs/PLAN.md 12h): tests replace the network with a fake; the pause between two
    # writes of a write-back keeps a wiki's rate limit at bay
    neowiki_transport: httpx.AsyncBaseTransport | None = None
    neowiki_pace_s: float = 0.2
    # the model that reads pages, in place of OpenRouter (tests only, docs/PLAN.md M10.3)
    annotation_model: Model | None = None
    # background work the app started (write-backs, reading pages), kept until it ends
    tasks: set[asyncio.Task[None]] = field(default_factory=set)


def build_executor(settings: Settings) -> Executor:
    if settings.executor == "prefect":
        auth, key = settings.prefect_auth_string, settings.prefect_api_key
        return PrefectExecutor(
            settings.prefect_api_url,
            settings.prefect_deployment,
            auth.get_secret_value() if auth else None,
            key.get_secret_value() if key else None,
        )
    return LocalExecutor(
        settings.data_dir / "runner", settings.local_services_file, settings.local_runner_env_file
    )


def build_state(settings: Settings) -> AppState:
    db = Database(settings)
    executor = build_executor(settings)
    return AppState(
        settings=settings,
        db=db,
        storage=LocalStorage(settings.data_dir),
        runtime=PydanticAIRuntime(),
        executor=executor,
        poller=Poller(
            db,
            executor,
            settings.run_poll_interval_s,
            stall_s=settings.run_stall_minutes * 60,
            max_s=settings.run_max_hours * 3600,
        ),
        secret_box=SecretBox.from_setting(
            settings.secret_key.get_secret_value() if settings.secret_key else None,
            settings.data_dir / "secret.key",
        ),
        catalog=ModelCatalog(),
        login_limiter=LoginLimiter(settings.login_max_failures, settings.login_window_s),
        registration_limiter=LoginLimiter(
            settings.registration_max_attempts, settings.registration_window_s
        ),
        mailer=build_mailer(settings),
    )
