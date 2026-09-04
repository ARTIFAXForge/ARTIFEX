from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import uuid4
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, func, or_, select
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
from artifex.models.job import Job
from artifex.models.matching import MatchResult
from artifex.models.resume import (
    RESUME_PARSE_PROCESSING_STAGES,
    Resume,
    ResumeParseRun,
    ResumeParseStage,
    ResumeParseStatus,
    ResumeReview,
    ResumeReviewStatus,
    ResumeRunSkill,
    ResumeRunSkillReviewStatus,
    ResumeWorkflowDisposition,
    WORKBENCH_VISIBLE_DISPOSITIONS,
    transition_resume_parse_run,
)
from artifex.ontology.resume_skill import normalize_resume_skill_name
from artifex.ontology.skill import normalize_ontology_name
from artifex.storage.files import ResumeFileStorage
from artifex.storage.postgres.jobs import JobRepository
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.post_commit import (
    add_post_commit_callback,
    add_rollback_callback,
)
from artifex.storage.postgres.resumes import ResumeRepository, ResumeSummaryRow
from artifex.storage.postgres.workspace_scope import get_workspace_scope


_MAX_DOCX_ARCHIVE_ENTRIES = 2048
_MAX_DOCX_MEMBER_BYTES = 32 * 1024 * 1024
_MAX_DOCX_UNCOMPRESSED_BYTES = 64 * 1024 * 1024
_MAX_DOCX_COMPRESSION_RATIO = 200
_DOCX_COMPRESSION_RATIO_MIN_BYTES = 1024 * 1024
_MAX_MANUAL_RETRIES = 3
# 工作台聚合接口一次最多物化多少份简历。没有上限时 /queue、/stats/today、/talents
# 会把整个工作区的活跃简历读进内存；超出上限的部分不再静默丢弃，而是通过
# snapshot_truncated 明确告诉前端「这只是最近的一段快照」。
WORKBENCH_SNAPSHOT_LIMIT = 500
# 人工编辑器暴露的结构化字段，按集合分组。字段名与抽取结果、adapters.ts 的读取
# 别名首选键一致，编辑一次之后前端读到的仍是同一批键。
EDUCATION_EDIT_FIELDS = (
    "school",
    "major",
    "degree",
    "start_date",
    "end_date",
    "description",
)
WORK_EXPERIENCE_EDIT_FIELDS = (
    "company",
    "title",
    "start_date",
    "end_date",
    "description",
)
PROJECT_EXPERIENCE_EDIT_FIELDS = (
    "project_name",
    "role",
    "start_date",
    "end_date",
    "description",
)
_STAGE_LABELS = {
    ResumeParseStage.QUEUED.value: "等待解析",
    ResumeParseStage.SOURCE_LOADING.value: "读取源文件",
    ResumeParseStage.TEXT_EXTRACTION.value: "提取文本",
    ResumeParseStage.CLEANING.value: "清洗与分段",
    ResumeParseStage.SKILL_RECALL.value: "召回技能候选",
    ResumeParseStage.LLM_EXTRACTION.value: "AI 结构化解析",
    ResumeParseStage.POST_PROCESSING.value: "交叉校验",
    ResumeParseStage.PERSISTING.value: "保存解析结果",
    ResumeParseStage.COMPLETED.value: "解析完成",
    ResumeParseStage.CANCELLED.value: "已取消",
    ResumeParseStage.FAILED.value: "解析失败",
}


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


class ResumeInvalidStateError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class ResumeReviewConflictError(ResumeInvalidStateError):
    def __init__(self, message: str = "简历版本已变化，请刷新后重试") -> None:
        super().__init__("REVIEW_CONFLICT", message)


class ResumeReviewPendingError(ResumeInvalidStateError):
    def __init__(self, pending_count: int) -> None:
        super().__init__("REVIEW_PENDING", f"仍有 {pending_count} 项待确认")
        self.pending_count = pending_count


class ResumeReviewTargetNotFoundError(ResumeNotFoundError):
    pass


@dataclass(frozen=True, slots=True)
class ResumeAcceptedResult:
    resume_id: str
    file_name: str
    parse_status: str
    parse_run_id: str | None = None
    run_no: int = 1


@dataclass(frozen=True, slots=True)
class ResumeRunStateResult:
    parse_run_id: str
    run_no: int
    parse_status: str
    stage: str
    stage_label: str
    progress: float
    completed_stages: list[str]
    stage_updated_at: datetime
    state_version: int
    attempt_count: int
    retry_count: int
    max_retries: int
    retryable: bool
    latency_ms: int | None
    started_at: datetime | None
    finished_at: datetime | None
    review_status: str | None
    review_revision: int | None
    target_job_id: str | None
    normalize_skills: bool
    hallucination_guard: bool
    auto_confirm_threshold: float
    trigger: str


@dataclass(frozen=True, slots=True)
class ResumeSummaryResult:
    resume_id: str
    file_name: str
    parse_status: str
    created_at: datetime
    updated_at: datetime
    candidate_name: str | None = None
    overall_confidence: float | None = None
    skill_count: int | None = None
    pending_count: int | None = None
    latest_run: ResumeRunStateResult | None = None
    #: 归档时间；未归档为 None。解析记录的档案视图按它排序与展示。
    archived_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ResumePageResult:
    items: list[ResumeSummaryResult]
    page: int
    page_size: int
    total: int
    has_next: bool


@dataclass(frozen=True, slots=True)
class TalentSummaryResult:
    resume_id: str
    candidate_name: str
    file_name: str
    top_skills: list[str]
    skill_total: int
    confidence: float | None
    manual_confirmed: bool
    # 简历导入（上传）时间，不是解析运行时间。
    imported_at: datetime


@dataclass(frozen=True, slots=True)
class TalentSnapshotResult:
    items: list[TalentSummaryResult]
    snapshot_limit: int
    snapshot_truncated: bool


@dataclass(frozen=True, slots=True)
class ResumeDetailResult:
    resume_id: str
    file_name: str
    parse_status: str
    candidate_profile: dict[str, Any] | None
    warnings: list[str]
    failure: dict[str, str] | None
    pending_count: int | None = None
    review_status: str | None = None
    review_revision: int | None = None
    latest_run: ResumeRunStateResult | None = None
    candidate_name: str | None = None
    basic_fields: list[dict[str, Any]] | None = None
    experiences: list[dict[str, Any]] | None = None
    educations: list[dict[str, Any]] | None = None
    projects: list[dict[str, Any]] | None = None
    # 尚未被人逐项确认的履历项数量。与 pending_count 分开：pending_count 是
    # 「有证据说明必须人工介入」的阻塞项（低置信 / 未归一技能），
    # unreviewed_count 只是「还没人点过确认」，不阻塞入库。
    unreviewed_count: int | None = None
    confirmation_source: str | None = None
    # 页面预览与坐标标注。解析时没有恢复出版面几何（DOCX、纯文本，或 OCR 没有
    # 给出框）时两者都为空，视图退回纯文本证据，不伪造页面。
    pages: list[dict[str, Any]] = field(default_factory=list)
    evidence_boxes: list[dict[str, Any]] = field(default_factory=list)
    layout_source: str | None = None
    #: 归档时间；未归档为 None。非空即表示这条记录是只读档案。
    archived_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ResumeReviewMutationResult:
    pending_count: int
    review_revision: int
    review_status: str
    unreviewed_count: int = 0
    resume_run_skill_id: str | None = None


@dataclass(frozen=True, slots=True)
class ResumeConfirmResult:
    talent_id: str
    parse_run_id: str
    version: str
    review_revision: int
    confirmed_at: datetime


@dataclass(frozen=True, slots=True)
class ResumeWorkflowResult:
    resume_id: str
    status: str
    parse_run_id: str | None = None
    run_no: int | None = None
    talent_id: str | None = None


@dataclass(frozen=True, slots=True)
class ResumeVersionResult:
    parse_run_id: str
    run_no: int
    parse_status: str
    stage: str
    progress: float
    trigger: str
    parent_parse_run_id: str | None
    review_status: str | None
    review_revision: int | None
    overall_confidence: float | None
    latency_ms: int | None
    error_code: str | None
    error_message: str | None
    created_at: datetime
    finished_at: datetime | None
    current: bool
    change_reason: str | None = None


@dataclass(frozen=True, slots=True)
class ResumeVersionMutationResult:
    resume_id: str
    parse_run_id: str
    run_no: int
    version: str
    status: str
    change_reason: str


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
        outbox_repository: OutboxRepository | None = None,
    ) -> None:
        self._repository = repository
        self._session = session
        self._file_storage = file_storage
        self._extractor = extractor
        self.max_file_size_bytes = max_file_size_bytes
        self._outbox_repository = outbox_repository or OutboxRepository(session)

    @staticmethod
    def _summary_result(row: ResumeSummaryRow) -> ResumeSummaryResult:
        return ResumeSummaryResult(
            resume_id=row.resume_id,
            file_name=row.file_name,
            parse_status=row.parse_status,
            created_at=row.created_at,
            updated_at=row.updated_at,
            archived_at=row.archived_at,
        )

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        keyword: str | None = None,
        status: ResumeParseStatus | None = None,
        archived: bool = False,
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
            archived=archived,
        )
        items: list[ResumeSummaryResult] = []
        for row in rows:
            run = await self._repository.get_latest_run(row.resume_id)
            if not isinstance(run, ResumeParseRun):
                items.append(self._summary_result(row))
                continue
            review = await self._get_review(run.parse_run_id)
            file_name = getattr(run, "source_file_name", None) or row.file_name
            skill_count = await self._session.scalar(
                select(func.count(ResumeRunSkill.resume_run_skill_id)).where(
                    ResumeRunSkill.parse_run_id == run.parse_run_id,
                    ResumeRunSkill.review_status
                    != ResumeRunSkillReviewStatus.REMOVED.value,
                )
            )
            items.append(
                ResumeSummaryResult(
                    resume_id=row.resume_id,
                    file_name=file_name,
                    parse_status=row.parse_status,
                    created_at=row.created_at,
                    updated_at=run.stage_updated_at,
                    candidate_name=self._candidate_name(
                        file_name, run.parsed_result, review
                    ),
                    overall_confidence=(
                        float(run.overall_confidence)
                        if run.overall_confidence is not None
                        else None
                    ),
                    skill_count=int(skill_count or 0),
                    pending_count=(
                        await self._pending_count(run.parse_run_id, review)
                        if review is not None
                        and run.status == ResumeParseStatus.SUCCEEDED.value
                        else None
                    ),
                    latest_run=self._run_state(run, review),
                    archived_at=row.archived_at,
                )
            )
        return ResumePageResult(
            items=items,
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )

    async def workbench_queue(
        self,
        *,
        page: int,
        page_size: int,
        keyword: str | None = None,
        status_filter: str | None = None,
    ) -> dict[str, Any]:
        rows, snapshot_truncated = await self._workbench_rows()
        skills_by_run = await self._run_skills_by_run(
            [run.parse_run_id for _, run, _ in rows]
        )

        pending_order = {
            run.parse_run_id: index + 1
            for index, (_, run, _) in enumerate(
                sorted(
                    (
                        row
                        for row in rows
                        if row[1].status == ResumeParseStatus.PENDING.value
                    ),
                    key=lambda item: (item[1].created_at, item[1].parse_run_id),
                )
            )
        }
        items: list[dict[str, Any]] = []
        counts = {"all": 0, "parsing": 0, "confirmed": 0, "failed": 0}
        normalized_keyword = (keyword or "").strip().casefold()
        for resume, run, review in rows:
            file_name = (
                getattr(run, "source_file_name", None) or resume.original_file_name
            )
            queue_status = self._queue_status(run, review)
            counts["all"] += 1
            counts[
                "parsing" if queue_status in {"waiting", "parsing"} else queue_status
            ] += 1
            candidate_name = self._candidate_name(file_name, run.parsed_result, review)
            if normalized_keyword and normalized_keyword not in " ".join(
                filter(
                    None,
                    [
                        resume.resume_id.casefold(),
                        file_name.casefold(),
                        candidate_name.casefold() if candidate_name else None,
                    ],
                )
            ):
                continue
            if status_filter and (
                queue_status not in {"waiting", "parsing"}
                if status_filter == "parsing"
                else queue_status != status_filter
            ):
                continue
            run_skills = skills_by_run.get(run.parse_run_id, [])
            pending_count = self._pending_count_from_rows(run_skills, review)
            run_state = self._run_state(run, review)
            items.append(
                {
                    "id": resume.resume_id,
                    "resume_id": resume.resume_id,
                    "parse_run_id": run.parse_run_id,
                    "file_name": file_name,
                    "file_type": Path(file_name).suffix.lstrip(".").lower(),
                    "candidate_name": candidate_name,
                    "status": queue_status,
                    "progress": run_state.progress,
                    "stage": run.stage,
                    "stage_label": run_state.stage_label,
                    "queue_position": pending_order.get(run.parse_run_id),
                    "confidence": (
                        float(run.overall_confidence)
                        if run.overall_confidence is not None
                        else None
                    ),
                    "low_confidence_count": (
                        pending_count
                        if run.status == ResumeParseStatus.SUCCEEDED.value
                        else None
                    ),
                    "skill_count": len(
                        [
                            skill
                            for skill in run_skills
                            if (getattr(skill, "review_status", None) or "unreviewed")
                            != "removed"
                        ]
                    ),
                    "submitted_at": resume.created_at,
                    "talent_id": (
                        resume.resume_id if queue_status == "confirmed" else None
                    ),
                    "review_status": review.status if review is not None else None,
                    "review_revision": review.revision if review is not None else None,
                    "error": (
                        {
                            "code": run.error_code or "RESUME_PARSE_FAILED",
                            "message": run.error_message or "简历解析失败",
                            "detail": run.error_message,
                            "retry_count": run_state.retry_count,
                            "max_retries": run_state.max_retries,
                            "retryable": run_state.retryable,
                        }
                        if queue_status == "failed"
                        else None
                    ),
                }
            )

        offset = (page - 1) * page_size
        return {
            "items": items[offset : offset + page_size],
            "counts": counts,
            "page": page,
            "page_size": page_size,
            "total": len(items),
            "has_next": offset + page_size < len(items),
            "snapshot_limit": WORKBENCH_SNAPSHOT_LIMIT,
            "snapshot_truncated": snapshot_truncated,
        }

    async def workbench_today_stats(self, timezone_name: str) -> dict[str, Any]:
        try:
            timezone = ZoneInfo(timezone_name)
        except (ZoneInfoNotFoundError, ValueError) as error:
            # zoneinfo 对绝对路径 / 含 ".." 的 key 抛的是 ValueError，
            # 只捕获 ZoneInfoNotFoundError 会让非法时区变成 500。
            raise InvalidResumeFileError("无效时区") from error
        today_runs, snapshot_truncated = await self._today_runs(timezone)
        completed = [
            run
            for run in today_runs
            if run.status
            in {ResumeParseStatus.SUCCEEDED.value, ResumeParseStatus.FAILED.value}
        ]
        succeeded = [
            run for run in completed if run.status == ResumeParseStatus.SUCCEEDED.value
        ]
        latencies = [run.latency_ms for run in succeeded if run.latency_ms is not None]
        return {
            "parsed_count": len(today_runs),
            "imported_count": len(succeeded),
            "success_rate": len(succeeded) / len(completed) if completed else None,
            "avg_seconds": (
                sum(latencies) / len(latencies) / 1000 if latencies else None
            ),
            "snapshot_limit": WORKBENCH_SNAPSHOT_LIMIT,
            "snapshot_truncated": snapshot_truncated,
        }

    async def _today_runs(
        self, timezone: ZoneInfo
    ) -> tuple[list[ResumeParseRun], bool]:
        """Every parse run started today, not just each resume's newest one.

        「今日解析量」以运行为单位：同一份简历当天重试或重新解析产生的每个 run
        都是一次真实解析。之前复用「每份简历只取最新 run」的快照，同一天的
        retry/reparse 会互相覆盖，成功率与平均耗时也跟着失真。
        """

        now_local = datetime.now(timezone)
        start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        # 时区窗口在 SQL 之外算好，查询本身仍是可走索引的 UTC 区间比较。
        start_utc = start_local.astimezone(UTC)
        end_utc = (start_local + timedelta(days=1)).astimezone(UTC)
        values = (
            await self._session.execute(
                select(ResumeParseRun)
                .join(Resume, Resume.resume_id == ResumeParseRun.resume_id)
                .where(
                    Resume.deleted_at.is_(None),
                    Resume.workflow_disposition.in_(WORKBENCH_VISIBLE_DISPOSITIONS),
                    ResumeParseRun.created_at >= start_utc,
                    ResumeParseRun.created_at < end_utc,
                )
                .order_by(
                    ResumeParseRun.created_at.desc(),
                    ResumeParseRun.parse_run_id.desc(),
                )
                # 多取一行只为判断截断，不进入统计。
                .limit(WORKBENCH_SNAPSHOT_LIMIT + 1)
            )
        ).scalars()
        runs = list(values)
        return runs[:WORKBENCH_SNAPSHOT_LIMIT], len(runs) > WORKBENCH_SNAPSHOT_LIMIT

    async def _pending_review_total(self) -> int:
        """Exact count of resumes whose current version is still awaiting review.

        待校对是 Tab 角标的数字，必须是全量真值，不能是快照里的局部计数。
        """

        latest = (
            select(
                ResumeParseRun.resume_id.label("resume_id"),
                func.max(ResumeParseRun.run_no).label("run_no"),
            )
            .group_by(ResumeParseRun.resume_id)
            .subquery()
        )
        total = await self._session.scalar(
            select(func.count())
            .select_from(ResumeReview)
            .join(
                ResumeParseRun,
                ResumeParseRun.parse_run_id == ResumeReview.parse_run_id,
            )
            .join(latest, latest.c.resume_id == ResumeParseRun.resume_id)
            .join(Resume, Resume.resume_id == ResumeParseRun.resume_id)
            .where(
                ResumeParseRun.run_no == latest.c.run_no,
                ResumeParseRun.status == ResumeParseStatus.SUCCEEDED.value,
                ResumeReview.status == ResumeReviewStatus.PENDING.value,
                Resume.deleted_at.is_(None),
                Resume.workflow_disposition.in_(WORKBENCH_VISIBLE_DISPOSITIONS),
            )
        )
        return int(total or 0)

    async def workbench_talents(
        self,
        *,
        keyword: str | None = None,
        skill: str | None = None,
    ) -> TalentSnapshotResult:
        """Load the confirmed talent snapshot in two queries instead of per-talent detail loads.

        姓名来自 parsed_result 与校对覆盖的叠加，无法在 SQL 里可靠过滤，因此这里
        先取一段有上限的快照（一条 join 查询），技能再用一条批量查询补齐，
        keyword/skill 在快照内过滤；分页与「最近匹配」过滤留给调用方。
        """

        latest_confirmed = (
            select(
                ResumeParseRun.resume_id.label("resume_id"),
                func.max(ResumeParseRun.run_no).label("run_no"),
            )
            .join(
                ResumeReview,
                ResumeReview.parse_run_id == ResumeParseRun.parse_run_id,
            )
            .where(
                ResumeParseRun.status == ResumeParseStatus.SUCCEEDED.value,
                ResumeReview.status == ResumeReviewStatus.CONFIRMED.value,
            )
            .group_by(ResumeParseRun.resume_id)
            .subquery()
        )
        values = (
            await self._session.execute(
                select(Resume, ResumeParseRun, ResumeReview)
                .join(
                    latest_confirmed,
                    latest_confirmed.c.resume_id == Resume.resume_id,
                )
                .join(
                    ResumeParseRun,
                    and_(
                        ResumeParseRun.resume_id == latest_confirmed.c.resume_id,
                        ResumeParseRun.run_no == latest_confirmed.c.run_no,
                    ),
                )
                .join(
                    ResumeReview,
                    ResumeReview.parse_run_id == ResumeParseRun.parse_run_id,
                )
                .where(
                    Resume.deleted_at.is_(None),
                    Resume.workflow_disposition.in_(WORKBENCH_VISIBLE_DISPOSITIONS),
                )
                .order_by(
                    ResumeParseRun.stage_updated_at.desc(),
                    Resume.resume_id.desc(),
                )
                .limit(WORKBENCH_SNAPSHOT_LIMIT + 1)
            )
        ).all()
        truncated = len(values) > WORKBENCH_SNAPSHOT_LIMIT
        rows = values[:WORKBENCH_SNAPSHOT_LIMIT]
        skills_by_run = await self._run_skills_by_run(
            [run.parse_run_id for _, run, _ in rows]
        )

        normalized_keyword = (keyword or "").strip().casefold()
        normalized_skill = (skill or "").strip().casefold()
        items: list[TalentSummaryResult] = []
        for resume, run, review in rows:
            file_name = (
                getattr(run, "source_file_name", None) or resume.original_file_name
            )
            candidate_name = (
                self._candidate_name(file_name, run.parsed_result, review)
                or Path(file_name).stem
            )
            skill_names = [
                getattr(row, "name_override", None) or row.extracted_name
                for row in skills_by_run.get(run.parse_run_id, [])
                if (
                    getattr(row, "review_status", None)
                    or ResumeRunSkillReviewStatus.UNREVIEWED.value
                )
                != ResumeRunSkillReviewStatus.REMOVED.value
            ]
            if normalized_keyword and normalized_keyword not in " ".join(
                [candidate_name.casefold(), file_name.casefold()]
            ):
                continue
            if normalized_skill and not any(
                normalized_skill in value.casefold() for value in skill_names
            ):
                continue
            items.append(
                TalentSummaryResult(
                    resume_id=resume.resume_id,
                    candidate_name=candidate_name,
                    file_name=file_name,
                    top_skills=skill_names[:5],
                    skill_total=len(skill_names),
                    confidence=(
                        float(run.overall_confidence)
                        if run.overall_confidence is not None
                        else None
                    ),
                    manual_confirmed=review.confirmation_source == "manual",
                    imported_at=resume.created_at,
                )
            )
        return TalentSnapshotResult(
            items=items,
            snapshot_limit=WORKBENCH_SNAPSHOT_LIMIT,
            snapshot_truncated=truncated,
        )

    async def _run_skills_by_run(
        self, parse_run_ids: list[str]
    ) -> dict[str, list[ResumeRunSkill]]:
        """Batch-load run skills so aggregate views never query once per resume."""

        if not parse_run_ids:
            return {}
        rows = await self._session.scalars(
            select(ResumeRunSkill)
            .where(ResumeRunSkill.parse_run_id.in_(parse_run_ids))
            .order_by(
                ResumeRunSkill.parse_run_id,
                ResumeRunSkill.source_skill_index,
            )
        )
        grouped: dict[str, list[ResumeRunSkill]] = {}
        for row in rows:
            grouped.setdefault(row.parse_run_id, []).append(row)
        return grouped

    async def _workbench_rows(
        self,
    ) -> tuple[list[tuple[Resume, ResumeParseRun, ResumeReview | None]], bool]:
        latest = (
            select(
                ResumeParseRun.resume_id.label("resume_id"),
                func.max(ResumeParseRun.run_no).label("run_no"),
            )
            .group_by(ResumeParseRun.resume_id)
            .subquery()
        )
        values = (
            await self._session.execute(
                select(Resume, ResumeParseRun, ResumeReview)
                .join(latest, latest.c.resume_id == Resume.resume_id)
                .join(
                    ResumeParseRun,
                    and_(
                        ResumeParseRun.resume_id == latest.c.resume_id,
                        ResumeParseRun.run_no == latest.c.run_no,
                    ),
                )
                .outerjoin(
                    ResumeReview,
                    ResumeReview.parse_run_id == ResumeParseRun.parse_run_id,
                )
                .where(
                    Resume.deleted_at.is_(None),
                    Resume.workflow_disposition.in_(WORKBENCH_VISIBLE_DISPOSITIONS),
                )
                .order_by(
                    ResumeParseRun.stage_updated_at.desc(), Resume.resume_id.desc()
                )
                # 多取一行只为判断「是否被上限截断」，不进入返回结果。
                .limit(WORKBENCH_SNAPSHOT_LIMIT + 1)
            )
        ).all()
        truncated = len(values) > WORKBENCH_SNAPSHOT_LIMIT
        return [
            (resume, run, review if isinstance(review, ResumeReview) else None)
            for resume, run, review in values[:WORKBENCH_SNAPSHOT_LIMIT]
        ], truncated

    @staticmethod
    def _queue_status(run: ResumeParseRun, review: ResumeReview | None) -> str:
        if run.status == ResumeParseStatus.PENDING.value:
            return "waiting"
        if run.status == ResumeParseStatus.RUNNING.value:
            return "parsing"
        if run.status == ResumeParseStatus.SUCCEEDED.value:
            return "confirmed"
        return "failed"

    @staticmethod
    def _pending_count_from_rows(
        rows: list[ResumeRunSkill], review: ResumeReview | None
    ) -> int:
        """Return the single admission-gate count shared by badges and confirm."""

        if review is None:
            return 0
        threshold = float(review.auto_confirm_threshold)
        unreviewed = ResumeRunSkillReviewStatus.UNREVIEWED.value
        return sum(
            1
            for row in rows
            if (getattr(row, "review_status", None) or unreviewed) == unreviewed
            and (
                float(row.confidence) < threshold
                or row.resolution_status != "resolved"
            )
        )

    async def create(
        self,
        *,
        file_name: str | None,
        declared_content_type: str | None,
        content: bytes,
        target_job_id: str | None = None,
        normalize_skills: bool = True,
        hallucination_guard: bool = True,
        auto_confirm_threshold: float = 0.9,
        isolated: bool = False,
    ) -> ResumeAcceptedResult:
        safe_name = _safe_file_name(file_name)
        if not content:
            raise InvalidResumeFileError("简历文件不能为空")
        if len(content) > self.max_file_size_bytes:
            raise ResumeFileTooLargeError("简历文件超过大小限制")
        media_type = _detect_content_type(content, safe_name)
        if not 0 < auto_confirm_threshold <= 1:
            raise InvalidResumeFileError("自动确认阈值必须大于 0 且不超过 1")
        target_job_id = await self._validated_target_job_id(target_job_id)
        resume_id = f"resume_{uuid4().hex}"
        parse_run_id = f"rprun_{uuid4().hex}"
        review_id = f"review_{uuid4().hex}"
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
            request_variant="",
            normalize_skills=normalize_skills,
            hallucination_guard=hallucination_guard,
        )
        add_rollback_callback(
            self._session,
            lambda key=object_key: self._file_storage.delete(key),
        )
        await self._file_storage.save(object_key, content)

        async def persist() -> None:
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
                    target_job_id=target_job_id,
                    normalize_skills=normalize_skills,
                    hallucination_guard=hallucination_guard,
                    request_variant="",
                    trigger="upload",
                    manual_retry_count=0,
                    source_object_key=object_key,
                    source_file_name=safe_name,
                    source_content_type=media_type,
                    source_file_sha256=file_hash,
                    source_file_size=len(content),
                    model_name=self._extractor.model_name,
                    parser_version=RESUME_PARSER_VERSION,
                    prompt_version=self._extractor.prompt_version,
                    schema_version=self._extractor.schema_version,
                    extractor_version=self._extractor.extractor_version,
                    extraction_fingerprint=fingerprint,
                    warnings=[],
                )
            )
            self._session.add(
                ResumeReview(
                    review_id=review_id,
                    resume_id=resume_id,
                    parse_run_id=parse_run_id,
                    status=ResumeReviewStatus.PENDING.value,
                    auto_confirm_threshold=Decimal(str(auto_confirm_threshold)),
                    profile_overrides={},
                    confirmed_target_ids=[],
                    revision=0,
                )
            )
            await self._repository.flush()

        try:
            if isolated:
                async with self._session.begin_nested():
                    await persist()
            else:
                await persist()
        except BaseException as error:
            if not isolated:
                await self._session.rollback()
            await self._file_storage.delete(object_key)
            if isinstance(error, IntegrityError):
                raise ResumeConflictError from error
            raise
        return ResumeAcceptedResult(
            resume_id=resume_id,
            file_name=safe_name,
            parse_status=ResumeParseStatus.PENDING.value,
            parse_run_id=parse_run_id,
            run_no=1,
        )

    async def get(self, resume_id: str) -> ResumeDetailResult:
        # 含已归档：档案视图要能打开它。写操作仍走 get_active，归档后改不了。
        resume = await self._repository.get_readable(resume_id)
        if resume is None:
            raise ResumeNotFoundError(resume_id)
        run = await self._repository.get_latest_run(resume_id)
        if run is None:
            raise ResumeNotFoundError(resume_id)

        return await self._detail_for_run(resume, run)

    async def get_confirmed(self, resume_id: str) -> ResumeDetailResult:
        """Return the active talent version, independent of a newer reparse."""

        resume = await self._repository.get_active(resume_id)
        if resume is None:
            raise ResumeNotFoundError(resume_id)
        run = await self._repository.get_latest_confirmed_run(resume_id)
        if run is None:
            raise ResumeNotFoundError(resume_id)
        return await self._detail_for_run(resume, run)

    async def _detail_for_run(
        self,
        resume: Resume,
        run: ResumeParseRun,
    ) -> ResumeDetailResult:

        review = await self._get_review(run.parse_run_id)
        profile = dict(run.parsed_result) if run.parsed_result is not None else None
        needs_pending_count = (
            review is not None and run.status == ResumeParseStatus.SUCCEEDED.value
        )
        # 技能行同时供画像与待校对计数使用，只读一次库。
        run_skills = (
            await self._repository.list_run_skills(run.parse_run_id)
            if profile is not None or needs_pending_count
            else []
        )
        if profile is not None:
            profile = self._apply_profile_overrides(profile, review)
            profile["skills"] = await self._build_skills(
                run.parse_run_id, run, rows=run_skills
            )
        file_name = getattr(run, "source_file_name", None) or resume.original_file_name
        candidate_name = self._candidate_name(file_name, profile, review)
        failure = None
        if run.status == ResumeParseStatus.FAILED.value:
            failure = {
                "code": run.error_code or "RESUME_PARSE_FAILED",
                "message": run.error_message or "简历解析失败",
            }
        basic_fields = self._build_basic_fields(
            profile, review, candidate_name=candidate_name
        )
        experiences = self._build_review_collection(
            profile,
            profile_key="work_experiences",
            item_prefix="exp_",
            block_id="b_exp",
        )
        educations = self._build_review_collection(
            profile, profile_key="education", item_prefix="edu_", block_id="b_edu"
        )
        projects = self._build_review_collection(
            profile,
            profile_key="project_experiences",
            item_prefix="proj_",
            block_id="b_proj",
        )
        layout_pages, evidence_boxes, layout_source = _cleaning_layout(
            run.cleaning_result
        )
        # 渲染是 best-effort 的，所以「有坐标」不等于「有底图」。逐页真实探测，
        # 不让前端去请求一个不存在的图片端点。
        for page in layout_pages:
            page["image_available"] = await self._file_storage.exists(
                self._file_storage.page_image_object_key(
                    resume.resume_id, run.parse_run_id, int(page["page_no"])
                )
            )
        return ResumeDetailResult(
            resume_id=resume.resume_id,
            file_name=file_name,
            parse_status=run.status,
            candidate_profile=profile,
            warnings=list(run.warnings or []),
            failure=failure,
            pending_count=(
                self._pending_count_from_rows(run_skills, review)
                if needs_pending_count
                else None
            ),
            review_status=review.status if review is not None else None,
            review_revision=review.revision if review is not None else None,
            confirmation_source=(
                review.confirmation_source if review is not None else None
            ),
            latest_run=self._run_state(run, review),
            candidate_name=candidate_name,
            basic_fields=basic_fields,
            experiences=experiences,
            educations=educations,
            projects=projects,
            unreviewed_count=(
                self._unreviewed_count(
                    basic_fields, (experiences, educations, projects)
                )
                if profile is not None
                else None
            ),
            pages=layout_pages,
            evidence_boxes=evidence_boxes,
            layout_source=layout_source,
            archived_at=resume.deleted_at,
        )

    async def page_image(self, resume_id: str, page_no: int) -> bytes | None:
        """Return one rendered page of the resume's newest run, if it exists.

        Reads go through the resume record first so the workspace scope and the
        soft-delete state are enforced before any file is touched — the image is
        a derived asset of the resume, not a public object.
        """

        resume = await self._repository.get_active(resume_id)
        if resume is None:
            raise ResumeNotFoundError(resume_id)
        run = await self._repository.get_latest_run(resume.resume_id)
        if run is None:
            return None
        if page_no not in _cleaning_page_numbers(run.cleaning_result):
            return None
        try:
            return await self._file_storage.read(
                self._file_storage.page_image_object_key(
                    resume.resume_id, run.parse_run_id, page_no
                )
            )
        except (FileNotFoundError, ValueError):
            # 渲染是 best-effort 的：坐标在、底图不在时按「没有预览图」处理。
            return None

    async def progress(self, resume_id: str) -> ResumeRunStateResult:
        resume = await self._repository.get_active(resume_id)
        if resume is None:
            raise ResumeNotFoundError(resume_id)
        run = await self._repository.get_latest_run(resume_id)
        if run is None:
            raise ResumeNotFoundError(resume_id)
        return self._run_state(run, await self._get_review(run.parse_run_id))

    async def versions(self, resume_id: str) -> list[ResumeVersionResult]:
        # 历史版本是档案的核心内容，归档后仍可查。
        resume = await self._repository.get_readable(resume_id)
        if resume is None:
            raise ResumeNotFoundError(resume_id)
        rows = (
            await self._session.execute(
                select(ResumeParseRun, ResumeReview)
                .outerjoin(
                    ResumeReview,
                    ResumeReview.parse_run_id == ResumeParseRun.parse_run_id,
                )
                .where(ResumeParseRun.resume_id == resume_id)
                .order_by(ResumeParseRun.run_no.desc())
            )
        ).all()
        versions: list[ResumeVersionResult] = []
        current_found = False
        for run, review in rows:
            is_current = (
                not current_found
                and review is not None
                and review.status == ResumeReviewStatus.CONFIRMED.value
                and run.status == ResumeParseStatus.SUCCEEDED.value
            )
            current_found = current_found or is_current
            versions.append(
                ResumeVersionResult(
                    parse_run_id=run.parse_run_id,
                    run_no=run.run_no,
                    parse_status=run.status,
                    stage=run.stage,
                    progress=float(run.progress),
                    trigger=run.trigger,
                    parent_parse_run_id=run.parent_parse_run_id,
                    review_status=review.status if review is not None else None,
                    review_revision=review.revision if review is not None else None,
                    overall_confidence=(
                        float(run.overall_confidence)
                        if run.overall_confidence is not None
                        else None
                    ),
                    latency_ms=run.latency_ms,
                    error_code=run.error_code,
                    error_message=run.error_message,
                    created_at=run.created_at,
                    finished_at=run.finished_at,
                    current=is_current,
                    change_reason=getattr(run, "change_reason", None),
                )
            )
        return versions

    async def version_detail(self, resume_id: str, run_no: int) -> ResumeDetailResult:
        """Return one immutable resume version for history preview."""

        resume = await self._repository.get_readable(resume_id)
        if resume is None:
            raise ResumeNotFoundError(resume_id)
        run = await self._session.scalar(
            select(ResumeParseRun).where(
                ResumeParseRun.resume_id == resume_id,
                ResumeParseRun.run_no == run_no,
            )
        )
        if not isinstance(run, ResumeParseRun):
            raise ResumeNotFoundError(f"{resume_id}:v{run_no}")
        return await self._detail_for_run(resume, run)

    async def edit_version(
        self,
        *,
        resume_id: str,
        candidate_name: str,
        work_experience_years: float,
        education: list[dict[str, Any]],
        work_experiences: list[dict[str, Any]],
        project_experiences: list[dict[str, Any]],
        skills: list[dict[str, str | None]],
        change_reason: str,
        expected_parse_run_id: str,
        actor_id: str,
    ) -> ResumeVersionMutationResult:
        """Publish an atomic, immutable manual edit as the next resume version."""

        resume = await self._repository.get_for_update(resume_id)
        if resume is None or resume.deleted_at is not None:
            raise ResumeNotFoundError(resume_id)
        latest = await self._repository.get_latest_run(resume_id, for_update=True)
        if latest is None:
            raise ResumeNotFoundError(resume_id)
        latest_review = await self._get_review(latest.parse_run_id, for_update=True)
        if (
            latest.parse_run_id != expected_parse_run_id
            or latest.status != ResumeParseStatus.SUCCEEDED.value
            or latest_review is None
            or latest_review.status != ResumeReviewStatus.CONFIRMED.value
        ):
            raise ResumeReviewConflictError("当前人才版本已变化，请刷新后重新编辑")

        normalized_names = [
            normalize_resume_skill_name(str(item.get("name") or "")) for item in skills
        ]
        if any(not value for value in normalized_names):
            raise ResumeInvalidStateError("INVALID_RESUME_EDIT", "技能名称不能为空")
        if len(normalized_names) != len(set(normalized_names)):
            raise ResumeInvalidStateError(
                "INVALID_RESUME_EDIT", "同一版本不能包含重名技能"
            )

        source_rows = await self._repository.list_run_skills(latest.parse_run_id)
        source_by_name = {
            normalize_resume_skill_name(
                getattr(row, "name_override", None) or row.extracted_name
            ): row
            for row in source_rows
            if (
                getattr(row, "review_status", None)
                or ResumeRunSkillReviewStatus.UNREVIEWED.value
            )
            != ResumeRunSkillReviewStatus.REMOVED.value
        }
        skill_specs: list[dict[str, Any]] = []
        profile_skills: list[dict[str, Any]] = []
        for item, normalized_name in zip(skills, normalized_names, strict=True):
            name = str(item.get("name") or "").strip()
            level = str(item.get("level") or "").strip() or None
            source_row = source_by_name.get(normalized_name)
            resume_skill_id = (
                source_row.resume_skill_id if source_row is not None else None
            )
            resolution_status = (
                source_row.resolution_status
                if source_row is not None
                else "needs_review"
            )
            resolution_method = (
                source_row.resolution_method
                if source_row is not None
                else "manual_review"
            )
            evidence_segment_ids = (
                list(source_row.evidence_segment_ids or [])
                if source_row is not None
                else []
            )
            confidence = (
                source_row.confidence if source_row is not None else Decimal("1")
            )
            spec = {
                "resume_skill_id": resume_skill_id,
                "canonical_skill_id": (
                    source_row.canonical_skill_id if source_row is not None else None
                ),
                "review_candidate_id": None,
                "extracted_name": name,
                "normalized_name": normalized_name,
                "extracted_category": (
                    source_row.extracted_category if source_row is not None else None
                ),
                "level": level,
                "experience_months": (
                    source_row.experience_months if source_row is not None else None
                ),
                "confidence": confidence,
                "evidence_segment_ids": evidence_segment_ids,
                "resolution_status": resolution_status,
                "resolution_method": resolution_method,
                "review_status": ResumeRunSkillReviewStatus.CONFIRMED.value,
                "name_override": None,
                "level_override": None,
                "is_manual": True,
                "reviewed_by_actor_id": actor_id,
            }
            skill_specs.append(spec)
            profile_skills.append(
                {
                    "resume_skill_id": resume_skill_id,
                    "name": name,
                    "category": spec["extracted_category"],
                    "level": level,
                    "experience_months": spec["experience_months"],
                    "confidence": float(confidence),
                    "evidence_segment_ids": evidence_segment_ids,
                    "resolution_status": resolution_status,
                    "resolution_method": resolution_method,
                }
            )

        profile = json.loads(json.dumps(latest.parsed_result or {}))
        candidate_fields = dict(profile.get("candidate_fields") or {})
        candidate_fields["name"] = {
            "value": candidate_name.strip(),
            "source": "manual_edit",
        }
        profile.update(
            {
                "candidate_fields": candidate_fields,
                "education": _merge_edited_entries(
                    education,
                    latest.parsed_result,
                    "education",
                    EDUCATION_EDIT_FIELDS,
                ),
                "work_experience_years": work_experience_years,
                "work_experiences": _merge_edited_entries(
                    work_experiences,
                    latest.parsed_result,
                    "work_experiences",
                    WORK_EXPERIENCE_EDIT_FIELDS,
                ),
                "project_experiences": _merge_edited_entries(
                    project_experiences,
                    latest.parsed_result,
                    "project_experiences",
                    PROJECT_EXPERIENCE_EDIT_FIELDS,
                ),
                "skills": profile_skills,
                # The evidence graph is rebuilt on demand from the edited
                # structure. Reusing the extraction snapshot would attribute
                # old claims to newly edited content.
                "evidence_profile": None,
            }
        )
        return await self._create_published_version(
            resume_id=resume_id,
            parent=latest,
            source=latest,
            parsed_result=profile,
            skill_specs=skill_specs,
            profile_overrides={},
            confirmed_target_ids=[],
            trigger="edit",
            change_reason=change_reason.strip(),
            actor_id=actor_id,
        )

    async def restore_version(
        self,
        *,
        resume_id: str,
        run_no: int,
        change_reason: str,
        actor_id: str,
    ) -> ResumeVersionMutationResult:
        """Restore a historical snapshot by publishing it as a new version."""

        resume = await self._repository.get_for_update(resume_id)
        if resume is None or resume.deleted_at is not None:
            raise ResumeNotFoundError(resume_id)
        parent = await self._repository.get_latest_run(resume_id, for_update=True)
        source = await self._session.scalar(
            select(ResumeParseRun)
            .where(
                ResumeParseRun.resume_id == resume_id,
                ResumeParseRun.run_no == run_no,
                ResumeParseRun.status == ResumeParseStatus.SUCCEEDED.value,
            )
            .with_for_update()
        )
        if parent is None or not isinstance(source, ResumeParseRun):
            raise ResumeNotFoundError(f"{resume_id}:v{run_no}")
        source_review = await self._get_review(source.parse_run_id, for_update=True)
        source_rows = await self._repository.list_run_skills(source.parse_run_id)
        skill_specs = [
            {
                "resume_skill_id": row.resume_skill_id,
                "canonical_skill_id": row.canonical_skill_id,
                "review_candidate_id": row.review_candidate_id,
                "extracted_name": row.extracted_name,
                "normalized_name": row.normalized_name,
                "extracted_category": row.extracted_category,
                "level": row.level,
                "experience_months": row.experience_months,
                "confidence": row.confidence,
                "evidence_segment_ids": list(row.evidence_segment_ids or []),
                "resolution_status": row.resolution_status,
                "resolution_method": row.resolution_method,
                "review_status": row.review_status,
                "name_override": row.name_override,
                "level_override": row.level_override,
                "is_manual": row.is_manual,
                "reviewed_by_actor_id": actor_id,
            }
            for row in source_rows
        ]
        return await self._create_published_version(
            resume_id=resume_id,
            parent=parent,
            source=source,
            parsed_result=json.loads(json.dumps(source.parsed_result or {})),
            skill_specs=skill_specs,
            profile_overrides=json.loads(
                json.dumps(source_review.profile_overrides or {})
            )
            if source_review is not None
            else {},
            confirmed_target_ids=list(source_review.confirmed_target_ids or [])
            if source_review is not None
            else [],
            trigger="restore",
            change_reason=change_reason.strip(),
            actor_id=actor_id,
        )

    async def _create_published_version(
        self,
        *,
        resume_id: str,
        parent: ResumeParseRun,
        source: ResumeParseRun,
        parsed_result: dict[str, Any],
        skill_specs: list[dict[str, Any]],
        profile_overrides: dict[str, Any],
        confirmed_target_ids: list[str],
        trigger: str,
        change_reason: str,
        actor_id: str,
    ) -> ResumeVersionMutationResult:
        if not change_reason:
            raise ResumeInvalidStateError("INVALID_RESUME_EDIT", "请填写本次修改说明")
        run_no = parent.run_no + 1
        parse_run_id = f"rprun_{uuid4().hex}"
        now = datetime.now(UTC)
        request_variant = f"{trigger}:{run_no}"
        fingerprint = sha256(
            json.dumps(
                {
                    "parent": parent.parse_run_id,
                    "source": source.parse_run_id,
                    "variant": request_variant,
                    "profile": parsed_result,
                    "skills": [
                        {
                            key: str(value) if isinstance(value, Decimal) else value
                            for key, value in spec.items()
                            if key not in {"reviewed_by_actor_id"}
                        }
                        for spec in skill_specs
                    ],
                },
                ensure_ascii=False,
                sort_keys=True,
                default=str,
            ).encode("utf-8")
        ).hexdigest()
        run = ResumeParseRun(
            parse_run_id=parse_run_id,
            resume_id=resume_id,
            run_no=run_no,
            status=ResumeParseStatus.SUCCEEDED.value,
            attempt_count=0,
            stage=ResumeParseStage.COMPLETED.value,
            progress=Decimal("1"),
            completed_stages=list(RESUME_PARSE_PROCESSING_STAGES),
            stage_updated_at=now,
            state_version=1,
            skill_review_mode="auto",
            target_job_id=None,
            normalize_skills=(getattr(source, "normalize_skills", None) is not False),
            hallucination_guard=(
                getattr(source, "hallucination_guard", None) is not False
            ),
            request_variant=request_variant,
            trigger=trigger,
            manual_retry_count=int(getattr(parent, "manual_retry_count", None) or 0),
            parent_parse_run_id=parent.parse_run_id,
            source_object_key=source.source_object_key,
            source_file_name=source.source_file_name,
            source_content_type=source.source_content_type,
            source_file_sha256=source.source_file_sha256,
            source_file_size=source.source_file_size,
            cleaning_result=json.loads(json.dumps(source.cleaning_result or {})),
            cleaned_content_hash=source.cleaned_content_hash,
            model_name=source.model_name,
            parser_version=source.parser_version,
            prompt_version=source.prompt_version,
            schema_version=source.schema_version,
            extractor_version=source.extractor_version,
            extraction_fingerprint=fingerprint,
            parsed_result=parsed_result,
            overall_confidence=source.overall_confidence,
            warnings=list(source.warnings or []),
            latency_ms=0,
            started_at=now,
            finished_at=now,
            change_reason=change_reason,
        )
        self._repository.add_parse_run(run)
        self._session.add(
            ResumeReview(
                review_id=f"review_{uuid4().hex}",
                resume_id=resume_id,
                parse_run_id=parse_run_id,
                status=ResumeReviewStatus.CONFIRMED.value,
                auto_confirm_threshold=Decimal("0.9"),
                profile_overrides=profile_overrides,
                confirmed_target_ids=confirmed_target_ids,
                revision=1,
                updated_by_actor_id=actor_id,
                confirmation_source="manual",
                confirmed_by_actor_id=actor_id,
                confirmed_at=now,
            )
        )
        self._repository.add_run_skills(
            [
                ResumeRunSkill(
                    resume_run_skill_id=f"rrskill_{uuid4().hex}",
                    parse_run_id=parse_run_id,
                    source_skill_index=index,
                    reviewed_at=now,
                    **spec,
                )
                for index, spec in enumerate(skill_specs)
            ]
        )
        await self._repository.flush()
        return ResumeVersionMutationResult(
            resume_id=resume_id,
            parse_run_id=parse_run_id,
            run_no=run_no,
            version=f"v{run_no}",
            status="confirmed",
            change_reason=change_reason,
        )

    async def patch_review(
        self,
        *,
        resume_id: str,
        target_type: str,
        target_id: str,
        action: str,
        value: str | None,
        actor_id: str,
        level: str | None = None,
        expected_revision: int | None = None,
    ) -> ResumeReviewMutationResult:
        run, review = await self._lock_reviewable(resume_id)
        self._check_review_revision(review, expected_revision)
        skill_id: str | None = None
        now = datetime.now(UTC)
        if target_type == "skill":
            skill = await self._session.scalar(
                select(ResumeRunSkill)
                .where(
                    ResumeRunSkill.parse_run_id == run.parse_run_id,
                    or_(
                        ResumeRunSkill.resume_run_skill_id == target_id,
                        ResumeRunSkill.resume_skill_id == target_id,
                    ),
                )
                .with_for_update()
            )
            if skill is None:
                raise ResumeReviewTargetNotFoundError(target_id)
            if action == "update":
                normalized_value = (value or "").strip()
                normalized_level = (level or "").strip()
                if not normalized_value and not normalized_level:
                    raise ResumeInvalidStateError(
                        "INVALID_REVIEW_VALUE", "修改技能时必须提供名称或等级"
                    )
                if normalized_value:
                    skill.name_override = normalized_value
                if normalized_level:
                    skill.level_override = normalized_level
                skill.review_status = ResumeRunSkillReviewStatus.CONFIRMED.value
            elif action == "remove":
                skill.review_status = ResumeRunSkillReviewStatus.REMOVED.value
            else:
                skill.review_status = ResumeRunSkillReviewStatus.CONFIRMED.value
            skill.reviewed_by_actor_id = actor_id
            skill.reviewed_at = now
            skill_id = skill.resume_run_skill_id
        else:
            overrides = dict(review.profile_overrides or {})
            if target_type == "field":
                if target_id not in {
                    "candidate_name",
                    "name",
                    "years",
                    "work_experience_years",
                    "degree",
                }:
                    raise ResumeReviewTargetNotFoundError(target_id)
                section_name = "fields"
                section = dict(overrides.get(section_name) or {})
            elif target_type in {"experience", "education", "project"}:
                collection_config = {
                    "experience": ("experiences", "work_experiences", "exp_"),
                    "education": ("educations", "education", "edu_"),
                    "project": ("projects", "project_experiences", "proj_"),
                }[target_type]
                section_name, profile_key, item_prefix = collection_config
                section = dict(overrides.get(section_name) or {})
                existing_patch = section.get(target_id)
                is_manual_item = (
                    isinstance(existing_patch, dict)
                    and existing_patch.get("origin") == "manual"
                )
                if not is_manual_item:
                    try:
                        item_index = int(target_id.removeprefix(item_prefix))
                    except ValueError as error:
                        raise ResumeReviewTargetNotFoundError(target_id) from error
                    profile_items = (run.parsed_result or {}).get(profile_key) or []
                    if (
                        target_id != f"{item_prefix}{item_index}"
                        or not 0 <= item_index < len(profile_items)
                    ):
                        raise ResumeReviewTargetNotFoundError(target_id)
            else:
                raise ResumeReviewTargetNotFoundError(target_type)
            if action == "update" and not (value or "").strip():
                raise ResumeInvalidStateError(
                    "INVALID_REVIEW_VALUE", "修改字段时必须提供非空 value"
                )
            if (
                target_type == "field"
                and target_id in {"years", "work_experience_years"}
                and action == "update"
            ):
                try:
                    _parse_years_override(value or "")
                except ValueError as error:
                    raise ResumeInvalidStateError(
                        "INVALID_REVIEW_VALUE",
                        "工作年限必须是大于或等于 0 的数字",
                    ) from error
            next_patch = {"action": action, "value": (value or "").strip()}
            previous_patch = section.get(target_id)
            if (
                isinstance(previous_patch, dict)
                and previous_patch.get("origin") == "manual"
            ):
                next_patch["origin"] = "manual"
            section[target_id] = next_patch
            overrides[section_name] = section
            review.profile_overrides = overrides
            confirmed = list(review.confirmed_target_ids or [])
            if target_id not in confirmed:
                confirmed.append(target_id)
            review.confirmed_target_ids = confirmed
        self._mark_review_changed(review, actor_id=actor_id, changed_at=now)
        await self._repository.flush()
        pending, unreviewed = await self._review_counts(run, review)
        return ResumeReviewMutationResult(
            pending_count=pending,
            review_revision=review.revision,
            review_status=review.status,
            unreviewed_count=unreviewed,
            resume_run_skill_id=skill_id,
        )

    async def add_review_skill(
        self,
        *,
        resume_id: str,
        name: str,
        level: str | None,
        evidence_text: str | None,
        actor_id: str,
        expected_revision: int | None = None,
    ) -> ResumeReviewMutationResult:
        display_name = name.strip()
        normalized_name = normalize_resume_skill_name(name)
        if not display_name or not normalized_name:
            raise ResumeInvalidStateError(
                "INVALID_REVIEW_VALUE", "新增技能时必须提供有效名称"
            )
        del (
            evidence_text
        )  # Manual evidence text is accepted but never forged into source segments.
        run, review = await self._lock_reviewable(resume_id)
        self._check_review_revision(review, expected_revision)
        max_index = await self._session.scalar(
            select(func.max(ResumeRunSkill.source_skill_index)).where(
                ResumeRunSkill.parse_run_id == run.parse_run_id
            )
        )
        now = datetime.now(UTC)
        skill = ResumeRunSkill(
            resume_run_skill_id=f"rrskill_{uuid4().hex}",
            parse_run_id=run.parse_run_id,
            source_skill_index=int(max_index if max_index is not None else -1) + 1,
            resume_skill_id=None,
            canonical_skill_id=None,
            review_candidate_id=None,
            extracted_name=display_name,
            normalized_name=normalized_name,
            extracted_category=None,
            level=level,
            experience_months=None,
            confidence=Decimal("1"),
            evidence_segment_ids=[],
            resolution_status="needs_review",
            resolution_method="manual_review",
            review_status=ResumeRunSkillReviewStatus.CONFIRMED.value,
            is_manual=True,
            reviewed_by_actor_id=actor_id,
            reviewed_at=now,
        )
        self._session.add(skill)
        self._mark_review_changed(review, actor_id=actor_id, changed_at=now)
        await self._repository.flush()
        pending, unreviewed = await self._review_counts(run, review)
        return ResumeReviewMutationResult(
            pending_count=pending,
            review_revision=review.revision,
            review_status=review.status,
            unreviewed_count=unreviewed,
            resume_run_skill_id=skill.resume_run_skill_id,
        )

    async def add_review_profile_item(
        self,
        *,
        resume_id: str,
        target_type: str,
        value: str,
        actor_id: str,
        expected_revision: int | None = None,
    ) -> ResumeReviewMutationResult:
        """Append a durable manual experience, education, or project item."""

        section_by_type = {
            "experience": ("experiences", "manual_exp"),
            "education": ("educations", "manual_edu"),
            "project": ("projects", "manual_proj"),
        }
        section_config = section_by_type.get(target_type)
        if section_config is None:
            raise ResumeReviewTargetNotFoundError(target_type)
        normalized_value = value.strip()
        if not normalized_value:
            raise ResumeInvalidStateError(
                "INVALID_REVIEW_VALUE", "新增资料时必须提供非空 value"
            )

        run, review = await self._lock_reviewable(resume_id)
        self._check_review_revision(review, expected_revision)
        section_name, item_prefix = section_config
        overrides = dict(review.profile_overrides or {})
        section = dict(overrides.get(section_name) or {})
        item_id = f"{item_prefix}_{uuid4().hex}"
        section[item_id] = {
            "action": "add",
            "origin": "manual",
            "value": normalized_value,
        }
        overrides[section_name] = section
        review.profile_overrides = overrides
        self._mark_review_changed(
            review,
            actor_id=actor_id,
            changed_at=datetime.now(UTC),
        )
        await self._repository.flush()
        pending, unreviewed = await self._review_counts(run, review)
        return ResumeReviewMutationResult(
            pending_count=pending,
            review_revision=review.revision,
            review_status=review.status,
            unreviewed_count=unreviewed,
        )

    async def confirm(
        self,
        *,
        resume_id: str,
        actor_id: str,
        expected_revision: int | None = None,
    ) -> ResumeConfirmResult:
        run, review = await self._lock_reviewable(resume_id)
        self._check_review_revision(review, expected_revision)
        if run.skill_review_mode == "manual":
            fields = dict((review.profile_overrides or {}).get("fields") or {})
            name_patch = fields.get("candidate_name") or fields.get("name")
            has_name = (
                isinstance(name_patch, dict)
                and name_patch.get("action") == "update"
                and bool(str(name_patch.get("value") or "").strip())
            )
            active_skill_count = int(
                await self._session.scalar(
                    select(func.count(ResumeRunSkill.resume_run_skill_id)).where(
                        ResumeRunSkill.parse_run_id == run.parse_run_id,
                        ResumeRunSkill.review_status
                        != ResumeRunSkillReviewStatus.REMOVED.value,
                    )
                )
                or 0
            )
            effective_profile = self._apply_profile_overrides(
                dict(run.parsed_result or {}), review
            )
            has_profile_item = (
                any(
                    bool(effective_profile.get(key))
                    for key in (
                        "education",
                        "work_experiences",
                        "project_experiences",
                        "highest_degree",
                    )
                )
                or float(effective_profile.get("work_experience_years") or 0) > 0
            )
            if not has_name or not (active_skill_count > 0 or has_profile_item):
                raise ResumeInvalidStateError(
                    "MANUAL_ENTRY_INCOMPLETE",
                    "人工录入至少需要填写姓名，并添加技能、教育、工作或项目资料",
                )
        now = datetime.now(UTC)
        if review.status != ResumeReviewStatus.CONFIRMED.value:
            review.status = ResumeReviewStatus.CONFIRMED.value
            review.confirmation_source = "manual"
            review.confirmed_by_actor_id = actor_id
            review.confirmed_at = now
            review.updated_by_actor_id = actor_id
            review.revision += 1
            review.updated_at = now
            await self._repository.flush()
        return ResumeConfirmResult(
            talent_id=resume_id,
            parse_run_id=run.parse_run_id,
            version=f"v{run.run_no}",
            review_revision=review.revision,
            confirmed_at=review.confirmed_at or now,
        )

    async def retry(self, resume_id: str) -> ResumeWorkflowResult:
        return await self._create_followup_run(resume_id, trigger="retry")

    async def reparse(
        self,
        resume_id: str,
        *,
        file_name: str | None = None,
        content: bytes | None = None,
        target_job_id: str | None = None,
        target_job_supplied: bool = False,
        normalize_skills: bool | None = None,
        hallucination_guard: bool | None = None,
        auto_confirm_threshold: float | None = None,
        apply_settings: bool = False,
    ) -> ResumeWorkflowResult:
        return await self._create_followup_run(
            resume_id,
            trigger="reparse",
            file_name=file_name,
            content=content,
            target_job_id=target_job_id,
            target_job_supplied=target_job_supplied,
            normalize_skills=normalize_skills,
            hallucination_guard=hallucination_guard,
            auto_confirm_threshold=auto_confirm_threshold,
            apply_settings=apply_settings,
        )

    async def cancel(self, resume_id: str) -> ResumeWorkflowResult:
        resume = await self._repository.get_for_update(resume_id)
        if resume is None or resume.deleted_at is not None:
            raise ResumeNotFoundError(resume_id)
        run = await self._repository.get_latest_run(resume_id, for_update=True)
        if run is None:
            raise ResumeNotFoundError(resume_id)
        if run.status not in {
            ResumeParseStatus.PENDING.value,
            ResumeParseStatus.RUNNING.value,
        }:
            raise ResumeInvalidStateError("RESUME_NOT_ACTIVE", "当前解析任务不可取消")
        now = datetime.now(UTC)
        transition_resume_parse_run(
            run,
            status=ResumeParseStatus.CANCELLED,
            stage=ResumeParseStage.CANCELLED,
            progress=run.progress,
            changed_at=now,
        )
        run.finished_at = now
        run.locked_by = None
        run.locked_until = None
        await self._repository.flush()
        return ResumeWorkflowResult(
            resume_id=resume_id,
            status="cancelled",
            parse_run_id=run.parse_run_id,
            run_no=run.run_no,
        )

    async def set_disposition(
        self, resume_id: str, disposition: ResumeWorkflowDisposition
    ) -> ResumeWorkflowResult:
        resume = await self._repository.get_for_update(resume_id)
        if resume is None or resume.deleted_at is not None:
            raise ResumeNotFoundError(resume_id)
        run = await self._repository.get_latest_run(resume_id, for_update=True)
        if disposition is ResumeWorkflowDisposition.IGNORED:
            # 忽略会把简历移出队列与人才库，且没有恢复入口；已确认入库的人才只能走
            # 归档，正在解析的任务要先取消，否则一次误点就是不可逆的数据丢失。
            await self._assert_ignorable(run)
        if run is not None and run.status in {
            ResumeParseStatus.PENDING.value,
            ResumeParseStatus.RUNNING.value,
        }:
            now = datetime.now(UTC)
            transition_resume_parse_run(
                run,
                status=ResumeParseStatus.CANCELLED,
                stage=ResumeParseStage.CANCELLED,
                progress=run.progress,
                changed_at=now,
            )
            run.finished_at = now
            run.locked_by = None
            run.locked_until = None
        resume.workflow_disposition = disposition.value
        await self._repository.flush()
        return ResumeWorkflowResult(
            resume_id=resume_id,
            status=disposition.value,
            parse_run_id=run.parse_run_id if run is not None else None,
            run_no=run.run_no if run is not None else None,
        )

    async def _assert_ignorable(self, run: ResumeParseRun | None) -> None:
        if run is None:
            return
        if run.status in {
            ResumeParseStatus.FAILED.value,
            ResumeParseStatus.CANCELLED.value,
        }:
            return
        if run.status == ResumeParseStatus.SUCCEEDED.value:
            review = await self._get_review(run.parse_run_id)
            if review is None or review.status != ResumeReviewStatus.CONFIRMED.value:
                return
            raise ResumeInvalidStateError(
                "IGNORE_NOT_ALLOWED",
                "已确认入库的人才不能被忽略，请改用归档",
            )
        raise ResumeInvalidStateError(
            "IGNORE_NOT_ALLOWED",
            "解析进行中的简历不能被忽略，请先取消解析",
        )

    async def start_manual_entry(self, resume_id: str) -> ResumeWorkflowResult:
        """Turn a failed parse into an editable, server-backed review draft."""

        resume = await self._repository.get_for_update(resume_id)
        if resume is None or resume.deleted_at is not None:
            raise ResumeNotFoundError(resume_id)
        previous = await self._repository.get_latest_run(resume_id, for_update=True)
        if previous is None:
            raise ResumeNotFoundError(resume_id)
        if previous.status not in {
            ResumeParseStatus.FAILED.value,
            ResumeParseStatus.CANCELLED.value,
        }:
            raise ResumeInvalidStateError(
                "MANUAL_ENTRY_NOT_ALLOWED",
                "只有失败或已取消的解析任务可以转人工录入",
            )

        run_no = previous.run_no + 1
        now = datetime.now(UTC)
        request_variant = f"manual-entry:{run_no}"
        source_object_key = (
            getattr(previous, "source_object_key", None) or resume.object_key
        )
        source_file_name = (
            getattr(previous, "source_file_name", None) or resume.original_file_name
        )
        source_content_type = (
            getattr(previous, "source_content_type", None)
            or resume.detected_content_type
        )
        source_file_sha256 = (
            getattr(previous, "source_file_sha256", None) or resume.file_sha256
        )
        source_file_size = (
            getattr(previous, "source_file_size", None) or resume.file_size
        )
        fingerprint = build_resume_extraction_fingerprint(
            content_hash=source_file_sha256,
            model_name=self._extractor.model_name,
            runtime_provider=self._extractor.runtime_provider,
            endpoint_hostname=self._extractor.endpoint_hostname,
            output_strategy=self._extractor.output_strategy,
            runtime_version=self._extractor.runtime_version,
            graph_version=self._extractor.graph_version,
            prompt_version=self._extractor.prompt_version,
            schema_version=self._extractor.schema_version,
            extractor_version=self._extractor.extractor_version,
            request_variant=request_variant,
            normalize_skills=previous.normalize_skills,
            hallucination_guard=previous.hallucination_guard,
        )
        parse_run_id = f"rprun_{uuid4().hex}"
        previous_review = await self._get_review(previous.parse_run_id)
        threshold = (
            previous_review.auto_confirm_threshold
            if previous_review is not None
            else Decimal("0.9")
        )
        manual_profile: dict[str, Any] = {
            "schema_version": self._extractor.schema_version,
            "manual_entry": True,
            "education": [],
            "work_experience_years": 0.0,
            "work_experiences": [],
            "project_experiences": [],
            "evidence_profile": None,
            "skills": [],
            "overall_confidence": 0.0,
            "warnings": ["解析失败，已创建人工录入草稿"],
        }
        try:
            self._repository.add_parse_run(
                ResumeParseRun(
                    parse_run_id=parse_run_id,
                    resume_id=resume_id,
                    run_no=run_no,
                    status=ResumeParseStatus.SUCCEEDED.value,
                    attempt_count=0,
                    stage=ResumeParseStage.COMPLETED.value,
                    progress=Decimal("1"),
                    completed_stages=[],
                    stage_updated_at=now,
                    state_version=1,
                    skill_review_mode="manual",
                    target_job_id=None,
                    normalize_skills=previous.normalize_skills,
                    hallucination_guard=previous.hallucination_guard,
                    request_variant=request_variant,
                    trigger="reparse",
                    manual_retry_count=int(
                        getattr(previous, "manual_retry_count", None) or 0
                    ),
                    parent_parse_run_id=previous.parse_run_id,
                    source_object_key=source_object_key,
                    source_file_name=source_file_name,
                    source_content_type=source_content_type,
                    source_file_sha256=source_file_sha256,
                    source_file_size=source_file_size,
                    model_name=self._extractor.model_name,
                    parser_version=RESUME_PARSER_VERSION,
                    prompt_version=self._extractor.prompt_version,
                    schema_version=self._extractor.schema_version,
                    extractor_version=self._extractor.extractor_version,
                    extraction_fingerprint=fingerprint,
                    parsed_result=manual_profile,
                    overall_confidence=Decimal("0"),
                    warnings=list(manual_profile["warnings"]),
                    latency_ms=0,
                    started_at=now,
                    finished_at=now,
                )
            )
            self._session.add(
                ResumeReview(
                    review_id=f"review_{uuid4().hex}",
                    resume_id=resume_id,
                    parse_run_id=parse_run_id,
                    status=ResumeReviewStatus.CONFIRMED.value,
                    auto_confirm_threshold=threshold,
                    profile_overrides={},
                    confirmed_target_ids=[],
                    revision=1,
                    confirmation_source="auto",
                    confirmed_at=now,
                )
            )
            # 真正落库 manual_entry，让响应里的 status 与数据库一致。
            resume.workflow_disposition = ResumeWorkflowDisposition.MANUAL_ENTRY.value
            await self._repository.flush()
        except BaseException as error:
            await self._session.rollback()
            if isinstance(error, IntegrityError):
                raise ResumeConflictError from error
            raise
        return ResumeWorkflowResult(
            resume_id=resume_id,
            status=ResumeWorkflowDisposition.MANUAL_ENTRY.value,
            parse_run_id=parse_run_id,
            run_no=run_no,
            talent_id=resume_id,
        )

    async def _create_followup_run(
        self,
        resume_id: str,
        *,
        trigger: str,
        file_name: str | None = None,
        content: bytes | None = None,
        target_job_id: str | None = None,
        target_job_supplied: bool = False,
        normalize_skills: bool | None = None,
        hallucination_guard: bool | None = None,
        auto_confirm_threshold: float | None = None,
        apply_settings: bool = False,
    ) -> ResumeWorkflowResult:
        new_source: tuple[str, str, str, int] | None = None
        if content is not None:
            safe_name = _safe_file_name(file_name)
            if not content:
                raise InvalidResumeFileError("简历文件不能为空")
            if len(content) > self.max_file_size_bytes:
                raise ResumeFileTooLargeError("简历文件超过大小限制")
            media_type = _detect_content_type(content, safe_name)
            new_source = (
                safe_name,
                media_type,
                sha256(content).hexdigest(),
                len(content),
            )
        if auto_confirm_threshold is not None and not (0 < auto_confirm_threshold <= 1):
            raise InvalidResumeFileError("自动确认阈值必须大于 0 且不超过 1")

        resume = await self._repository.get_for_update(resume_id)
        if resume is None or resume.deleted_at is not None:
            raise ResumeNotFoundError(resume_id)
        previous = await self._repository.get_latest_run(resume_id, for_update=True)
        if previous is None:
            raise ResumeNotFoundError(resume_id)
        if trigger == "retry":
            if previous.status != ResumeParseStatus.FAILED.value:
                raise ResumeInvalidStateError(
                    "RETRY_NOT_ALLOWED", "只有失败的解析任务可以重试"
                )
            retry_count = await self._session.scalar(
                select(func.count(ResumeParseRun.parse_run_id)).where(
                    ResumeParseRun.resume_id == resume_id,
                    ResumeParseRun.trigger == "retry",
                )
            )
            if int(retry_count or 0) >= _MAX_MANUAL_RETRIES:
                raise ResumeInvalidStateError(
                    "RETRY_EXHAUSTED", "该简历已达到人工重试上限"
                )
        elif previous.status in {
            ResumeParseStatus.PENDING.value,
            ResumeParseStatus.RUNNING.value,
        }:
            raise ResumeInvalidStateError(
                "REPARSE_NOT_ALLOWED", "当前解析尚未结束，不能重新解析"
            )

        run_no = previous.run_no + 1
        # Resume parsing no longer pre-associates a job. Matching remains an
        # explicit action from the talent detail page.
        effective_target_job_id = None
        effective_normalize_skills = (
            normalize_skills
            if apply_settings and normalize_skills is not None
            else previous.normalize_skills
        )
        effective_hallucination_guard = (
            hallucination_guard
            if apply_settings and hallucination_guard is not None
            else previous.hallucination_guard
        )
        source_object_key = (
            getattr(previous, "source_object_key", None) or resume.object_key
        )
        source_file_name = (
            getattr(previous, "source_file_name", None) or resume.original_file_name
        )
        source_content_type = (
            getattr(previous, "source_content_type", None)
            or resume.detected_content_type
        )
        source_file_sha256 = (
            getattr(previous, "source_file_sha256", None) or resume.file_sha256
        )
        source_file_size = (
            getattr(previous, "source_file_size", None) or resume.file_size
        )
        saved_source_key: str | None = None
        if new_source is not None:
            (
                source_file_name,
                source_content_type,
                source_file_sha256,
                source_file_size,
            ) = new_source
            source_object_key = self._file_storage.version_object_key(
                resume_id,
                run_no,
                source_content_type,
            )
        request_variant = (
            previous.request_variant if trigger == "retry" else f"reparse:{run_no}"
        )
        manual_retry_count = int(getattr(previous, "manual_retry_count", None) or 0) + (
            1 if trigger == "retry" else 0
        )
        fingerprint = build_resume_extraction_fingerprint(
            content_hash=source_file_sha256,
            model_name=self._extractor.model_name,
            runtime_provider=self._extractor.runtime_provider,
            endpoint_hostname=self._extractor.endpoint_hostname,
            output_strategy=self._extractor.output_strategy,
            runtime_version=self._extractor.runtime_version,
            graph_version=self._extractor.graph_version,
            prompt_version=self._extractor.prompt_version,
            schema_version=self._extractor.schema_version,
            extractor_version=self._extractor.extractor_version,
            request_variant=request_variant,
            normalize_skills=effective_normalize_skills,
            hallucination_guard=effective_hallucination_guard,
        )
        parse_run_id = f"rprun_{uuid4().hex}"
        threshold = Decimal("0.9")
        try:
            if new_source is not None:
                add_rollback_callback(
                    self._session,
                    lambda key=source_object_key: self._file_storage.delete(key),
                )
                await self._file_storage.save(source_object_key, content or b"")
                saved_source_key = source_object_key
            self._repository.add_parse_run(
                ResumeParseRun(
                    parse_run_id=parse_run_id,
                    resume_id=resume_id,
                    run_no=run_no,
                    status=ResumeParseStatus.PENDING.value,
                    attempt_count=0,
                    stage=ResumeParseStage.QUEUED.value,
                    progress=Decimal("0"),
                    completed_stages=[],
                    stage_updated_at=datetime.now(UTC),
                    state_version=0,
                    skill_review_mode="auto",
                    target_job_id=effective_target_job_id,
                    normalize_skills=effective_normalize_skills,
                    hallucination_guard=effective_hallucination_guard,
                    request_variant=request_variant,
                    trigger=trigger,
                    manual_retry_count=manual_retry_count,
                    parent_parse_run_id=previous.parse_run_id,
                    source_object_key=source_object_key,
                    source_file_name=source_file_name,
                    source_content_type=source_content_type,
                    source_file_sha256=source_file_sha256,
                    source_file_size=source_file_size,
                    model_name=self._extractor.model_name,
                    parser_version=RESUME_PARSER_VERSION,
                    prompt_version=self._extractor.prompt_version,
                    schema_version=self._extractor.schema_version,
                    extractor_version=self._extractor.extractor_version,
                    extraction_fingerprint=fingerprint,
                    warnings=[],
                )
            )
            self._session.add(
                ResumeReview(
                    review_id=f"review_{uuid4().hex}",
                    resume_id=resume_id,
                    parse_run_id=parse_run_id,
                    status=ResumeReviewStatus.PENDING.value,
                    auto_confirm_threshold=threshold,
                    profile_overrides={},
                    confirmed_target_ids=[],
                    revision=0,
                )
            )
            resume.workflow_disposition = ResumeWorkflowDisposition.ACTIVE.value
            await self._repository.flush()
        except BaseException as error:
            await self._session.rollback()
            if saved_source_key is not None:
                await self._file_storage.delete(saved_source_key)
            if isinstance(error, IntegrityError):
                raise ResumeConflictError from error
            raise
        return ResumeWorkflowResult(
            resume_id=resume_id,
            status="pending",
            parse_run_id=parse_run_id,
            run_no=run_no,
        )

    async def _lock_reviewable(
        self, resume_id: str
    ) -> tuple[ResumeParseRun, ResumeReview]:
        resume = await self._repository.get_for_update(resume_id)
        if resume is None or resume.deleted_at is not None:
            raise ResumeNotFoundError(resume_id)
        run = await self._repository.get_latest_run(resume_id, for_update=True)
        if run is None:
            raise ResumeNotFoundError(resume_id)
        if run.status != ResumeParseStatus.SUCCEEDED.value:
            raise ResumeInvalidStateError(
                "RESUME_NOT_REVIEWABLE", "简历解析完成后才能校对"
            )
        review = await self._get_review(run.parse_run_id, for_update=True)
        if review is None:
            review = ResumeReview(
                review_id=f"review_{uuid4().hex}",
                resume_id=resume_id,
                parse_run_id=run.parse_run_id,
                status=ResumeReviewStatus.PENDING.value,
                auto_confirm_threshold=Decimal("0.9"),
                profile_overrides={},
                confirmed_target_ids=[],
                revision=0,
            )
            self._session.add(review)
            await self._repository.flush()
        return run, review

    async def _get_review(
        self, parse_run_id: str, *, for_update: bool = False
    ) -> ResumeReview | None:
        statement = select(ResumeReview).where(
            ResumeReview.parse_run_id == parse_run_id
        )
        if for_update:
            statement = statement.with_for_update()
        value = await self._session.scalar(statement)
        return value if isinstance(value, ResumeReview) else None

    @staticmethod
    def _check_review_revision(
        review: ResumeReview, expected_revision: int | None
    ) -> None:
        if expected_revision is not None and review.revision != expected_revision:
            raise ResumeReviewConflictError()

    @staticmethod
    def _mark_review_changed(
        review: ResumeReview, *, actor_id: str, changed_at: datetime
    ) -> None:
        review.status = ResumeReviewStatus.PENDING.value
        review.confirmation_source = None
        review.confirmed_by_actor_id = None
        review.confirmed_at = None
        review.updated_by_actor_id = actor_id
        review.revision += 1
        review.updated_at = changed_at

    async def _review_counts(
        self, run: ResumeParseRun, review: ResumeReview | None
    ) -> tuple[int, int]:
        """(blocking pending items, advisory unreviewed items) for one run."""

        pending = await self._pending_count(run.parse_run_id, review)
        if run.parsed_result is None:
            return pending, 0
        profile = self._apply_profile_overrides(dict(run.parsed_result), review)
        file_name = getattr(run, "source_file_name", None) or ""
        basic_fields = self._build_basic_fields(
            profile,
            review,
            candidate_name=self._candidate_name(file_name, profile, review),
        )
        collections = tuple(
            self._build_review_collection(
                profile,
                profile_key=profile_key,
                item_prefix=item_prefix,
                block_id=block_id,
            )
            for profile_key, item_prefix, block_id in (
                ("work_experiences", "exp_", "b_exp"),
                ("education", "edu_", "b_edu"),
                ("project_experiences", "proj_", "b_proj"),
            )
        )
        return pending, self._unreviewed_count(basic_fields, collections)

    async def _pending_count(
        self, parse_run_id: str, review: ResumeReview | None
    ) -> int:
        """confirm 门禁读的阻塞项数——与徽标共用 _pending_count_from_rows。"""

        if review is None:
            return 0
        rows = await self._repository.list_run_skills(parse_run_id)
        return self._pending_count_from_rows(rows, review)

    @staticmethod
    def _run_state(
        run: ResumeParseRun, review: ResumeReview | None
    ) -> ResumeRunStateResult:
        manual_retries = int(getattr(run, "manual_retry_count", None) or 0)
        fallback_stage = {
            ResumeParseStatus.SUCCEEDED.value: ResumeParseStage.COMPLETED.value,
            ResumeParseStatus.FAILED.value: ResumeParseStage.FAILED.value,
            ResumeParseStatus.CANCELLED.value: ResumeParseStage.CANCELLED.value,
        }.get(run.status, ResumeParseStage.QUEUED.value)
        stage = getattr(run, "stage", None) or fallback_stage
        raw_progress = getattr(run, "progress", None)
        progress = (
            float(raw_progress)
            if raw_progress is not None
            else (1.0 if run.status == ResumeParseStatus.SUCCEEDED.value else 0.0)
        )
        return ResumeRunStateResult(
            parse_run_id=run.parse_run_id,
            run_no=run.run_no,
            parse_status=run.status,
            stage=stage,
            stage_label=_STAGE_LABELS.get(stage, stage),
            progress=progress,
            completed_stages=list(getattr(run, "completed_stages", None) or []),
            stage_updated_at=(
                getattr(run, "stage_updated_at", None)
                or run.updated_at
                or run.created_at
            ),
            state_version=int(getattr(run, "state_version", None) or 0),
            attempt_count=int(run.attempt_count or 0),
            retry_count=manual_retries,
            max_retries=_MAX_MANUAL_RETRIES,
            retryable=(
                run.status == ResumeParseStatus.FAILED.value
                and manual_retries < _MAX_MANUAL_RETRIES
            ),
            latency_ms=run.latency_ms,
            started_at=run.started_at,
            finished_at=run.finished_at,
            review_status=review.status if review is not None else None,
            review_revision=review.revision if review is not None else None,
            target_job_id=getattr(run, "target_job_id", None),
            normalize_skills=(getattr(run, "normalize_skills", None) is not False),
            hallucination_guard=(
                getattr(run, "hallucination_guard", None) is not False
            ),
            auto_confirm_threshold=(
                float(review.auto_confirm_threshold) if review is not None else 0.9
            ),
            trigger=getattr(run, "trigger", None) or "upload",
        )

    @staticmethod
    def _apply_profile_overrides(
        profile: dict[str, Any], review: ResumeReview | None
    ) -> dict[str, Any]:
        if review is None:
            return profile
        overrides = dict(review.profile_overrides or {})
        field_overrides = dict(overrides.get("fields") or {})
        if field_overrides:
            profile["review_fields"] = field_overrides
        aliases = {
            "name": "candidate_name",
            "work_experience_years": "years",
        }
        normalized_fields = {
            aliases.get(key, key): patch for key, patch in field_overrides.items()
        }
        name_patch = normalized_fields.get("candidate_name")
        if isinstance(name_patch, dict):
            candidate_fields = (
                dict(profile.get("candidate_fields") or {})
                if isinstance(profile.get("candidate_fields"), dict)
                else {}
            )
            if name_patch.get("action") == "remove":
                candidate_fields.pop("name", None)
            elif name_patch.get("action") == "update":
                existing_name = candidate_fields.get("name")
                name_field = (
                    dict(existing_name) if isinstance(existing_name, dict) else {}
                )
                name_field["value"] = str(name_patch.get("value") or "").strip()
                name_field["source"] = "manual_review"
                candidate_fields["name"] = name_field
            profile["candidate_fields"] = candidate_fields
        years_patch = normalized_fields.get("years")
        if isinstance(years_patch, dict):
            if years_patch.get("action") == "remove":
                profile["work_experience_years"] = 0.0
            elif years_patch.get("action") == "update":
                try:
                    profile["work_experience_years"] = _parse_years_override(
                        str(years_patch.get("value") or "")
                    )
                except ValueError:
                    # Keep legacy review data readable even if it predates validation.
                    pass
        degree_patch = normalized_fields.get("degree")
        if isinstance(degree_patch, dict):
            if degree_patch.get("action") == "remove":
                profile.pop("highest_degree", None)
            elif degree_patch.get("action") == "update":
                profile["highest_degree"] = str(degree_patch.get("value") or "").strip()
        confirmed_ids = frozenset(review.confirmed_target_ids or [])
        profile["work_experiences"] = _apply_profile_collection_overrides(
            profile.get("work_experiences"),
            overrides.get("experiences"),
            item_prefix="exp_",
            value_key="name",
            block_id="b_exp",
            confirmed_ids=confirmed_ids,
        )
        profile["education"] = _apply_profile_collection_overrides(
            profile.get("education"),
            overrides.get("educations"),
            item_prefix="edu_",
            value_key="degree",
            block_id="b_edu",
            confirmed_ids=confirmed_ids,
        )
        profile["project_experiences"] = _apply_profile_collection_overrides(
            profile.get("project_experiences"),
            overrides.get("projects"),
            item_prefix="proj_",
            value_key="project_name",
            block_id="b_proj",
            confirmed_ids=confirmed_ids,
        )
        return profile

    @staticmethod
    def _build_basic_fields(
        profile: dict[str, Any] | None,
        review: ResumeReview | None,
        *,
        candidate_name: str | None,
    ) -> list[dict[str, Any]]:
        if profile is None:
            return []
        degree = str(profile.get("highest_degree") or "").strip() or None
        degree_rank = ("博士后", "博士", "硕士", "MBA", "本科", "学士", "大专", "专科")
        if degree is None:
            education_text = str(profile.get("education") or [])
            for value in degree_rank:
                if value in education_text:
                    degree = value
                    break
        if degree is None and profile.get("manual_entry") is True:
            degree = "待录入"
        fields: list[dict[str, Any]] = []
        values = (
            ("candidate_name", "姓名", candidate_name, "b_basic"),
            (
                "years",
                "工作年限",
                f"{float(profile.get('work_experience_years') or 0):g} 年",
                "b_basic",
            ),
            ("degree", "最高学历", degree, "b_basic"),
            (
                "experiences",
                "工作经历",
                f"{len(profile.get('work_experiences') or [])} 段",
                "b_exp",
            ),
            (
                "projects",
                "项目经历",
                f"{len(profile.get('project_experiences') or [])} 段",
                "b_proj",
            ),
        )
        aliases = {
            "name": "candidate_name",
            "work_experience_years": "years",
        }
        overrides = (
            dict((review.profile_overrides or {}).get("fields") or {})
            if review is not None
            else {}
        )
        normalized_overrides = {
            aliases.get(key, key): patch for key, patch in overrides.items()
        }
        confirmed_ids = {
            aliases.get(value, value)
            for value in ((review.confirmed_target_ids or []) if review else [])
        }
        # experiences / projects 只是下方列表的条数摘要，patch_review 也不接受
        # 它们作为 field 目标；标成 derived，避免界面把「不可确认」画成「待确认」。
        derived_keys = {"experiences", "projects"}
        for key, label, value, block_id in values:
            patch = normalized_overrides.get(key)
            if isinstance(patch, dict):
                if patch.get("action") == "remove":
                    continue
                if patch.get("action") == "update":
                    value = str(patch.get("value") or "").strip()
            if value is None or str(value).strip() == "":
                continue
            derived = key in derived_keys
            # patch 只可能来自校对接口，等价于「有人经手过这个字段」。
            reviewed = key in confirmed_ids or isinstance(patch, dict)
            fields.append(
                {
                    "key": key,
                    "label": label,
                    "value": str(value),
                    # 抽取层没有字段级置信度，这里保持 null；前端据此隐藏 chip，
                    # 而不是把「无」渲染成 0%。
                    "confidence": None,
                    "derived": derived,
                    "confirmed": derived or reviewed,
                    "block_id": block_id,
                }
            )
        return fields

    @staticmethod
    def _build_review_collection(
        profile: dict[str, Any] | None,
        *,
        profile_key: str,
        item_prefix: str,
        block_id: str,
    ) -> list[dict[str, Any]]:
        """Project one profile collection into the review payload.

        `_apply_profile_overrides` has already merged校对覆盖 and stamped the real
        `review_status`; this only fills the identifiers the review UI addresses
        items by. It must not invent a confidence — the extractor produces none
        for履历条目, and defaulting to 1.0 turned "unknown" into "100%".
        """

        if profile is None:
            return []
        values: list[dict[str, Any]] = []
        for index, raw in enumerate(profile.get(profile_key) or []):
            if not isinstance(raw, dict):
                continue
            item = dict(raw)
            item.setdefault("review_id", f"{item_prefix}{index}")
            item.setdefault("review_status", "unreviewed")
            item.setdefault("confidence", None)
            item.setdefault("block_id", block_id)
            values.append(item)
        return values

    @staticmethod
    def _unreviewed_count(
        basic_fields: list[dict[str, Any]],
        collections: tuple[list[dict[str, Any]], ...],
    ) -> int:
        """Items nobody has confirmed yet. Advisory — it does not block confirm."""

        total = sum(
            1
            for field in basic_fields
            if not field.get("derived") and not field.get("confirmed")
        )
        for collection in collections:
            total += sum(
                1 for item in collection if item.get("review_status") != "confirmed"
            )
        return total

    @staticmethod
    def _candidate_name(
        file_name: str,
        profile: dict[str, Any] | None,
        review: ResumeReview | None,
    ) -> str | None:
        fields = (
            dict((review.profile_overrides or {}).get("fields") or {}) if review else {}
        )
        name_patch = fields.get("candidate_name") or fields.get("name")
        if isinstance(name_patch, dict) and name_patch.get("action") != "remove":
            value = str(name_patch.get("value") or "").strip()
            if value:
                return value
        candidate_fields = (profile or {}).get("candidate_fields")
        if isinstance(candidate_fields, dict):
            name_field = candidate_fields.get("name")
            if isinstance(name_field, dict):
                value = str(name_field.get("value") or "").strip()
                if value:
                    return value
            if isinstance(name_field, str) and name_field.strip():
                return name_field.strip()
        stem = Path(file_name).stem.strip()
        for suffix in ("_简历", "-简历", " 简历", "resume", "Resume"):
            if stem.endswith(suffix):
                stem = stem[: -len(suffix)].strip(" _-")
        return stem or None

    async def delete(self, resume_id: str) -> None:
        resume = await self._repository.get_for_update(resume_id)
        if resume is None or resume.deleted_at is not None:
            raise ResumeNotFoundError(resume_id)
        match_id = await self._session.scalar(
            select(MatchResult.match_id)
            .where(MatchResult.resume_id == resume_id)
            .limit(1)
        )
        if match_id is not None:
            raise ResumeInvalidStateError(
                "RESUME_HAS_MATCH_HISTORY",
                "该简历已有匹配审计记录，请使用归档或忽略保留历史",
            )
        source_keys = {
            key
            for key in await self._session.scalars(
                select(ResumeParseRun.source_object_key).where(
                    ResumeParseRun.resume_id == resume_id
                )
            )
            if isinstance(key, str) and key
        }
        source_keys.add(resume.object_key)
        # Rendered page previews are derived assets of each run, so they have to
        # go out with the source file; otherwise a deleted resume leaves readable
        # page images behind.
        for parse_run_id, cleaning_result in await self._session.execute(
            select(ResumeParseRun.parse_run_id, ResumeParseRun.cleaning_result).where(
                ResumeParseRun.resume_id == resume_id
            )
        ):
            for page_no in _cleaning_page_numbers(cleaning_result):
                source_keys.add(
                    self._file_storage.page_image_object_key(
                        resume_id, str(parse_run_id), page_no
                    )
                )
        sorted_source_keys = tuple(sorted(source_keys))
        self._outbox_repository.enqueue_resume_file_deletion_requested(
            resume_id=resume_id,
            object_keys=sorted_source_keys,
        )
        await self._repository.hard_delete(resume)
        for object_key in sorted_source_keys:
            add_post_commit_callback(
                self._session,
                lambda key=object_key: self._file_storage.delete(key),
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
        self,
        parse_run_id: str,
        run: ResumeParseRun,
        *,
        rows: list[ResumeRunSkill] | None = None,
    ) -> list[dict[str, Any]]:
        source_rows = (
            rows
            if rows is not None
            else await self._repository.list_run_skills(parse_run_id)
        )
        rows = [
            row
            for row in source_rows
            if (
                getattr(row, "review_status", None)
                or ResumeRunSkillReviewStatus.UNREVIEWED.value
            )
            != ResumeRunSkillReviewStatus.REMOVED.value
        ]

        def name_was_changed(row: ResumeRunSkill) -> bool:
            override = getattr(row, "name_override", None)
            return isinstance(override, str) and normalize_ontology_name(
                override
            ) != normalize_ontology_name(row.extracted_name)

        resume_skill_ids = [
            row.resume_skill_id
            for row in rows
            if row.resume_skill_id is not None and not name_was_changed(row)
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
        renamed_names = list(
            dict.fromkeys(
                normalize_ontology_name(
                    getattr(row, "name_override", None) or row.extracted_name
                )
                for row in rows
                if name_was_changed(row)
            )
        )
        renamed_canonical = await JobRepository(
            self._session
        ).get_skills_by_normalized_names(renamed_names)
        mappings_by_run_skill: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            if name_was_changed(row):
                canonical = renamed_canonical.get(
                    normalize_ontology_name(
                        getattr(row, "name_override", None) or row.extracted_name
                    )
                )
                mappings_by_run_skill[row.resume_run_skill_id] = (
                    [
                        {
                            "skill_id": canonical.skill_id,
                            "mapping_type": "exact",
                            "confidence": float(row.confidence),
                        }
                    ]
                    if canonical is not None
                    else []
                )
                continue
            existing = list(mappings_by_skill.get(row.resume_skill_id or "", []))
            mappings_by_run_skill[row.resume_run_skill_id] = existing
            canonical_skill_id = getattr(row, "canonical_skill_id", None)
            if not isinstance(canonical_skill_id, str) or not canonical_skill_id:
                continue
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
                "resume_run_skill_id": getattr(row, "resume_run_skill_id", None),
                "resume_skill_id": row.resume_skill_id,
                "skill_name": getattr(row, "name_override", None) or row.extracted_name,
                "category": row.extracted_category,
                "level": getattr(row, "level_override", None) or row.level,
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
                "mapped_job_skills": mappings_by_run_skill.get(
                    row.resume_run_skill_id, []
                ),
                "review_status": getattr(row, "review_status", None)
                or ResumeRunSkillReviewStatus.UNREVIEWED.value,
                "manually_confirmed": (
                    getattr(row, "review_status", None)
                    == ResumeRunSkillReviewStatus.CONFIRMED.value
                ),
                "is_manual": bool(getattr(row, "is_manual", False)),
            }
            for row in rows
        ]

    async def _validated_target_job_id(self, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise InvalidResumeFileError("目标岗位不能为空")
        workspace_id = get_workspace_scope(self._session)
        job_id = await self._session.scalar(
            select(Job.job_id).where(
                Job.workspace_id == workspace_id,
                Job.job_id == normalized,
            )
        )
        if job_id is None:
            raise InvalidResumeFileError("目标岗位不存在或不属于当前工作区")
        return normalized


def _merge_edited_entries(
    entries: list[dict[str, Any]],
    parsed_result: Any,
    collection: str,
    fields: tuple[str, ...],
) -> list[dict[str, Any]]:
    """Apply a manual edit on top of the record it came from.

    人工编辑此前把每段经历压成一行字符串再写回（教育写成 ``{"degree": <整行>}``、
    工作写成 ``{"name": <整行>}``），学校、专业、公司、职位、起止时间在新版本里
    再也拿不回来。现在编辑器按字段提交，并带上 ``source_index`` 指回当前版本里
    的那条记录：以原记录为底改写，编辑器没有暴露的键（证据锚点、block_id、
    条目级置信度）原样保留；``source_index`` 为空的是手工新增的条目。

    某一行的可编辑字段被全部清空，等于用户删掉了这一行，不再写入。
    """

    source_records: list[Any] = []
    if isinstance(parsed_result, dict):
        raw = parsed_result.get(collection)
        if isinstance(raw, list):
            source_records = raw

    merged: list[dict[str, Any]] = []
    for entry in entries:
        index = entry.get("source_index")
        record: dict[str, Any] = {}
        if isinstance(index, int) and 0 <= index < len(source_records):
            candidate = source_records[index]
            if isinstance(candidate, dict):
                record = json.loads(json.dumps(candidate))
        for key in fields:
            value = entry.get(key)
            text = str(value).strip() if isinstance(value, str) else ""
            if text:
                record[key] = text
            else:
                record.pop(key, None)
        if any(str(record.get(key) or "").strip() for key in fields):
            merged.append(record)
    return merged


def _apply_profile_collection_overrides(
    raw_items: Any,
    raw_overrides: Any,
    *,
    item_prefix: str,
    value_key: str,
    block_id: str,
    confirmed_ids: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    overrides = dict(raw_overrides) if isinstance(raw_overrides, dict) else {}
    effective: list[dict[str, Any]] = []
    source_items = raw_items if isinstance(raw_items, list) else []
    for index, raw_item in enumerate(source_items):
        if not isinstance(raw_item, dict):
            continue
        item = dict(raw_item)
        item_id = f"{item_prefix}{index}"
        patch = overrides.get(item_id)
        if isinstance(patch, dict) and patch.get("action") == "remove":
            continue
        item["review_id"] = item_id
        # 抽取出来的履历项在有人经手之前就是 unreviewed。此前这里无条件写
        # "confirmed"，等于替用户签了字，校对界面也就永远没有待办。
        # 一条 patch 只可能由校对接口写入，所以带 patch 的条目同样算已确认——
        # 这也让 confirmed_target_ids 出现之前的旧 review 数据保持正确。
        item["review_status"] = (
            "confirmed"
            if item_id in confirmed_ids or isinstance(patch, dict)
            else "unreviewed"
        )
        item["origin"] = "extracted"
        if isinstance(patch, dict) and patch.get("action") == "update":
            value = str(patch.get("value") or "").strip()
            item["review_value"] = value
            item[value_key] = value
        effective.append(item)

    for item_id, patch in overrides.items():
        if (
            not isinstance(patch, dict)
            or patch.get("origin") != "manual"
            or patch.get("action") == "remove"
        ):
            continue
        value = str(patch.get("value") or "").strip()
        if not value:
            continue
        effective.append(
            {
                "review_id": item_id,
                # 人工录入的条目由人自己写下，本身就是确认过的。
                "review_status": "confirmed",
                "review_value": value,
                value_key: value,
                # 人工条目没有抽取置信度；给它编一个 1.0 会让界面显示
                # 「置信度 100%」这种后端从未算过的结论。
                "confidence": None,
                "block_id": block_id,
                "origin": "manual",
                "source": "manual_review",
            }
        )
    return effective


def _parse_years_override(value: str) -> float:
    match = re.fullmatch(
        r"\s*(\d+(?:\.\d+)?)\s*(?:年(?:经验)?|years?|yrs?)?\s*",
        value,
        flags=re.IGNORECASE,
    )
    if match is None:
        raise ValueError("invalid work experience years")
    return float(match.group(1))


def _cleaning_layout(
    cleaning_result: Any,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str | None]:
    """Read page boxes and per-segment boxes out of a stored cleaning result.

    Runs cleaned before page geometry existed simply lack these keys, so they
    yield empty lists and the review degrades to text-only evidence.
    """

    if not isinstance(cleaning_result, dict):
        return [], [], None
    raw_pages = cleaning_result.get("pages")
    pages: list[dict[str, Any]] = []
    if isinstance(raw_pages, list):
        for page in raw_pages:
            if not isinstance(page, dict):
                continue
            page_no = page.get("page_no")
            width = page.get("width")
            height = page.get("height")
            if (
                isinstance(page_no, int)
                and page_no > 0
                and isinstance(width, (int, float))
                and isinstance(height, (int, float))
                and width > 0
                and height > 0
            ):
                pages.append(
                    {
                        "page_no": page_no,
                        "width": float(width),
                        "height": float(height),
                    }
                )
    boxes: list[dict[str, Any]] = []
    for segment in cleaning_result.get("segments") or []:
        if not isinstance(segment, dict):
            continue
        box = segment.get("box")
        segment_id = segment.get("segment_id")
        if not isinstance(box, dict) or not isinstance(segment_id, str):
            continue
        try:
            entry = {
                "segment_id": segment_id,
                "page_no": int(box["page_no"]),
                "left": float(box["left"]),
                "top": float(box["top"]),
                "width": float(box["width"]),
                "height": float(box["height"]),
            }
        except (KeyError, TypeError, ValueError):
            continue
        if entry["page_no"] > 0 and entry["width"] > 0 and entry["height"] > 0:
            boxes.append(entry)
    source = cleaning_result.get("layout_source")
    return (
        sorted(pages, key=lambda page: page["page_no"]),
        boxes,
        source if isinstance(source, str) else None,
    )


def _cleaning_page_numbers(cleaning_result: Any) -> list[int]:
    """Page numbers a stored cleaning result recovered geometry for.

    Runs cleaned before page previews existed simply have no ``pages`` key, so
    this returns an empty list and nothing extra is deleted or served.
    """

    if not isinstance(cleaning_result, dict):
        return []
    pages = cleaning_result.get("pages")
    if not isinstance(pages, list):
        return []
    numbers: list[int] = []
    for page in pages:
        if not isinstance(page, dict):
            continue
        page_no = page.get("page_no")
        if isinstance(page_no, int) and page_no > 0:
            numbers.append(page_no)
    return sorted(set(numbers))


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
    "ResumeConfirmResult",
    "ResumeDetailResult",
    "ResumeFileTooLargeError",
    "ResumeInvalidStateError",
    "ResumeNotFoundError",
    "ResumePageResult",
    "ResumeReviewConflictError",
    "ResumeReviewMutationResult",
    "ResumeReviewPendingError",
    "ResumeReviewTargetNotFoundError",
    "ResumeRunStateResult",
    "ResumeSummaryResult",
    "ResumeService",
    "ResumeVersionResult",
    "ResumeWorkflowResult",
    "UnsupportedResumeTypeError",
]
