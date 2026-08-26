from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import artifex.evolution.supplement_worker as supplement_worker_module
from artifex.evolution.capability_schema import ExtractionCohort, PostingObservation
from artifex.evolution.supplement_worker import (
    RoleCapabilitySupplementWorker,
    _corpus_replay_candidates,
    _employment_track_mismatch,
    _post_import_reasons,
    _retryable_import_error,
)
from artifex.evolution.web_supplement import (
    SupplementWindow,
    build_supplement_queries,
    parse_job_page,
    role_title_match_confidence,
)
from artifex.storage.postgres.role_capability_supplement import (
    ImportOutcome,
    RoleCapabilitySupplementRepository,
    SupplementClaim,
)
from artifex.websearch import SearchHit, SearchResponse


def test_supplement_worker_cancels_web_work_after_lease_is_lost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def exercise() -> None:
        lease_checked = asyncio.Event()
        work_started = asyncio.Event()
        work_cancelled = asyncio.Event()

        class FakeSession:
            def __init__(self) -> None:
                self.info: dict[str, object] = {}
                self.commit = AsyncMock()
                self.rollback = AsyncMock()

            async def __aenter__(self) -> "FakeSession":
                return self

            async def __aexit__(self, *_args: object) -> None:
                return None

        class LosingLeaseRepository:
            def __init__(self, _session: FakeSession) -> None:
                return None

            async def renew_claim(self, *_args: object, **_kwargs: object) -> bool:
                lease_checked.set()
                return False

        monkeypatch.setattr(
            supplement_worker_module,
            "RoleCapabilitySupplementRepository",
            LosingLeaseRepository,
        )
        worker = object.__new__(RoleCapabilitySupplementWorker)
        worker._worker_id = "supplement-worker-1"
        worker._lease_duration = timedelta(seconds=1)
        worker._lease_renew_interval = 0.01
        worker._session_factory = lambda: FakeSession()
        worker._queue_corpus_replays = AsyncMock(return_value=0)
        worker._fail = AsyncMock()
        worker._release = AsyncMock()

        async def block_web_work(_claim: object) -> None:
            work_started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                work_cancelled.set()
                raise

        worker._discover_fetch_and_queue = block_web_work  # type: ignore[method-assign]
        claim = SimpleNamespace(
            supplement_run_id="capsup_001",
            workspace_id="ws_default",
            worker_id="supplement-worker-1",
            attempt_count=1,
            previous_status="pending",
        )

        task = asyncio.create_task(worker._process_with_lease(claim))  # type: ignore[arg-type]
        await asyncio.wait_for(work_started.wait(), timeout=1)
        await asyncio.wait_for(lease_checked.wait(), timeout=1)

        await asyncio.wait_for(task, timeout=0.5)

        assert work_cancelled.is_set()
        worker._fail.assert_not_awaited()
        worker._release.assert_not_awaited()

    asyncio.run(exercise())


def test_query_plan_is_bounded_and_records_window_year() -> None:
    queries = build_supplement_queries(
        job_name="平台工程师",
        role_field="engineering",
        role_level="senior",
        windows=(
            SupplementWindow("baseline", date(2024, 1, 1), date(2024, 12, 31)),
            SupplementWindow("current", date(2025, 1, 1), date(2025, 12, 31)),
        ),
        maximum_per_window=2,
    )

    assert len(queries) == 4
    assert [item.target_window for item in queries] == [
        "baseline",
        "current",
        "baseline",
        "current",
    ]
    assert all(len(item.query) <= 200 for item in queries)
    assert all("2024" in queries[index].query for index in (0, 2))
    assert all("2025" in queries[index].query for index in (1, 3))
    assert "高级 5年以上" in queries[2].query
    assert all("-校招" in item.query for item in queries)
    assert all("after:" in item.query and "before:" in item.query for item in queries)
    assert all("-应届" in item.query for item in queries)


@pytest.mark.parametrize(
    ("hit_count", "expected_execute_count"),
    ((0, 0), (2, 1), (501, 2)),
)
def test_repository_batches_search_result_inserts(
    hit_count: int,
    expected_execute_count: int,
) -> None:
    session = MagicMock()
    session.execute = AsyncMock()
    repository = RoleCapabilitySupplementRepository(session)
    run = SimpleNamespace(search_log=[], updated_at=None)
    repository._required_claim = AsyncMock(return_value=run)  # type: ignore[method-assign]
    claim = SimpleNamespace(
        supplement_run_id="capsup_001",
        workspace_id="ws_default",
        attempt_count=1,
    )
    response = SearchResponse(
        query="平台工程师",
        provider="test",
        results=tuple(
            SearchHit(
                title=f"平台工程师 {index}",
                url=f"https://example.com/jobs/{index}",
                snippet="岗位职责与任职要求",
                source="example",
                rank=index,
            )
            for index in range(1, hit_count + 1)
        ),
    )

    inserted = asyncio.run(
        repository.record_search(
            claim,  # type: ignore[arg-type]
            target_window="current",
            query=response.query,
            response=response,
            now=datetime(2026, 8, 26, tzinfo=UTC),
        )
    )

    assert inserted == hit_count
    assert session.execute.await_count == expected_execute_count


def test_parser_accepts_auditable_schema_org_job_posting() -> None:
    description = "负责平台稳定性建设、自动化交付和可观测性治理。" * 30
    html = f"""
    <html><head><script type="application/ld+json">
    {{
      "@context": "https://schema.org",
      "@type": "JobPosting",
      "title": "高级平台工程师",
      "datePosted": "2025-06-15",
      "hiringOrganization": {{"@type": "Organization", "name": "示例科技"}},
      "jobLocation": {{"address": {{"addressLocality": "上海", "addressCountry": "CN"}}}},
      "description": {description!r}
    }}
    </script></head></html>
    """.replace("'", '"')

    parsed = parse_job_page(
        html.encode(),
        content_type="text/html; charset=utf-8",
        minimum_text_chars=300,
    )

    assert parsed is not None
    assert parsed.title == "高级平台工程师"
    assert parsed.company == "示例科技"
    assert parsed.location == "上海, CN"
    assert parsed.published_at == datetime(2025, 6, 15, tzinfo=UTC)
    assert len(parsed.raw_text) >= 300


def test_parser_rejects_page_without_company_or_publication_date() -> None:
    html = "<html><main><h1>平台工程师</h1><p>岗位职责</p></main></html>"

    assert (
        parse_job_page(
            html.encode(),
            content_type="text/html",
            minimum_text_chars=10,
        )
        is None
    )


def test_parser_supports_nonstandard_embedded_job_state() -> None:
    description = "负责Java服务开发、性能优化、单元测试与技术文档。" * 25
    html = f"""
    <html><head><title>java开发工程师招聘_示例科技招聘 - 招聘站</title>
    <script type="application/ld+json">
    {{"title":"java开发工程师招聘_示例科技招聘", "pubDate":"2026-08-21T10:10:08",
      "description":"职位摘要"}}
    </script>
    <script>window.__INITIAL_STATE__={{"companyName":"示例科技有限公司"}};</script>
    </head><body><div class="describtion-card__detail-content">{description}</div>
    </body></html>
    """

    parsed = parse_job_page(
        html.encode(),
        content_type="text/html",
        minimum_text_chars=300,
        expected_role="java开发工程师",
    )

    assert parsed is not None
    assert parsed.title == "java开发工程师"
    assert parsed.company == "示例科技有限公司"
    assert parsed.published_at == datetime(2026, 8, 21, 10, 10, 8, tzinfo=UTC)


def test_parser_uses_explicit_delivery_start_as_job_date() -> None:
    description = "岗位职责：完成模块编码与测试。任职要求：熟悉Java和Spring。" * 20
    html = f"""
    <html><head><title>Java开发工程师_浪潮集团校招_招聘站</title>
    <script>window.state={{"companyName":"浪潮集团","jobName":"Java开发工程师"}};</script>
    </head><body><div class="job-detail-infos">
      <p>投递时间：2024年6月28日-2025年6月30日</p>{description}
    </div></body></html>
    """

    parsed = parse_job_page(
        html.encode(),
        content_type="text/html",
        minimum_text_chars=300,
        expected_role="java开发工程师",
    )

    assert parsed is not None
    assert parsed.published_at == datetime(2024, 6, 28, tzinfo=UTC)
    assert parsed.company == "浪潮集团"


def test_parser_bounds_company_metadata_blob() -> None:
    description = "负责Java服务开发、性能优化、单元测试与技术文档。" * 25
    html = f"""
    <html><head><title>Java开发工程师_招聘站</title></head>
    <body><main>
      <p>公司名称： 小红书(xiaohongshu) 行业：互联网 官网：https://example.com/
      公司简介：不应进入公司名</p>
      <p>发布时间：2026-08-08</p><p>{description}</p>
    </main></body></html>
    """

    parsed = parse_job_page(
        html.encode(),
        content_type="text/html",
        minimum_text_chars=300,
        expected_role="java开发工程师",
    )

    assert parsed is not None
    assert parsed.company == "小红书(xiaohongshu)"


def test_parser_supports_visible_recruitment_article_without_schema_org() -> None:
    description = (
        "岗位职责：负责Java服务开发、性能优化和单元测试。任职要求：熟悉Spring。" * 20
    )
    html = f"""
    <html><head><title>2024国投证券Java开发工程师社招公告_银行招聘网</title></head>
    <body><nav>国投证券招聘</nav><p>发布时间：2024-03-11</p>
    <div>{description}</div><footer>版权所有</footer></body></html>
    """

    parsed = parse_job_page(
        html.encode(),
        content_type="text/html",
        minimum_text_chars=300,
        expected_role="Java开发工程师",
    )

    assert parsed is not None
    assert parsed.company == "国投证券"
    assert parsed.published_at == datetime(2024, 3, 11, tzinfo=UTC)
    assert parsed.raw_text.startswith("岗位职责")


def test_parser_honors_html_meta_charset_without_response_charset() -> None:
    description = "岗位职责：负责Java服务开发。任职要求：熟悉Spring和数据库。" * 25
    html = f"""
    <html><head><meta http-equiv="Content-Type" content="text/html; charset=gb2312">
    <title>Java开发工程师_示例证券社招_银行招聘网</title></head>
    <body><p>示例证券招聘</p><p>发布时间：2024-03-11</p><div>{description}</div></body></html>
    """.encode("gb18030")

    parsed = parse_job_page(
        html,
        content_type="text/html",
        minimum_text_chars=300,
        expected_role="Java开发工程师",
    )

    assert parsed is not None
    assert parsed.company == "示例证券"
    assert parsed.published_at == datetime(2024, 3, 11, tzinfo=UTC)


def test_parser_removes_role_prefix_from_visible_company_line() -> None:
    description = "岗位职责：负责Java服务开发。任职要求：熟悉Spring和数据库。" * 25
    html = f"""
    <html><head><title>Java开发工程师-深圳竹云科技股份有限公司北京分公司</title></head>
    <body><p>Java开发工程师-深圳竹云科技股份有限公司北京分公司</p>
    <p>发布时间：2024-11-26</p><div>{description}</div></body></html>
    """

    parsed = parse_job_page(
        html.encode(),
        content_type="text/html",
        minimum_text_chars=300,
        expected_role="Java开发工程师",
    )

    assert parsed is not None
    assert parsed.company == "深圳竹云科技股份有限公司北京分公司"


def test_role_title_match_is_deterministic() -> None:
    assert role_title_match_confidence("平台工程师", "平台工程师") == 1.0
    assert role_title_match_confidence("平台工程师", "高级平台工程师") > 0.5
    assert role_title_match_confidence("平台工程师", "销售经理") < 0.5
    assert (
        role_title_match_confidence("java开发工程师", "Java开发工程师（2026届春招）")
        == 0.9
    )


def test_intermediate_role_rejects_explicit_campus_title_before_llm() -> None:
    assert _employment_track_mismatch(
        "intermediate",
        "2024届校招-Java开发工程师-本科",
    )
    assert _employment_track_mismatch("senior", "Java开发工程师（应届生）")
    assert not _employment_track_mismatch(
        "intermediate",
        "Java开发工程师-社会招聘",
    )
    assert not _employment_track_mismatch("junior", "Java开发工程师-校招")


def test_corpus_replay_balances_windows_and_respects_run_budget() -> None:
    target = ExtractionCohort(
        "stealth/ox-alpha",
        "1.3.2",
        "1.3.0",
        "extraction-normalizer/1.2",
    )
    legacy = ExtractionCohort(
        "stealth/ox-alpha",
        "1.3.2",
        "1.3.0",
        "extraction-normalizer/1.1",
    )
    claim = SupplementClaim(
        supplement_run_id="capsup_test",
        workspace_id="ws_test",
        source_evolution_id="evol_test",
        job_id="job_test",
        job_name="Java开发工程师",
        role_field="software_development",
        role_level="intermediate",
        baseline_start=datetime(2024, 1, 1, tzinfo=UTC),
        baseline_end=datetime(2024, 12, 31, 23, 59, 59, tzinfo=UTC),
        current_start=datetime(2026, 1, 1, tzinfo=UTC),
        current_end=datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC),
        min_confidence=0.75,
        target_cohort=target,
        worker_id="worker-test",
        attempt_count=1,
        previous_status="pending",
    )

    def observation(
        posting_id: str,
        published_at: datetime,
        cohort: ExtractionCohort,
    ) -> PostingObservation:
        return PostingObservation(
            posting_id=posting_id,
            role_id="job_test",
            role_name="Java开发工程师",
            parent_role_id=None,
            published_at=published_at,
            collected_at=published_at,
            source_id="source_test",
            source_weight=1.0,
            company=f"company-{posting_id}",
            content_hash=f"hash-{posting_id}",
            role_confidence=0.9,
            cohort=cohort,
            title="Java开发工程师",
        )

    candidates = _corpus_replay_candidates(
        claim,
        (
            observation("target-baseline", claim.baseline_start, target),
            observation("legacy-baseline-1", claim.baseline_start, legacy),
            observation("legacy-baseline-2", claim.baseline_end, legacy),
            observation("legacy-current-1", claim.current_start, legacy),
            observation("legacy-current-2", claim.current_end, legacy),
        ),
        excluded_posting_ids={"legacy-baseline-1"},
        limit=2,
    )

    assert [(window, item.posting_id) for window, item in candidates] == [
        ("current", "legacy-current-1"),
        ("baseline", "legacy-baseline-2"),
    ]


def test_import_retry_is_limited_to_transient_provider_failures() -> None:
    assert _retryable_import_error("JD_QUALITY_SCORING_RATE_LIMITED")
    assert _retryable_import_error("LLM_TIMEOUT")
    assert _retryable_import_error("LLM_UNAVAILABLE")
    assert not _retryable_import_error("JD_QUALITY_SCORING_FAILED")
    assert not _retryable_import_error(None)


def test_post_import_gate_accepts_only_exact_leaf_role() -> None:
    claim = SupplementClaim(
        supplement_run_id="capsup_test",
        workspace_id="ws_default",
        source_evolution_id="evol_source",
        job_id="job_target",
        job_name="java开发工程师",
        role_field="software_development",
        role_level="intermediate",
        baseline_start=datetime(2024, 1, 1, tzinfo=UTC),
        baseline_end=datetime(2024, 12, 31, 23, 59, 59, tzinfo=UTC),
        current_start=datetime(2026, 1, 1, tzinfo=UTC),
        current_end=datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC),
        min_confidence=0.75,
        target_cohort=ExtractionCohort(
            "stealth/ox-alpha",
            "1.3.2",
            "1.3.0",
            "extraction-normalizer/1.2",
        ),
        worker_id="worker-test",
        attempt_count=1,
        previous_status="waiting_imports",
    )

    accepted = ImportOutcome(
        status="succeeded",
        normalized_name="Java开发工程师",
        role_field="software_development",
        role_level="intermediate",
        role_confidence=0.93,
        extraction_cohort=claim.target_cohort,
    )
    assert _post_import_reasons(claim, accepted) == []

    rejected = ImportOutcome(
        status="succeeded",
        normalized_name="Java测试工程师",
        role_field="quality_assurance",
        role_level="junior",
        role_confidence=0.70,
        duplicate_content=True,
        extraction_cohort=ExtractionCohort(
            "stealth/ox-alpha",
            "1.3.2",
            "1.3.0",
            "extraction-normalizer/1.1",
        ),
    )
    assert _post_import_reasons(claim, rejected) == [
        "duplicate_content_reused",
        "extracted_role_name_mismatch",
        "extracted_role_field_mismatch",
        "extracted_role_level_mismatch",
        "extracted_role_confidence_low",
        "extraction_cohort_mismatch",
    ]
