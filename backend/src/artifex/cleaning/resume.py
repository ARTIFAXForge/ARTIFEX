from __future__ import annotations

from hashlib import sha256
import re
import unicodedata
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from artifex.cleaning.document import DocumentDecodingError, DocumentMarkdownConverter


RESUME_PARSER_VERSION = "resume-cleaner/1.2.0"
RESUME_CLEANING_SCHEMA_VERSION = "1.1.0"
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
    "项目经历": "project_experience",
    "项目经验": "project_experience",
    "skills": "skills",
    "technicalskills": "skills",
    "专业技能": "skills",
    "技能": "skills",
    "技能能力": "skills",
    "certificates": "certificate",
    "certifications": "certificate",
    "证书": "certificate",
    "证书资质": "certificate",
    "summary": "summary",
    "profile": "summary",
    "个人简介": "summary",
    "自我评价": "summary",
    "个人评价": "summary",
    "科研与竞赛": "other",
}


class EmptyResumeError(ValueError):
    """Raised when conversion produces no usable resume text."""


class ResumeSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segment_id: Annotated[str, StringConstraints(pattern=r"^seg_[a-f0-9]{16}$")]
    kind: Literal["resume_content"] = "resume_content"
    text: Annotated[str, StringConstraints(min_length=1)]
    section: ResumeSection = "other"
    position: Annotated[int, Field(ge=0)]


class ResumeCleaningResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.1.0"] = RESUME_CLEANING_SCHEMA_VERSION
    parser_version: Literal["resume-cleaner/1.2.0"] = RESUME_PARSER_VERSION
    content_hash: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    segments: Annotated[list[ResumeSegment], Field(min_length=1)]
    warnings: list[str]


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
        elif media_type in _BINARY_MEDIA_TYPES:
            conversion = await self._converter.convert(
                content=content,
                media_type=media_type,
                filename=filename,
            )
            text = conversion.markdown
            warnings = [conversion.warning]
        else:
            raise ValueError(f"不支持的简历类型: {media_type}")

        normalized = _normalize_text(
            text,
            repair_ocr_layout=warnings == ["rapidocr_conversion"],
        )
        if not normalized:
            raise EmptyResumeError("简历没有可解析的文本内容")
        segments = _build_segments(normalized)
        return ResumeCleaningResult(
            content_hash=sha256(normalized.encode("utf-8")).hexdigest(),
            segments=segments,
            warnings=warnings,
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


def _detect_section(paragraph: str) -> ResumeSection | None:
    first_line = paragraph.splitlines()[0]
    heading = unicodedata.normalize("NFKC", first_line).strip().casefold()
    heading = re.sub(r"^[#>*\-\s]+|\s+$", "", heading)
    heading_prefix = re.split(r"[:：]", heading, maxsplit=1)[0]
    compact = re.sub(r"[\s_\-/]+", "", heading_prefix)
    return _SECTION_HEADINGS.get(compact)


__all__ = [
    "EmptyResumeError",
    "RESUME_CLEANING_SCHEMA_VERSION",
    "RESUME_PARSER_VERSION",
    "ResumeCleaningResult",
    "ResumeCleaningService",
    "ResumeSection",
    "ResumeSegment",
]
