from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.cleaning.resume import RESUME_PARSER_VERSION
from artifex.core.query_limits import (
    MAX_QUERY_TEXT_CHARS,
    normalize_optional_query_text,
)
from artifex.extraction.resume import (
    ResumeExtractor,
    build_resume_extraction_fingerprint,
)
from artifex.models.resume import (
    Resume,
    ResumeParseRun,
    ResumeParseStage,
    ResumeParseStatus,
    transition_resume_parse_run,
)
from artifex.storage.files import ResumeFileStorage
from artifex.storage.postgres.post_commit import add_post_commit_callback
from artifex.storage.postgres.resumes import ResumeRepository, ResumeSummaryRow


_MAX_DOCX_ARCHIVE_ENTRIES = 2048
_MAX_DOCX_MEMBER_BYTES = 32 * 1024 * 1024
_MAX_DOCX_UNCOMPRESSED_BYTES = 64 * 1024 * 1024
_MAX_DOCX_COMPRESSION_RATIO = 200
_DOCX_COMPRESSION_RATIO_MIN_BYTES = 1024 * 1024


class ResumeNotFoundError(Exception):
    pass


class ResumeFileTooLargeError(ValueError):
    pass


class UnsupportedResumeTypeError(ValueError):
    pass


class InvalidResumeFileError(ValueError):
    pass


class ResumeConflictError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class ResumeAcceptedResult:
    resume_id: str
    file_name: str
    parse_status: str


@dataclass(frozen=True, slots=True)
class ResumeSummaryResult:
    resume_id: str
    file_name: str
    parse_status: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ResumePageResult:
    items: list[ResumeSummaryResult]
    page: int
    page_size: int
    total: int
    has_next: bool


@dataclass(frozen=True, slots=True)
class ResumeDetailResult:
    resume_id: str
    file_name: str
    parse_status: str
    candidate_profile: dict[str, Any] | None
    warnings: list[str]
    failure: dict[str, str] | None


@dataclass(frozen=True, slots=True)
class ResumeArchiveResult:
    resume_id: str
    status: str


class ResumeService:
    def __init__(
        self,
        repository: ResumeRepository,
        session: AsyncSession,
        file_storage: ResumeFileStorage,
        extractor: ResumeExtractor,
        max_file_size_bytes: int,
    ) -> None:
        self._repository = repository
        self._session = session
        self._file_storage = file_storage
        self._extractor = extractor
        self.max_file_size_bytes = max_file_size_bytes

    @staticmethod
    def _summary_result(row: ResumeSummaryRow) -> ResumeSummaryResult:
        return ResumeSummaryResult(
            resume_id=row.resume_id,
            file_name=row.file_name,
            parse_status=row.parse_status,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        keyword: str | None = None,
        status: ResumeParseStatus | None = None,
    ) -> ResumePageResult:
        keyword = normalize_optional_query_text(
            keyword,
            field_name="keyword",
            max_length=MAX_QUERY_TEXT_CHARS,
        )
        rows, total = await self._repository.list(
            page=page,
            page_size=page_size,
            keyword=keyword,
            status=status,
        )
        return ResumePageResult(
            items=[self._summary_result(row) for row in rows],
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )

    async def create(
        self,
        *,
        file_name: str | None,
        declared_content_type: str | None,
        content: bytes,
    ) -> ResumeAcceptedResult:
        safe_name = _safe_file_name(file_name)
        if not content:
            raise InvalidResumeFileError("简历文件不能为空")
        if len(content) > self.max_file_size_bytes:
            raise ResumeFileTooLargeError("简历文件超过大小限制")
        media_type = _detect_content_type(content, safe_name)
        resume_id = f"resume_{uuid4().hex}"
        parse_run_id = f"rprun_{uuid4().hex}"
        file_hash = sha256(content).hexdigest()
        object_key = self._file_storage.object_key(resume_id, media_type)
        fingerprint = build_resume_extraction_fingerprint(
            content_hash=file_hash,
            model_name=self._extractor.model_name,
            runtime_provider=self._extractor.runtime_provider,
            endpoint_hostname=self._extractor.endpoint_hostname,
            output_strategy=self._extractor.output_strategy,
            runtime_version=self._extractor.runtime_version,
            graph_version=self._extractor.graph_version,
            prompt_version=self._extractor.prompt_version,
            schema_version=self._extractor.schema_version,
            extractor_version=self._extractor.extractor_version,
        )
        await self._file_storage.save(object_key, content)
        try:
            self._repository.add_resume(
                Resume(
                    resume_id=resume_id,
                    original_file_name=safe_name,
                    declared_content_type=declared_content_type,
                    detected_content_type=media_type,
                    file_size=len(content),
                    file_sha256=file_hash,
                    object_key=object_key,
                )
            )
            self._repository.add_parse_run(
                ResumeParseRun(
                    parse_run_id=parse_run_id,
                    resume_id=resume_id,
                    run_no=1,
                    status=ResumeParseStatus.PENDING.value,
                    attempt_count=0,
                    stage=ResumeParseStage.QUEUED.value,
                    progress=Decimal("0"),
                    completed_stages=[],
                    stage_updated_at=datetime.now(UTC),
                    state_version=0,
                    # Kept only as a compatibility marker; it no longer
                    # controls parsing or exposes an API option.
                    skill_review_mode="auto",
                    model_name=self._extractor.model_name,
                    parser_version=RESUME_PARSER_VERSION,
                    prompt_version=self._extractor.prompt_version,
                    schema_version=self._extractor.schema_version,
                    extractor_version=self._extractor.extractor_version,
                    extraction_fingerprint=fingerprint,
                    warnings=[],
                )
            )
            await self._repository.flush()
        except BaseException as error:
            await self._session.rollback()
            await self._file_storage.delete(object_key)
            if isinstance(error, IntegrityError):
                raise ResumeConflictError from error
            raise
        return ResumeAcceptedResult(
            resume_id=resume_id,
            file_name=safe_name,
            parse_status=ResumeParseStatus.PENDING.value,
        )

    async def get(self, resume_id: str) -> ResumeDetailResult:
        resume = await self._repository.get_active(resume_id)
        if resume is None:
            raise ResumeNotFoundError(resume_id)
        run = await self._repository.get_latest_run(resume_id)
        if run is None:
            raise ResumeNotFoundError(resume_id)

        profile = dict(run.parsed_result) if run.parsed_result is not None else None
        if profile is not None:
            profile["skills"] = await self._build_skills(run.parse_run_id, run)
        failure = None
        if run.status == ResumeParseStatus.FAILED.value:
            failure = {
                "code": run.error_code or "RESUME_PARSE_FAILED",
                "message": run.error_message or "简历解析失败",
            }
        return ResumeDetailResult(
            resume_id=resume.resume_id,
            file_name=resume.original_file_name,
            parse_status=run.status,
            candidate_profile=profile,
            warnings=list(run.warnings or []),
            failure=failure,
        )

    async def delete(self, resume_id: str) -> None:
        resume = await self._repository.get_for_update(resume_id)
        if resume is None or resume.deleted_at is not None:
            raise ResumeNotFoundError(resume_id)
        await self._repository.hard_delete(resume)
        add_post_commit_callback(
            self._session,
            lambda: self._file_storage.delete(resume.object_key),
        )

    async def archive(self, resume_id: str) -> ResumeArchiveResult:
        resume = await self._repository.get_for_update(resume_id)
        if resume is None or resume.deleted_at is not None:
            raise ResumeNotFoundError(resume_id)
        run = await self._repository.get_latest_run(
            resume_id,
            for_update=True,
        )
        archived_at = datetime.now(UTC)
        if run is not None and run.status in {
            ResumeParseStatus.PENDING.value,
            ResumeParseStatus.RUNNING.value,
        }:
            transition_resume_parse_run(
                run,
                status=ResumeParseStatus.CANCELLED,
                stage=ResumeParseStage.CANCELLED,
                progress=run.progress or Decimal("0"),
                changed_at=archived_at,
            )
            run.finished_at = archived_at
            run.locked_by = None
            run.locked_until = None
        resume.deleted_at = archived_at
        await self._repository.flush()
        return ResumeArchiveResult(resume_id=resume.resume_id, status="archived")

    async def unarchive(self, resume_id: str) -> ResumeArchiveResult:
        resume = await self._repository.get_for_update(resume_id)
        if resume is None:
            raise ResumeNotFoundError(resume_id)
        if resume.deleted_at is None:
            return ResumeArchiveResult(resume_id=resume.resume_id, status="active")
        run = await self._repository.get_latest_run(
            resume_id,
            for_update=True,
        )
        if run is not None and run.status == ResumeParseStatus.CANCELLED.value:
            await self._repository.delete_run_skills(run.parse_run_id)
            transition_resume_parse_run(
                run,
                status=ResumeParseStatus.PENDING,
                stage=ResumeParseStage.QUEUED,
                progress=Decimal("0"),
                completed_stages=[],
            )
            run.cleaning_result = None
            run.cleaned_content_hash = None
            run.parsed_result = None
            run.overall_confidence = None
            run.warnings = []
            run.input_tokens = None
            run.output_tokens = None
            run.latency_ms = None
            run.error_code = None
            run.error_message = None
            run.locked_by = None
            run.locked_until = None
            run.started_at = None
            run.finished_at = None
        resume.deleted_at = None
        resume.purge_after = None
        await self._repository.flush()
        return ResumeArchiveResult(resume_id=resume.resume_id, status="active")

    async def _build_skills(
        self, parse_run_id: str, run: ResumeParseRun
    ) -> list[dict[str, Any]]:
        rows = await self._repository.list_run_skills(parse_run_id)
        resume_skill_ids = [
            row.resume_skill_id for row in rows if row.resume_skill_id is not None
        ]
        mappings = await self._repository.list_mappings(resume_skill_ids)
        mappings_by_skill: dict[str, list[dict[str, Any]]] = {}
        for mapping in mappings:
            mappings_by_skill.setdefault(mapping.resume_skill_id, []).append(
                {
                    "skill_id": mapping.job_skill_id,
                    "mapping_type": mapping.mapping_type,
                    "confidence": float(mapping.confidence),
                }
            )
        for row in rows:
            canonical_skill_id = getattr(row, "canonical_skill_id", None)
            if not isinstance(canonical_skill_id, str) or not canonical_skill_id:
                continue
            existing = mappings_by_skill.setdefault(row.resume_skill_id or "", [])
            if any(item["skill_id"] == canonical_skill_id for item in existing):
                continue
            existing.insert(
                0,
                {
                    "skill_id": canonical_skill_id,
                    "mapping_type": "exact",
                    "confidence": float(row.confidence),
                },
            )
        segment_text = {
            segment["segment_id"]: segment["text"]
            for segment in (run.cleaning_result or {}).get("segments", [])
            if "segment_id" in segment and "text" in segment
        }
        return [
            {
                "resume_skill_id": row.resume_skill_id,
                "skill_name": row.extracted_name,
                "category": row.extracted_category,
                "level": row.level,
                "experience_months": row.experience_months,
                "confidence": float(row.confidence),
                "evidence_segment_ids": list(row.evidence_segment_ids),
                "evidence_text": "\n".join(
                    segment_text[segment_id]
                    for segment_id in row.evidence_segment_ids
                    if segment_id in segment_text
                ),
                "resolution_status": row.resolution_status,
                "resolution_method": row.resolution_method,
                "mapped_job_skills": mappings_by_skill.get(
                    row.resume_skill_id or "", []
                ),
            }
            for row in rows
        ]


def _safe_file_name(value: str | None) -> str:
    if value is None or not value.strip():
        raise InvalidResumeFileError("必须提供简历文件名")
    name = Path(value.replace("\\", "/")).name.strip()
    if not name or "\x00" in name or len(name) > 500:
        raise InvalidResumeFileError("简历文件名不合法")
    return name


def _detect_content_type(content: bytes, file_name: str) -> str:
    extension = Path(file_name).suffix.casefold()
    if content.startswith(b"%PDF-"):
        if extension != ".pdf":
            raise UnsupportedResumeTypeError("文件扩展名与 PDF 内容不一致")
        return "application/pdf"
    if content.startswith(b"PK"):
        try:
            with ZipFile(BytesIO(content)) as archive:
                names = _validated_docx_names(archive)
        except BadZipFile as error:
            raise InvalidResumeFileError("DOCX 文件已损坏") from error
        if "word/document.xml" in names and "[Content_Types].xml" in names:
            if extension != ".docx":
                raise UnsupportedResumeTypeError("文件扩展名与 DOCX 内容不一致")
            return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    image_signatures = {
        ".jpg": ((b"\xff\xd8\xff",), "image/jpeg"),
        ".jpeg": ((b"\xff\xd8\xff",), "image/jpeg"),
        ".png": ((b"\x89PNG\r\n\x1a\n",), "image/png"),
        ".tif": ((b"II*\x00", b"MM\x00*"), "image/tiff"),
        ".tiff": ((b"II*\x00", b"MM\x00*"), "image/tiff"),
        ".webp": ((b"RIFF",), "image/webp"),
    }
    if extension in image_signatures:
        signatures, media_type = image_signatures[extension]
        if not content.startswith(signatures) or (
            media_type == "image/webp" and content[8:12] != b"WEBP"
        ):
            raise UnsupportedResumeTypeError("文件扩展名与图片内容不一致")
        return media_type
    if extension in {".txt", ".md"}:
        try:
            content.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise InvalidResumeFileError("文本简历必须使用 UTF-8 编码") from error
        return "text/markdown" if extension == ".md" else "text/plain"
    raise UnsupportedResumeTypeError("仅支持 PDF、DOCX、TXT、Markdown 和图片简历")


def _validated_docx_names(archive: ZipFile) -> set[str]:
    entries = archive.infolist()
    if len(entries) > _MAX_DOCX_ARCHIVE_ENTRIES:
        raise InvalidResumeFileError("DOCX 压缩包条目数量超过安全限制")

    names: set[str] = set()
    total_uncompressed_bytes = 0
    for entry in entries:
        normalized_name = entry.filename.replace("\\", "/")
        path = PurePosixPath(normalized_name)
        if (
            not normalized_name
            or "\x00" in normalized_name
            or path.is_absolute()
            or ".." in path.parts
        ):
            raise InvalidResumeFileError("DOCX 压缩包包含不安全路径")
        if normalized_name in names:
            raise InvalidResumeFileError("DOCX 压缩包包含重复路径")
        names.add(normalized_name)
        if entry.flag_bits & 0x1:
            raise InvalidResumeFileError("DOCX 压缩包不能包含加密条目")
        unix_file_type = (entry.external_attr >> 16) & 0o170000
        if unix_file_type == 0o120000:
            raise InvalidResumeFileError("DOCX 压缩包不能包含符号链接")
        if entry.is_dir():
            continue
        if entry.file_size > _MAX_DOCX_MEMBER_BYTES:
            raise InvalidResumeFileError("DOCX 单个解压条目超过安全限制")
        total_uncompressed_bytes += entry.file_size
        if total_uncompressed_bytes > _MAX_DOCX_UNCOMPRESSED_BYTES:
            raise InvalidResumeFileError("DOCX 解压后大小超过安全限制")
        if (
            entry.file_size >= _DOCX_COMPRESSION_RATIO_MIN_BYTES
            and entry.file_size
            > max(entry.compress_size, 1) * _MAX_DOCX_COMPRESSION_RATIO
        ):
            raise InvalidResumeFileError("DOCX 条目压缩比超过安全限制")
    return names


__all__ = [
    "InvalidResumeFileError",
    "ResumeAcceptedResult",
    "ResumeArchiveResult",
    "ResumeConflictError",
    "ResumeDetailResult",
    "ResumeFileTooLargeError",
    "ResumeNotFoundError",
    "ResumePageResult",
    "ResumeSummaryResult",
    "ResumeService",
    "UnsupportedResumeTypeError",
]
