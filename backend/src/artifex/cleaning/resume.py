from __future__ import annotations

from hashlib import sha256
import re
import unicodedata
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from artifex.cleaning.document import DocumentDecodingError, DocumentMarkdownConverter
from artifex.cleaning.layout import DocumentLayout, LayoutSource


RESUME_PARSER_VERSION = "resume-cleaner/1.3.0"
RESUME_CLEANING_SCHEMA_VERSION = "1.2.0"
_BINARY_MEDIA_TYPES = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "image/jpeg",
    "image/png",
    "image/tiff",
    "image/webp",
}
_TEXT_MEDIA_TYPES = {"text/plain", "text/markdown"}
_PARAGRAPH_BREAK = re.compile(r"\n\s*\n+")
_WHITESPACE = re.compile(r"[ \t]+")
_OCR_SQUARE_BULLET = re.compile(r"^□\s*")
_OCR_STRUCTURAL_START = re.compile(r"^(?:[-#|]|\d+[.)、]|\d{4}[./-])")
_OCR_SOFT_WRAP_MIN_ALNUM = 20
ResumeSection = Literal[
    "education",
    "work_experience",
    "project_experience",
    "skills",
    "certificate",
    "summary",
    "other",
]
_SECTION_HEADINGS: dict[str, ResumeSection] = {
    "education": "education",
    "educationbackground": "education",
    "教育经历": "education",
    "教育背景": "education",
    "workexperience": "work_experience",
    "employmenthistory": "work_experience",
    "工作经历": "work_experience",
    "工作经验": "work_experience",
    "实习经历": "work_experience",
    "projectexperience": "project_experience",
    "projects": "project_experience",
    "project": "project_experience",
    "项目经历": "project_experience",
    "项目经验": "project_experience",
    "项目实践": "project_experience",
    "internship": "work_experience",
    "skills": "skills",
    "technicalskills": "skills",
    "专业技能": "skills",
    "技能": "skills",
    "技能能力": "skills",
    "certificates": "certificate",
    "certifications": "certificate",
    "证书": "certificate",
    "证书资质": "certificate",
    "学历": "education",
    "summary": "summary",
    "profile": "summary",
    "个人简介": "summary",
    "自我评价": "summary",
    "个人评价": "summary",
    "科研与竞赛": "other",
}


class EmptyResumeError(ValueError):
    """Raised when conversion produces no usable resume text."""


class SegmentBox(BaseModel):
    """Where one segment sits on its page, in normalised top-left coordinates."""

    model_config = ConfigDict(extra="forbid")

    page_no: Annotated[int, Field(ge=1)]
    left: Annotated[float, Field(ge=0.0, le=1.0)]
    top: Annotated[float, Field(ge=0.0, le=1.0)]
    width: Annotated[float, Field(gt=0.0, le=1.0)]
    height: Annotated[float, Field(gt=0.0, le=1.0)]


class ResumeSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segment_id: Annotated[str, StringConstraints(pattern=r"^seg_[a-f0-9]{16}$")]
    kind: Literal["resume_content"] = "resume_content"
    text: Annotated[str, StringConstraints(min_length=1)]
    section: ResumeSection = "other"
    position: Annotated[int, Field(ge=0)]
    #: Only present when the converter recovered geometry *and* this segment's
    #: text could be traced back to it. Absent means "we do not know where this
    #: came from" — never a guess.
    box: SegmentBox | None = None


class ResumeCleaningPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_no: Annotated[int, Field(ge=1)]
    width: Annotated[float, Field(gt=0)]
    height: Annotated[float, Field(gt=0)]


class ResumeCleaningResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.2.0"] = RESUME_CLEANING_SCHEMA_VERSION
    parser_version: Literal["resume-cleaner/1.3.0"] = RESUME_PARSER_VERSION
    content_hash: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    segments: Annotated[list[ResumeSegment], Field(min_length=1)]
    warnings: list[str]
    #: Page boxes for the pages the segments refer to, so a viewer can size its
    #: overlay without re-opening the source document.
    pages: list[ResumeCleaningPage] = []
    #: ``digital_pdf`` boxes are exact; ``ocr`` boxes are a model's guess. Null
    #: when no geometry was recovered at all.
    layout_source: LayoutSource | None = None


class ResumeCleaningService:
    def __init__(self, converter: DocumentMarkdownConverter) -> None:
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
            # Plain text has no page box to point at.
            layout: DocumentLayout | None = None
        elif media_type in _BINARY_MEDIA_TYPES:
            conversion = await self._converter.convert(
                content=content,
                media_type=media_type,
                filename=filename,
            )
            text = conversion.markdown
            warnings = [conversion.warning]
            layout = conversion.layout
        else:
            raise ValueError(f"不支持的简历类型: {media_type}")

        normalized = _normalize_text(
            text,
            repair_ocr_layout=warnings == ["rapidocr_conversion"],
        )
        if not normalized:
            raise EmptyResumeError("简历没有可解析的文本内容")
        segments = _build_segments(normalized)
        segments = _attach_boxes(segments, layout)
        return ResumeCleaningResult(
            content_hash=sha256(normalized.encode("utf-8")).hexdigest(),
            segments=segments,
            warnings=warnings,
            pages=(
                [
                    ResumeCleaningPage(
                        page_no=page.page_no, width=page.width, height=page.height
                    )
                    for page in layout.pages
                ]
                if layout is not None
                else []
            ),
            layout_source=layout.source if layout is not None else None,
        )


def _normalize_text(value: str, *, repair_ocr_layout: bool = False) -> str:
    lines = [_WHITESPACE.sub(" ", line).strip() for line in value.splitlines()]
    normalized = "\n".join(lines).strip()
    return _repair_ocr_layout(normalized) if repair_ocr_layout else normalized


def _repair_ocr_layout(value: str) -> str:
    paragraphs = [
        _OCR_SQUARE_BULLET.sub("- ", part.strip())
        for part in _PARAGRAPH_BREAK.split(value)
        if part.strip()
    ]
    repaired: list[str] = []
    for paragraph in paragraphs:
        if repaired and _is_ocr_soft_wrap(repaired[-1], paragraph):
            repaired[-1] += paragraph
        else:
            repaired.append(paragraph)
    return "\n\n".join(repaired)


def _is_ocr_soft_wrap(previous: str, current: str) -> bool:
    if _detect_section(previous) is not None or _detect_section(current) is not None:
        return False
    if _OCR_STRUCTURAL_START.match(current):
        return False
    previous_alnum = sum(character.isalnum() for character in previous)
    return (
        previous_alnum >= _OCR_SOFT_WRAP_MIN_ALNUM
        and _is_cjk(previous[-1])
        and _is_cjk(current[0])
    )


def _is_cjk(character: str) -> bool:
    return "\u3400" <= character <= "\u9fff"


def _build_segments(value: str) -> list[ResumeSegment]:
    paragraphs = [
        part.strip() for part in _PARAGRAPH_BREAK.split(value) if part.strip()
    ]
    if not paragraphs:
        paragraphs = [value]
    segments: list[ResumeSegment] = []
    current_section: ResumeSection = "other"
    for index, paragraph in enumerate(paragraphs):
        detected_section = _detect_section(paragraph)
        if detected_section is not None:
            current_section = detected_section
        digest = sha256(f"{index}\x1f{paragraph}".encode("utf-8")).hexdigest()[:16]
        segments.append(
            ResumeSegment(
                segment_id=f"seg_{digest}",
                text=paragraph,
                section=current_section,
                position=index,
            )
        )
    return segments


def _match_key(value: str) -> str:
    """Collapse a string to what survives both conversion and normalisation.

    The converter emits lines; the cleaner then joins, re-wraps and strips them
    into paragraphs. Whitespace is therefore not comparable between the two, and
    CJK text may lose the spaces OCR inserted between runs. Dropping whitespace
    and case entirely leaves a key that still matches on real content.
    """

    return re.sub(r"\s+", "", value).casefold()


def _attach_boxes(
    segments: list[ResumeSegment], layout: DocumentLayout | None
) -> list[ResumeSegment]:
    """Tie each segment to the page region its text was recognised in.

    A segment is matched to the layout lines whose text it contains. The union
    of those lines' boxes becomes the segment box, restricted to the single page
    that contributed the most lines — a highlight has to live on one page, and
    spanning a page break is rare enough that picking the dominant page beats
    inventing a box that covers neither.

    Segments that match nothing keep ``box=None``. That is the honest outcome for
    headings the converter merged, text the cleaner rewrote, or documents with no
    geometry at all.
    """

    if layout is None:
        return segments

    keyed_lines: list[tuple[str, int, object]] = []
    for page in layout.pages:
        for line in page.lines:
            key = _match_key(line.text)
            if key:
                keyed_lines.append((key, page.page_no, line))
    if not keyed_lines:
        return segments

    attached: list[ResumeSegment] = []
    for segment in segments:
        segment_key = _match_key(segment.text)
        if not segment_key:
            attached.append(segment)
            continue
        by_page: dict[int, list[object]] = {}
        for key, page_no, line in keyed_lines:
            if key in segment_key:
                by_page.setdefault(page_no, []).append(line)
        if not by_page:
            attached.append(segment)
            continue
        page_no, lines = max(by_page.items(), key=lambda item: len(item[1]))
        left = min(line.left for line in lines)  # type: ignore[attr-defined]
        top = min(line.top for line in lines)  # type: ignore[attr-defined]
        right = max(line.right for line in lines)  # type: ignore[attr-defined]
        bottom = max(line.bottom for line in lines)  # type: ignore[attr-defined]
        width = min(1.0, right) - left
        height = min(1.0, bottom) - top
        if width <= 0 or height <= 0:
            attached.append(segment)
            continue
        attached.append(
            segment.model_copy(
                update={
                    "box": SegmentBox(
                        page_no=page_no,
                        left=left,
                        top=top,
                        width=width,
                        height=height,
                    )
                }
            )
        )
    return attached


_HEADING_DECORATION = re.compile(r"^[#>*_\-\s•·]+|\s+$")
#: 简历标题常带序号，如 "一、项目经历"、"2. 教育背景"。
_HEADING_NUMBERING = re.compile(
    r"^(?:[一二三四五六七八九十百]+|\d{1,3})\s*[、.．)）：:]?\s*"
)
_HEADING_TRAILING_LATIN = re.compile(r"[a-z0-9]+$")


def _detect_section(paragraph: str) -> ResumeSection | None:
    first_line = paragraph.splitlines()[0]
    heading = unicodedata.normalize("NFKC", first_line).strip().casefold()
    heading = _HEADING_DECORATION.sub("", heading)
    heading = _HEADING_NUMBERING.sub("", heading, count=1)
    heading_prefix = re.split(r"[:：|]", heading, maxsplit=1)[0]
    compact = re.sub(r"[\s_\-/*•·]+", "", heading_prefix)
    section = _SECTION_HEADINGS.get(compact)
    if section is not None:
        return section
    # 双语标题折叠成中文前缀，如 "项目经历Project Experience"。
    cjk_prefix = _HEADING_TRAILING_LATIN.sub("", compact)
    if cjk_prefix and cjk_prefix != compact:
        return _SECTION_HEADINGS.get(cjk_prefix)
    return None


__all__ = [
    "EmptyResumeError",
    "RESUME_CLEANING_SCHEMA_VERSION",
    "RESUME_PARSER_VERSION",
    "ResumeCleaningPage",
    "ResumeCleaningResult",
    "ResumeCleaningService",
    "ResumeSection",
    "ResumeSegment",
    "SegmentBox",
]
