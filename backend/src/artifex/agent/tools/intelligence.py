"""Safe projections of published-job quality, evolution, and trend evidence."""

from __future__ import annotations

from datetime import date, datetime
import math
from typing import Literal

from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.agent.contracts import StrictContract
from artifex.agent.tools.read_support import (
    BoundedIdentifier,
    BoundedLabel,
    BoundedQuery,
    WorkspaceReadHandler,
    bind_read_tool,
    build_read_tool,
)
from artifex.agent.tools.spec import RegisteredTool
from artifex.evolution.ecosystem_schema import TrendLifecycleState
from artifex.evolution.service import JobEvolutionService
from artifex.identity.permissions import Permission
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.ecosystem_trends import EcosystemTrendRepository
from artifex.storage.postgres.job_quality import JobQualityEvaluationRepository
from artifex.storage.postgres.job_status import JobStatusRepository
from artifex.storage.postgres.jobs import JobRepository
from artifex.storage.postgres.role_capability import RoleCapabilityRepository


class PublishedJobToolInput(StrictContract):
    job_id: BoundedIdentifier = Field(
        description="用户提供或 jobs.search 返回的真实已发布岗位 ID，不得编造。"
    )


class JobQualityToolOutput(StrictContract):
    found: bool
    job_id: BoundedIdentifier | None = None
    job_version_id: BoundedIdentifier | None = None
    score_status: Literal["scored", "partial", "not_assessed", "expired"] | None = None
    data_record_score: float | None = Field(default=None, ge=0, le=100)
    content_quality_score: float | None = Field(default=None, ge=0, le=100)
    extraction_evidence_score: float | None = Field(default=None, ge=0, le=100)
    temporal_score: float | None = Field(default=None, ge=0, le=100)
    content_independence_score: float | None = Field(default=None, ge=0, le=100)
    snapshot_score: float | None = Field(default=None, ge=0, le=100)
    overall_score: float | None = Field(default=None, ge=0, le=100)
    graph_eligible: bool | None = None
    formal_graph_publish_allowed: bool | None = None
    score_as_of: datetime | None = None
    valid_until: datetime | None = None


class JobQualityGetHandler(
    WorkspaceReadHandler[PublishedJobToolInput, JobQualityToolOutput]
):
    async def read(
        self,
        value: PublishedJobToolInput,
        *,
        session: AsyncSession,
        workspace_id: str,
    ) -> JobQualityToolOutput:
        detail = await JobRepository(session).get_published_version_detail(value.job_id)
        if (
            detail is None
            or detail.job.workspace_id != workspace_id
            or detail.version.workspace_id != workspace_id
        ):
            return JobQualityToolOutput(found=False)
        evaluation = await JobQualityEvaluationRepository(
            session
        ).get_latest_for_job_version(detail.version.job_version_id)
        if evaluation is None or evaluation.workspace_id != workspace_id:
            return JobQualityToolOutput(found=False, job_id=detail.job.job_id)
        return JobQualityToolOutput(
            found=True,
            job_id=detail.job.job_id,
            job_version_id=detail.version.job_version_id,
            score_status=evaluation.score_status,
            data_record_score=_optional_float(evaluation.data_record_score),
            content_quality_score=_optional_float(evaluation.content_quality_score),
            extraction_evidence_score=_optional_float(
                evaluation.extraction_evidence_score
            ),
            temporal_score=_optional_float(evaluation.temporal_score),
            content_independence_score=_optional_float(
                evaluation.content_independence_score
            ),
            snapshot_score=_optional_float(evaluation.jd_snapshot_quality_score),
            overall_score=_optional_float(evaluation.jd_overall_score),
            graph_eligible=evaluation.graph_eligibility,
            formal_graph_publish_allowed=evaluation.allow_formal_graph_publish,
            score_as_of=evaluation.score_as_of,
            valid_until=evaluation.valid_until,
        )


class JobStatusToolOutput(StrictContract):
    found: bool
    job_id: BoundedIdentifier | None = None
    job_version_id: BoundedIdentifier | None = None
    observed_status: Literal["active", "inactive", "closed", "unknown"] | None = None
    evidence_type: str | None = Field(default=None, max_length=30)
    observation_origin: str | None = Field(default=None, max_length=30)
    confidence: float | None = Field(default=None, ge=0, le=1)
    observed_at: datetime | None = None


class JobStatusGetHandler(
    WorkspaceReadHandler[PublishedJobToolInput, JobStatusToolOutput]
):
    async def read(
        self,
        value: PublishedJobToolInput,
        *,
        session: AsyncSession,
        workspace_id: str,
    ) -> JobStatusToolOutput:
        detail = await JobRepository(session).get_published_version_detail(value.job_id)
        if (
            detail is None
            or detail.job.workspace_id != workspace_id
            or detail.version.workspace_id != workspace_id
        ):
            return JobStatusToolOutput(found=False)
        evaluation = await JobQualityEvaluationRepository(
            session
        ).get_latest_for_job_version(detail.version.job_version_id)
        if evaluation is None or evaluation.workspace_id != workspace_id:
            return JobStatusToolOutput(found=False, job_id=detail.job.job_id)
        observation = await JobStatusRepository(session).get_latest_observation(
            evaluation.raw_posting_id
        )
        if observation is None or observation.workspace_id != workspace_id:
            return JobStatusToolOutput(found=False, job_id=detail.job.job_id)
        return JobStatusToolOutput(
            found=True,
            job_id=detail.job.job_id,
            job_version_id=detail.version.job_version_id,
            observed_status=observation.observed_status,
            evidence_type=observation.evidence_type,
            observation_origin=observation.observation_origin,
            confidence=_optional_float(observation.confidence),
            observed_at=observation.observed_at,
        )


class EvolutionCandidateSummary(StrictContract):
    candidate_id: BoundedIdentifier
    item_type: str = Field(max_length=40)
    name: BoundedLabel
    requirement_level: str = Field(max_length=40)
    trend_state: str = Field(max_length=40)
    confidence: float = Field(ge=0, le=1)
    publishable: bool
    decision: str = Field(max_length=40)


class JobEvolutionToolOutput(StrictContract):
    found: bool
    evolution_id: BoundedIdentifier | None = None
    job_id: BoundedIdentifier | None = None
    job_name: str | None = Field(default=None, max_length=300)
    status: str | None = Field(default=None, max_length=40)
    ready: bool = False
    baseline_start: date | None = None
    baseline_end: date | None = None
    current_start: date | None = None
    current_end: date | None = None
    diagnostics: dict[str, int | float | bool] = Field(default_factory=dict, max_length=20)
    reason_codes: tuple[str, ...] = Field(default=(), max_length=12)
    candidates: tuple[EvolutionCandidateSummary, ...] = Field(default=(), max_length=20)
    candidate_count: int = Field(default=0, ge=0)
    candidates_truncated: bool = False
    published_profile_version_id: BoundedIdentifier | None = None
    created_at: datetime | None = None


class JobEvolutionGetHandler(
    WorkspaceReadHandler[PublishedJobToolInput, JobEvolutionToolOutput]
):
    async def read(
        self,
        value: PublishedJobToolInput,
        *,
        session: AsyncSession,
        workspace_id: str,
    ) -> JobEvolutionToolOutput:
        detail = await JobRepository(session).get_published_version_detail(value.job_id)
        if (
            detail is None
            or detail.job.workspace_id != workspace_id
            or detail.version.workspace_id != workspace_id
        ):
            return JobEvolutionToolOutput(found=False)
        run = await JobEvolutionService(
            RoleCapabilityRepository(session),
            session,
        ).get_latest(job_id=value.job_id)
        if run is None or run.job_id != detail.job.job_id:
            return JobEvolutionToolOutput(found=False, job_id=detail.job.job_id)
        diagnostics = {
            str(key)[:80]: item
            for key, item in run.diagnostics.items()
            if str(key).startswith(
                ("baseline_", "current_", "selected_", "sample_", "minimum_", "ready")
            )
            and isinstance(item, (int, float, bool))
            and (not isinstance(item, float) or math.isfinite(item))
        }
        reasons = run.diagnostics.get("reason_codes", ())
        if not isinstance(reasons, (list, tuple)):
            reasons = ()
        candidates = tuple(
            EvolutionCandidateSummary(
                candidate_id=item.candidate_id,
                item_type=item.item_type[:40],
                name=item.name[:300],
                requirement_level=item.requirement_level[:40],
                trend_state=item.trend_state[:40],
                confidence=item.confidence,
                publishable=item.publishable,
                decision=item.decision[:40],
            )
            for item in run.candidates[:20]
        )
        return JobEvolutionToolOutput(
            found=True,
            evolution_id=run.evolution_id,
            job_id=run.job_id,
            job_name=run.job_name[:300],
            status=run.status[:40],
            ready=run.ready,
            baseline_start=run.baseline_start,
            baseline_end=run.baseline_end,
            current_start=run.current_start,
            current_end=run.current_end,
            diagnostics=dict(list(diagnostics.items())[:20]),
            reason_codes=tuple(str(reason)[:100] for reason in reasons[:12]),
            candidates=candidates,
            candidate_count=len(run.candidates),
            candidates_truncated=len(run.candidates) > len(candidates),
            published_profile_version_id=run.applied_profile_version_id,
            created_at=run.created_at,
        )


class EcosystemTrendToolInput(StrictContract):
    name_query: BoundedQuery | None = Field(
        default=None,
        description="用户询问的技术、工具或生态主题名称，例如 LangGraph 或 智能体。",
    )
    lifecycle_state: TrendLifecycleState | None = Field(
        default=None,
        description="可选生命周期筛选；没有明确要求时不要猜测。",
    )
    limit: int = Field(default=10, ge=1, le=20)


class EcosystemTrendSummary(StrictContract):
    topic_id: BoundedIdentifier
    topic_name: BoundedLabel
    capability_name: BoundedLabel
    lifecycle_state: TrendLifecycleState
    momentum: float
    confidence: float = Field(ge=0, le=1)
    independent_event_count: int = Field(ge=0)
    source_count: int = Field(ge=0)
    source_types: tuple[str, ...] = Field(max_length=8)
    last_seen_at: datetime


class EcosystemTrendToolOutput(StrictContract):
    scan_run_id: BoundedIdentifier | None = None
    scan_status: str | None = Field(default=None, max_length=20)
    finished_at: datetime | None = None
    items: tuple[EcosystemTrendSummary, ...] = Field(default=(), max_length=20)
    total: int = Field(default=0, ge=0)
    has_more: bool = False


class EcosystemTrendHandler(
    WorkspaceReadHandler[EcosystemTrendToolInput, EcosystemTrendToolOutput]
):
    async def read(
        self,
        value: EcosystemTrendToolInput,
        *,
        session: AsyncSession,
        workspace_id: str,
    ) -> EcosystemTrendToolOutput:
        del workspace_id
        repository = EcosystemTrendRepository(session)
        latest = await repository.latest_scan_run()
        if latest is None:
            return EcosystemTrendToolOutput()
        signals = await repository.load_latest_signals()
        keyword = value.name_query.casefold() if value.name_query else None
        filtered = [
            item
            for item in signals
            if (value.lifecycle_state is None or item.lifecycle_state == value.lifecycle_state)
            and (
                keyword is None
                or any(
                    keyword in str(name).casefold()
                    for name in (
                        item.topic_name,
                        item.capability_name,
                        item.canonical_name,
                        *item.aliases,
                    )
                )
            )
        ]
        filtered.sort(
            key=lambda item: (
                item.confidence,
                item.momentum,
                item.independent_event_count,
            ),
            reverse=True,
        )
        return EcosystemTrendToolOutput(
            scan_run_id=latest.scan_run_id,
            scan_status=latest.status,
            finished_at=latest.finished_at,
            items=tuple(
                EcosystemTrendSummary(
                    topic_id=item.topic_id,
                    topic_name=item.topic_name[:300],
                    capability_name=item.capability_name[:300],
                    lifecycle_state=item.lifecycle_state,
                    momentum=item.momentum,
                    confidence=item.confidence,
                    independent_event_count=item.independent_event_count,
                    source_count=item.source_count,
                    source_types=tuple(item.source_types[:8]),
                    last_seen_at=item.last_seen_at,
                )
                for item in filtered[: value.limit]
            ),
            total=len(filtered),
            has_more=len(filtered) > value.limit,
        )


def _optional_float(value: object | None) -> float | None:
    if value is None:
        return None
    return float(value)  # type: ignore[arg-type]


JOB_QUALITY_GET_TOOL = build_read_tool(
    name="jobs.quality",
    description=(
        "只读查看已发布岗位最新五维 JD 质量评分、评分时间与正式图谱准入状态。"
        "必须先用 jobs.search 获取真实岗位 ID；缺失或过期评分不能解释为高质量。"
        "不返回原始 JD、证据片段或 LLM 原始响应。"
    ),
    input_model=PublishedJobToolInput,
    output_model=JobQualityToolOutput,
    permission=Permission.CATALOG_READ,
    impact_class="job_quality_evaluation_read",
)

JOB_STATUS_GET_TOOL = build_read_tool(
    name="jobs.status",
    description=(
        "只读查看已发布岗位最近一次有依据的在招状态观察及观察时间。"
        "unknown 或没有观察证据表示未知，绝不能猜测外部网站状态；"
        "不访问网页，也不返回链接、证据原文或内部观察载荷。"
    ),
    input_model=PublishedJobToolInput,
    output_model=JobStatusToolOutput,
    permission=Permission.CATALOG_READ,
    impact_class="job_status_observation_read",
)

JOB_EVOLUTION_GET_TOOL = build_read_tool(
    name="jobs.evolution.get",
    description=(
        "只读查看已发布岗位最近一次能力演化分析、样本诊断、候选技能和审批状态。"
        "样本不足、ready=false 或未审批都不代表市场趋势已经确认；"
        "不启动分析、不发布能力画像，也不返回原始证据。"
    ),
    input_model=PublishedJobToolInput,
    output_model=JobEvolutionToolOutput,
    permission=Permission.CATALOG_READ,
    impact_class="job_capability_evolution_read",
)

ECOSYSTEM_TRENDS_TOOL = build_read_tool(
    name="ecosystem.trends",
    description=(
        "只读查询最近一次生态扫描生成的技术主题趋势、跨来源样本数量和置信度。"
        "支持主题名称和生命周期筛选；不会联网、重新扫描、读取原始网页或夸大证据。"
    ),
    input_model=EcosystemTrendToolInput,
    output_model=EcosystemTrendToolOutput,
    permission=Permission.CATALOG_READ,
    impact_class="ecosystem_trend_snapshot_read",
)


def bind_job_quality_get_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[PublishedJobToolInput, JobQualityToolOutput]:
    return bind_read_tool(JOB_QUALITY_GET_TOOL, JobQualityGetHandler(session_factory))


def bind_job_status_get_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[PublishedJobToolInput, JobStatusToolOutput]:
    return bind_read_tool(JOB_STATUS_GET_TOOL, JobStatusGetHandler(session_factory))


def bind_job_evolution_get_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[PublishedJobToolInput, JobEvolutionToolOutput]:
    return bind_read_tool(JOB_EVOLUTION_GET_TOOL, JobEvolutionGetHandler(session_factory))


def bind_ecosystem_trends_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[EcosystemTrendToolInput, EcosystemTrendToolOutput]:
    return bind_read_tool(ECOSYSTEM_TRENDS_TOOL, EcosystemTrendHandler(session_factory))


__all__ = [
    "ECOSYSTEM_TRENDS_TOOL",
    "JOB_EVOLUTION_GET_TOOL",
    "JOB_QUALITY_GET_TOOL",
    "JOB_STATUS_GET_TOOL",
    "EcosystemTrendHandler",
    "EcosystemTrendSummary",
    "EcosystemTrendToolInput",
    "EcosystemTrendToolOutput",
    "EvolutionCandidateSummary",
    "JobEvolutionGetHandler",
    "JobEvolutionToolOutput",
    "JobQualityGetHandler",
    "JobQualityToolOutput",
    "JobStatusGetHandler",
    "JobStatusToolOutput",
    "PublishedJobToolInput",
    "bind_ecosystem_trends_tool",
    "bind_job_evolution_get_tool",
    "bind_job_quality_get_tool",
    "bind_job_status_get_tool",
]
