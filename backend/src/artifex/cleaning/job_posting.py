from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from enum import StrEnum
from hashlib import sha256
import re
import unicodedata
from typing import Any

from artifex.cleaning.markitdown_document import convert_html_to_markdown


SCHEMA_VERSION = "1.0.0"

_HTML_DOCTYPE_RE = re.compile(r"<!doctype\s+html\b", re.IGNORECASE)
_HTML_PAIRED_TAG_RE = re.compile(
    r"<(?P<tag>html|body|p|div|li|ul|ol|h[1-6]|section|article|script|style)"
    r"\b[^>]*>.*?</(?P=tag)\s*>",
    re.IGNORECASE | re.DOTALL,
)
_BULLET_RE = re.compile(r"^(?:(?:\d+[.)、])|[\-*•●▪◦·])\s*")
_SEPARATOR_RE = re.compile(r"^[\-=_*~·•]{3,}$")
_REMOVED_FORMAT_CHARACTERS = {"\ufeff", "\u200b", "\u200c", "\u200d", "\u2060"}


class EmptyJobPostingError(ValueError):
    """Raised when a job posting has no usable title or body after cleaning."""


class SegmentKind(StrEnum):
    TITLE = "title"
    BODY = "body"


@dataclass(frozen=True, slots=True)
class EvidenceSegment:
    segment_id: str
    kind: SegmentKind
    text: str
    source_text: str
    source_order: int


@dataclass(frozen=True, slots=True)
class JobCleaningResult:
    schema_version: str
    normalized_title: str
    normalized_text: str
    content_hash: str
    segments: tuple[EvidenceSegment, ...]
    removed_duplicate_count: int
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["segments"] = [
            {
                **segment,
                "kind": str(segment["kind"]),
            }
            for segment in value["segments"]
        ]
        value["warnings"] = list(self.warnings)
        return value


class JobPostingCleaner:
    """Normalize a raw job posting into deterministic, traceable segments."""

    def __init__(
        self,
        html_converter: Callable[..., str] | None = None,
    ) -> None:
        self._html_converter = html_converter or convert_html_to_markdown

    def clean(
        self,
        *,
        raw_text: str,
        title: str | None = None,
        content_type: str | None = None,
    ) -> JobCleaningResult:
        markdown, converted_html = self._convert_to_markdown(
            raw_text,
            content_type=content_type,
        )
        body_segments, duplicate_count = _clean_body(markdown)
        if not body_segments:
            raise EmptyJobPostingError("岗位正文清洗后为空")

        normalized_title = _normalize_line(title) if title is not None else ""
        title_source = title.strip() if title is not None else ""
        if title is None:
            title_source = body_segments[0][1]
            normalized_title = body_segments[0][2]
            body_segments = body_segments[1:]
        if not normalized_title:
            raise EmptyJobPostingError("岗位标题清洗后为空")
        if not body_segments:
            raise EmptyJobPostingError("岗位正文清洗后为空")

        segments = (
            EvidenceSegment(
                segment_id="seg_title",
                kind=SegmentKind.TITLE,
                text=normalized_title,
                source_text=title_source,
                source_order=0,
            ),
            *(
                EvidenceSegment(
                    segment_id=_segment_id(text),
                    kind=SegmentKind.BODY,
                    text=text,
                    source_text=source_text,
                    source_order=source_order,
                )
                for source_order, source_text, text in body_segments
            ),
        )
        normalized_text = "\n".join(segment.text for segment in segments[1:])
        normalized_document = f"{normalized_title}\n{normalized_text}"
        warnings = []
        if converted_html:
            warnings.append("html_markup_removed")
        if duplicate_count:
            warnings.append("duplicate_segments_removed")

        return JobCleaningResult(
            schema_version=SCHEMA_VERSION,
            normalized_title=normalized_title,
            normalized_text=normalized_text,
            content_hash=sha256(normalized_document.encode("utf-8")).hexdigest(),
            segments=segments,
            removed_duplicate_count=duplicate_count,
            warnings=tuple(warnings),
        )

    def _convert_to_markdown(
        self,
        raw_text: str,
        *,
        content_type: str | None,
    ) -> tuple[str, bool]:
        normalized_content_type = (
            content_type.split(";", maxsplit=1)[0].strip().casefold()
            if content_type is not None
            else None
        )
        is_html = normalized_content_type in {
            "text/html",
            "application/xhtml+xml",
        } or (normalized_content_type is None and _looks_like_html(raw_text))
        if not is_html:
            return raw_text, False

        return self._html_converter(raw_text), True


def _looks_like_html(value: str) -> bool:
    return (
        _HTML_DOCTYPE_RE.search(value) is not None
        or _HTML_PAIRED_TAG_RE.search(value) is not None
    )


def _clean_body(text: str) -> tuple[list[tuple[int, str, str]], int]:
    segments: list[tuple[int, str, str]] = []
    seen: set[str] = set()
    duplicate_count = 0

    for source_order, source_line in enumerate(text.split("\n"), start=1):
        normalized_line = _normalize_line(source_line)
        if not normalized_line or _SEPARATOR_RE.fullmatch(normalized_line):
            continue

        deduplication_key = normalized_line.casefold()
        if deduplication_key in seen:
            duplicate_count += 1
            continue

        seen.add(deduplication_key)
        segments.append((source_order, source_line.strip(), normalized_line))

    return segments, duplicate_count


def _normalize_line(value: str) -> str:
    value = unicodedata.normalize("NFKC", value)
    value = "".join(
        character
        for character in value
        if character not in _REMOVED_FORMAT_CHARACTERS
        and not (unicodedata.category(character) == "Cc" and character not in "\t")
    )
    value = re.sub(r"\s+", " ", value).strip()
    if _SEPARATOR_RE.fullmatch(value):
        return value
    bullet = _BULLET_RE.match(value)
    if bullet is not None:
        value = f"- {value[bullet.end() :].lstrip()}"
    return value


def _segment_id(text: str) -> str:
    digest = sha256(text.encode("utf-8")).hexdigest()[:16]
    return f"seg_{digest}"


__all__ = [
    "EmptyJobPostingError",
    "EvidenceSegment",
    "JobCleaningResult",
    "JobPostingCleaner",
    "SCHEMA_VERSION",
    "SegmentKind",
]
