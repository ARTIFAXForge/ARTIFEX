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
    r"<(?P<tag>html|body|p|div|li|ul|ol|h[1-6]|section|article|script|style"
    r"|span|table|thead|tbody|tr|td|th|a|b|strong|em|i|u|font|center|pre|blockquote"
    r"|dl|dt|dd)"
    r"\b[^>]*>.*?</(?P=tag)\s*>",
    re.IGNORECASE | re.DOTALL,
)
# 相当一部分招聘页正文只有 <span> + <br>，没有任何成对块级标签；单个 <br> 可能只是
# 正文里提到的标签名，出现两次以上才当成标记。
_HTML_LINE_BREAK_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_HTML_LINE_BREAK_MIN_COUNT = 2
_BULLET_RE = re.compile(r"^(?:(?:\d+[.)、])|[\-*•●▪◦·])\s*")
_SEPARATOR_RE = re.compile(r"^[\-=_*~·•]{3,}$")
_REMOVED_FORMAT_CHARACTERS = {"\ufeff", "\u200b", "\u200c", "\u200d", "\u2060"}
_MAX_BODY_SEGMENT_CHARS = 500
_INLINE_BULLET_MARKERS = "•●▪◦"
_SECTION_LABELS = (
    "岗位职责",
    "工作职责",
    "职位职责",
    "岗位描述",
    "工作描述",
    "职位描述",
    "岗位要求",
    "工作要求",
    "职位要求",
    "任职要求",
    "任职资格",
    "岗位资格",
    "职位资格",
    "加分项",
    "优先条件",
    "优先考虑",
)
_SECTION_LABEL_PATTERN = "|".join(
    re.escape(label) for label in sorted(_SECTION_LABELS, key=len, reverse=True)
)
_INLINE_STRUCTURE_RE = re.compile(
    rf"[{re.escape(_INLINE_BULLET_MARKERS)}]"
    rf"|\d{{1,2}}[)）、](?=\s*(?:[A-Za-z\u3400-\u9fff]|\d{{4}}届))"
    rf"|\d{{1,2}}\.(?!\s*[xX](?:\b|[.\d\u3400-\u9fff]))"
    rf"(?=\s*(?:[A-Za-z\u3400-\u9fff]|\d{{4}}届))"
    rf"|(?:{_SECTION_LABEL_PATTERN})"
    rf"(?=\s*(?:[:：]|\d{{1,2}}[.)）、]))",
    re.IGNORECASE,
)
_SENTENCE_END_RE = re.compile(r"[。！？；;!?]|(?<!\d)\.(?=\s|$)")
_CLAUSE_END_RE = re.compile(r"[，,、]")
_INLINE_BOUNDARY_PREFIXES = frozenset(":：。！？；;)]）")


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
        or len(_HTML_LINE_BREAK_RE.findall(value)) >= _HTML_LINE_BREAK_MIN_COUNT
    )


def _clean_body(text: str) -> tuple[list[tuple[int, str, str]], int]:
    segments: list[tuple[int, str, str]] = []
    seen: set[str] = set()
    duplicate_count = 0
    previous_source_order = 0

    for source_line_order, source_line in enumerate(text.split("\n"), start=1):
        for source_fragment in _split_source_line(source_line):
            normalized_line = _normalize_line(source_fragment)
            if not normalized_line or _SEPARATOR_RE.fullmatch(normalized_line):
                continue

            deduplication_key = normalized_line.casefold()
            if deduplication_key in seen:
                duplicate_count += 1
                continue

            seen.add(deduplication_key)
            source_order = max(source_line_order, previous_source_order + 1)
            segments.append((source_order, source_fragment.strip(), normalized_line))
            previous_source_order = source_order

    return segments, duplicate_count


def _split_source_line(value: str) -> list[str]:
    value = value.strip()
    if not value:
        return []

    boundaries = [0]
    for match in _INLINE_STRUCTURE_RE.finditer(value):
        position = match.start()
        if position == 0:
            continue

        marker = match.group(0)
        previous_character = value[position - 1]
        if marker[0] in _INLINE_BULLET_MARKERS or (
            previous_character.isspace()
            or previous_character in _INLINE_BOUNDARY_PREFIXES
            or any(
                value[:position].rstrip().endswith(label) for label in _SECTION_LABELS
            )
        ):
            boundaries.append(position)
    boundaries.append(len(value))

    fragments: list[str] = []
    for start, end in zip(boundaries, boundaries[1:], strict=False):
        fragment = value[start:end].strip()
        if fragment:
            fragments.extend(_split_oversized_fragment(fragment))
    return fragments


def _split_oversized_fragment(value: str) -> list[str]:
    fragments = [value]
    for delimiter in (_SENTENCE_END_RE, _CLAUSE_END_RE):
        split_fragments: list[str] = []
        for fragment in fragments:
            if _normalized_length(fragment) <= _MAX_BODY_SEGMENT_CHARS:
                split_fragments.append(fragment)
                continue
            split_fragments.extend(_pack_delimited_fragment(fragment, delimiter))
        fragments = split_fragments

    result: list[str] = []
    for fragment in fragments:
        result.extend(_hard_wrap_fragment(fragment))
    return result


def _pack_delimited_fragment(value: str, delimiter: re.Pattern[str]) -> list[str]:
    boundaries = [match.end() for match in delimiter.finditer(value)]
    if not boundaries or boundaries[-1] != len(value):
        boundaries.append(len(value))

    fragments: list[str] = []
    start = 0
    previous_end = 0
    for end in boundaries:
        if (
            previous_end > start
            and _normalized_length(value[start:end]) > _MAX_BODY_SEGMENT_CHARS
        ):
            fragments.append(value[start:previous_end].strip())
            start = previous_end
        previous_end = end

    tail = value[start:].strip()
    if tail:
        fragments.append(tail)
    return fragments


def _hard_wrap_fragment(value: str) -> list[str]:
    fragments: list[str] = []
    remaining = value.strip()
    while _normalized_length(remaining) > _MAX_BODY_SEGMENT_CHARS:
        split_at = _largest_normalized_prefix(remaining)
        whitespace = remaining.rfind(" ", 0, split_at + 1)
        if whitespace >= split_at // 2:
            split_at = whitespace
        fragments.append(remaining[:split_at].strip())
        remaining = remaining[split_at:].strip()
    if remaining:
        fragments.append(remaining)
    return fragments


def _largest_normalized_prefix(value: str) -> int:
    lower = 1
    upper = min(len(value), _MAX_BODY_SEGMENT_CHARS)
    while lower < upper:
        middle = (lower + upper + 1) // 2
        if _normalized_length(value[:middle]) <= _MAX_BODY_SEGMENT_CHARS:
            lower = middle
        else:
            upper = middle - 1
    return lower


def _normalized_length(value: str) -> int:
    return len(_normalize_line(value))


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
