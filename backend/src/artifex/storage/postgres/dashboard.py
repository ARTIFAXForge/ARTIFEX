"""PostgreSQL read repository for the Dashboard views.

All statements are workspace-scoped by the request ``AsyncSession``. The
repository never commits and deliberately selects no raw worker error message.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, cast, exists, false, func, literal, or_, select
from sqlalchemy.dialects.postgresql import INTERVAL, JSONPATH
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from artifex.dashboard.schema import (
    BASE_RUN_TYPES,
    COMPREHENSIVE_SCORE_SCOPE,
    CandidateFailureAttentionRow,
    CleaningAggregateRow,
    CrossSourceValidationRow,
    DashboardAttentionKind,
    DashboardTimeBucket,
    ExtractionFailureAttentionRow,
    EvaluationSummaryRow,
    ImportAttentionRow,
    QualityFindingSeverity,
    PostingTrendRow,
    PublishedAtCoverageRow,
    QualityPopulationRow,
    RecordAggregateRow,
    RoleGrowthPopulationRow,
    RoleGrowthSourceCellRow,
    RoleGrowthSourceTotalRow,
    RunAggregateRow,
    RunAttentionRow,
    SourceAttentionRow,
    SourceSnapshotRow,
)
from artifex.models.data_source import DataSource, DataSourceStatus
from artifex.models.evaluation import EvaluationRun, EvaluationRunStatus
from artifex.models.extraction import ExtractionRun, ExtractionStatus
from artifex.models.import_task import (
    CleanedJobPosting,
    ImportItemStatus,
    ImportReviewStatus,
    ImportTask,
    ImportTaskItem,
    ImportTaskOrigin,
)
from artifex.models.job import Job, JobVersion, JobVersionSkill, JobVersionSource
from artifex.models.job_comprehensive_quality import JobStatusObservation
from artifex.models.job_quality import JobQualityEvaluation
from artifex.models.raw_job_posting import RawJobPosting
from artifex.models.skill import Skill
from artifex.models.source_discovery import (
    CandidateStatus,
    CrawlProfile,
    CrawlProfileStatus,
    CrawlRun,
    CrawlRunStatus,
    DataSourceEndpoint,
    EndpointStatus,
    JobCandidate,
    JobSourceBinding,
)
from artifex.models.enums import ReviewStatus
from artifex.storage.postgres.sql_dialect import is_mysql, mysql_null_ordering


CURATED_STATUSES = (
    ReviewStatus.PUBLISHED.value,
    ReviewStatus.APPROVED.value,
)


class DashboardRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def snapshot_as_of(self) -> datetime:
        """Return the timestamp of the repository's repeatable-read transaction."""

        await self._session.connection(
            execution_options={"isolation_level": "REPEATABLE READ"}
        )
        value = await self._session.scalar(select(func.transaction_timestamp()))
        if not isinstance(value, datetime):
            raise RuntimeError("PostgreSQL 未返回 Dashboard 快照时间")
        return value

    def _source_exists_query(self, source_id: str) -> Any:
        return select(DataSource.source_id).where(DataSource.source_id == source_id)

    async def source_exists(self, source_id: str) -> bool:
        result = await self._session.execute(self._source_exists_query(source_id))
        return result.scalar_one_or_none() is not None

    def _source_snapshot_query(self, *, source_id: str | None) -> Any:
        active_profile = exists(
            select(CrawlProfile.profile_id).where(
                CrawlProfile.profile_id == DataSource.active_profile_id,
                CrawlProfile.source_id == DataSource.source_id,
                CrawlProfile.profile_status == CrawlProfileStatus.ACTIVE.value,
            )
        )
        active_endpoint = exists(
            select(DataSourceEndpoint.endpoint_id).where(
                DataSourceEndpoint.source_id == DataSource.source_id,
                DataSourceEndpoint.enabled.is_(True),
                DataSourceEndpoint.endpoint_status == EndpointStatus.ACTIVE.value,
            )
        )
        collection_ready = and_(
            DataSource.crawl_enabled.is_(True),
            DataSource.status.in_(
                (DataSourceStatus.ACTIVE.value, DataSourceStatus.DEGRADED.value)
            ),
            DataSource.active_profile_id.is_not(None),
            active_profile,
            active_endpoint,
        )
        query = select(
            func.count(DataSource.source_id).label("registered_count"),
            func.count(DataSource.source_id)
            .filter(DataSource.crawl_enabled.is_(True))
            .label("crawl_enabled_count"),
            func.count(DataSource.source_id)
            .filter(collection_ready)
            .label("collection_ready_count"),
            func.max(DataSource.last_discovery_at).label("latest_discovery_at"),
        )
        if source_id is not None:
            query = query.where(DataSource.source_id == source_id)
        return query

    async def source_snapshot(self, *, source_id: str | None) -> SourceSnapshotRow:
        result = await self._session.execute(
            self._source_snapshot_query(source_id=source_id)
        )
        row = result.one()
        return SourceSnapshotRow(
            registered_count=int(row.registered_count or 0),
            crawl_enabled_count=int(row.crawl_enabled_count or 0),
            collection_ready_count=int(row.collection_ready_count or 0),
            latest_discovery_at=row.latest_discovery_at,
        )

    @staticmethod
    def _dynamics_bucket_start(
        *,
        timestamp: Any,
        from_utc: datetime,
        bucket: DashboardTimeBucket,
        timezone_name: str,
    ) -> Any:
        if bucket is not DashboardTimeBucket.HOUR:
            local_timestamp = func.timezone(timezone_name, timestamp)
            return func.date_trunc(bucket.value, local_timestamp)

        local_origin = from_utc.astimezone(ZoneInfo(timezone_name)).replace(
            minute=0,
            second=0,
            microsecond=0,
        )
        return func.date_bin(
            cast(literal("1 hour"), INTERVAL),
            timestamp,
            literal(local_origin),
        )

    def _dynamics_run_query(
        self,
        *,
        from_utc: datetime,
        to_utc: datetime,
        bucket: DashboardTimeBucket,
        timezone_name: str,
        source_id: str | None,
        include_maintenance: bool,
    ) -> Any:
        bucket_start = self._dynamics_bucket_start(
            timestamp=CrawlRun.created_at,
            from_utc=from_utc,
            bucket=bucket,
            timezone_name=timezone_name,
        ).label("bucket_start")
        query = (
            select(
                bucket_start,
                CrawlRun.status,
                func.count(CrawlRun.run_id).label("run_count"),
                func.coalesce(func.sum(CrawlRun.pages_fetched), 0).label(
                    "pages_fetched"
                ),
                func.coalesce(func.sum(CrawlRun.items_discovered), 0).label(
                    "items_discovered"
                ),
                func.coalesce(func.sum(CrawlRun.known_items), 0).label("known_items"),
                func.coalesce(func.sum(CrawlRun.new_candidates), 0).label(
                    "new_candidates"
                ),
                func.coalesce(func.sum(CrawlRun.new_jobs_created), 0).label(
                    "new_jobs_created"
                ),
                func.coalesce(func.sum(CrawlRun.failed_items), 0).label("failed_items"),
            )
            .where(CrawlRun.created_at >= from_utc, CrawlRun.created_at < to_utc)
            .group_by(bucket_start, CrawlRun.status)
            .order_by(bucket_start, CrawlRun.status)
        )
        if source_id is not None:
            query = query.where(CrawlRun.source_id == source_id)
        if not include_maintenance:
            query = query.where(CrawlRun.run_type.in_(BASE_RUN_TYPES))
        return query

    async def dynamics_run_rows(
        self,
        *,
        from_utc: datetime,
        to_utc: datetime,
        bucket: DashboardTimeBucket,
        timezone_name: str,
        source_id: str | None,
        include_maintenance: bool,
    ) -> list[RunAggregateRow]:
        result = await self._session.execute(
            self._dynamics_run_query(
                from_utc=from_utc,
                to_utc=to_utc,
                bucket=bucket,
                timezone_name=timezone_name,
                source_id=source_id,
                include_maintenance=include_maintenance,
            )
        )
        return [
            RunAggregateRow(
                bucket_start=row.bucket_start,
                status=str(row.status),
                run_count=int(row.run_count),
                pages_fetched=int(row.pages_fetched),
                items_discovered=int(row.items_discovered),
                known_items=int(row.known_items),
                new_candidates=int(row.new_candidates),
                new_jobs_created=int(row.new_jobs_created),
                failed_items=int(row.failed_items),
            )
            for row in result.all()
        ]

    def _dynamics_record_query(
        self,
        *,
        from_utc: datetime,
        to_utc: datetime,
        bucket: DashboardTimeBucket,
        timezone_name: str,
        source_id: str | None,
    ) -> Any:
        bucket_start = self._dynamics_bucket_start(
            timestamp=JobCandidate.first_discovered_at,
            from_utc=from_utc,
            bucket=bucket,
            timezone_name=timezone_name,
        ).label("bucket_start")
        query = (
            select(
                bucket_start,
                JobCandidate.candidate_status,
                func.count(JobCandidate.candidate_id).label("record_count"),
                func.count(JobSourceBinding.binding_id).label("linked_job_count"),
            )
            .outerjoin(
                JobSourceBinding,
                and_(
                    JobSourceBinding.workspace_id == JobCandidate.workspace_id,
                    JobSourceBinding.source_id == JobCandidate.source_id,
                    JobSourceBinding.source_job_key == JobCandidate.source_job_key,
                ),
            )
            .where(
                JobCandidate.first_discovered_at >= from_utc,
                JobCandidate.first_discovered_at < to_utc,
            )
            .group_by(bucket_start, JobCandidate.candidate_status)
            .order_by(bucket_start, JobCandidate.candidate_status)
        )
        if source_id is not None:
            query = query.where(JobCandidate.source_id == source_id)
        return query

    async def dynamics_record_rows(
        self,
        *,
        from_utc: datetime,
        to_utc: datetime,
        bucket: DashboardTimeBucket,
        timezone_name: str,
        source_id: str | None,
    ) -> list[RecordAggregateRow]:
        result = await self._session.execute(
            self._dynamics_record_query(
                from_utc=from_utc,
                to_utc=to_utc,
                bucket=bucket,
                timezone_name=timezone_name,
                source_id=source_id,
            )
        )
        return [
            RecordAggregateRow(
                bucket_start=row.bucket_start,
                status=str(row.candidate_status),
                record_count=int(row.record_count),
                linked_job_count=int(row.linked_job_count),
            )
            for row in result.all()
        ]

    def _backlog_query(self, *, source_id: str | None) -> Any:
        query = select(
            JobCandidate.candidate_status,
            func.count(JobCandidate.candidate_id).label("status_count"),
        ).group_by(JobCandidate.candidate_status)
        if source_id is not None:
            query = query.where(JobCandidate.source_id == source_id)
        return query

    async def backlog_status_counts(self, *, source_id: str | None) -> dict[str, int]:
        result = await self._session.execute(self._backlog_query(source_id=source_id))
        return {str(status): int(count) for status, count in result.all()}

    def _latest_version_id(self, job_ref: Any) -> Any:
        candidate = aliased(JobVersion)
        return (
            select(candidate.job_version_id)
            .where(
                candidate.job_id == job_ref.job_id,
                candidate.review_status.in_(CURATED_STATUSES),
            )
            .order_by(candidate.version.desc(), candidate.job_version_id.desc())
            .limit(1)
            .correlate(job_ref)
            .scalar_subquery()
        )

    def _quality_population_query(
        self,
        *,
        field: str | None,
        level: str | None,
        job_status: str | None,
        rubric_version: str | None,
        source_id: str | None,
        compact_findings: bool = False,
    ) -> Any:
        evaluation_query = select(
            JobQualityEvaluation.evaluation_id,
            JobQualityEvaluation.raw_posting_id,
            JobQualityEvaluation.job_version_id,
            JobQualityEvaluation.rubric_version,
            JobQualityEvaluation.score_policy_version,
            JobQualityEvaluation.score_status,
            JobQualityEvaluation.score_as_of,
            JobQualityEvaluation.valid_until,
            JobQualityEvaluation.data_record_score,
            JobQualityEvaluation.content_quality_score,
            JobQualityEvaluation.extraction_evidence_score,
            JobQualityEvaluation.temporal_score,
            JobQualityEvaluation.content_independence_score,
            JobQualityEvaluation.jd_overall_score,
            JobQualityEvaluation.evaluation_result,
            JobQualityEvaluation.created_at.label("evaluation_created_at"),
            func.row_number()
            .over(
                partition_by=JobQualityEvaluation.job_version_id,
                order_by=(
                    (
                        *mysql_null_ordering(
                            JobQualityEvaluation.score_as_of,
                            descending=True,
                        ),
                        JobQualityEvaluation.created_at.desc(),
                        JobQualityEvaluation.evaluation_id.desc(),
                    )
                    if is_mysql(getattr(self, "_session", None))
                    else (
                        JobQualityEvaluation.score_as_of.desc().nulls_last(),
                        JobQualityEvaluation.created_at.desc(),
                        JobQualityEvaluation.evaluation_id.desc(),
                    )
                ),
            )
            .label("evaluation_rank"),
        ).where(JobQualityEvaluation.score_scope == COMPREHENSIVE_SCORE_SCOPE)
        if rubric_version is not None:
            evaluation_query = evaluation_query.where(
                JobQualityEvaluation.rubric_version == rubric_version
            )
        latest_evaluation = evaluation_query.subquery("latest_dashboard_evaluation")
        latest_status_observation = (
            select(
                JobStatusObservation.observation_id,
                JobStatusObservation.observed_status,
                JobStatusObservation.observed_at,
                JobStatusObservation.confidence,
            )
            .where(
                JobStatusObservation.raw_posting_id
                == latest_evaluation.c.raw_posting_id,
                JobStatusObservation.workspace_id == RawJobPosting.workspace_id,
                JobStatusObservation.observed_at <= func.transaction_timestamp(),
            )
            .order_by(
                JobStatusObservation.observed_at.desc(),
                JobStatusObservation.created_at.desc(),
                JobStatusObservation.observation_id.desc(),
            )
            .limit(1)
            .lateral("latest_dashboard_status_observation")
        )
        evaluation_result = latest_evaluation.c.evaluation_result
        if compact_findings:
            evaluation_result = func.jsonb_build_object(
                "finding_dimensions",
                func.jsonb_path_query_array(
                    latest_evaluation.c.evaluation_result,
                    cast(literal("$.findings[*].dimension"), JSONPATH),
                ),
                "finding_severities",
                func.jsonb_path_query_array(
                    latest_evaluation.c.evaluation_result,
                    cast(literal("$.findings[*].severity"), JSONPATH),
                ),
            )
        current_version = aliased(JobVersion)
        conditions: list[Any] = [
            Job.status.in_(CURATED_STATUSES),
            current_version.review_status.in_(CURATED_STATUSES),
            current_version.job_version_id == self._latest_version_id(Job),
            exists(
                select(JobVersionSkill.job_version_skill_id)
                .join(
                    Skill,
                    and_(
                        Skill.skill_id == JobVersionSkill.skill_id,
                        Skill.workspace_id == JobVersionSkill.workspace_id,
                    ),
                )
                .where(
                    JobVersionSkill.job_version_id == current_version.job_version_id,
                    Skill.status.in_(CURATED_STATUSES),
                )
            ),
        ]
        if field is not None:
            conditions.append(Job.field == field)
        if level is not None:
            conditions.append(Job.level == level)
        if job_status is not None:
            conditions.append(Job.status == job_status)
        if source_id is not None:
            source_match = exists(
                select(JobVersionSource.job_version_id)
                .join(
                    RawJobPosting,
                    and_(
                        RawJobPosting.raw_posting_id == JobVersionSource.raw_posting_id,
                        RawJobPosting.workspace_id == JobVersionSource.workspace_id,
                    ),
                )
                .where(
                    JobVersionSource.job_version_id == current_version.job_version_id,
                    RawJobPosting.source_id == source_id,
                )
            )
            conditions.append(source_match)
        return (
            select(
                Job.job_id,
                current_version.job_version_id,
                Job.status.label("job_status"),
                Job.field,
                Job.level,
                latest_evaluation.c.evaluation_id,
                latest_evaluation.c.rubric_version,
                latest_evaluation.c.score_policy_version,
                latest_evaluation.c.score_status,
                latest_evaluation.c.score_as_of,
                latest_evaluation.c.valid_until,
                latest_evaluation.c.data_record_score,
                latest_evaluation.c.content_quality_score,
                latest_evaluation.c.extraction_evidence_score,
                latest_evaluation.c.temporal_score,
                latest_evaluation.c.content_independence_score,
                latest_evaluation.c.jd_overall_score,
                evaluation_result.label("evaluation_result"),
                latest_evaluation.c.evaluation_created_at,
                latest_evaluation.c.raw_posting_id.label(
                    "quality_raw_posting_id"
                ),
                RawJobPosting.published_at.label("quality_published_at"),
                RawJobPosting.collected_at.label("quality_collected_at"),
                DataSource.source_type.label("quality_source_type"),
                latest_status_observation.c.observation_id.label(
                    "quality_status_observation_id"
                ),
                latest_status_observation.c.observed_status.label(
                    "quality_observed_status"
                ),
                latest_status_observation.c.observed_at.label(
                    "quality_status_observed_at"
                ),
                latest_status_observation.c.confidence.label(
                    "quality_status_confidence"
                ),
            )
            .join(current_version, current_version.job_id == Job.job_id)
            .outerjoin(
                latest_evaluation,
                and_(
                    latest_evaluation.c.job_version_id
                    == current_version.job_version_id,
                    latest_evaluation.c.evaluation_rank == 1,
                ),
            )
            .outerjoin(
                RawJobPosting,
                and_(
                    RawJobPosting.raw_posting_id
                    == latest_evaluation.c.raw_posting_id,
                    RawJobPosting.workspace_id == Job.workspace_id,
                ),
            )
            .outerjoin(
                DataSource,
                and_(
                    DataSource.source_id == RawJobPosting.source_id,
                    DataSource.workspace_id == Job.workspace_id,
                ),
            )
            .outerjoin(latest_status_observation, literal(True))
            .where(*conditions)
            .order_by(Job.job_id)
        )

    async def quality_population_rows(
        self,
        *,
        field: str | None = None,
        level: str | None = None,
        job_status: str | None = None,
        rubric_version: str | None = None,
        source_id: str | None = None,
    ) -> list[QualityPopulationRow]:
        result = await self._session.execute(
            self._quality_population_query(
                field=field,
                level=level,
                job_status=job_status,
                rubric_version=rubric_version,
                source_id=source_id,
                compact_findings=True,
            )
        )
        return self._quality_population_rows(result.all())

    def _attention_quality_query(
        self,
        *,
        field: str | None,
        level: str | None,
        source_id: str | None,
        as_of: datetime,
        kind: DashboardAttentionKind | None,
        min_severity: QualityFindingSeverity,
    ) -> Any:
        population = (
            self._quality_population_query(
                field=field,
                level=level,
                job_status=None,
                rubric_version=None,
                source_id=source_id,
            )
            .order_by(None)
            .subquery("dashboard_attention_quality_population")
        )
        evaluated = and_(
            population.c.evaluation_id.is_not(None),
            population.c.score_status.is_not(None),
        )
        current_evaluation = and_(
            evaluated,
            or_(
                population.c.valid_until.is_(None),
                population.c.valid_until > as_of,
            ),
        )
        missing_evaluation = or_(
            population.c.evaluation_id.is_(None),
            population.c.score_status.is_(None),
        )
        expired_evaluation = and_(
            evaluated,
            population.c.valid_until.is_not(None),
            population.c.valid_until <= as_of,
        )
        minor_evaluation = or_(
            missing_evaluation,
            and_(
                current_evaluation,
                population.c.score_status == "partial",
            ),
        )
        major_evaluation = or_(
            expired_evaluation,
            and_(
                current_evaluation,
                population.c.score_status.not_in(("scored", "partial")),
            ),
        )
        if min_severity in {
            QualityFindingSeverity.INFO,
            QualityFindingSeverity.MINOR,
        }:
            evaluation_attention = or_(minor_evaluation, major_evaluation)
        elif min_severity is QualityFindingSeverity.MAJOR:
            evaluation_attention = major_evaluation
        else:
            evaluation_attention = false()

        finding_severities = (
            ("critical",)
            if min_severity is QualityFindingSeverity.CRITICAL
            else ("major", "critical")
        )
        severity_predicate = " || ".join(
            f'@.severity == "{severity}"' for severity in finding_severities
        )
        finding_path = f"$.findings[*] ? ({severity_predicate})"
        finding_attention = and_(
            current_evaluation,
            population.c.score_status.in_(("scored", "partial")),
            population.c.evaluation_result.op("@?")(
                cast(literal(finding_path), JSONPATH)
            ),
        )

        if kind is DashboardAttentionKind.QUALITY_EVALUATION:
            attention_filter = evaluation_attention
            evaluation_result = literal(None).label("evaluation_result")
        elif kind is DashboardAttentionKind.QUALITY_FINDING:
            attention_filter = finding_attention
            evaluation_result = func.jsonb_build_object(
                "findings", population.c.evaluation_result["findings"]
            ).label("evaluation_result")
        else:
            attention_filter = or_(evaluation_attention, finding_attention)
            evaluation_result = func.jsonb_build_object(
                "findings", population.c.evaluation_result["findings"]
            ).label("evaluation_result")

        columns = [
            column for column in population.c if column.key != "evaluation_result"
        ]
        return (
            select(*columns, evaluation_result)
            .where(attention_filter)
            .order_by(population.c.job_id)
        )

    async def attention_quality_rows(
        self,
        *,
        field: str | None,
        level: str | None,
        source_id: str | None,
        as_of: datetime,
        kind: DashboardAttentionKind | None,
        min_severity: QualityFindingSeverity,
    ) -> list[QualityPopulationRow]:
        result = await self._session.execute(
            self._attention_quality_query(
                field=field,
                level=level,
                source_id=source_id,
                as_of=as_of,
                kind=kind,
                min_severity=min_severity,
            )
        )
        return self._quality_population_rows(result.all())

    @staticmethod
    def _quality_population_rows(rows: list[Any]) -> list[QualityPopulationRow]:
        return [
            QualityPopulationRow(
                job_id=str(row.job_id),
                job_version_id=str(row.job_version_id),
                job_status=str(row.job_status),
                field=str(row.field),
                level=str(row.level),
                evaluation_id=(
                    str(row.evaluation_id) if row.evaluation_id is not None else None
                ),
                rubric_version=row.rubric_version,
                score_policy_version=row.score_policy_version,
                score_status=row.score_status,
                score_as_of=row.score_as_of,
                valid_until=row.valid_until,
                data_record_score=_optional_float(row.data_record_score),
                content_quality_score=_optional_float(row.content_quality_score),
                extraction_evidence_score=_optional_float(
                    row.extraction_evidence_score
                ),
                temporal_score=_optional_float(row.temporal_score),
                content_independence_score=_optional_float(
                    row.content_independence_score
                ),
                jd_overall_score=_optional_float(row.jd_overall_score),
                evaluation_result=row.evaluation_result,
                evaluation_created_at=row.evaluation_created_at,
                temporal_context_available=(
                    row.quality_raw_posting_id is not None
                ),
                published_at=row.quality_published_at,
                collected_at=row.quality_collected_at,
                source_type=row.quality_source_type,
                status_observation_id=(
                    str(row.quality_status_observation_id)
                    if row.quality_status_observation_id is not None
                    else None
                ),
                observed_status=row.quality_observed_status,
                status_observed_at=row.quality_status_observed_at,
                status_confidence=_optional_float(
                    row.quality_status_confidence
                ),
            )
            for row in rows
        ]

    def _source_attention_query(self, *, source_id: str | None) -> Any:
        query = select(
            DataSource.source_id,
            DataSource.status,
            DataSource.updated_at.label("observed_at"),
        ).where(
            DataSource.status.in_(
                (
                    DataSourceStatus.DEGRADED.value,
                    DataSourceStatus.AUTHORIZATION_REQUIRED.value,
                    DataSourceStatus.UNSUPPORTED.value,
                )
            )
        )
        if source_id is not None:
            query = query.where(DataSource.source_id == source_id)
        return query

    async def source_attention_rows(
        self, *, source_id: str | None
    ) -> list[SourceAttentionRow]:
        result = await self._session.execute(
            self._source_attention_query(source_id=source_id)
        )
        return [SourceAttentionRow(*row) for row in result.all()]

    def _latest_failed_run_query(self, *, source_id: str | None) -> Any:
        ranked_query = select(
            CrawlRun.run_id,
            CrawlRun.source_id,
            CrawlRun.status,
            CrawlRun.created_at.label("observed_at"),
            func.row_number()
            .over(
                partition_by=CrawlRun.source_id,
                order_by=(CrawlRun.created_at.desc(), CrawlRun.run_id.desc()),
            )
            .label("run_rank"),
        ).where(CrawlRun.run_type.in_(BASE_RUN_TYPES))
        if source_id is not None:
            ranked_query = ranked_query.where(CrawlRun.source_id == source_id)
        ranked = ranked_query.subquery("latest_dashboard_run")
        return select(
            ranked.c.run_id,
            ranked.c.source_id,
            ranked.c.status,
            ranked.c.observed_at,
        ).where(
            ranked.c.run_rank == 1,
            ranked.c.status == CrawlRunStatus.FAILED.value,
        )

    async def latest_failed_run_rows(
        self, *, source_id: str | None
    ) -> list[RunAttentionRow]:
        result = await self._session.execute(
            self._latest_failed_run_query(source_id=source_id)
        )
        return [RunAttentionRow(*row) for row in result.all()]

    def _pending_import_query(self, *, source_id: str | None) -> Any:
        pending_items = (
            select(
                ImportTaskItem.task_id,
                func.count(ImportTaskItem.item_id).label("pending_item_count"),
            )
            .where(ImportTaskItem.status == ImportItemStatus.PENDING_REVIEW.value)
            .group_by(ImportTaskItem.task_id)
            .subquery("dashboard_pending_import_items")
        )
        query = (
            select(
                ImportTask.task_id,
                ImportTask.source_id,
                ImportTask.discovery_run_id,
                ImportTask.review_status,
                ImportTask.updated_at.label("observed_at"),
                func.greatest(
                    1, func.coalesce(pending_items.c.pending_item_count, 0)
                ).label("affected_count"),
            )
            .outerjoin(pending_items, pending_items.c.task_id == ImportTask.task_id)
            .where(
                ImportTask.deleted_at.is_(None),
                ImportTask.origin == ImportTaskOrigin.DISCOVERY.value,
                ImportTask.review_status == ImportReviewStatus.PENDING.value,
            )
        )
        if source_id is not None:
            query = query.where(ImportTask.source_id == source_id)
        return query

    async def pending_import_rows(
        self, *, source_id: str | None
    ) -> list[ImportAttentionRow]:
        result = await self._session.execute(
            self._pending_import_query(source_id=source_id)
        )
        return [
            ImportAttentionRow(
                task_id=str(row.task_id),
                source_id=str(row.source_id),
                run_id=row.discovery_run_id,
                review_status=str(row.review_status),
                observed_at=row.observed_at,
                affected_count=int(row.affected_count),
            )
            for row in result.all()
        ]

    def _candidate_failure_query(self, *, source_id: str | None) -> Any:
        normalized_error = func.coalesce(JobCandidate.last_error, "")
        query = (
            select(
                JobCandidate.source_id,
                JobCandidate.crawl_run_id,
                func.min(JobCandidate.candidate_id).label(
                    "representative_candidate_id"
                ),
                func.md5(normalized_error).label("error_fingerprint"),
                func.max(JobCandidate.updated_at).label("observed_at"),
                func.count(JobCandidate.candidate_id).label("affected_count"),
            )
            .where(
                JobCandidate.candidate_status == CandidateStatus.PERMANENT_FAILED.value
            )
            .group_by(
                JobCandidate.source_id,
                JobCandidate.crawl_run_id,
                normalized_error,
            )
        )
        if source_id is not None:
            query = query.where(JobCandidate.source_id == source_id)
        return query

    async def candidate_failure_rows(
        self, *, source_id: str | None
    ) -> list[CandidateFailureAttentionRow]:
        result = await self._session.execute(
            self._candidate_failure_query(source_id=source_id)
        )
        return [
            CandidateFailureAttentionRow(
                source_id=str(row.source_id),
                run_id=str(row.crawl_run_id),
                representative_candidate_id=str(row.representative_candidate_id),
                error_fingerprint=str(row.error_fingerprint),
                observed_at=row.observed_at,
                affected_count=int(row.affected_count),
            )
            for row in result.all()
        ]

    def _latest_extraction_failure_query(
        self,
        *,
        source_id: str | None,
        field: str | None,
        level: str | None,
    ) -> Any:
        ranked_query = (
            select(
                ExtractionRun.extraction_id,
                RawJobPosting.source_id,
                JobVersion.job_id,
                Job.field.label("job_field"),
                Job.level.label("job_level"),
                ExtractionRun.status,
                func.md5(func.coalesce(ExtractionRun.error_message, "")).label(
                    "error_fingerprint"
                ),
                func.coalesce(
                    ExtractionRun.finished_at, ExtractionRun.created_at
                ).label("observed_at"),
                func.row_number()
                .over(
                    partition_by=ExtractionRun.raw_posting_id,
                    order_by=(
                        ExtractionRun.created_at.desc(),
                        ExtractionRun.extraction_id.desc(),
                    ),
                )
                .label("extraction_rank"),
            )
            .join(
                RawJobPosting,
                and_(
                    RawJobPosting.raw_posting_id == ExtractionRun.raw_posting_id,
                    RawJobPosting.workspace_id == ExtractionRun.workspace_id,
                ),
            )
            .outerjoin(
                JobVersion,
                and_(
                    JobVersion.job_version_id == ExtractionRun.job_version_id,
                    JobVersion.workspace_id == ExtractionRun.workspace_id,
                ),
            )
            .outerjoin(
                Job,
                and_(
                    Job.job_id == JobVersion.job_id,
                    Job.workspace_id == JobVersion.workspace_id,
                ),
            )
            .where(ExtractionRun.deleted_at.is_(None))
        )
        if source_id is not None:
            ranked_query = ranked_query.where(RawJobPosting.source_id == source_id)
        ranked = ranked_query.subquery("latest_dashboard_extraction")
        current_conditions = [
            ranked.c.extraction_rank == 1,
            ranked.c.status == ExtractionStatus.FAILED.value,
        ]
        if field is not None:
            current_conditions.append(ranked.c.job_field == field)
        if level is not None:
            current_conditions.append(ranked.c.job_level == level)
        current_failures = (
            select(
                ranked.c.source_id,
                ranked.c.error_fingerprint,
                ranked.c.observed_at,
            )
            .where(*current_conditions)
            .subquery("current_dashboard_extraction_failure")
        )
        return (
            select(
                current_failures.c.source_id,
                current_failures.c.error_fingerprint,
                func.max(current_failures.c.observed_at).label("observed_at"),
                func.count().label("affected_count"),
            )
            .group_by(
                current_failures.c.source_id,
                current_failures.c.error_fingerprint,
            )
            .order_by(
                func.max(current_failures.c.observed_at).desc(),
                current_failures.c.source_id.asc(),
                current_failures.c.error_fingerprint.asc(),
            )
        )

    async def latest_extraction_failure_rows(
        self,
        *,
        source_id: str | None,
        field: str | None,
        level: str | None,
    ) -> list[ExtractionFailureAttentionRow]:
        result = await self._session.execute(
            self._latest_extraction_failure_query(
                source_id=source_id,
                field=field,
                level=level,
            )
        )
        return [
            ExtractionFailureAttentionRow(
                source_id=str(row.source_id),
                error_fingerprint=str(row.error_fingerprint),
                observed_at=row.observed_at,
                affected_count=int(row.affected_count),
            )
            for row in result.all()
        ]

    def _latest_evaluation_summary_query(self) -> Any:
        ranked = (
            select(
                EvaluationRun.evaluation_type,
                EvaluationRun.dataset_id,
                EvaluationRun.run_id,
                EvaluationRun.model_version,
                EvaluationRun.metrics,
                EvaluationRun.thresholds,
                EvaluationRun.primary_metric,
                EvaluationRun.metric_policy_version,
                EvaluationRun.sample_count,
                EvaluationRun.passed,
                EvaluationRun.finished_at,
                func.row_number()
                .over(
                    partition_by=EvaluationRun.evaluation_type,
                    order_by=(
                        (
                            *mysql_null_ordering(
                                EvaluationRun.finished_at,
                                descending=True,
                            ),
                            EvaluationRun.created_at.desc(),
                            EvaluationRun.run_id.desc(),
                        )
                        if is_mysql(getattr(self, "_session", None))
                        else (
                            EvaluationRun.finished_at.desc().nulls_last(),
                            EvaluationRun.created_at.desc(),
                            EvaluationRun.run_id.desc(),
                        )
                    ),
                )
                .label("evaluation_rank"),
            )
            .where(
                EvaluationRun.status == EvaluationRunStatus.SUCCEEDED.value,
                EvaluationRun.evaluation_type.in_(
                    ("jd_parsing", "resume_extraction", "matching")
                ),
            )
            .subquery("latest_dashboard_evaluation")
        )
        return select(ranked).where(ranked.c.evaluation_rank == 1)

    async def latest_evaluation_summary_rows(self) -> list[EvaluationSummaryRow]:
        result = await self._session.execute(self._latest_evaluation_summary_query())
        return [
            EvaluationSummaryRow(
                evaluation_type=str(row.evaluation_type),
                dataset_id=str(row.dataset_id),
                run_id=str(row.run_id),
                model_version=str(row.model_version),
                metrics={
                    str(key): float(value)
                    for key, value in dict(row.metrics or {}).items()
                },
                thresholds={
                    str(key): float(value)
                    for key, value in dict(row.thresholds or {}).items()
                },
                primary_metric=str(row.primary_metric),
                metric_policy_version=str(row.metric_policy_version),
                sample_count=int(row.sample_count),
                passed=bool(row.passed),
                finished_at=row.finished_at,
            )
            for row in result.all()
            if row.finished_at is not None
        ]

    def _role_growth_base_query(
        self,
        *,
        baseline_from: datetime,
        current_to: datetime,
        field: str | None,
        level: str | None,
    ) -> Any:
        mapped_version = aliased(JobVersion)
        current_version = aliased(JobVersion)
        canonical_posting_id = func.coalesce(
            CleanedJobPosting.canonical_raw_posting_id,
            RawJobPosting.raw_posting_id,
        ).label("canonical_posting_id")
        event_time = self._role_growth_event_time().label("event_time")
        query = (
            select(
                Job.job_id,
                current_version.job_name,
                Job.field,
                Job.level,
                canonical_posting_id,
                RawJobPosting.source_id,
                RawJobPosting.company,
                event_time,
            )
            .join(
                mapped_version,
                and_(
                    mapped_version.job_id == Job.job_id,
                    mapped_version.workspace_id == Job.workspace_id,
                ),
            )
            .join(
                JobVersionSource,
                and_(
                    JobVersionSource.job_version_id == mapped_version.job_version_id,
                    JobVersionSource.workspace_id == Job.workspace_id,
                ),
            )
            .join(
                RawJobPosting,
                and_(
                    RawJobPosting.raw_posting_id == JobVersionSource.raw_posting_id,
                    RawJobPosting.workspace_id == Job.workspace_id,
                ),
            )
            .join(
                CleanedJobPosting,
                and_(
                    CleanedJobPosting.raw_posting_id == RawJobPosting.raw_posting_id,
                    CleanedJobPosting.workspace_id == Job.workspace_id,
                ),
            )
            .join(
                current_version,
                and_(
                    current_version.job_id == Job.job_id,
                    current_version.workspace_id == Job.workspace_id,
                    current_version.version == Job.current_version,
                ),
            )
            .where(
                Job.identity_type == "concept",
                Job.status.in_(CURATED_STATUSES),
                mapped_version.review_status.in_(CURATED_STATUSES),
                current_version.review_status.in_(CURATED_STATUSES),
                event_time >= baseline_from,
                event_time < current_to,
            )
            .distinct()
        )
        if field is not None:
            query = query.where(Job.field == field)
        if level is not None:
            query = query.where(Job.level == level)
        # CTE 而不是 subquery：下面那条语句要引用它三次（逐岗位聚合 + 两个总体
        # 计数），PostgreSQL 对被多次引用的 CTE 会物化一份，于是这套五表 DISTINCT
        # 连接每次请求只跑一遍，不再是过去的两遍。
        return query.cte("dashboard_role_growth_population")

    def _role_growth_event_time(self) -> Any:
        """事件时间：优先站点发布时间，缺失时回落到我们的采集时间。

        这个 COALESCE 表达式对普通 b-tree 索引不可用，所以迁移
        ``20260830_0080`` 为它建了一条同名的表达式索引；改这里的表达式就必须
        同步改那条索引，否则窗口过滤会静默退化成全表扫描。
        """

        return func.coalesce(
            RawJobPosting.published_at,
            RawJobPosting.collected_at,
        )

    def _role_growth_by_source_base(
        self,
        *,
        baseline_from: datetime,
        current_to: datetime,
        field: str | None,
        level: str | None,
    ) -> Any:
        """按来源统计时用的总体，去重口径和跨来源那套**故意不同**。

        主口径按 ``canonical_raw_posting_id`` 去重，为的是「同一个岗位帖在三个站
        重复出现只算一次」。可那个 canonical 只会落在其中一个来源上，直接拿它
        分组，等于把跨站重复的功劳全记给被选中的那个站，另外两个站系统性归零。

        所以这里改成按 ``(source_id, raw_posting_id)`` 计数：问题变成「这个站自己
        登了多少条」，分母也换成该来源在同窗口内的自有帖数。每个来源内部份额各自
        加总为 1，跨来源比较的是「各站内部的结构变化」，而不是被去重规则扭曲过的
        绝对量。

        另一处刻意的差异：这里不 INNER JOIN ``CleanedJobPosting``。主口径需要它
        才能拿到 canonical id，代价是清洗完成率低的来源会被系统性少算；本口径不
        需要 canonical，于是把这个偏差整个去掉。
        """

        mapped_version = aliased(JobVersion)
        current_version = aliased(JobVersion)
        event_time = self._role_growth_event_time().label("event_time")
        query = (
            select(
                Job.job_id,
                current_version.job_name,
                Job.field,
                Job.level,
                RawJobPosting.source_id,
                RawJobPosting.raw_posting_id,
                RawJobPosting.published_at,
                event_time,
            )
            .join(
                mapped_version,
                and_(
                    mapped_version.job_id == Job.job_id,
                    mapped_version.workspace_id == Job.workspace_id,
                ),
            )
            .join(
                JobVersionSource,
                and_(
                    JobVersionSource.job_version_id == mapped_version.job_version_id,
                    JobVersionSource.workspace_id == Job.workspace_id,
                ),
            )
            .join(
                RawJobPosting,
                and_(
                    RawJobPosting.raw_posting_id == JobVersionSource.raw_posting_id,
                    RawJobPosting.workspace_id == Job.workspace_id,
                ),
            )
            .join(
                current_version,
                and_(
                    current_version.job_id == Job.job_id,
                    current_version.workspace_id == Job.workspace_id,
                    current_version.version == Job.current_version,
                ),
            )
            .where(
                Job.identity_type == "concept",
                Job.status.in_(CURATED_STATUSES),
                mapped_version.review_status.in_(CURATED_STATUSES),
                current_version.review_status.in_(CURATED_STATUSES),
                event_time >= baseline_from,
                event_time < current_to,
            )
            .distinct()
        )
        if field is not None:
            query = query.where(Job.field == field)
        if level is not None:
            query = query.where(Job.level == level)
        return query.cte("dashboard_role_growth_by_source")

    async def role_growth_source_totals(
        self,
        *,
        baseline_from: datetime,
        current_from: datetime,
        current_to: datetime,
        field: str | None,
        level: str | None,
    ) -> list[RoleGrowthSourceTotalRow]:
        population = self._role_growth_by_source_base(
            baseline_from=baseline_from,
            current_to=current_to,
            field=field,
            level=level,
        )
        query = (
            select(
                population.c.source_id,
                func.coalesce(DataSource.name, population.c.source_id).label(
                    "source_name"
                ),
                func.count(func.distinct(population.c.raw_posting_id))
                .filter(population.c.event_time < current_from)
                .label("baseline_total"),
                func.count(func.distinct(population.c.raw_posting_id))
                .filter(population.c.event_time >= current_from)
                .label("current_total"),
                # published_at 覆盖率：没有它，上面两个窗口的时间轴可信度无法他证。
                func.count(func.distinct(population.c.raw_posting_id))
                .filter(population.c.published_at.isnot(None))
                .label("published_at_numerator"),
                func.count(func.distinct(population.c.raw_posting_id)).label(
                    "published_at_denominator"
                ),
            )
            .select_from(population)
            .outerjoin(
                DataSource,
                DataSource.source_id == population.c.source_id,
            )
            .group_by(population.c.source_id, DataSource.name)
            .order_by(population.c.source_id)
        )
        result = await self._session.execute(query)
        return [
            RoleGrowthSourceTotalRow(
                source_id=str(row.source_id),
                source_name=str(row.source_name),
                baseline_total=int(row.baseline_total or 0),
                current_total=int(row.current_total or 0),
                published_at_numerator=int(row.published_at_numerator or 0),
                published_at_denominator=int(row.published_at_denominator or 0),
            )
            for row in result.all()
        ]

    async def role_growth_source_cells(
        self,
        *,
        baseline_from: datetime,
        current_from: datetime,
        current_to: datetime,
        field: str | None,
        level: str | None,
    ) -> list[RoleGrowthSourceCellRow]:
        population = self._role_growth_by_source_base(
            baseline_from=baseline_from,
            current_to=current_to,
            field=field,
            level=level,
        )
        query = (
            select(
                population.c.source_id,
                population.c.job_id,
                population.c.job_name,
                population.c.field,
                population.c.level,
                func.count(func.distinct(population.c.raw_posting_id))
                .filter(population.c.event_time < current_from)
                .label("baseline_count"),
                func.count(func.distinct(population.c.raw_posting_id))
                .filter(population.c.event_time >= current_from)
                .label("current_count"),
            )
            .select_from(population)
            .group_by(
                population.c.source_id,
                population.c.job_id,
                population.c.job_name,
                population.c.field,
                population.c.level,
            )
            .order_by(population.c.job_id, population.c.source_id)
        )
        result = await self._session.execute(query)
        return [
            RoleGrowthSourceCellRow(
                source_id=str(row.source_id),
                job_id=str(row.job_id),
                job_name=str(row.job_name),
                field=str(row.field),
                level=str(row.level),
                baseline_count=int(row.baseline_count or 0),
                current_count=int(row.current_count or 0),
            )
            for row in result.all()
        ]

    async def posting_trend_rows(
        self,
        *,
        from_utc: datetime,
        to_utc: datetime,
        bucket: DashboardTimeBucket,
        timezone_name: str,
        field: str | None,
        level: str | None,
        published_only: bool,
    ) -> list[PostingTrendRow]:
        """招聘帖按时间桶 × 来源计数。

        ``published_only`` 决定时间轴的语义，也决定这条查询能不能走索引：

        * ``True`` —— 只统计站点给了 ``published_at`` 的帖子，按发布时间分桶。
          过滤条件是列本身，走 ``ix_raw_job_postings_workspace_published_source``。
          这是唯一能诚实叫「市场发布节奏」的口径。
        * ``False`` —— 按 ``collected_at`` 分桶，也就是我们的采集节奏，走
          ``ix_raw_job_postings_workspace_collected``。

        两条路都不用 COALESCE，因此都不会退化成全表扫描。想要「有发布时间就用、
        没有就回落」的混合口径请走 role-growth，那条路有自己的表达式索引。
        """

        mapped_version = aliased(JobVersion)
        time_column = (
            RawJobPosting.published_at if published_only else RawJobPosting.collected_at
        )
        local_timestamp = func.timezone(timezone_name, time_column)
        bucket_start = func.date_trunc(bucket.value, local_timestamp).label(
            "bucket_start"
        )
        posting = (
            select(
                RawJobPosting.raw_posting_id,
                RawJobPosting.source_id,
                bucket_start,
            )
            .join(
                JobVersionSource,
                and_(
                    JobVersionSource.raw_posting_id == RawJobPosting.raw_posting_id,
                    JobVersionSource.workspace_id == RawJobPosting.workspace_id,
                ),
            )
            .join(
                mapped_version,
                and_(
                    mapped_version.job_version_id == JobVersionSource.job_version_id,
                    mapped_version.workspace_id == JobVersionSource.workspace_id,
                ),
            )
            .join(
                Job,
                and_(
                    Job.job_id == mapped_version.job_id,
                    Job.workspace_id == mapped_version.workspace_id,
                ),
            )
            .where(
                Job.identity_type == "concept",
                Job.status.in_(CURATED_STATUSES),
                mapped_version.review_status.in_(CURATED_STATUSES),
                time_column >= from_utc,
                time_column < to_utc,
            )
            .distinct()
        )
        if published_only:
            posting = posting.where(RawJobPosting.published_at.isnot(None))
        if field is not None:
            posting = posting.where(Job.field == field)
        if level is not None:
            posting = posting.where(Job.level == level)
        subquery = posting.subquery("dashboard_posting_trend")
        query = (
            select(
                subquery.c.bucket_start,
                subquery.c.source_id,
                func.coalesce(DataSource.name, subquery.c.source_id).label(
                    "source_name"
                ),
                func.count(func.distinct(subquery.c.raw_posting_id)).label(
                    "posting_count"
                ),
            )
            .select_from(subquery)
            .outerjoin(DataSource, DataSource.source_id == subquery.c.source_id)
            .group_by(subquery.c.bucket_start, subquery.c.source_id, DataSource.name)
            .order_by(subquery.c.bucket_start, subquery.c.source_id)
        )
        result = await self._session.execute(query)
        return [
            PostingTrendRow(
                bucket_start=row.bucket_start,
                source_id=str(row.source_id),
                source_name=str(row.source_name),
                posting_count=int(row.posting_count or 0),
            )
            for row in result.all()
        ]

    async def published_at_coverage_rows(
        self,
        *,
        from_utc: datetime,
        to_utc: datetime,
        field: str | None,
        level: str | None,
    ) -> list[PublishedAtCoverageRow]:
        """每个来源在窗口内有多少帖子真的带发布时间。

        没有这个数字，上面两个接口的时间轴可信度就只能靠信任。窗口按
        ``collected_at`` 划：这是唯一对所有帖子都存在的时间，用 published_at
        划窗口会把「没有发布时间」的帖子直接排除在分母之外，覆盖率恒等于 1。
        """

        mapped_version = aliased(JobVersion)
        posting = (
            select(
                RawJobPosting.raw_posting_id,
                RawJobPosting.source_id,
                RawJobPosting.published_at,
            )
            .join(
                JobVersionSource,
                and_(
                    JobVersionSource.raw_posting_id == RawJobPosting.raw_posting_id,
                    JobVersionSource.workspace_id == RawJobPosting.workspace_id,
                ),
            )
            .join(
                mapped_version,
                and_(
                    mapped_version.job_version_id == JobVersionSource.job_version_id,
                    mapped_version.workspace_id == JobVersionSource.workspace_id,
                ),
            )
            .join(
                Job,
                and_(
                    Job.job_id == mapped_version.job_id,
                    Job.workspace_id == mapped_version.workspace_id,
                ),
            )
            .where(
                Job.identity_type == "concept",
                Job.status.in_(CURATED_STATUSES),
                mapped_version.review_status.in_(CURATED_STATUSES),
                RawJobPosting.collected_at >= from_utc,
                RawJobPosting.collected_at < to_utc,
            )
            .distinct()
        )
        if field is not None:
            posting = posting.where(Job.field == field)
        if level is not None:
            posting = posting.where(Job.level == level)
        subquery = posting.subquery("dashboard_published_coverage")
        query = (
            select(
                subquery.c.source_id,
                func.coalesce(DataSource.name, subquery.c.source_id).label(
                    "source_name"
                ),
                func.count(func.distinct(subquery.c.raw_posting_id))
                .filter(subquery.c.published_at.isnot(None))
                .label("published_count"),
                func.count(func.distinct(subquery.c.raw_posting_id)).label(
                    "posting_count"
                ),
            )
            .select_from(subquery)
            .outerjoin(DataSource, DataSource.source_id == subquery.c.source_id)
            .group_by(subquery.c.source_id, DataSource.name)
            .order_by(subquery.c.source_id)
        )
        result = await self._session.execute(query)
        return [
            PublishedAtCoverageRow(
                source_id=str(row.source_id),
                source_name=str(row.source_name),
                published_count=int(row.published_count or 0),
                posting_count=int(row.posting_count or 0),
            )
            for row in result.all()
        ]

    def _role_growth_population_query(
        self,
        *,
        baseline_from: datetime,
        current_from: datetime,
        current_to: datetime,
        field: str | None,
        level: str | None,
    ) -> Any:
        population = self._role_growth_base_query(
            baseline_from=baseline_from,
            current_to=current_to,
            field=field,
            level=level,
        )
        # 两个总体计数作为标量子查询挂在同一条语句上。它们不是逐岗位计数之和：
        # 一个帖子可以同时支撑多个标准岗位，按岗位分组后再相加会重复计算。
        baseline_total = (
            select(func.count(func.distinct(population.c.canonical_posting_id)))
            .select_from(population)
            .where(population.c.event_time < current_from)
            .scalar_subquery()
            .label("baseline_total")
        )
        current_total = (
            select(func.count(func.distinct(population.c.canonical_posting_id)))
            .select_from(population)
            .where(population.c.event_time >= current_from)
            .scalar_subquery()
            .label("current_total")
        )
        return (
            select(
                population.c.job_id,
                population.c.job_name,
                population.c.field,
                population.c.level,
                func.count(func.distinct(population.c.canonical_posting_id))
                .filter(population.c.event_time < current_from)
                .label("baseline_count"),
                func.count(func.distinct(population.c.canonical_posting_id))
                .filter(population.c.event_time >= current_from)
                .label("current_count"),
                func.count(func.distinct(population.c.source_id))
                .filter(population.c.event_time >= current_from)
                .label("support_source_count"),
                func.count(func.distinct(population.c.company))
                .filter(population.c.event_time >= current_from)
                .label("support_company_count"),
                baseline_total,
                current_total,
            )
            .select_from(population)
            .group_by(
                population.c.job_id,
                population.c.job_name,
                population.c.field,
                population.c.level,
            )
            .order_by(population.c.job_id)
        )

    async def role_growth_population(
        self,
        *,
        baseline_from: datetime,
        current_from: datetime,
        current_to: datetime,
        field: str | None,
        level: str | None,
    ) -> tuple[int, int, list[RoleGrowthPopulationRow]]:
        """逐岗位计数与两个窗口的总体计数，一条语句一起取回。

        过去这是两次调用，各自重建同一个五表 DISTINCT 连接并各跑一遍。
        返回顺序是 ``(baseline_total, current_total, rows)``。

        总体为空时 GROUP BY 不产生任何行，标量子查询也就无从读起——这没问题，
        总体为空本来就意味着两个总数都是 0。
        """

        result = await self._session.execute(
            self._role_growth_population_query(
                baseline_from=baseline_from,
                current_from=current_from,
                current_to=current_to,
                field=field,
                level=level,
            )
        )
        rows = result.all()
        if not rows:
            return 0, 0, []
        return (
            int(rows[0].baseline_total or 0),
            int(rows[0].current_total or 0),
            [
                RoleGrowthPopulationRow(
                    job_id=str(row.job_id),
                    job_name=str(row.job_name),
                    field=str(row.field),
                    level=str(row.level),
                    baseline_count=int(row.baseline_count or 0),
                    current_count=int(row.current_count or 0),
                    support_source_count=int(row.support_source_count or 0),
                    support_company_count=int(row.support_company_count or 0),
                )
                for row in rows
            ],
        )

    def _latest_extraction_attempts(self) -> Any:
        return (
            select(
                ExtractionRun.raw_posting_id,
                ExtractionRun.extraction_id,
                ExtractionRun.status,
                ExtractionRun.parsed_result,
                func.row_number()
                .over(
                    partition_by=ExtractionRun.raw_posting_id,
                    order_by=(
                        ExtractionRun.created_at.desc(),
                        ExtractionRun.extraction_id.desc(),
                    ),
                )
                .label("extraction_rank"),
            )
            .where(ExtractionRun.deleted_at.is_(None))
            .subquery("latest_dashboard_validation_extraction")
        )

    def _cleaning_aggregate_query(
        self,
        *,
        from_: datetime,
        to: datetime,
        source_id: str | None,
    ) -> Any:
        latest = self._latest_extraction_attempts()
        removed_duplicates = func.coalesce(
            CleanedJobPosting.cleaning_result["removed_duplicate_count"].as_integer(),
            0,
        )
        retained_segments = func.coalesce(
            func.json_array_length(CleanedJobPosting.cleaning_result["segments"]),
            0,
        )
        query = (
            select(
                func.count(RawJobPosting.raw_posting_id).label("raw_record_count"),
                func.count(CleanedJobPosting.cleaned_posting_id).label(
                    "cleaned_record_count"
                ),
                func.count(CleanedJobPosting.cleaned_posting_id)
                .filter(CleanedJobPosting.dedup_status == "duplicate_content")
                .label("duplicate_record_count"),
                func.coalesce(func.sum(removed_duplicates), 0).label(
                    "removed_duplicate_segment_count"
                ),
                func.coalesce(func.sum(retained_segments), 0).label(
                    "retained_segment_count"
                ),
                func.count(latest.c.extraction_id)
                .filter(latest.c.extraction_rank == 1)
                .label("extraction_attempt_count"),
                func.count(latest.c.extraction_id)
                .filter(
                    latest.c.extraction_rank == 1,
                    latest.c.status == ExtractionStatus.SUCCEEDED.value,
                    latest.c.parsed_result.is_not(None),
                )
                .label("valid_extraction_count"),
            )
            .select_from(RawJobPosting)
            .outerjoin(
                CleanedJobPosting,
                and_(
                    CleanedJobPosting.raw_posting_id == RawJobPosting.raw_posting_id,
                    CleanedJobPosting.workspace_id == RawJobPosting.workspace_id,
                ),
            )
            .outerjoin(
                latest,
                and_(
                    latest.c.raw_posting_id == RawJobPosting.raw_posting_id,
                    latest.c.extraction_rank == 1,
                ),
            )
            .where(
                RawJobPosting.collected_at >= from_,
                RawJobPosting.collected_at < to,
            )
        )
        if source_id is not None:
            query = query.where(RawJobPosting.source_id == source_id)
        return query

    async def cleaning_aggregate(
        self,
        *,
        from_: datetime,
        to: datetime,
        source_id: str | None,
    ) -> CleaningAggregateRow:
        result = await self._session.execute(
            self._cleaning_aggregate_query(from_=from_, to=to, source_id=source_id)
        )
        row = result.one()
        return CleaningAggregateRow(
            raw_record_count=int(row.raw_record_count or 0),
            cleaned_record_count=int(row.cleaned_record_count or 0),
            duplicate_record_count=int(row.duplicate_record_count or 0),
            removed_duplicate_segment_count=int(
                row.removed_duplicate_segment_count or 0
            ),
            retained_segment_count=int(row.retained_segment_count or 0),
            extraction_attempt_count=int(row.extraction_attempt_count or 0),
            valid_extraction_count=int(row.valid_extraction_count or 0),
        )

    def _cross_source_validation_query(
        self,
        *,
        from_: datetime,
        to: datetime,
        source_id: str | None,
    ) -> Any:
        mapped_version = aliased(JobVersion)
        latest = self._latest_extraction_attempts()
        extracted_field = (
            latest.c.parsed_result["field"].as_string().label("extracted_field")
        )
        population_query = (
            select(
                Job.job_id,
                RawJobPosting.source_id,
                extracted_field,
            )
            .join(
                mapped_version,
                and_(
                    mapped_version.job_id == Job.job_id,
                    mapped_version.workspace_id == Job.workspace_id,
                ),
            )
            .join(
                JobVersionSource,
                and_(
                    JobVersionSource.job_version_id == mapped_version.job_version_id,
                    JobVersionSource.workspace_id == Job.workspace_id,
                ),
            )
            .join(
                RawJobPosting,
                and_(
                    RawJobPosting.raw_posting_id == JobVersionSource.raw_posting_id,
                    RawJobPosting.workspace_id == Job.workspace_id,
                ),
            )
            .join(
                CleanedJobPosting,
                and_(
                    CleanedJobPosting.raw_posting_id == RawJobPosting.raw_posting_id,
                    CleanedJobPosting.workspace_id == Job.workspace_id,
                ),
            )
            .outerjoin(
                latest,
                and_(
                    latest.c.raw_posting_id == RawJobPosting.raw_posting_id,
                    latest.c.extraction_rank == 1,
                    latest.c.status == ExtractionStatus.SUCCEEDED.value,
                ),
            )
            .where(
                Job.identity_type == "concept",
                Job.status.in_(CURATED_STATUSES),
                mapped_version.review_status.in_(CURATED_STATUSES),
                RawJobPosting.collected_at >= from_,
                RawJobPosting.collected_at < to,
            )
            .distinct()
        )
        if source_id is not None:
            population_query = population_query.where(
                RawJobPosting.source_id == source_id
            )
        population = population_query.subquery("dashboard_cross_source_population")
        return (
            select(
                population.c.job_id,
                func.count(func.distinct(population.c.source_id)).label("source_count"),
                func.count(func.distinct(population.c.source_id))
                .filter(population.c.extracted_field.is_not(None))
                .label("extracted_source_count"),
                func.count(func.distinct(population.c.extracted_field)).label(
                    "distinct_field_count"
                ),
            )
            .group_by(population.c.job_id)
            .order_by(population.c.job_id)
        )

    async def cross_source_validation_rows(
        self,
        *,
        from_: datetime,
        to: datetime,
        source_id: str | None,
    ) -> list[CrossSourceValidationRow]:
        result = await self._session.execute(
            self._cross_source_validation_query(
                from_=from_,
                to=to,
                source_id=source_id,
            )
        )
        return [
            CrossSourceValidationRow(
                job_id=str(row.job_id),
                source_count=int(row.source_count or 0),
                extracted_source_count=int(row.extracted_source_count or 0),
                distinct_field_count=int(row.distinct_field_count or 0),
            )
            for row in result.all()
        ]


def _optional_float(value: object | None) -> float | None:
    return None if value is None else float(value)


__all__ = ["DashboardRepository"]
