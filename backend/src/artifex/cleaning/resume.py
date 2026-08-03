from __future__ import annotations

from hashlib import sha256
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from artifex.cleaning.document import DocumentDecodingError
from artifex.cleaning.markitdown_document import MarkItDownDocumentConverter


RESUME_PARSER_VERSION = "resume-cleaner/1.0.0"
RESUME_CLEANING_SCHEMA_VERSION = "1.0.0"
_BINARY_MEDIA_TYPES = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
_TEXT_MEDIA_TYPES = {"text/plain", "text/markdown"}
_PARAGRAPH_BREAK = re.compile(r"\n\s*\n+")
_WHITESPACE = re.compile(r"[ \t]+")


class EmptyResumeError(ValueError):
    """Raised when conversion produces no usable resume text."""


class ResumeSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segment_id: Annotated[str, StringConstraints(pattern=r"^seg_[a-f0-9]{16}$")]
    kind: Literal["resume_content"] = "resume_content"
    text: Annotated[str, StringConstraints(min_length=1)]


class ResumeCleaningResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0.0"] = RESUME_CLEANING_SCHEMA_VERSION
    parser_version: Literal["resume-cleaner/1.0.0"] = RESUME_PARSER_VERSION
    content_hash: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    segments: Annotated[list[ResumeSegment], Field(min_length=1)]
    warnings: list[str]


class ResumeCleaningService:
    def __init__(self, converter: MarkItDownDocumentConverter) -> None:
        self._converter = converter

    async def clean(
        self,
        *,
        content: bytes,
        media_type: str,
        filename: str,
    ) -> ResumeCleaningResult:
        if media_type in _TEXT_MEDIA_TYPES:
            try:
                text = content.decode("utf-8-sig")
            except UnicodeDecodeError as error:
                raise DocumentDecodingError("文本简历必须使用 UTF-8 编码") from error
            warnings: list[str] = []
        elif media_type in _BINARY_MEDIA_TYPES:
            text = await self._converter.convert(
                content=content,
                media_type=media_type,
                filename=filename,
            )
            warnings = ["markitdown_conversion"]
        else:
            raise ValueError(f"不支持的简历类型: {media_type}")

        normalized = _normalize_text(text)
        if not normalized:
            raise EmptyResumeError("简历没有可解析的文本内容")
        segments = _build_segments(normalized)
        return ResumeCleaningResult(
            content_hash=sha256(normalized.encode("utf-8")).hexdigest(),
            segments=segments,
            warnings=warnings,
        )


def _normalize_text(value: str) -> str:
    lines = [_WHITESPACE.sub(" ", line).strip() for line in value.splitlines()]
    return "\n".join(lines).strip()


def _build_segments(value: str) -> list[ResumeSegment]:
    paragraphs = [part.strip() for part in _PARAGRAPH_BREAK.split(value) if part.strip()]
    if not paragraphs:
        paragraphs = [value]
    segments: list[ResumeSegment] = []
    for index, paragraph in enumerate(paragraphs):
        digest = sha256(f"{index}\x1f{paragraph}".encode("utf-8")).hexdigest()[:16]
        segments.append(ResumeSegment(segment_id=f"seg_{digest}", text=paragraph))
    return segments


__all__ = [
    "EmptyResumeError",
    "RESUME_CLEANING_SCHEMA_VERSION",
    "RESUME_PARSER_VERSION",
    "ResumeCleaningResult",
    "ResumeCleaningService",
    "ResumeSegment",
]
