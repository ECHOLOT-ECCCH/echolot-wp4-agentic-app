"""API request and response models shared by routers."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)


class WorkspaceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)


class WorkspaceOut(ApiModel):
    id: uuid.UUID
    name: str
    description: str | None
    created_at: datetime
    updated_at: datetime


class TaskIn(BaseModel):
    markdown: str = Field(max_length=200_000)


class TaskOut(BaseModel):
    markdown: str
    updated_at: datetime


class FileOut(ApiModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    kind: str
    name: str
    size: int
    sha256: str | None
    mime: str | None
    meta: dict[str, Any]
    created_at: datetime


class RecordOut(BaseModel):
    row: int
    record: dict[str, Any]


class RecordsPage(BaseModel):
    total: int
    offset: int
    columns: list[str]
    records: list[RecordOut]


class ListColumnsIn(BaseModel):
    """The fields a list of nested records shows after each record's label (docs/PLAN.md
    M7.10), by path."""

    columns: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(max_length=50)


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class ConversationOut(ApiModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class MessagesIn(BaseModel):
    messages: list[dict[str, Any]]


class ScriptIn(BaseModel):
    code: str = Field(max_length=600_000)
    note: str | None = Field(default=None, max_length=2000)


class ScriptSummary(ApiModel):
    id: uuid.UUID
    version: int
    note: str | None
    author: str
    services: list[str]
    sha256: str
    created_at: datetime


class ScriptOut(ScriptSummary):
    workspace_id: uuid.UUID
    code: str


class RunCreate(BaseModel):
    file_id: uuid.UUID
    script_version: int | None = Field(default=None, ge=1)  # the latest when omitted
    limit: int | None = Field(default=None, ge=1)
    concurrency: int | None = Field(default=None, ge=1, le=32)
    script_params: dict[str, Any] = Field(default_factory=dict)
    purpose: str | None = Field(default=None, max_length=2000)


class RunOut(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    script_version: int | None
    services: list[str]
    input_file_id: uuid.UUID
    input_file_name: str | None
    parent_run_id: uuid.UUID | None
    record_limit: int | None
    selected_rows: int | None
    concurrency: int
    script_params: dict[str, Any]
    purpose: str | None
    status: str
    executor: str
    progress: dict[str, Any]
    counts: dict[str, Any]
    result_file_id: uuid.UUID | None
    error: str | None
    submitted_by: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class RunRow(BaseModel):
    row: int
    status: str | None
    error: str | None
    ms: int | None
    input: dict[str, Any]
    output: dict[str, Any]


class RunRowsPage(BaseModel):
    total: int
    offset: int
    run_status: str
    input_columns: list[str]
    output_columns: list[str]
    rows: list[RunRow]


# --- accounts (docs/PLAN.md 7.11) --------------------------------------------------------------


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)


class UserOut(ApiModel):
    id: uuid.UUID
    email: str
    name: str
    is_admin: bool
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None
    # a request for an account (7.12): "unconfirmed", "pending" or "approved"
    status: Literal["unconfirmed", "pending", "approved"]
    organisation: str
    purpose: str
    email_confirmed_at: datetime | None
    approved_at: datetime | None


# --- self-registration (docs/PLAN.md 7.12) -----------------------------------------------------


class RegistrationInfoOut(BaseModel):
    enabled: bool
    # who reviews requests, e.g. "An administrator at Example Institute"
    reviewer: str


class RegisterIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    name: str = Field(max_length=400)
    organisation: str = Field(max_length=400)
    purpose: str = Field(max_length=4000)
    # no password: it is chosen when the address is confirmed (ConfirmEmailIn)
    # a field people never see and leave empty; form-filling robots tend to fill it
    website: str = Field(default="", max_length=400)


class RegisterOut(BaseModel):
    """The same answer whether or not the address already has an account."""

    status: Literal["check_email"] = "check_email"


class ConfirmEmailIn(BaseModel):
    token: str = Field(min_length=16, max_length=200)
    password: str = Field(min_length=1, max_length=256)


class ConfirmEmailOut(BaseModel):
    status: Literal["pending"] = "pending"


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    name: str = Field(default="", max_length=200)
    is_admin: bool = False
    # omitted: a temporary password is generated and returned once
    password: str | None = Field(default=None, max_length=256)


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    is_admin: bool | None = None
    is_active: bool | None = None


class UserWithPassword(BaseModel):
    """A new account or a reset: the temporary password is shown once and never stored."""

    user: UserOut
    password: str | None


# --- model vendors and keys (docs/PLAN.md 7.11) ------------------------------------------------


class SuggestedModelOut(BaseModel):
    id: str
    label: str


class VendorOut(BaseModel):
    name: str
    label: str
    needs_key: bool
    needs_base_url: bool
    key_url: str
    suggested: list[SuggestedModelOut]
    # the user's stored key for this vendor, if any
    has_key: bool
    key_hint: str
    base_url: str | None
    key_updated_at: datetime | None
    key_last_used_at: datetime | None


class KeyIn(BaseModel):
    api_key: str | None = Field(default=None, max_length=4000)
    base_url: str | None = Field(default=None, max_length=500)


class ServiceKeyOut(BaseModel):
    """A kind of service key (service_keys.SERVICE_KEYS) and whether the user has one."""

    name: str
    label: str
    used_for: str
    key_url: str
    has_key: bool
    key_hint: str
    key_updated_at: datetime | None
    key_last_used_at: datetime | None


class ServiceKeyIn(BaseModel):
    api_key: str = Field(min_length=1, max_length=4000)


class ModelChoiceIn(BaseModel):
    """Null provider: the server's model."""

    provider: str | None = Field(default=None, max_length=32)
    model_id: str | None = Field(default=None, max_length=200)


class ServerModelOut(BaseModel):
    provider: str
    model_id: str


class ModelChoiceOut(BaseModel):
    provider: str
    model_id: str
    source: str  # "server" or "own"
    # the server's model, when users may use it
    server_model: ServerModelOut | None
    ready: bool
    problem: str | None


class ProbeIn(BaseModel):
    model_id: str | None = Field(default=None, max_length=200)


# -- NeoWiki (docs/PLAN.md 12h) ------------------------------------------------------------------


class NeoWikiAccountIn(BaseModel):
    """A bot password from the wiki's Special:BotPasswords: ``Name@bot`` and its password."""

    username: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=500)


class NeoWikiAccountOut(ApiModel):
    username: str
    updated_at: datetime
    last_used_at: datetime | None


class NeoWikiStatusOut(BaseModel):
    """Whether this server has a NeoWiki (``ECHO_NEOWIKI_URL``) and the user's account there."""

    enabled: bool
    url: str | None
    account: NeoWikiAccountOut | None


class NeoWikiSchemaOut(BaseModel):
    """A Schema's whole shape (``neowiki.shape``): its properties with the column each gives,
    its parts with their fields, its links and what reading the linked records adds."""

    schema_name: str
    description: str | None
    dependent: bool
    properties: list[dict[str, Any]]
    links: dict[str, list[str]]
    linked_records: dict[str, list[str]]


class NeoWikiImportIn(BaseModel):
    schema_name: str = Field(min_length=1, max_length=255)
    limit: int = Field(default=1000, ge=1, le=5000)
    # the linked records to read in full, by column path; "*" is every link one step away (the
    # default), [] none (their labels only)
    follow: list[Annotated[str, Field(min_length=1, max_length=500)]] | None = Field(
        default=None, max_length=50
    )


class NeoWikiMappingOut(ApiModel):
    """A version of the workspace's mapping (docs/PLAN.md M7.11)."""

    id: uuid.UUID
    version: int
    schema_name: str
    rows: list[dict[str, Any]]
    note: str | None
    author: str
    created_at: datetime


class NeoWikiWriteBackIn(BaseModel):
    """Which version of the mapping a write-back follows; the latest without one."""

    mapping_version: int | None = Field(default=None, ge=1)


class NeoWikiChangeOut(BaseModel):
    """One field of one record in a write-back: what it would do (preview) or did."""

    row: int
    rule: int
    field: str
    title: str | None
    record_url: str | None
    page_id: int | None
    subject: str | None
    schema_name: str | None
    property: str | None
    before: list[str]
    after: list[str]
    outcome: str
    reason: str
    violations: list[str]
    diff_url: str | None


class NeoWikiExampleOut(BaseModel):
    """A record in a preview: its changes, and the record as a tree to mark them on."""

    row: int
    title: str | None
    record_url: str | None
    changes: list[NeoWikiChangeOut]
    record: dict[str, Any]


class NeoWikiRuleCountsOut(BaseModel):
    field: str
    counts: dict[str, int]


class NeoWikiPreviewOut(BaseModel):
    wiki: str | None
    schema_name: str
    mapping_version: int
    rows: list[dict[str, Any]]
    records: int
    changes: int
    counts: dict[str, int]
    rules: list[NeoWikiRuleCountsOut]
    examples: list[NeoWikiExampleOut]


class NeoWikiWritebackOut(ApiModel):
    id: uuid.UUID
    run_id: uuid.UUID
    status: str
    total: int
    done: int
    counts: dict[str, Any]
    mapping: dict[str, Any]
    report_file_id: uuid.UUID | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None
