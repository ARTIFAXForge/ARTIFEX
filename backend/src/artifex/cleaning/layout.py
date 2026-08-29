"""Page geometry recovered from a converted document.

The markdown converters throw layout away by design: extraction only needs the
text.  The review workbench, though, has to show the operator *where on the page*
a piece of evidence came from, so the converters now hand back this second,
optional artefact alongside the markdown.

Coordinates are normalised to ``0..1`` against the page box with the origin at
the **top-left**, which is what a browser overlay wants.  Callers therefore never
need to know the render scale, the DPI, or whether PDF user space put the origin
at the bottom.  ``width``/``height`` on the page are kept in their source units
purely so a viewer can reproduce the aspect ratio.

``source`` is provenance, not decoration: ``digital_pdf`` boxes come from the
PDF's own text layer and are exact, while ``ocr`` boxes are a model's guess.  The
UI is expected to say which one it is rather than presenting both as equal.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


LAYOUT_SCHEMA_VERSION = "1.0.0"

#: A layout is only worth persisting when it can be tied back to page images we
#: also rendered, so both share this ceiling.
MAX_LAYOUT_PAGES = 30

LayoutSource = Literal["digital_pdf", "ocr"]

NormalizedCoordinate = Annotated[float, Field(ge=0.0, le=1.0)]


class LayoutLine(BaseModel):
    """One recognised line of text and the box it occupies on its page."""

    model_config = ConfigDict(extra="forbid")

    text: Annotated[str, StringConstraints(min_length=1)]
    left: NormalizedCoordinate
    top: NormalizedCoordinate
    width: NormalizedCoordinate
    height: NormalizedCoordinate

    @property
    def right(self) -> float:
        return self.left + self.width

    @property
    def bottom(self) -> float:
        return self.top + self.height


class LayoutPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: 1-based, matching what the operator sees in a page picker.
    page_no: Annotated[int, Field(ge=1)]
    #: Source units (PDF points, or pixels for a bare image). Aspect ratio only.
    width: Annotated[float, Field(gt=0)]
    height: Annotated[float, Field(gt=0)]
    lines: list[LayoutLine]


class DocumentLayout(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0.0"] = LAYOUT_SCHEMA_VERSION
    source: LayoutSource
    pages: Annotated[list[LayoutPage], Field(min_length=1)]

    def page(self, page_no: int) -> LayoutPage | None:
        for page in self.pages:
            if page.page_no == page_no:
                return page
        return None


def normalized_line(
    *,
    text: str,
    left: float,
    top: float,
    right: float,
    bottom: float,
    page_width: float,
    page_height: float,
) -> LayoutLine | None:
    """Build a line from absolute box edges, or ``None`` if it is unusable.

    Degenerate boxes (zero area, non-finite values, or edges the converter
    reported inverted) are dropped rather than clamped into a plausible-looking
    rectangle: a wrong highlight is worse than a missing one.
    """

    if page_width <= 0 or page_height <= 0:
        return None
    stripped = text.strip()
    if not stripped:
        return None
    values = (left, top, right, bottom)
    if not all(value == value and value not in (float("inf"), float("-inf")) for value in values):
        return None
    if right <= left or bottom <= top:
        return None

    normalized_left = max(0.0, min(1.0, left / page_width))
    normalized_top = max(0.0, min(1.0, top / page_height))
    normalized_right = max(0.0, min(1.0, right / page_width))
    normalized_bottom = max(0.0, min(1.0, bottom / page_height))
    width = normalized_right - normalized_left
    height = normalized_bottom - normalized_top
    if width <= 0 or height <= 0:
        return None

    return LayoutLine(
        text=stripped,
        left=normalized_left,
        top=normalized_top,
        width=width,
        height=height,
    )


__all__ = [
    "LAYOUT_SCHEMA_VERSION",
    "MAX_LAYOUT_PAGES",
    "DocumentLayout",
    "LayoutLine",
    "LayoutPage",
    "LayoutSource",
    "normalized_line",
]
