from __future__ import annotations

from dataclasses import replace
import mimetypes
from typing import Protocol

from artifex.cleaning.job_posting import JobCleaningResult, JobPostingCleaner


_LOCAL_TEXT_MEDIA_TYPES = {
    "application/json",
    "application/markdown",
    "text/csv",
    "text/markdown",
    "text/plain",
}
_LOCAL_HTML_MEDIA_TYPES = {
    "application/xhtml+xml",
    "text/html",
}
_MARKITDOWN_DOCUMENT_MEDIA_TYPES = {
    "application/pdf",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


class UnsupportedDocumentTypeError(ValueError):
    """Raised when no safe converter is available for a document type."""


class DocumentDecodingError(ValueError):
    """Raised when a declared text document is not valid UTF-8."""


class DocumentMarkdownConverter(Protocol):
    async def convert(
        self,
        *,
        content: bytes,
        media_type: str,
        filename: str | None,
    ) -> str: ...


class DocumentCleaningService:
    """Route text and binary documents into the common job cleaning pipeline."""

    def __init__(
        self,
        cleaner: JobPostingCleaner,
        document_converter: DocumentMarkdownConverter,
    ) -> None:
        self._cleaner = cleaner
        self._document_converter = document_converter

    async def clean(
        self,
        *,
        title: str,
        content: bytes,
        filename: str | None = None,
        content_type: str | None = None,
    ) -> JobCleaningResult:
        media_type = _resolve_media_type(
            filename=filename,
            content_type=content_type,
        )

        if media_type in _LOCAL_TEXT_MEDIA_TYPES:
            text = _decode_utf8(content)
            return self._cleaner.clean(
                title=title,
                raw_text=text,
                content_type=media_type,
            )

        if media_type in _LOCAL_HTML_MEDIA_TYPES:
            html = _decode_utf8(content)
            return self._cleaner.clean(
                title=title,
                raw_text=html,
                content_type=media_type,
            )

        if media_type not in _MARKITDOWN_DOCUMENT_MEDIA_TYPES:
            raise UnsupportedDocumentTypeError(f"不支持的文件类型: {media_type}")

        markdown = await self._document_converter.convert(
            content=content,
            media_type=media_type,
            filename=filename,
        )
        result = self._cleaner.clean(
            title=title,
            raw_text=markdown,
            content_type="text/markdown",
        )
        return replace(
            result,
            warnings=(*result.warnings, "markitdown_conversion"),
        )


def _resolve_media_type(
    *,
    filename: str | None,
    content_type: str | None,
) -> str:
    if content_type is not None:
        media_type = content_type.split(";", maxsplit=1)[0].strip().casefold()
        if media_type:
            return media_type

    if filename is not None:
        guessed_type, _ = mimetypes.guess_type(filename, strict=False)
        if guessed_type is not None:
            return guessed_type.casefold()

    raise UnsupportedDocumentTypeError("必须提供可识别的 filename 或 content_type")


def _decode_utf8(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise DocumentDecodingError("文本文件必须使用 UTF-8 编码") from error


__all__ = [
    "DocumentCleaningService",
    "DocumentDecodingError",
    "DocumentMarkdownConverter",
    "UnsupportedDocumentTypeError",
]
