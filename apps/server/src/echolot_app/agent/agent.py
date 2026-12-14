"""Build the workbench agent."""

from __future__ import annotations

from pathlib import Path

from pydantic_ai import Agent, DeferredToolRequests, RunContext
from pydantic_ai.models import Model
from pydantic_ai.models.test import TestModel
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import ToolDefinition
from pydantic_ai.toolsets import AbstractToolset
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from echolot_app.agent.deps import AgentDeps
from echolot_app.agent.tools.annotation import annotation_toolset
from echolot_app.agent.tools.dev import dev_toolset
from echolot_app.agent.tools.files import files_toolset
from echolot_app.agent.tools.neowiki import neowiki_toolset
from echolot_app.agent.tools.runs import runs_toolset
from echolot_app.agent.tools.scripts import scripts_toolset
from echolot_app.agent.tools.services import services_toolset
from echolot_app.agent.tools.task import task_toolset
from echolot_app.annotation.jobs import key_of
from echolot_app.annotation.setup import Setup, latest_setup
from echolot_app.db import AnnotationPage, File, FileKind, NeoWikiAccount, Workspace
from echolot_app.neowiki.mapping import get_mapping
from echolot_app.neowiki.shape import follow_text
from echolot_app.runs.poller import duration
from echolot_app.scripts import latest_script
from echolot_app.service_keys import SERVICE_KEYS, key_status

PROMPTS_DIR = Path(__file__).with_name("prompts")

AgentOutput = str | DeferredToolRequests
WorkbenchAgent = Agent[AgentDeps, AgentOutput]

# Provider defaults are small (Anthropic: 4096); a script written in one tool call needs more.
MAX_OUTPUT_TOKENS = 16384
MAX_FILES_LISTED = 20
MAX_TASK_IN_PROMPT = 4000  # longer notes: the model reads them with task_read


def load_prompt(name: str) -> str:
    return (PROMPTS_DIR / name).read_text(encoding="utf-8")


async def workspace_block(deps: AgentDeps) -> str:
    """What the model should know about the workspace at the start of every turn."""
    lines = ["## This workspace", f"- Name: {deps.workspace.name}"]
    if deps.workspace.description:
        lines.append(f"- Description: {deps.workspace.description}")
    async with deps.session() as db:
        workspace = await db.get(Workspace, deps.workspace.id)
        script = await latest_script(db, deps.workspace.id)
        mapping = await get_mapping(db, deps.workspace.id)
        has_key = await key_status(db, workspace.owner_id if workspace else None)
        neowiki_account = (
            await db.scalar(
                select(NeoWikiAccount.id).where(NeoWikiAccount.user_id == workspace.owner_id)
            )
            if workspace and deps.settings.neowiki_url
            else None
        )
        reading = await reading_line(db, deps)
        files = (
            (
                await db.execute(
                    select(File)
                    .where(File.workspace_id == deps.workspace.id, File.kind == FileKind.INPUT)
                    .order_by(File.created_at)
                    .limit(MAX_FILES_LISTED)
                )
            )
            .scalars()
            .all()
        )
    if files:
        lines.append("- Input files:")
        for f in files:
            count = f.meta.get("record_count")
            detail = f"{count:,} records" if isinstance(count, int) else "no records"
            if isinstance(f.meta.get("pages"), dict):
                detail = f"{f.meta['pages']['count']} pages, a scan or PDF"
            elif f.meta.get("error"):
                detail = f"could not be read: {f.meta['error']}"
            origin = f.meta.get("neowiki")
            if origin:
                detail += f", from NeoWiki's Schema {origin.get('schema')}"
            lines.append(f"  - {f.name} ({detail}), file_id {f.id}")
            if origin:
                trees = "" if origin.get("records") == "tree" else " (flat: import it again)"
                lines.append(
                    f"    NeoWiki records as trees{trees}; linked records read in full: "
                    + follow_text(origin.get("follow"))
                )
    else:
        lines.append("- No input files yet.")
    if reading:
        lines.append(f"- Reading pages: {reading}")
    if deps.settings.neowiki_url:
        if mapping is None:
            lines.append("- NeoWiki mapping (where a write-back puts values): none yet")
        else:
            by = "you" if mapping.author == "agent" else "the user"
            fields = ", ".join(str(r.get("field")) for r in mapping.rows)
            lines.append(
                f"- NeoWiki mapping: version {mapping.version} for {mapping.schema_name}, by {by}; "
                f"fields: {fields}"
            )
    if script is None:
        lines.append("- Script: none yet")
    else:
        who = "you" if script.author == "agent" else "the user"
        services = ", ".join(script.services) or "no services"
        lines.append(f"- Script: version {script.version}, written by {who}, uses {services}")
    lines.append(
        "- The user's service keys (Settings → Keys): "
        + "; ".join(
            f"{kind.label} for {kind.used_for}: {'added' if has_key[name] else 'missing'}"
            for name, kind in SERVICE_KEYS.items()
        )
    )
    if deps.settings.neowiki_url:
        account = "added" if neowiki_account else "missing (Settings → Keys)"
        lines.append(
            f"- NeoWiki: {deps.settings.neowiki_url}; the user's bot password there: {account}"
        )
    task = workspace.task_md.strip() if workspace else ""
    if not task:
        lines.append("- Task notes: not written yet")
    elif len(task) <= MAX_TASK_IN_PROMPT:
        lines += ["- Task notes (the user may have edited them):", '"""', task, '"""']
    else:
        lines.append(f"- Task notes: {len(task):,} characters; read them with task_read")
    limits = run_limits(deps.settings.run_stall_minutes * 60, deps.settings.run_max_hours * 3600)
    if limits:
        lines.append(f"- Runs on this server stop {limits}: a full run has to fit")
    return "\n".join(lines)


async def reading_line(db: AsyncSession, deps: AgentDeps) -> str:
    """Where reading the scans and PDFs stands (docs/PLAN.md M10.3), or '' without a setup."""
    row = await latest_setup(db, deps.workspace.id)
    if row is None:
        return ""
    setup = Setup.model_validate(row.setup)
    key = key_of("all", setup, deps.settings.annotation_model)
    statuses = list(
        (
            await db.execute(
                select(AnnotationPage.status).where(
                    AnnotationPage.workspace_id == deps.workspace.id, AnnotationPage.key == key
                )
            )
        ).scalars()
    )
    counts = ", ".join(
        f"{statuses.count(s)} {s}" for s in ("read", "skipped", "left", "failed") if s in statuses
    )
    agreed = "agreed" if row.agreed_at else "a draft"
    return f"setup version {row.version}, {agreed}; {counts or 'no page read with it yet'}"


def run_limits(stall_s: float, max_s: float) -> str:
    """The poller's limits (docs/PLAN.md M6.3) in words, or '' when there are none."""
    parts = []
    if max_s > 0:
        parts.append(f"after {duration(max_s)}")
    if stall_s > 0:
        parts.append(f"when no record has finished for {duration(stall_s)}")
    return ", or ".join(parts)


GATED_RUN_TOOLS = frozenset({"submit_run", "retry_failed", "service_call"})


def _not_gated_for_canned_model(ctx: RunContext[AgentDeps], tool: ToolDefinition) -> bool:
    """The dev/CI test model calls every tool it sees with generated arguments; it gets the one
    demo approval, not a run or call approval on every turn."""
    return tool.name not in GATED_RUN_TOOLS or not isinstance(ctx.model, TestModel)


def toolsets_for(*, dev_tools: bool = False) -> list[AbstractToolset[AgentDeps]]:
    toolsets: list[AbstractToolset[AgentDeps]] = [
        files_toolset,
        task_toolset,
        services_toolset.filtered(_not_gated_for_canned_model),
        scripts_toolset,
        runs_toolset.filtered(_not_gated_for_canned_model),
        # the canned test model would call them with made-up arguments on every turn
        neowiki_toolset.filtered(lambda ctx, _tool: not isinstance(ctx.model, TestModel)),
        annotation_toolset.filtered(lambda ctx, _tool: not isinstance(ctx.model, TestModel)),
    ]
    if dev_tools:
        toolsets.append(dev_toolset)
    return toolsets


def build_agent(model: Model, *, name: str = "echolot", dev_tools: bool = False) -> WorkbenchAgent:
    agent: WorkbenchAgent = Agent(
        model,
        deps_type=AgentDeps,
        output_type=[str, DeferredToolRequests],
        toolsets=toolsets_for(dev_tools=dev_tools),
        name=name,
        retries=2,
        model_settings=ModelSettings(max_tokens=MAX_OUTPUT_TOKENS),
    )

    @agent.instructions
    async def _instructions(ctx: RunContext[AgentDeps]) -> str:
        # a plain replace: the prompt's code examples contain braces
        return load_prompt("system.md").replace(
            "{workspace_block}", await workspace_block(ctx.deps)
        )

    return agent
