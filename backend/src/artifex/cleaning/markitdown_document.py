from __future__ import annotations

import asyncio
from io import BytesIO
import mimetypes
from pathlib import PurePath

from markitdown import MarkItDown, StreamInfo

from artifex.cleaning.conversion import DocumentConversion


class MarkItDownConversionError(RuntimeError):
    """Raised when MarkItDown cannot produce usable document Markdown."""


class MarkItDownDocumentConverter:
    """Convert an in-memory document to Markdown without model calls."""

    conversion_warning = "markitdown_conversion"

    async def convert(
        self,
        *,
        content: bytes,
        media_type: str,
        filename: str | None,
    ) -> DocumentConversion:
        if not content:
            raise MarkItDownConversionError("Document content is empty")

        try:
            markdown = await asyncio.to_thread(
                self._convert_sync,
                content=content,
                media_type=media_type,
                filename=filename,
            )
        except Exception as error:
            raise MarkItDownConversionError(
                f"MarkItDown failed to convert {media_type} document"
            ) from error

        if not markdown:
            raise MarkItDownConversionError("MarkItDown returned an empty document")
        return DocumentConversion(
            markdown=markdown,
            warning=self.conversion_warning,
        )

    @staticmethod
    def _convert_sync(
        *,
        content: bytes,
        media_type: str,
        filename: str | None,
    ) -> str:
        extension = (
            PurePath(filename).suffix
            if filename is not None
            else mimetypes.guess_extension(media_type, strict=False)
        )
        stream_info = StreamInfo(
            mimetype=media_type,
            extension=extension,
            filename=filename,
        )
        converter = MarkItDown(enable_plugins=False)
        result = converter.convert_stream(
            BytesIO(content),
            stream_info=stream_info,
        )
        return result.text_content.strip()


def convert_html_to_markdown(html: str) -> str:
    """Convert a trusted HTML string through the same MarkItDown pipeline."""
    result = MarkItDown(enable_plugins=False).convert_stream(
        # MarkItDown's HTML converter can fall back to a platform-dependent
        # charset when invoked from a worker thread.  The BOM makes the UTF-8
        # boundary explicit without relying on the source page's meta tags.
        BytesIO(html.encode("utf-8-sig")),
        stream_info=StreamInfo(
            mimetype="text/html",
            extension=".html",
        ),
    )
    return result.text_content.strip()


__all__ = [
    "MarkItDownConversionError",
    "MarkItDownDocumentConverter",
    "convert_html_to_markdown",
]
