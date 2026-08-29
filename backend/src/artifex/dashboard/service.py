"""Read-only orchestration for Dashboard views."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Hashable
from datetime import datetime
from typing import TypeVar

from artifex.dashboard.cache import DashboardCache, DashboardCacheBlock
from artifex.dashboard.schema import (
    AttentionPageView,
    CleaningValidationView,
    DashboardAttentionKind,
    DashboardSourceNotFoundError,
    DashboardTimeBucket,
    DynamicsView,
    EvaluationSummaryRow,
    EvaluationSummaryView,
    QualityFindingSeverity,
    PostingTrendView,
    QualitySummaryView,
    ROLE_GROWTH_BY_SOURCE_DEFAULT_JOB_LIMIT,
    RoleGrowthBySourceView,
    RoleGrowthView,
    build_attention_page,
    build_dynamics_view,
    build_evaluation_summary,
    build_cleaning_validation,
    build_posting_trend,
    build_quality_summary,
    build_role_growth,
    build_role_growth_by_source,
    prepare_comparison_windows,
    prepare_dynamics_scope,
)
from artifex.storage.postgres.dashboard import DashboardRepository


ValueT = TypeVar("ValueT")


class DashboardService:
    def __init__(
        self,
        repository: DashboardRepository,
        *,
        cache: DashboardCache | None = None,
        workspace_id: str | None = None,
    ) -> None:
        self._repository = repository
        self._cache = cache
        self._workspace_id = workspace_id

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
        window_key = (
            prepared.view.from_,
            prepared.view.to,
            bucket.value,
            timezone_name,
            source_id,
        )

        async def load() -> DynamicsView:
            now = as_of or await self._repository.snapshot_as_of()
            await self._require_source(source_id)
            snapshot = await self._cached(
                DashboardCacheBlock.DYNAMICS_SOURCE_SNAPSHOT,
                (source_id,),
                lambda: self._repository.source_snapshot(source_id=source_id),
            )
            run_rows = await self._cached(
                DashboardCacheBlock.DYNAMICS_RUNS,
                (*window_key, include_maintenance),
                lambda: self._repository.dynamics_run_rows(
                    from_utc=prepared.view.from_,
                    to_utc=prepared.view.to,
                    bucket=bucket,
                    timezone_name=timezone_name,
                    source_id=source_id,
                    include_maintenance=include_maintenance,
                ),
            )
            record_rows = await self._cached(
                DashboardCacheBlock.DYNAMICS_RECORDS,
                window_key,
                lambda: self._repository.dynamics_record_rows(
                    from_utc=prepared.view.from_,
                    to_utc=prepared.view.to,
                    bucket=bucket,
                    timezone_name=timezone_name,
                    source_id=source_id,
                ),
            )
            backlog = await self._cached(
                DashboardCacheBlock.DYNAMICS_BACKLOG,
                (source_id,),
                lambda: self._repository.backlog_status_counts(source_id=source_id),
            )
            return build_dynamics_view(
                as_of=now,
                prepared=prepared,
                source_snapshot=snapshot,
                run_rows=run_rows,
                record_rows=record_rows,
                backlog_status_counts=backlog,
            )

        return await self._cached(
            DashboardCacheBlock.DYNAMICS,
            (*window_key, include_maintenance, as_of),
            load,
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
        key = (field, level, job_status, rubric_version)

        async def load() -> QualitySummaryView:
            now = as_of or await self._repository.snapshot_as_of()
            rows = await self._cached(
                DashboardCacheBlock.QUALITY_POPULATION,
                key,
                lambda: self._repository.quality_population_rows(
                    field=field,
                    level=level,
                    job_status=job_status,
                    rubric_version=rubric_version,
                    source_id=None,
                ),
            )
            return build_quality_summary(
                rows=rows,
                as_of=now,
                requested_rubric_version=rubric_version,
            )

        return await self._cached(
            DashboardCacheBlock.QUALITY,
            (*key, as_of),
            load,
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
        kind_value = kind.value if kind is not None else None

        async def load() -> AttentionPageView:
            now = as_of or await self._repository.snapshot_as_of()
            await self._require_source(source_id)
            has_job_dimension_filter = field is not None or level is not None

            def includes(target: DashboardAttentionKind) -> bool:
                return kind is None or kind is target

            # Source/run/import/candidate items do not have trustworthy job
            # field/level ownership, so filtered requests skip them entirely.
            source_rows = (
                await self._cached(
                    DashboardCacheBlock.ATTENTION_SOURCES,
                    (source_id,),
                    lambda: self._repository.source_attention_rows(source_id=source_id),
                )
                if includes(DashboardAttentionKind.SOURCE_HEALTH)
                and not has_job_dimension_filter
                else []
            )
            run_rows = (
                await self._cached(
                    DashboardCacheBlock.ATTENTION_RUNS,
                    (source_id,),
                    lambda: self._repository.latest_failed_run_rows(source_id=source_id),
                )
                if includes(DashboardAttentionKind.DISCOVERY_RUN_FAILURE)
                and not has_job_dimension_filter
                else []
            )
            import_rows = (
                await self._cached(
                    DashboardCacheBlock.ATTENTION_IMPORTS,
                    (source_id,),
                    lambda: self._repository.pending_import_rows(source_id=source_id),
                )
                if includes(DashboardAttentionKind.IMPORT_REVIEW)
                and not has_job_dimension_filter
                else []
            )
            candidate_rows = (
                await self._cached(
                    DashboardCacheBlock.ATTENTION_CANDIDATES,
                    (source_id,),
                    lambda: self._repository.candidate_failure_rows(source_id=source_id),
                )
                if includes(DashboardAttentionKind.CANDIDATE_FAILURE)
                and not has_job_dimension_filter
                else []
            )
            extraction_rows = (
                await self._cached(
                    DashboardCacheBlock.ATTENTION_EXTRACTIONS,
                    (source_id, field, level),
                    lambda: self._repository.latest_extraction_failure_rows(
                        source_id=source_id,
                        field=field,
                        level=level,
                    ),
                )
                if includes(DashboardAttentionKind.EXTRACTION_FAILURE)
                else []
            )
            quality_rows = (
                await self._cached(
                    DashboardCacheBlock.ATTENTION_QUALITY,
                    (
                        source_id,
                        field,
                        level,
                        kind_value,
                        min_severity.value,
                        as_of,
                    ),
                    lambda: self._repository.attention_quality_rows(
                        field=field,
                        level=level,
                        source_id=source_id,
                        as_of=now,
                        kind=kind,
                        min_severity=min_severity,
                    ),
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

        return await self._cached(
            DashboardCacheBlock.ATTENTION,
            (
                kind_value,
                min_severity.value,
                source_id,
                field,
                level,
                page,
                page_size,
                as_of,
            ),
            load,
        )

    async def evaluation_summary(
        self,
        *,
        as_of: datetime | None = None,
    ) -> EvaluationSummaryView:
        async def load() -> EvaluationSummaryView:
            now = as_of or await self._repository.snapshot_as_of()
            rows = await self._evaluation_rows()
            return build_evaluation_summary(rows=rows, as_of=now)

        return await self._cached(
            DashboardCacheBlock.EVALUATION,
            (as_of,),
            load,
        )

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
        population_key = (
            baseline_window.from_,
            current_window.from_,
            current_window.to,
            field,
            level,
        )

        async def load() -> RoleGrowthView:
            now = as_of or await self._repository.snapshot_as_of()
            # 一次取数拿回逐岗位计数与两个窗口的总体计数。过去这里是两个缓存块，
            # 各自重建同一套五表 DISTINCT 连接并各跑一遍。
            baseline_total, current_total, rows = await self._cached(
                DashboardCacheBlock.ROLE_GROWTH_POPULATION,
                population_key,
                lambda: self._repository.role_growth_population(
                    baseline_from=baseline_window.from_,
                    current_from=current_window.from_,
                    current_to=current_window.to,
                    field=field,
                    level=level,
                ),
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

        return await self._cached(
            DashboardCacheBlock.ROLE_GROWTH,
            (*population_key, page, page_size, as_of),
            load,
        )

    async def role_growth_by_source(
        self,
        *,
        from_: datetime,
        to: datetime,
        field: str | None = None,
        level: str | None = None,
        job_limit: int = ROLE_GROWTH_BY_SOURCE_DEFAULT_JOB_LIMIT,
        as_of: datetime | None = None,
    ) -> RoleGrowthBySourceView:
        """按来源拆开的份额变化。

        和 :meth:`role_growth` 是**两个不同的去重口径**，不是同一个接口的分组视图：
        主口径按跨来源 canonical 帖去重，本口径按 (来源, 帖) 计数，各来源用自己的
        分母。响应里的 ``dedupe_basis`` 就是为了让读者知道自己拿的是哪一个，
        两个接口的数字不能相加，也不能互相校验。
        """

        baseline_window, current_window = prepare_comparison_windows(
            from_=from_,
            to=to,
        )
        population_key = (
            baseline_window.from_,
            current_window.from_,
            current_window.to,
            field,
            level,
        )

        async def load() -> RoleGrowthBySourceView:
            now = as_of or await self._repository.snapshot_as_of()
            source_rows = await self._cached(
                DashboardCacheBlock.ROLE_GROWTH_SOURCE_TOTALS,
                population_key,
                lambda: self._repository.role_growth_source_totals(
                    baseline_from=baseline_window.from_,
                    current_from=current_window.from_,
                    current_to=current_window.to,
                    field=field,
                    level=level,
                ),
            )
            cell_rows = await self._cached(
                DashboardCacheBlock.ROLE_GROWTH_SOURCE_CELLS,
                population_key,
                lambda: self._repository.role_growth_source_cells(
                    baseline_from=baseline_window.from_,
                    current_from=current_window.from_,
                    current_to=current_window.to,
                    field=field,
                    level=level,
                ),
            )
            return build_role_growth_by_source(
                source_rows=source_rows,
                cell_rows=cell_rows,
                as_of=now,
                baseline_window=baseline_window,
                current_window=current_window,
                job_limit=job_limit,
            )

        return await self._cached(
            DashboardCacheBlock.ROLE_GROWTH_BY_SOURCE,
            (*population_key, job_limit, as_of),
            load,
        )

    async def posting_trend(
        self,
        *,
        from_: datetime,
        to: datetime,
        bucket: DashboardTimeBucket = DashboardTimeBucket.DAY,
        timezone_name: str = "UTC",
        field: str | None = None,
        level: str | None = None,
        published_only: bool = True,
        as_of: datetime | None = None,
    ) -> PostingTrendView:
        """招聘帖到达量的时间序列，按来源分组。

        默认 ``published_only=True``：只有站点自己给了发布时间的帖子才进这条
        时间轴，所以它可以诚实地叫「市场发布节奏」。想看我们自己的采集节奏就传
        ``published_only=False``，两条轴各自都是可索引的列过滤，都不会退化成
        全表扫描。响应里的 ``published_at_coverage`` 告诉读者前者丢掉了多少。
        """

        prepared = prepare_dynamics_scope(
            from_=from_,
            to=to,
            bucket=bucket,
            timezone_name=timezone_name,
            source_id=None,
            include_maintenance=False,
        )
        scope_key = (
            prepared.view.from_,
            prepared.view.to,
            prepared.view.bucket,
            prepared.view.timezone,
            field,
            level,
            published_only,
        )

        async def load() -> PostingTrendView:
            now = as_of or await self._repository.snapshot_as_of()
            rows = await self._cached(
                DashboardCacheBlock.POSTING_TREND_ROWS,
                scope_key,
                lambda: self._repository.posting_trend_rows(
                    from_utc=prepared.view.from_,
                    to_utc=prepared.view.to,
                    bucket=bucket,
                    timezone_name=prepared.view.timezone,
                    field=field,
                    level=level,
                    published_only=published_only,
                ),
            )
            coverage_rows = await self._cached(
                DashboardCacheBlock.PUBLISHED_AT_COVERAGE,
                (prepared.view.from_, prepared.view.to, field, level),
                lambda: self._repository.published_at_coverage_rows(
                    from_utc=prepared.view.from_,
                    to_utc=prepared.view.to,
                    field=field,
                    level=level,
                ),
            )
            return build_posting_trend(
                rows=rows,
                coverage_rows=coverage_rows,
                as_of=now,
                prepared=prepared,
                field=field,
                level=level,
                published_only=published_only,
            )

        return await self._cached(
            DashboardCacheBlock.POSTING_TREND,
            (*scope_key, as_of),
            load,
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
        window_key = (window.from_, window.to, source_id)

        async def load() -> CleaningValidationView:
            now = as_of or await self._repository.snapshot_as_of()
            await self._require_source(source_id)
            aggregate = await self._cached(
                DashboardCacheBlock.CLEANING_AGGREGATE,
                window_key,
                lambda: self._repository.cleaning_aggregate(
                    from_=window.from_,
                    to=window.to,
                    source_id=source_id,
                ),
            )
            cross_source_rows = await self._cached(
                DashboardCacheBlock.CLEANING_CROSS_SOURCE,
                window_key,
                lambda: self._repository.cross_source_validation_rows(
                    from_=window.from_,
                    to=window.to,
                    source_id=source_id,
                ),
            )
            evaluation_rows = await self._evaluation_rows()
            return build_cleaning_validation(
                aggregate=aggregate,
                cross_source_rows=cross_source_rows,
                evaluation_rows=evaluation_rows,
                as_of=now,
                window=window,
                source_id=source_id,
            )

        return await self._cached(
            DashboardCacheBlock.CLEANING,
            (*window_key, as_of),
            load,
        )

    async def _evaluation_rows(self) -> list[EvaluationSummaryRow]:
        return await self._cached(
            DashboardCacheBlock.EVALUATION_ROWS,
            (),
            self._repository.latest_evaluation_summary_rows,
        )

    async def _cached(
        self,
        block: DashboardCacheBlock,
        parameters: tuple[Hashable, ...],
        loader: Callable[[], Awaitable[ValueT]],
    ) -> ValueT:
        if self._cache is None or self._workspace_id is None:
            return await loader()
        return await self._cache.get_or_load(
            workspace_id=self._workspace_id,
            block=block,
            parameters=parameters,
            loader=loader,
        )

    async def _require_source(self, source_id: str | None) -> None:
        if source_id is not None and not await self._repository.source_exists(
            source_id
        ):
            raise DashboardSourceNotFoundError(source_id)


__all__ = ["DashboardService"]
