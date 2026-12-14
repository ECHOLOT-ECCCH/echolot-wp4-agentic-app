"""Reading scans and PDFs with a vision model on OpenRouter (docs/PLAN.md M10.3): the setup in
versions, the survey, the agreed setup, the preview, the full run, pages kept per question,
duplicates, failures and the user's key. A FunctionModel stands in for OpenRouter."""

from __future__ import annotations

import dataclasses
import io
from typing import Any

import httpx
import pytest
from PIL import Image
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    BinaryContent,
    ModelMessage,
    ModelResponse,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.openrouter import OpenRouterModel

from echolot_app.agent.agent import workspace_block
from echolot_app.agent.deps import AgentDeps
from echolot_app.annotation import reader
from echolot_app.annotation.models import AnnotationNotReady, reading_model
from echolot_app.annotation.setup import Setup
from echolot_app.db import Workspace as WorkspaceRow
from echolot_app.state import AppState

from .conftest import Workspace, call_gated_tool, call_tool, upload

BLACK = (0, 0, 0)


def _tiff(colours: list[tuple[int, int, int]], size: tuple[int, int] = (400, 600)) -> bytes:
    out = io.BytesIO()
    first, *rest = [Image.new("RGB", size, c) for c in colours]
    first.save(out, format="TIFF", save_all=bool(rest), append_images=rest)
    return out.getvalue()


class FakeReader:
    """Answers as a vision model would: a survey or a reading; a black page fails."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.instructions: list[str] = []

    def __call__(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        [tool] = info.output_tools
        png = next(
            c.data
            for m in messages
            for p in m.parts
            if isinstance(p, UserPromptPart) and not isinstance(p.content, str)
            for c in p.content
            if isinstance(c, BinaryContent)
        )
        with Image.open(io.BytesIO(png)) as image:
            pixel = image.convert("RGB").getpixel((0, 0))
        survey = "regions" not in tool.parameters_json_schema["properties"]
        self.calls.append("survey" if survey else "read")
        self.instructions.append(info.instructions or "")
        if pixel == BLACK:
            raise ModelHTTPError(status_code=503, model_name="fake", body="busy")
        if survey:
            args: dict[str, Any] = {
                "page_type": "a register page",
                "writing": "handwritten",
                "tables": True,
                "figures": False,
                "stamps": True,
                "languages": ["es"],
                "scripts": ["Latin"],
                "names": ["person", "date"],
                "condition": "faded",
            }
        else:
            args = {
                "page_type": "a register page",
                "languages": ["es"],
                "regions": [
                    {
                        "kind": "heading",
                        "box_2d": [100, 100, 200, 900],
                        "writing": "handwritten",
                        "text": "Libro de bautismos",
                    },
                    {
                        "kind": "text",
                        "box_2d": [250, 100, 600, 900],
                        "writing": "handwritten",
                        "text": "Juan de Goya\nbautizado en 12 de marzo de 1746",
                    },
                    {"kind": "stamp", "box_2d": [900, 900, 800, 950], "description": "a seal"},
                ],
                "names": [
                    {"kind": "person", "text": "Juan  de Goya", "region": 1},
                    {
                        "kind": "date",
                        "text": "12 de marzo de 1746",
                        "normal": "1746-03-12",
                        "region": 1,
                    },
                    {"kind": "place", "text": "X", "region": 7},
                ],
            }
        return ModelResponse(parts=[ToolCallPart(tool_name=tool.name, args=args)])


@pytest.fixture
def fake(state: AppState) -> FakeReader:
    reader_ = FakeReader()
    state.annotation_model = FunctionModel(reader_)
    return reader_


def with_app(workspace: Workspace, state: AppState) -> AgentDeps:
    return dataclasses.replace(workspace.deps, app=state)


def test_boxes_turn_into_page_pixels() -> None:
    assert reader.pixel_box([100, 250, 300, 750], (2000, 3000)) == {
        "x": 500,
        "y": 300,
        "w": 1000,
        "h": 600,
    }
    assert reader.pixel_box([300, 250, 100, 750], (2000, 3000)) is None  # upside down
    assert reader.pixel_box([1, 2, 3], (2000, 3000)) is None
    assert reader.pixel_box([-5, 0, 2000, 1000], (100, 100)) == {"x": 0, "y": 0, "w": 100, "h": 100}


def test_the_question_follows_the_setup() -> None:
    usual = reader.read_prompt(Setup())
    assert "box_2d: the region's box" in usual
    assert "persons, places, organisations, dates named" in usual.replace("persons", "persons")
    assert "Leave leave_out empty" in usual and "asks:" not in usual
    other = reader.read_prompt(
        Setup(
            positions=False,
            tables="text",
            figures="skip",
            names=["person"],
            leave_out=["envelopes"],
            instructions="Keep the long s as s.",
        )
    )
    assert "Leave box_2d empty" in other and "transcribed as text" in other
    assert "Leave out figures" in other and "persons named" in other
    assert '"envelopes"' in other and "asks: Keep the long s as s." in other
    # the model and the duplicates rule do not change what a page is asked
    assert Setup().reading_key("m") == Setup(duplicates="read").reading_key("m")
    assert Setup().reading_key("m") != Setup().reading_key("n")
    assert Setup().reading_key("m") != Setup(names=["person"]).reading_key("m")


async def test_without_an_openrouter_key_pages_are_not_read(
    client: httpx.AsyncClient, state: AppState, workspace: Workspace
) -> None:
    deps = with_app(workspace, state)
    await upload(client, workspace.id, "register.tif", _tiff([(250, 240, 230)]))
    result = await call_gated_tool(deps, "annotation_survey", {})
    assert result is not None
    assert "needs an OpenRouter key" in result["data"]["error"]


async def test_the_users_own_key_or_the_servers(
    client: httpx.AsyncClient, state: AppState, workspace: Workspace
) -> None:
    async with state.db.session() as db:
        found = await db.get(WorkspaceRow, workspace.id)
        assert found is not None and found.owner_id is not None
        owner = found.owner_id
        with pytest.raises(AnnotationNotReady):
            await reading_model(state, db, owner, "google/gemini-3.7-flash")
    saved = await client.put("/api/me/keys/openrouter", json={"api_key": "sk-or-test-key"})
    assert saved.status_code == 200, saved.text
    async with state.db.session() as db:
        model = await reading_model(state, db, owner, "qwen/qwen3.8-27b")
    assert isinstance(model, OpenRouterModel) and model.model_name == "qwen/qwen3.8-27b"


async def test_from_survey_to_a_full_run(
    client: httpx.AsyncClient, state: AppState, workspace: Workspace, fake: FakeReader
) -> None:
    deps = with_app(workspace, state)
    cream, grey = (250, 240, 230), (200, 200, 200)
    register = await upload(client, workspace.id, "register.tif", _tiff([cream, cream, grey]))
    torn = await upload(client, workspace.id, "torn.png", _png(BLACK))

    status = await call_tool(deps, "annotation_status", {})
    assert status["summary"] == "4 page(s) in 2 file(s); 4 not read"
    assert status["data"]["setup"] is None
    assert "google/gemini-3.7-flash" in [m["id"] for m in status["data"]["models"]]

    # nothing goes out without a card
    assert await call_gated_tool(deps, "annotation_survey", {}, approve=False) is None
    assert fake.calls == []
    survey = await call_gated_tool(deps, "annotation_survey", {"file_ids": [register]})
    assert survey is not None
    assert survey["summary"] == "The survey ended: 3 surveyed"
    assert survey["data"]["pages"][0]["writing"] == "handwritten"
    assert survey["data"]["pages"][0]["names"] == ["person", "date"]
    assert fake.calls == ["survey"] * 3

    # a draft is not read until the user agrees it
    early = await call_tool(deps, "annotation_preview", {})
    assert "ask the user to agree it" in early["data"]["error"]
    # the setup's questions: one draft fills in as the user answers
    questions = {"questions": ["names", "instructions", "tables"], "not_needed": {}}
    asked = await call_tool(
        deps,
        "annotation_setup",
        {"setup": {}, **questions, "not_needed": {"figures": "no figures on the pages"}},
    )
    assert asked["summary"] == (
        "Setup version 1 (a draft): 0 of 3 answered; ask question 1 of 3: Tables"
    )
    view = asked["data"]["questions"]
    by_topic = {r["topic"]: r for r in view["rows"]}
    assert [r["topic"] for r in view["rows"]][:4] == ["leave_out", "tables", "figures", "names"]
    assert by_topic["tables"]["state"] == "asking" and by_topic["names"]["state"] == "to ask"
    assert by_topic["figures"] == {
        "topic": "figures",
        "what": "Figures and stamps",
        "choice": "described",
        "state": "not needed",
        "why": "no figures on the pages",
    }
    assert by_topic["leave_out"]["state"] == "usual"
    await call_tool(deps, "annotation_setup", {"setup": {}, **questions, "answered": ["tables"]})
    saved = await call_tool(
        deps,
        "annotation_setup",
        {
            "setup": {"names": ["person", "date"], "instructions": "Keep the old spelling."},
            **questions,
            "answered": ["tables", "names", "instructions"],
            "note": "people and dates",
        },
    )
    assert saved["summary"] == (
        "Setup version 1 (a draft): every question answered; ask the user to agree it "
        "(annotation_agree)"
    )
    rows = {r["topic"]: r for r in saved["data"]["questions"]["rows"]}
    assert rows["names"]["choice"] == "person, date" and rows["names"]["state"] == "chosen"
    panel = (await client.get(f"/api/workspaces/{workspace.id}/annotation")).json()
    assert panel["setup"]["version"] == 1 and panel["setup"]["agreed"] is False
    assert panel["setup"]["questions"]["answered"] == 3
    agreed = await call_gated_tool(
        deps, "annotation_agree", {"version": 1, "purpose": "Read the baptisms"}
    )
    assert agreed is not None and agreed["data"]["agreed"] is True
    card = (await client.get(f"/api/workspaces/{workspace.id}/annotation?version=1")).json()
    assert card["setup"]["agreed"] is True and card["pages"] == 4
    assert card["counts"] == {"not read": 4} and card["model"] == "google/gemini-3.7-flash"
    missing = await client.get(f"/api/workspaces/{workspace.id}/annotation?version=9")
    assert missing.status_code == 404

    fake.calls.clear()
    fake.instructions.clear()
    preview = await call_tool(deps, "annotation_preview", {})
    assert preview["summary"].startswith("The preview ended: ")
    counts = preview["data"]["counts"]
    assert counts == {"read": 2, "skipped": 1, "failed": 1}
    assert fake.calls == ["read"] * 3  # the duplicate page is not sent
    assert "The person reading these pages asks: Keep the old spelling." in fake.instructions[0]
    by_page = {(p["file_id"], p["page"]): p for p in preview["data"]["pages"]}
    assert by_page[(register, 2)]["reason"] == "duplicate: the same image as register.tif, page 1"
    assert by_page[(register, 1)]["names"] == ["person: Juan de Goya", "date: 12 de marzo de 1746"]
    assert by_page[(torn, 1)]["reason"] == "the model's service answered 503"

    page = await call_tool(deps, "annotation_page", {"file_id": register, "page": 1})
    assert page["summary"] == "Page 1: read, 3 region(s), 2 name(s)"
    heading, _text, stamp = page["data"]["regions"]
    assert heading["box"] == {"x": 40, "y": 60, "w": 320, "h": 60}
    assert "box" not in stamp and stamp["description"] == "a seal"
    assert page["data"]["names"][1] == {
        "kind": "date",
        "text": "12 de marzo de 1746",
        "normal": "1746-03-12",
        "region": 1,
    }
    drawn = await client.get(f"/api/workspaces/{workspace.id}/files/{register}/pages/1/annotations")
    assert drawn.status_code == 200
    assert drawn.json()["current"] is True and drawn.json()["regions"][0]["box"]["w"] == 320

    attention = await call_tool(deps, "annotation_needs_attention", {})
    assert attention["data"]["pages"] == [
        {
            "file_id": torn,
            "name": "torn.png",
            "page": 1,
            "why": "failed: the model's service answered 503",
        },
    ]

    # the full run reads only what is missing; the failed page fails again
    fake.calls.clear()
    full = await call_gated_tool(deps, "annotation_run", {"purpose": "Read all of them"})
    assert full is not None
    assert full["data"]["counts"] == {"read": 2, "skipped": 1, "failed": 1}
    assert fake.calls == ["read"]
    left = await call_tool(deps, "annotation_leave", {"pages": [{"file_id": torn, "page": 1}]})
    assert left["summary"] == "1 page(s) left out"
    assert (await call_tool(deps, "annotation_needs_attention", {}))["summary"] == (
        "No page needs a look"
    )
    block = await workspace_block(deps)
    assert "register.tif (3 pages, a scan or PDF)" in block
    assert "Reading pages: setup version 1, agreed; 2 read, 1 skipped, 1 left" in block

    # a change after the agreed version is a new version, a draft
    changed = await call_tool(
        deps,
        "annotation_setup",
        {"setup": {"names": ["person"]}, "questions": ["names"], "answered": ["names"]},
    )
    assert changed["summary"].startswith("Setup version 2 (a draft): every question answered")
    block = await workspace_block(deps)
    assert "Reading pages: setup version 2, a draft" in block


async def test_a_refused_key_ends_the_run(
    client: httpx.AsyncClient, state: AppState, workspace: Workspace
) -> None:
    def refuse(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        raise ModelHTTPError(status_code=401, model_name="fake", body="no")

    state.annotation_model = FunctionModel(refuse)
    deps = with_app(workspace, state)
    await upload(client, workspace.id, "register.tif", _tiff([(250, 240, 230), (1, 2, 3)]))
    survey = await call_gated_tool(deps, "annotation_survey", {})
    assert survey is not None
    assert survey["summary"].startswith("The survey stopped after 0 pages: OpenRouter refused")


def _png(colour: tuple[int, int, int]) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (300, 300), colour).save(out, format="PNG")
    return out.getvalue()
