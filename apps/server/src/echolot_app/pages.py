"""Files of pages: scans and PDFs (docs/PLAN.md M10.2).

An upload whose name says image or PDF is read once for its pages and their sizes, which go in
the file's meta. A page is shown in the browser as a PNG made from it here, at a width the viewer
asks for, kept next to the file so it is made once. TIFF and BMP, which browsers do not show, and
PDF pages, which have no image of their own, look the same as any other page.

Sizes are in pixels of the page as rendered at ``PDF_DPI`` for a PDF, or of the image itself:
annotations drawn over a page use these coordinates.
"""

from __future__ import annotations

import io
import os
import threading
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
from PIL import Image, ImageSequence

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp")
PDF_EXTENSIONS = (".pdf",)
PAGE_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".pdf": "application/pdf",
}
PDF_DPI = 200  # as echolot-annotate renders a PDF page
MAX_PAGES = 2000
MAX_WIDTH = 2400
MIN_WIDTH = 64
# a page larger than this many pixels is refused rather than decoded (a decompression bomb)
MAX_PIXELS = 250_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS
# pdfium is not thread-safe: pages are rendered in worker threads (the viewer and a run's reads at
# once), and two threads in pdfium together crash the process. Every pdfium call holds this lock.
_PDFIUM = threading.Lock()


class PagesError(Exception):
    """A file that should hold pages but cannot be read as such."""


def page_kind(name: str) -> str | None:
    lowered = name.lower()
    if lowered.endswith(IMAGE_EXTENSIONS):
        return "image"
    if lowered.endswith(PDF_EXTENSIONS):
        return "pdf"
    return None


def page_mime(name: str) -> str | None:
    lowered = name.lower()
    return next((mime for ext, mime in PAGE_MIME.items() if lowered.endswith(ext)), None)


def read_pages(path: Path, kind: str) -> dict[str, Any]:
    """The meta of a file of pages: ``{"pages": {"kind", "count", "sizes": [[w, h], ...]}}``."""
    sizes: list[list[int]] = []
    try:
        if kind == "pdf":
            with _PDFIUM:
                pdf = pdfium.PdfDocument(path)
                try:
                    count = len(pdf)
                    if count > MAX_PAGES:
                        raise PagesError(f"the PDF has {count} pages, more than {MAX_PAGES}")
                    for index in range(count):
                        width, height = pdf.get_page_size(index)
                        sizes.append([_px(width), _px(height)])
                finally:
                    pdf.close()
        else:
            with Image.open(path) as image:
                for index, frame in enumerate(ImageSequence.Iterator(image)):
                    if index >= MAX_PAGES:
                        raise PagesError(f"the image has more than {MAX_PAGES} pages")
                    sizes.append([frame.width, frame.height])
    except PagesError:
        raise
    except Image.DecompressionBombError as exc:
        raise PagesError("the image is too large to show") from exc
    except Exception as exc:
        raise PagesError(f"could not read the pages: {type(exc).__name__}") from exc
    if not sizes:
        raise PagesError("the file holds no page")
    return {"pages": {"kind": kind, "count": len(sizes), "sizes": sizes}}


def render_page(path: Path, kind: str, page: int, width: int) -> bytes:
    """Page ``page`` (from 1) as a PNG ``width`` pixels wide, never wider than the page itself."""
    width = max(MIN_WIDTH, min(width, MAX_WIDTH))
    if kind == "pdf":
        with _PDFIUM:
            pdf = pdfium.PdfDocument(path)
            try:
                if not 1 <= page <= len(pdf):
                    raise PagesError(f"there is no page {page}")
                pdf_page = pdf[page - 1]
                points = pdf_page.get_width()
                scale = min(width, _px(points)) / points
                image = pdf_page.render(scale=scale).to_pil()
                pdf_page.close()
            finally:
                pdf.close()
    else:
        if page < 1:
            raise PagesError(f"there is no page {page}")
        with Image.open(path) as source:
            try:
                source.seek(page - 1)
            except EOFError as exc:
                raise PagesError(f"there is no page {page}") from exc
            image = (
                source.convert("RGB") if source.mode not in ("RGB", "L", "RGBA") else source.copy()
            )
        if image.width > width:
            image = image.resize((width, round(image.height * width / image.width)))
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=False)
    return out.getvalue()


def step_width(width: int) -> int:
    """Widths in steps of 100 within the limits, so a viewer resized by a pixel makes no new
    image."""
    return max(MIN_WIDTH, min(MAX_WIDTH, -(-width // 100) * 100))


def cached_page(source: Path, cache_dir: Path, kind: str, page: int, width: int) -> bytes:
    """Page ``page`` as a PNG at ``width`` (stepped), made once and kept in ``cache_dir``."""
    width = step_width(width)
    cached = cache_dir / f"{page}-{width}.png"
    if cached.exists():
        return cached.read_bytes()
    data = render_page(source, kind, page, width)
    cached.parent.mkdir(parents=True, exist_ok=True)
    # a name of its own per thread: two readers of the same page may make it at once
    partial = cached.with_name(f"{cached.name}.{os.getpid()}.{threading.get_ident()}.part")
    partial.write_bytes(data)
    partial.replace(cached)
    return data


def _px(points: float) -> int:
    return round(points * PDF_DPI / 72)
