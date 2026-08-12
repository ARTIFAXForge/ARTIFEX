from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class DocumentConversion:
    """Markdown plus the converter provenance for one document call."""

    markdown: str
    warning: str


class DocumentMarkdownConverter(Protocol):
    async def convert(
        self,
        *,
        content: bytes,
        media_type: str,
        filename: str | None,
    ) -> DocumentConversion: ...


__all__ = ["DocumentConversion", "DocumentMarkdownConverter"]
