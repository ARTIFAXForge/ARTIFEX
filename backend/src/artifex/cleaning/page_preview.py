"""Render document pages to preview images for the review workbench.

The workbench overlays evidence boxes on the page the text came from, which
means it needs a picture of that page.  Rendering happens once, during parsing,
and the images are stored next to the source file so the review UI is a plain
image fetch rather than a re-render on every open.

Only formats with a real page box are rendered.  DOCX and plain text have no
fixed geometry without a layout engine, so they produce nothing and the UI falls
back to text-only evidence — the same honesty rule the layout artefact follows.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import math

from PIL import Image, ImageSequence
import pypdfium2 as pdfium

from artifex.cleaning.layout import MAX_LAYOUT_PAGES


PDF_MEDIA_TYPE = "application/pdf"
IMAGE_MEDIA_TYPES = frozenset(
    {"image/jpeg", "image/png", "image/tiff", "image/webp"}
)
PREVIEWABLE_MEDIA_TYPES = frozenset({PDF_MEDIA_TYPE, *IMAGE_MEDIA_TYPES})

#: WebP keeps a full page legible at roughly a fifth of the bytes of PNG, which
#: matters because these are fetched on every review open, including on mobile.
PREVIEW_MEDIA_TYPE = "image/webp"
PREVIEW_QUALITY = 80

#: Enough to read body text on a high-DPI screen without storing print scans.
DEFAULT_RENDER_SCALE = 2.0
DEFAULT_MAX_EDGE_PIXELS = 2200


class PagePreviewError(RuntimeError):
    """Raised when previews cannot be produced for a document we accepted."""


@dataclass(frozen=True, slots=True)
class PagePreview:
    page_no: int
    #: Source units, matching the layout page box so the overlay lines up.
    width: float
    height: float
    image_width: int
    image_height: int
    media_type: str
    content: bytes


def render_page_previews(
    *,
    content: bytes,
    media_type: str,
    max_pages: int = MAX_LAYOUT_PAGES,
    scale: float = DEFAULT_RENDER_SCALE,
    max_edge_pixels: int = DEFAULT_MAX_EDGE_PIXELS,
) -> list[PagePreview]:
    """Render up to ``max_pages`` pages, or return ``[]`` for unpageable input."""

    if not content or media_type not in PREVIEWABLE_MEDIA_TYPES:
        return []
    if max_pages <= 0 or scale <= 0 or max_edge_pixels <= 0:
        return []
    if media_type == PDF_MEDIA_TYPE:
        return _render_pdf(content, max_pages, scale, max_edge_pixels)
    return _render_image(content, max_pages, max_edge_pixels)


def _render_pdf(
    content: bytes, max_pages: int, scale: float, max_edge_pixels: int
) -> list[PagePreview]:
    document = pdfium.PdfDocument(content)
    try:
        previews: list[PagePreview] = []
        for page_number in range(min(len(document), max_pages)):
            page = document[page_number]
            try:
                width, height = page.get_size()
                if not _is_usable_size(width, height):
                    continue
                effective = _fit_scale(width, height, scale, max_edge_pixels)
                bitmap = page.render(scale=effective)
                try:
                    image = bitmap.to_pil()
                    previews.append(
                        _encode(
                            image=image,
                            page_no=page_number + 1,
                            width=float(width),
                            height=float(height),
                        )
                    )
                finally:
                    bitmap.close()
            finally:
                page.close()
        return previews
    finally:
        document.close()


def _render_image(
    content: bytes, max_pages: int, max_edge_pixels: int
) -> list[PagePreview]:
    previews: list[PagePreview] = []
    with Image.open(BytesIO(content)) as source:
        for page_no, frame in enumerate(
            ImageSequence.Iterator(source), start=1
        ):
            if page_no > max_pages:
                break
            if not _is_usable_size(frame.width, frame.height):
                continue
            with frame.convert("RGB") as rgb:
                bounded = _downscale(rgb, max_edge_pixels)
                try:
                    previews.append(
                        _encode(
                            image=bounded,
                            page_no=page_no,
                            width=float(rgb.width),
                            height=float(rgb.height),
                        )
                    )
                finally:
                    if bounded is not rgb:
                        bounded.close()
    return previews


def _encode(
    *, image: Image.Image, page_no: int, width: float, height: float
) -> PagePreview:
    buffer = BytesIO()
    image.save(buffer, format="WEBP", quality=PREVIEW_QUALITY, method=4)
    return PagePreview(
        page_no=page_no,
        width=width,
        height=height,
        image_width=image.width,
        image_height=image.height,
        media_type=PREVIEW_MEDIA_TYPE,
        content=buffer.getvalue(),
    )


def _is_usable_size(width: float, height: float) -> bool:
    return (
        math.isfinite(width)
        and math.isfinite(height)
        and width > 0
        and height > 0
    )


def _fit_scale(
    width: float, height: float, scale: float, max_edge_pixels: int
) -> float:
    """Clamp the render scale so neither edge exceeds the pixel budget."""

    longest = max(width, height) * scale
    if longest <= max_edge_pixels:
        return scale
    return max(max_edge_pixels / max(width, height), 0.1)


def _downscale(image: Image.Image, max_edge_pixels: int) -> Image.Image:
    longest = max(image.width, image.height)
    if longest <= max_edge_pixels:
        return image
    ratio = max_edge_pixels / longest
    return image.resize(
        (max(1, round(image.width * ratio)), max(1, round(image.height * ratio))),
        Image.LANCZOS,
    )


__all__ = [
    "DEFAULT_MAX_EDGE_PIXELS",
    "DEFAULT_RENDER_SCALE",
    "IMAGE_MEDIA_TYPES",
    "PDF_MEDIA_TYPE",
    "PREVIEWABLE_MEDIA_TYPES",
    "PREVIEW_MEDIA_TYPE",
    "PagePreview",
    "PagePreviewError",
    "render_page_previews",
]
