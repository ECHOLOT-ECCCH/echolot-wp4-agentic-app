"""Files of pages: scans and PDFs read for their pages and shown one page at a time (M10.2)."""

from __future__ import annotations

import io

import httpx
import pypdfium2 as pdfium
from PIL import Image

from echolot_app import pages

from .conftest import Workspace, call_tool, upload


async def _workspace(client: httpx.AsyncClient) -> str:
    response = await client.post("/api/workspaces", json={"name": "Scans"})
    return response.json()["id"]


async def _upload(client: httpx.AsyncClient, wid: str, name: str, data: bytes) -> httpx.Response:
    return await client.post(f"/api/workspaces/{wid}/files", params={"name": name}, content=data)


def _image(fmt: str, size: tuple[int, int] = (300, 400), frames: int = 1) -> bytes:
    out = io.BytesIO()
    first, *rest = [Image.new("RGB", size, (200, 180 + i, 160)) for i in range(frames)]
    first.save(out, format=fmt, save_all=frames > 1, append_images=rest)
    return out.getvalue()


def _pdf(sizes: list[tuple[float, float]]) -> bytes:
    pdf = pdfium.PdfDocument.new()
    for width, height in sizes:
        pdf.new_page(width, height)
    out = io.BytesIO()
    pdf.save(out)
    pdf.close()
    return out.getvalue()


def _png_size(data: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(data)) as image:
        assert image.format == "PNG"
        return image.size


async def test_a_scan_is_read_for_its_pages_and_shown_as_png(client: httpx.AsyncClient) -> None:
    wid = await _workspace(client)
    response = await _upload(client, wid, "letter.tif", _image("TIFF", (300, 400), frames=2))
    assert response.status_code == 201
    body = response.json()
    assert body["mime"] == "image/tiff"
    assert body["meta"] == {
        "pages": {"kind": "image", "count": 2, "sizes": [[300, 400], [300, 400]]}
    }

    page = await client.get(f"/api/workspaces/{wid}/files/{body['id']}/pages/2")
    assert page.status_code == 200
    assert page.headers["content-type"] == "image/png"
    # never wider than the page itself
    assert _png_size(page.content) == (300, 400)
    small = await client.get(f"/api/workspaces/{wid}/files/{body['id']}/pages/1?width=150")
    assert _png_size(small.content) == (200, 267)  # widths in steps of 100

    missing = await client.get(f"/api/workspaces/{wid}/files/{body['id']}/pages/3")
    assert missing.status_code == 404


async def test_a_pdf_has_its_pages_sized_as_rendered(client: httpx.AsyncClient) -> None:
    wid = await _workspace(client)
    response = await _upload(client, wid, "register.pdf", _pdf([(612, 792), (792, 612)]))
    body = response.json()
    assert body["mime"] == "application/pdf"
    # points at 200 dpi
    assert body["meta"]["pages"] == {
        "kind": "pdf",
        "count": 2,
        "sizes": [[1700, 2200], [2200, 1700]],
    }
    page = await client.get(f"/api/workspaces/{wid}/files/{body['id']}/pages/2?width=1100")
    assert _png_size(page.content) == (1100, 850)


async def test_a_broken_scan_keeps_the_upload_with_its_error(client: httpx.AsyncClient) -> None:
    wid = await _workspace(client)
    response = await _upload(client, wid, "torn.jpg", b"not an image at all")
    assert response.status_code == 201
    body = response.json()
    assert body["meta"]["error"].startswith("could not read the pages")
    page = await client.get(f"/api/workspaces/{wid}/files/{body['id']}/pages/1")
    assert page.status_code == 409


async def test_records_files_have_no_pages(client: httpx.AsyncClient) -> None:
    wid = await _workspace(client)
    body = (await _upload(client, wid, "people.csv", b"id,name\n1,Goya\n")).json()
    page = await client.get(f"/api/workspaces/{wid}/files/{body['id']}/pages/1")
    assert page.status_code == 409


def test_pdf_pages_render_from_many_threads_at_once(tmp_path) -> None:
    # pdfium is not thread-safe: a run's reads and the viewer render pages in threads together,
    # which crashed the server before every pdfium call took a lock
    from concurrent.futures import ThreadPoolExecutor

    path = tmp_path / "pages.pdf"
    path.write_bytes(_pdf([(595, 842)] * 4))
    cache = tmp_path / "cache"

    def render(n: int) -> tuple[int, int]:
        page = n % 4 + 1
        if n % 2:
            return n, _png_size(pages.cached_page(path, cache, "pdf", page, 800))[0]
        pages.read_pages(path, "pdf")
        return 600 + n, _png_size(pages.render_page(path, "pdf", page, 600 + n))[0]

    with ThreadPoolExecutor(max_workers=8) as pool:
        widths = list(pool.map(render, range(64)))
    # a PDF page renders to the width asked for, give or take a pixel of rounding
    assert all(abs(got - (800 if asked < 600 else asked)) <= 1 for asked, got in widths)
    assert sorted(p.name for p in cache.iterdir()) == ["2-800.png", "4-800.png"]


def test_a_huge_image_is_refused_before_it_is_decoded(tmp_path, monkeypatch) -> None:
    path = tmp_path / "huge.png"
    path.write_bytes(_image("PNG", (100, 100)))
    monkeypatch.setattr(pages.Image, "MAX_IMAGE_PIXELS", 2_000)
    try:
        pages.read_pages(path, "image")
    except pages.PagesError as exc:
        assert "too large" in str(exc)
    else:
        raise AssertionError("expected PagesError")


async def test_the_agent_lists_pages_and_opens_one(
    client: httpx.AsyncClient, workspace: Workspace
) -> None:
    fid = await upload(client, workspace.id, "register.pdf", _pdf([(612, 792)] * 3))
    listed = await call_tool(workspace.deps, "list_files", {})
    item = listed["data"]["files"][0]
    assert (item["pages"], item["page_kind"]) == (3, "pdf")
    shown = await call_tool(workspace.deps, "show_page", {"file_id": fid, "page": 2})
    assert shown["summary"] == "Showing page 2 of 3 of register.pdf"
    beyond = await call_tool(workspace.deps, "show_page", {"file_id": fid, "page": 4})
    assert "pages 1 to 3" in beyond["summary"]
