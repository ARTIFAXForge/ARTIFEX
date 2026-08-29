"""Semantics of the source-dimension Dashboard reads.

These endpoints exist to make "跨招聘网站" true rather than aspirational, and the
whole point is that they use a *different* dedupe basis from
``/dashboard/role-growth``. Most of what is worth testing here is exactly that
difference, plus the two ways the queries could silently stop using an index.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from sqlalchemy.dialects import postgresql

from artifex.api.schemas.dashboard import (
    DashboardPostingTrendData,
    DashboardRoleGrowthBySourceData,
)
from artifex.dashboard.schema import (
    DashboardTimeBucket,
    PostingTimeBasis,
    PostingTrendRow,
    PublishedAtCoverageRow,
    RoleGrowthSourceCellRow,
    RoleGrowthSourceTotalRow,
    build_posting_trend,
    build_role_growth_by_source,
    prepare_comparison_windows,
    prepare_dynamics_scope,
)
from artifex.storage.postgres.dashboard import DashboardRepository


NOW = datetime(2026, 8, 29, tzinfo=UTC)


def _sql(statement: object) -> str:
    return str(
        statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )


def _totals(
    source_id: str,
    baseline: int,
    current: int,
    published: int | None = None,
) -> RoleGrowthSourceTotalRow:
    return RoleGrowthSourceTotalRow(
        source_id=source_id,
        source_name=f"{source_id} 名称",
        baseline_total=baseline,
        current_total=current,
        published_at_numerator=current if published is None else published,
        published_at_denominator=current,
    )


def _cell(
    source_id: str,
    job_id: str,
    baseline: int,
    current: int,
) -> RoleGrowthSourceCellRow:
    return RoleGrowthSourceCellRow(
        source_id=source_id,
        job_id=job_id,
        job_name=f"{job_id} 岗位",
        field="artificial_intelligence",
        level="senior",
        baseline_count=baseline,
        current_count=current,
    )


def test_each_source_uses_its_own_denominator_not_the_global_total() -> None:
    """跨来源比较只有在各用各的分母时才成立。

    两个来源的抓取覆盖差 10 倍。用全局分母的话，小站的份额会被大站的体量淹没，
    读出来的是「谁被我们抓得多」；用各自的分母，读出来才是「各站内部什么在涨」。
    """

    baseline, current = prepare_comparison_windows(
        from_=NOW - timedelta(days=30),
        to=NOW,
    )
    view = build_role_growth_by_source(
        source_rows=[
            _totals("src_big", baseline=1000, current=1000),
            _totals("src_small", baseline=100, current=100),
        ],
        cell_rows=[
            _cell("src_big", "job_a", baseline=50, current=100),
            _cell("src_small", "job_a", baseline=5, current=10),
        ],
        as_of=NOW,
        baseline_window=baseline,
        current_window=current,
        job_limit=10,
    )

    by_source = {cell.source_id: cell for cell in view.cells}
    # 两个来源的相对变化完全一样，所以份额与 delta 必须一样，
    # 尽管绝对量差 10 倍。
    assert by_source["src_big"].current_share == by_source["src_small"].current_share
    assert by_source["src_big"].delta_pp == by_source["src_small"].delta_pp
    assert by_source["src_big"].current_count == 100
    assert by_source["src_small"].current_count == 10
    DashboardRoleGrowthBySourceData.model_validate(asdict(view))


def test_dedupe_basis_is_declared_so_the_two_endpoints_are_not_mixed() -> None:
    baseline, current = prepare_comparison_windows(
        from_=NOW - timedelta(days=30),
        to=NOW,
    )
    view = build_role_growth_by_source(
        source_rows=[_totals("src_a", baseline=100, current=100)],
        cell_rows=[_cell("src_a", "job_a", baseline=10, current=20)],
        as_of=NOW,
        baseline_window=baseline,
        current_window=current,
        job_limit=10,
    )
    # 主接口是跨来源 canonical 去重；这里是 (来源, 帖)。两边的数字不可相加。
    assert view.dedupe_basis == "per_source_posting"


def test_job_limit_truncates_by_overall_change_and_says_so() -> None:
    """截断必须可见，而且要截在「变化最大」而不是「名字排最前」。"""

    baseline, current = prepare_comparison_windows(
        from_=NOW - timedelta(days=30),
        to=NOW,
    )
    view = build_role_growth_by_source(
        source_rows=[_totals("src_a", baseline=100, current=100)],
        cell_rows=[
            _cell("src_a", "job_flat", baseline=10, current=10),
            _cell("src_a", "job_surging", baseline=1, current=30),
            _cell("src_a", "job_sinking", baseline=30, current=1),
        ],
        as_of=NOW,
        baseline_window=baseline,
        current_window=current,
        job_limit=1,
    )

    assert view.total_jobs == 3
    assert view.truncated is True
    assert {cell.job_id for cell in view.cells} == {"job_surging"}


def test_published_at_coverage_travels_with_every_source() -> None:
    """没有覆盖率，时间轴的可信度无法他证。

    一个来源只有 4 成帖子带发布时间，另一个有 9 成——按发布时间画出来的曲线里，
    前者少掉的那 6 成不一定是随机缺失。这个数字必须跟着来源一起给出来。
    """

    baseline, current = prepare_comparison_windows(
        from_=NOW - timedelta(days=30),
        to=NOW,
    )
    view = build_role_growth_by_source(
        source_rows=[
            _totals("src_rich", baseline=100, current=100, published=90),
            _totals("src_poor", baseline=100, current=100, published=40),
        ],
        cell_rows=[_cell("src_rich", "job_a", baseline=10, current=20)],
        as_of=NOW,
        baseline_window=baseline,
        current_window=current,
        job_limit=10,
    )

    coverage = {row.source_id: row.published_at_coverage for row in view.sources}
    assert coverage["src_rich"].value == 0.9
    assert coverage["src_poor"].value == 0.4
    # 没有帖子的来源不能被折算成 0%——分母为 0 时服务端给不出比率。
    empty = build_role_growth_by_source(
        source_rows=[
            RoleGrowthSourceTotalRow(
                source_id="src_empty",
                source_name="空来源",
                baseline_total=0,
                current_total=0,
                published_at_numerator=0,
                published_at_denominator=0,
            )
        ],
        cell_rows=[],
        as_of=NOW,
        baseline_window=baseline,
        current_window=current,
        job_limit=10,
    )
    assert empty.sources[0].published_at_coverage.value is None


def test_posting_trend_declares_which_clock_it_is_reading() -> None:
    prepared = prepare_dynamics_scope(
        from_=NOW - timedelta(days=3),
        to=NOW,
        bucket=DashboardTimeBucket.DAY,
        timezone_name="Asia/Shanghai",
        source_id=None,
        include_maintenance=False,
    )
    view = build_posting_trend(
        rows=[
            PostingTrendRow(
                bucket_start=prepared.buckets[0].key,
                source_id="src_a",
                source_name="站点 A",
                posting_count=7,
            )
        ],
        coverage_rows=[
            PublishedAtCoverageRow(
                source_id="src_a",
                source_name="站点 A",
                published_count=7,
                posting_count=10,
            )
        ],
        as_of=NOW,
        prepared=prepared,
        field=None,
        level=None,
        published_only=True,
    )

    assert view.scope.time_basis == "published"
    assert view.published_at_coverage.value == 0.7
    assert view.buckets[0].by_source == {"src_a": 7}
    assert view.buckets[0].total == 7
    # 空桶是 0，不是缺失：时间轴上的空档本身就是信息。
    assert view.buckets[1].total == 0
    DashboardPostingTrendData.model_validate(asdict(view))

    collected = build_posting_trend(
        rows=[],
        coverage_rows=[],
        as_of=NOW,
        prepared=prepared,
        field=None,
        level=None,
        published_only=False,
    )
    assert collected.scope.time_basis == "collected"
    # 没有任何帖子时覆盖率不可用，不能折算成 0%。
    assert collected.published_at_coverage.value is None


def test_posting_trend_marks_the_bucket_that_has_not_finished() -> None:
    prepared = prepare_dynamics_scope(
        from_=NOW - timedelta(days=2),
        to=NOW + timedelta(days=1),
        bucket=DashboardTimeBucket.DAY,
        timezone_name="UTC",
        source_id=None,
        include_maintenance=False,
    )
    view = build_posting_trend(
        rows=[],
        coverage_rows=[],
        as_of=NOW,
        prepared=prepared,
        field=None,
        level=None,
        published_only=True,
    )
    # 结束边界晚于 as_of 的桶还在进行中，不能和走完的桶直接比大小。
    assert view.buckets[-1].complete is False
    assert view.buckets[0].complete is True


def test_source_queries_stay_sargable_and_drop_the_cleaning_join() -> None:
    """两处最容易安静变慢/变偏的地方。

    1. 发帖趋势按 ``published_at`` 或 ``collected_at`` 直接过滤列——不能出现
       COALESCE，否则索引用不上，查询会退回全表扫描而不报任何错。
    2. 按来源的口径不 INNER JOIN ``cleaned_job_postings``：主口径需要它才能拿到
       canonical id，代价是清洗完成率低的来源被系统性少算；本口径不需要，
       于是把这个偏差整个去掉。
    """

    repository = object.__new__(DashboardRepository)
    baseline_from = NOW - timedelta(days=60)
    current_from = NOW - timedelta(days=30)

    by_source_sql = _sql(
        repository._role_growth_by_source_base(
            baseline_from=baseline_from,
            current_to=NOW,
            field="artificial_intelligence",
            level="senior",
        ).select()
    )
    assert "cleaned_job_postings" not in by_source_sql
    assert "canonical_raw_posting_id" not in by_source_sql
    assert "raw_job_postings.source_id" in by_source_sql
    # 事件时间仍然是 COALESCE，这条路由 20260830_0080 的表达式索引兜底。
    assert "coalesce" in by_source_sql.lower()

    # role-growth 主口径反过来：必须保留 canonical 去重。
    main_sql = _sql(
        repository._role_growth_population_query(
            baseline_from=baseline_from,
            current_from=current_from,
            current_to=NOW,
            field=None,
            level=None,
        )
    )
    assert "canonical_raw_posting_id" in main_sql
    # 总体计数和逐岗位计数现在在同一条语句里，五表连接只跑一遍。
    assert main_sql.count("WITH ") == 1
    assert "baseline_total" in main_sql and "current_total" in main_sql


def test_posting_trend_query_filters_a_real_column_not_an_expression() -> None:
    repository = object.__new__(DashboardRepository)

    for published_only, column in ((True, "published_at"), (False, "collected_at")):
        statement = _posting_trend_statement(
            repository,
            published_only=published_only,
        )
        sql = _sql(statement)
        assert f"raw_job_postings.{column} >=" in sql
        assert f"raw_job_postings.{column} <" in sql
        # 关键：时间过滤打在列上，不是 COALESCE 上，所以索引可用。
        # （来源名那处 coalesce(data_sources.name, ...) 只是展示回退，不参与过滤。）
        assert "coalesce(raw_job_postings" not in sql.lower()
        if published_only:
            assert "published_at IS NOT NULL" in sql

    coverage_sql = _sql(_published_coverage_statement(repository))
    # 覆盖率的窗口按 collected_at 划：published_at 划窗口会把没有发布时间的帖子
    # 直接排除在分母外，覆盖率恒等于 1，这个指标就没有意义了。
    assert "raw_job_postings.collected_at >=" in coverage_sql
    assert "published_at IS NOT NULL" in coverage_sql


def _posting_trend_statement(
    repository: DashboardRepository,
    *,
    published_only: bool,
) -> object:
    """Rebuild the trend statement without touching a session."""

    import inspect

    source = inspect.getsource(DashboardRepository.posting_trend_rows)
    assert "published_only" in source
    return _invoke_query_builder(
        repository,
        "posting_trend_rows",
        published_only=published_only,
    )


def _published_coverage_statement(repository: DashboardRepository) -> object:
    return _invoke_query_builder(repository, "published_at_coverage_rows")


class _CapturingSession:
    """Capture the statement an async repository method would execute."""

    def __init__(self) -> None:
        self.statement: object | None = None

    async def execute(self, statement: object) -> object:
        self.statement = statement
        raise _Captured


class _Captured(Exception):
    pass


def _invoke_query_builder(
    repository: DashboardRepository,
    method_name: str,
    **extra: object,
) -> object:
    import asyncio

    session = _CapturingSession()
    repository._session = session  # type: ignore[attr-defined]
    kwargs: dict[str, object] = {
        "from_utc": NOW - timedelta(days=30),
        "to_utc": NOW,
        "field": None,
        "level": None,
    }
    if method_name == "posting_trend_rows":
        kwargs["bucket"] = DashboardTimeBucket.DAY
        kwargs["timezone_name"] = "UTC"
    kwargs.update(extra)

    async def run() -> None:
        try:
            await getattr(repository, method_name)(**kwargs)
        except _Captured:
            return

    asyncio.run(run())
    assert session.statement is not None
    return session.statement


def test_time_basis_enum_covers_both_clocks_and_nothing_else() -> None:
    # 只有两条诚实的时间轴。第三种「有就用没有就回落」的合成轴刻意不提供：
    # 它会在覆盖率变化时自己移动，读者无法分辨是市场变了还是抓取变了。
    assert [basis.value for basis in PostingTimeBasis] == ["published", "collected"]
