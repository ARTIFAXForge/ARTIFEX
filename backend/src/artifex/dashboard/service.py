"""Read-only orchestration for Dashboard views."""

from __future__ import annotations

from datetime import datetime

from artifex.dashboard.schema import (
    AttentionPageView,
    CleaningValidationView,
    DashboardAttentionKind,
    DashboardSourceNotFoundError,
    DashboardTimeBucket,
    DynamicsView,
    EvaluationSummaryView,
    QualityFindingSeverity,
    QualitySummaryView,
    RoleGrowthView,
    build_attention_page,
    build_dynamics_view,
    build_evaluation_summary,
    build_cleaning_validation,
    build_quality_summary,
    build_role_growth,
    prepare_comparison_windows,
    prepare_dynamics_scope,
)
from artifex.storage.postgres.dashboard import DashboardRepository


class DashboardService:
    def __init__(self, repository: DashboardRepository) -> None:
        self._repository = repository

    async def dynamics(
        self,
        *,
        from_: datetime,
        to: datetime,
        bucket: DashboardTimeBucket = DashboardTimeBucket.DAY,
        timezone_name: str = "UTC",
        source_id: str | None = None,
        include_maintenance: bool = False,
        as_of: datetime | None = None,
    ) -> DynamicsView:
        prepared = prepare_dynamics_scope(
            from_=from_,
            to=to,
            bucket=bucket,
            timezone_name=timezone_name,
            source_id=source_id,
            include_maintenance=include_maintenance,
        )
        now = as_of or await self._repository.snapshot_as_of()
        await self._require_source(source_id)
        snapshot = await self._repository.source_snapshot(source_id=source_id)
        run_rows = await self._repository.dynamics_run_rows(
            from_utc=prepared.view.from_,
            to_utc=prepared.view.to,
            bucket=bucket,
            timezone_name=timezone_name,
            source_id=source_id,
            include_maintenance=include_maintenance,
        )
        record_rows = await self._repository.dynamics_record_rows(
            from_utc=prepared.view.from_,
            to_utc=prepared.view.to,
            bucket=bucket,
            timezone_name=timezone_name,
            source_id=source_id,
        )
        backlog = await self._repository.backlog_status_counts(source_id=source_id)
        return build_dynamics_view(
            as_of=now,
            prepared=prepared,
            source_snapshot=snapshot,
            run_rows=run_rows,
            record_rows=record_rows,
            backlog_status_counts=backlog,
        )

    async def quality_summary(
        self,
        *,
        field: str | None = None,
        level: str | None = None,
        job_status: str | None = None,
        rubric_version: str | None = None,
        as_of: datetime | None = None,
    ) -> QualitySummaryView:
        now = as_of or await self._repository.snapshot_as_of()
        rows = await self._repository.quality_population_rows(
            field=field,
            level=level,
            job_status=job_status,
            rubric_version=rubric_version,
            source_id=None,
        )
        return build_quality_summary(
            rows=rows,
            as_of=now,
            requested_rubric_version=rubric_version,
        )

    async def attention_items(
        self,
        *,
        kind: DashboardAttentionKind | None = None,
        min_severity: QualityFindingSeverity = QualityFindingSeverity.INFO,
        source_id: str | None = None,
        field: str | None = None,
        level: str | None = None,
        page: int = 1,
        page_size: int = 20,
        as_of: datetime | None = None,
    ) -> AttentionPageView:
        now = as_of or await self._repository.snapshot_as_of()
        await self._require_source(source_id)
        has_job_dimension_filter = field is not None or level is not None

        def includes(target: DashboardAttentionKind) -> bool:
            return kind is None or kind is target

        # Source/run/import/candidate items do not have trustworthy job
        # field/level ownership, so dimension-filtered requests exclude them at
        # the query boundary instead of fetching and discarding them later.
        source_rows = (
            await self._repository.source_attention_rows(source_id=source_id)
            if includes(DashboardAttentionKind.SOURCE_HEALTH)
            and not has_job_dimension_filter
            else []
        )
        run_rows = (
            await self._repository.latest_failed_run_rows(source_id=source_id)
            if includes(DashboardAttentionKind.DISCOVERY_RUN_FAILURE)
            and not has_job_dimension_filter
            else []
        )
        import_rows = (
            await self._repository.pending_import_rows(source_id=source_id)
            if includes(DashboardAttentionKind.IMPORT_REVIEW)
            and not has_job_dimension_filter
            else []
        )
        candidate_rows = (
            await self._repository.candidate_failure_rows(source_id=source_id)
            if includes(DashboardAttentionKind.CANDIDATE_FAILURE)
            and not has_job_dimension_filter
            else []
        )
        extraction_rows = (
            await self._repository.latest_extraction_failure_rows(
                source_id=source_id,
                field=field,
                level=level,
            )
            if includes(DashboardAttentionKind.EXTRACTION_FAILURE)
            else []
        )
        quality_rows = (
            await self._repository.attention_quality_rows(
                field=field,
                level=level,
                source_id=source_id,
                as_of=now,
                kind=kind,
                min_severity=min_severity,
            )
            if includes(DashboardAttentionKind.QUALITY_EVALUATION)
            or includes(DashboardAttentionKind.QUALITY_FINDING)
            else []
        )
        return build_attention_page(
            as_of=now,
            source_rows=source_rows,
            run_rows=run_rows,
            import_rows=import_rows,
            candidate_rows=candidate_rows,
            extraction_rows=extraction_rows,
            quality_rows=quality_rows,
            source_id=source_id,
            kind=kind,
            min_severity=min_severity,
            page=page,
            page_size=page_size,
        )

    async def evaluation_summary(
        self,
        *,
        as_of: datetime | None = None,
    ) -> EvaluationSummaryView:
        now = as_of or await self._repository.snapshot_as_of()
        rows = await self._repository.latest_evaluation_summary_rows()
        return build_evaluation_summary(rows=rows, as_of=now)

    async def role_growth(
        self,
        *,
        from_: datetime,
        to: datetime,
        field: str | None = None,
        level: str | None = None,
        page: int = 1,
        page_size: int = 20,
        as_of: datetime | None = None,
    ) -> RoleGrowthView:
        baseline_window, current_window = prepare_comparison_windows(
            from_=from_,
            to=to,
        )
        now = as_of or await self._repository.snapshot_as_of()
        baseline_total, current_total = await self._repository.role_growth_totals(
            baseline_from=baseline_window.from_,
            current_from=current_window.from_,
            current_to=current_window.to,
            field=field,
            level=level,
        )
        rows = await self._repository.role_growth_population_rows(
            baseline_from=baseline_window.from_,
            current_from=current_window.from_,
            current_to=current_window.to,
            field=field,
            level=level,
        )
        return build_role_growth(
            rows=rows,
            as_of=now,
            baseline_window=baseline_window,
            current_window=current_window,
            baseline_total=baseline_total,
            current_total=current_total,
            page=page,
            page_size=page_size,
        )

    async def cleaning_validation(
        self,
        *,
        from_: datetime,
        to: datetime,
        source_id: str | None = None,
        as_of: datetime | None = None,
    ) -> CleaningValidationView:
        _, window = prepare_comparison_windows(from_=from_, to=to)
        now = as_of or await self._repository.snapshot_as_of()
        await self._require_source(source_id)
        aggregate = await self._repository.cleaning_aggregate(
            from_=window.from_,
            to=window.to,
            source_id=source_id,
        )
        cross_source_rows = await self._repository.cross_source_validation_rows(
            from_=window.from_,
            to=window.to,
            source_id=source_id,
        )
        evaluation_rows = await self._repository.latest_evaluation_summary_rows()
        return build_cleaning_validation(
            aggregate=aggregate,
            cross_source_rows=cross_source_rows,
            evaluation_rows=evaluation_rows,
            as_of=now,
            window=window,
            source_id=source_id,
        )

    async def _require_source(self, source_id: str | None) -> None:
        if source_id is not None and not await self._repository.source_exists(
            source_id
        ):
            raise DashboardSourceNotFoundError(source_id)


__all__ = ["DashboardService"]
