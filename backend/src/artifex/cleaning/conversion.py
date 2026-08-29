from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from artifex.cleaning.layout import DocumentLayout


@dataclass(frozen=True, slots=True)
class DocumentConversion:
    """Markdown plus the converter provenance for one document call."""

    markdown: str
    warning: str
    #: Page geometry, when the converter could recover it. Stays ``None`` for
    #: formats that have no page box to point at (DOCX, plain text) — callers
    #: must degrade rather than invent coordinates.
    layout: DocumentLayout | None = None


class DocumentMarkdownConverter(Protocol):
    async def convert(
        self,
        *,
        content: bytes,
        media_type: str,
        filename: str | None,
    ) -> DocumentConversion: ...


__all__ = ["DocumentConversion", "DocumentMarkdownConverter"]
