"""Dashboard metric semantics, orchestration, and PostgreSQL query tests."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.dashboard import router
from artifex.api.schemas.dashboard import (
    DashboardAttentionPage,
    DashboardDynamicsData,
    DashboardQualitySummaryData,
)
from artifex.dashboard.cache import DashboardCache
from artifex.dashboard.schema import (
    ATTENTION_POLICY_VERSION,
    CURRENT_RUBRIC_VERSION,
    CURRENT_SCORE_POLICY_VERSION,
    AttentionKind,
    AttentionSeverity,
    CandidateFailureAttentionRow,
    DashboardSourceNotFoundError,
    DashboardTimeBucket,
    DashboardValidationError,
    ExtractionFailureAttentionRow,
    ImportAttentionRow,
    QualityPopulationRow,
    RecordAggregateRow,
    RunAggregateRow,
    RunAttentionRow,
    SourceAttentionRow,
    SourceSnapshotRow,
    build_attention_page,
    build_dynamics_view,
    build_quality_summary,
    prepare_dynamics_scope,
)
from artifex.dashboard.service import DashboardService
from artifex.storage.postgres.dashboard import DashboardRepository
from artifex.storage.postgres.workspace_scope import WorkspaceScopeViolation


NOW = datetime(2026, 8, 25, 4, tzinfo=UTC)  # Asia/Shanghai 12:00


def test_dashboard_repository_imports_in_a_fresh_interpreter() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from artifex.storage.postgres.dashboard import DashboardRepository",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def _quality_row(
    *,
    job_id: str,
    status: str | None,
    evaluation_id: str | None = None,
    valid_until: datetime | None = None,
    overall: float | None = None,
    temporal: float | None = 50,
    findings: list[dict[str, object]] | None = None,
) -> QualityPopulationRow:
    evaluated = evaluation_id is not None
    return QualityPopulationRow(
        job_id=job_id,
        job_version_id=f"jobv_{job_id}",
        job_status="published",
        field="information_technology",
        level="senior",
        evaluation_id=evaluation_id,
        rubric_version=(CURRENT_RUBRIC_VERSION if evaluated else None),
        score_policy_version=(CURRENT_SCORE_POLICY_VERSION if evaluated else None),
        score_status=status,
        score_as_of=(NOW - timedelta(hours=1) if evaluated else None),
        valid_until=valid_until,
        data_record_score=(80 if evaluated else None),
        content_quality_score=(70 if evaluated else None),
        extraction_evidence_score=(90 if evaluated else None),
        temporal_score=(temporal if evaluated else None),
        content_independence_score=(60 if evaluated else None),
        jd_overall_score=overall,
        evaluation_result=({"findings": findings or []} if evaluated else None),
        evaluation_created_at=(NOW - timedelta(hours=1) if evaluated else None),
    )


def test_dynamics_zero_fills_and_uses_full_calendar_boundary_for_complete() -> None:
    prepared = prepare_dynamics_scope(
        from_=datetime(2026, 8, 24, 0),
        to=datetime(2026, 8, 25, 10),
        bucket=DashboardTimeBucket.DAY,
        timezone_name="Asia/Shanghai",
        source_id=None,
        include_maintenance=False,
    )
    view = build_dynamics_view(
        as_of=NOW,
        prepared=prepared,
        source_snapshot=SourceSnapshotRow(3, 2, 1, NOW - timedelta(hours=2)),
        run_rows=[
            RunAggregateRow(
                bucket_start=datetime(2026, 8, 24),
                status="succeeded",
                run_count=2,
                pages_fetched=8,
                items_discovered=30,
                known_items=5,
                new_candidates=12,
                new_jobs_created=4,
                failed_items=1,
            ),
            RunAggregateRow(
                bucket_start=datetime(2026, 8, 25),
                status="failed",
                run_count=1,
                pages_fetched=1,
                items_discovered=2,
                known_items=0,
                new_candidates=1,
                new_jobs_created=0,
                failed_items=2,
            ),
        ],
        record_rows=[
            RecordAggregateRow(
                bucket_start=datetime(2026, 8, 24),
                status="ingested",
                record_count=10,
                linked_job_count=8,
            )
        ],
        backlog_status_counts={"pending_review": 3, "ingested": 7, "known": 2},
    )

    assert view.scope.from_ == datetime(2026, 8, 23, 16, tzinfo=UTC)
    assert view.scope.included_run_types == (
        "incremental",
        "extended",
        "full",
        "repair",
    )
    assert view.runs.total == 3
    assert view.runs.by_status == {
        "pending": 0,
        "running": 0,
        "succeeded": 2,
        "failed": 1,
        "cancelled": 0,
    }
    assert view.runs.success_rate.value == pytest.approx(2 / 3, abs=1e-6)
    assert view.records.link_rate.value == 0.8
    assert view.backlog.total == 12
    assert view.backlog.status_counts["ingested"] == 7
    assert len(view.buckets) == 2
    assert view.buckets[0].complete is True
    # The response end is clipped to 10:00, but the natural day ends at 00:00
    # on Aug 26, so the current bucket is not complete at local noon.
    assert view.buckets[1].end == datetime(2026, 8, 25, 2, tzinfo=UTC)
    assert view.buckets[1].complete is False
    assert view.buckets[1].succeeded == 0
    assert view.buckets[1].failed == 1
    assert view.buckets[1].first_discovered_count == 0

    # Alias-aware Pydantic conversion emits the public `from` property.
    payload = DashboardDynamicsData.model_validate(asdict(view)).model_dump(
        mode="json", by_alias=True
    )
    assert "from" in payload["scope"]
    assert "from_" not in payload["scope"]


def test_dynamics_week_starts_monday_and_maintenance_scope_is_explicit() -> None:
    prepared = prepare_dynamics_scope(
        from_=datetime(2026, 8, 17, tzinfo=UTC),  # Monday
        to=datetime(2026, 8, 31, tzinfo=UTC),
        bucket=DashboardTimeBucket.WEEK,
        timezone_name="UTC",
        source_id="src_1",
        include_maintenance=True,
    )
    assert len(prepared.buckets) == 2
    assert prepared.buckets[0].start.weekday() == 0
    assert prepared.view.included_run_types[-2:] == ("probe", "reprofile")


def test_dynamics_hour_uses_one_real_hour_per_bucket() -> None:
    prepared = prepare_dynamics_scope(
        from_=datetime(2026, 8, 25, 0, tzinfo=UTC),
        to=datetime(2026, 8, 25, 8, tzinfo=UTC),
        bucket=DashboardTimeBucket.HOUR,
        timezone_name="Asia/Shanghai",
        source_id=None,
        include_maintenance=False,
    )

    assert len(prepared.buckets) == 8
    assert all(
        item.end - item.start == timedelta(hours=1)
        for item in prepared.buckets
    )
    assert prepared.view.bucket == "hour"


def test_dynamics_hour_preserves_both_hours_during_dst_fold() -> None:
    prepared = prepare_dynamics_scope(
        from_=datetime(2026, 11, 1, 0),
        to=datetime(2026, 11, 1, 4),
        bucket=DashboardTimeBucket.HOUR,
        timezone_name="America/New_York",
        source_id=None,
        include_maintenance=False,
    )

    assert len(prepared.buckets) == 5
    assert [item.start for item in prepared.buckets] == [
        datetime(2026, 11, 1, hour, tzinfo=UTC)
        for hour in range(4, 9)
    ]
    repeated_hours = [
        item.key
        for item in prepared.buckets
        if item.key.hour == 1
    ]
    assert len(repeated_hours) == 2
    assert repeated_hours[0].utcoffset() != repeated_hours[1].utcoffset()


def test_dynamics_dst_day_returns_utc_boundaries_but_uses_local_natural_day() -> None:
    prepared = prepare_dynamics_scope(
        from_=datetime(2026, 3, 8, 0),
        to=datetime(2026, 3, 9, 0),
        bucket=DashboardTimeBucket.DAY,
        timezone_name="America/New_York",
        source_id=None,
        include_maintenance=False,
    )
    view = build_dynamics_view(
        as_of=datetime(2026, 3, 9, 5, tzinfo=UTC),
        prepared=prepared,
        source_snapshot=SourceSnapshotRow(0, 0, 0, None),
        run_rows=[],
        record_rows=[],
        backlog_status_counts={},
    )
    assert view.buckets[0].start == datetime(2026, 3, 8, 5, tzinfo=UTC)
    assert view.buckets[0].end == datetime(2026, 3, 9, 4, tzinfo=UTC)
    assert view.buckets[0].end - view.buckets[0].start == timedelta(hours=23)
    assert view.buckets[0].complete is True


def test_dynamics_fall_dst_fold_keeps_the_real_half_open_window() -> None:
    zone = ZoneInfo("America/New_York")
    prepared = prepare_dynamics_scope(
        from_=datetime(2026, 11, 1, 1, 30, tzinfo=zone, fold=0),
        to=datetime(2026, 11, 1, 1, 15, tzinfo=zone, fold=1),
        bucket=DashboardTimeBucket.DAY,
        timezone_name=zone.key,
        source_id=None,
        include_maintenance=False,
    )
    view = build_dynamics_view(
        as_of=datetime(2026, 11, 2, 6, tzinfo=UTC),
        prepared=prepared,
        source_snapshot=SourceSnapshotRow(0, 0, 0, None),
        run_rows=[],
        record_rows=[],
        backlog_status_counts={},
    )

    assert len(view.buckets) == 1
    assert view.buckets[0].start == datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
    assert view.buckets[0].end == datetime(2026, 11, 1, 6, 15, tzinfo=UTC)
    assert view.buckets[0].end - view.buckets[0].start == timedelta(minutes=45)


@pytest.mark.parametrize(
    ("from_", "to", "timezone_name", "message"),
    [
        (
            datetime(2025, 1, 1, tzinfo=UTC),
            datetime(2026, 1, 3, tzinfo=UTC),
            "UTC",
            "366 天",
        ),
        (
            datetime(2026, 1, 2, tzinfo=UTC),
            datetime(2026, 1, 1, tzinfo=UTC),
            "UTC",
            "晚于",
        ),
        (
            datetime(2026, 1, 1, tzinfo=UTC),
            datetime(2026, 1, 2, tzinfo=UTC),
            "Mars/Olympus",
            "IANA",
        ),
    ],
)
def test_dynamics_rejects_invalid_cross_field_scope(
    from_: datetime, to: datetime, timezone_name: str, message: str
) -> None:
    with pytest.raises(DashboardValidationError, match=message):
        prepare_dynamics_scope(
            from_=from_,
            to=to,
            bucket=DashboardTimeBucket.DAY,
            timezone_name=timezone_name,
            source_id=None,
            include_maintenance=False,
        )


def test_quality_summary_uses_mutually_exclusive_current_population() -> None:
    rows = [
        _quality_row(
            job_id="1",
            status="scored",
            evaluation_id="eval_1",
            overall=80,
            valid_until=NOW + timedelta(days=1),
            findings=[
                {
                    "dimension": "B1_core_content_completeness",
                    "severity": "major",
                    "machine_reason_code": "CORE_FIELDS_MISSING",
                    "message": "raw LLM text that must not reach attention",
                },
                {
                    "dimension": "A3_time_and_version",
                    "severity": "minor",
                },
            ],
        ),
        _quality_row(
            job_id="2",
            status="partial",
            evaluation_id="eval_2",
            temporal=None,
            findings=[{"dimension": "D1_capture_latency", "severity": "critical"}],
        ),
        _quality_row(job_id="3", status="not_assessed", evaluation_id="eval_3"),
        _quality_row(
            job_id="4",
            status="scored",
            evaluation_id="eval_4",
            overall=95,
            valid_until=NOW,  # half-open validity: expired at exactly as_of
        ),
        _quality_row(job_id="5", status=None),
    ]
    view = build_quality_summary(
        rows=rows,
        as_of=NOW,
        requested_rubric_version=CURRENT_RUBRIC_VERSION,
    )

    assert view.population.current_job_versions == 5
    assert (
        view.population.missing_evaluation
        + view.population.scored
        + view.population.partial
        + view.population.not_assessed
        + view.population.expired
        == 5
    )
    assert view.population.expired == 1
    assert view.evaluation_coverage.numerator == 4
    assert view.evaluation_coverage.denominator == 5
    assert view.overall_score.mean == 80
    assert view.overall_score.denominator == 1
    by_key = {item.key.value: item for item in view.dimensions}
    assert by_key["data_record"].denominator == 2
    assert by_key["temporal"].denominator == 1
    assert by_key["content_quality"].by_severity["major"] == 1
    assert by_key["temporal"].by_severity["critical"] == 1
    assert all(item.population_denominator == 5 for item in view.dimensions)
    DashboardQualitySummaryData.model_validate(asdict(view))


def test_quality_empty_population_still_reports_current_versions() -> None:
    view = build_quality_summary(
        rows=[],
        as_of=NOW,
        requested_rubric_version=None,
    )
    assert view.rubric_version == CURRENT_RUBRIC_VERSION
    assert view.score_policy_version == CURRENT_SCORE_POLICY_VERSION
    assert view.evaluation_coverage.value is None
    assert view.overall_score.mean is None
    assert len(view.dimensions) == 5


def test_quality_summary_accepts_compact_finding_projection() -> None:
    row = replace(
        _quality_row(
            job_id="compact",
            status="scored",
            evaluation_id="eval_compact",
            overall=75,
            valid_until=NOW + timedelta(days=1),
        ),
        evaluation_result={
            "finding_dimensions": [
                "B1_core_content_completeness",
                "D1_capture_latency",
            ],
            "finding_severities": ["major", "minor"],
        },
    )

    view = build_quality_summary(
        rows=[row],
        as_of=NOW,
        requested_rubric_version=CURRENT_RUBRIC_VERSION,
    )

    by_key = {item.key.value: item for item in view.dimensions}
    assert by_key["content_quality"].by_severity["major"] == 1
    assert by_key["temporal"].by_severity["minor"] == 1


def test_quality_summary_recomposes_current_scores_like_job_detail() -> None:
    row = replace(
        _quality_row(
            job_id="current",
            status="scored",
            evaluation_id="eval_current",
            overall=75,
            temporal=20,
            valid_until=NOW - timedelta(days=1),
        ),
        evaluation_result={
            "finding_dimensions": [
                "B1_core_content_completeness",
                "D1_capture_latency",
            ],
            "finding_severities": ["major", "critical"],
        },
        temporal_context_available=True,
        published_at=NOW - timedelta(days=2),
        collected_at=NOW - timedelta(days=1),
        source_type="job_board",
        status_observation_id="jobobs_current",
        observed_status="closed",
        status_observed_at=NOW - timedelta(hours=1),
        status_confidence=0.99,
    )

    view = build_quality_summary(
        rows=[row],
        as_of=NOW,
        requested_rubric_version=CURRENT_RUBRIC_VERSION,
    )

    assert view.population.scored == 1
    assert view.population.expired == 0
    # 行声明的是 v4：E（内容独立性）不进综合分，A/B/C/D 按 0.85 归一化。
    # 0.20*80 + 0.30*70 + 0.20*90 + 0.15*40 = 61；61 / 0.85 = 71.8。
    # 70 是 v2 的算法（再加 0.15*60），那条策略已经不是这一行的策略了。
    assert view.overall_score.mean == 71.8
    assert view.overall_score.denominator == 1
    by_key = {item.key.value: item for item in view.dimensions}
    assert by_key["temporal"].mean == 40
    assert by_key["temporal"].by_severity["critical"] == 0
    assert by_key["content_quality"].by_severity["major"] == 1


def test_attention_is_derived_safe_sorted_aggregated_and_paginated() -> None:
    quality = _quality_row(
        job_id="quality",
        status="scored",
        evaluation_id="eval_quality",
        overall=60,
        valid_until=NOW + timedelta(days=1),
        findings=[
            {
                "dimension": "C1_evidence_reference_validity",
                "severity": "critical",
                "machine_reason_code": "BAD_REFERENCE",
                "message": "SECRET_WORKER_OR_LLM_ERROR",
                "remediation": "unsafe free text",
            }
        ],
    )
    missing = _quality_row(job_id="missing", status=None)
    kwargs = dict(
        as_of=NOW,
        source_rows=[SourceAttentionRow("src_degraded", "degraded", NOW)],
        run_rows=[RunAttentionRow("run_failed", "src_1", "failed", NOW)],
        import_rows=[ImportAttentionRow("task_1", "src_1", "run_1", "pending", NOW, 8)],
        candidate_rows=[
            CandidateFailureAttentionRow(
                "src_1", "run_1", "candidate_1", "deadbeef", NOW, 23
            )
        ],
        extraction_rows=[
            ExtractionFailureAttentionRow("src_1", "extraction-fingerprint", NOW, 11)
        ],
        quality_rows=[quality, missing],
        source_id=None,
        kind=None,
        min_severity=AttentionSeverity.INFO,
        page=1,
        page_size=3,
    )
    page = build_attention_page(**kwargs)
    repeated = build_attention_page(**{**kwargs, "page_size": 20})

    assert page.total == 7
    assert page.summary.total == 7
    assert page.summary.by_kind["candidate_failure"] == 1
    assert page.summary.by_severity["critical"] == 1
    assert page.items[0].severity == "critical"
    assert page.has_next is True
    assert page.items[0].item_id == repeated.items[0].item_id
    assert {item.policy_version for item in repeated.items} == {
        ATTENTION_POLICY_VERSION
    }
    all_text = str(asdict(page))
    assert "SECRET_WORKER_OR_LLM_ERROR" not in all_text
    assert "unsafe free text" not in all_text
    assert "deadbeef" not in all_text
    extraction = next(
        item for item in repeated.items if item.kind == "extraction_failure"
    )
    assert extraction.affected_count == 11
    assert extraction.resource_type == "data_source"
    assert extraction.resource_id == "src_1"
    DashboardAttentionPage.model_validate(asdict(page))

    only_major_findings = build_attention_page(
        **{
            **kwargs,
            "kind": AttentionKind.QUALITY_FINDING,
            "min_severity": AttentionSeverity.CRITICAL,
            "page_size": 20,
        }
    )
    assert only_major_findings.total == 1
    assert only_major_findings.items[0].dimension == ("C1_evidence_reference_validity")


def test_attention_example_is_the_exact_deterministic_view() -> None:
    as_of = datetime(2026, 8, 25, tzinfo=UTC)
    quality = replace(
        _quality_row(
            job_id="job_ai_platform_engineer",
            status="scored",
            evaluation_id="jdeval_001",
            overall=80,
            valid_until=as_of + timedelta(days=1),
            findings=[
                {
                    "dimension": "B1_core_content_completeness",
                    "severity": "critical",
                    "machine_reason_code": "QUALITY_CRITICAL_FINDING",
                }
            ],
        ),
        score_as_of=datetime(2026, 8, 24, 11, tzinfo=UTC),
    )
    view = build_attention_page(
        as_of=as_of,
        source_rows=[],
        run_rows=[],
        import_rows=[
            ImportAttentionRow(
                "task_import_20260824_001",
                "src_job_board_001",
                "run_discovery_20260824_001",
                "pending",
                datetime(2026, 8, 24, 9, tzinfo=UTC),
                16,
            )
        ],
        candidate_rows=[
            CandidateFailureAttentionRow(
                "src_job_board_001",
                "run_discovery_20260824_001",
                "candidate_001",
                "b6a924ea2547a959b6c9182044593b2e",
                datetime(2026, 8, 24, 10, tzinfo=UTC),
                5,
            )
        ],
        extraction_rows=[],
        quality_rows=[quality],
        source_id=None,
        kind=None,
        min_severity=AttentionSeverity.INFO,
        page=1,
        page_size=3,
    )
    actual = DashboardAttentionPage.model_validate(asdict(view)).model_dump(mode="json")
    example_path = (
        Path(__file__).resolve().parents[3]
        / "contracts"
        / "api"
        / "examples"
        / "dashboard-attention-items.json"
    )
    expected = json.loads(example_path.read_text(encoding="utf-8"))["data"]
    assert actual == expected


def test_attention_ignores_non_actionable_source_states_defensively() -> None:
    page = build_attention_page(
        as_of=NOW,
        source_rows=[SourceAttentionRow("src_paused", "paused", NOW)],
        run_rows=[],
        import_rows=[],
        candidate_rows=[],
        extraction_rows=[],
        quality_rows=[],
        source_id=None,
        kind=None,
        min_severity=AttentionSeverity.INFO,
        page=1,
        page_size=20,
    )
    assert page.total == 0


class _FakeRepository:
    def __init__(self, *, source_exists: bool = True) -> None:
        self._source_exists = source_exists
        self.calls: list[tuple[str, object]] = []

    async def snapshot_as_of(self) -> datetime:
        self.calls.append(("snapshot_as_of", None))
        return NOW

    async def source_exists(self, source_id: str) -> bool:
        self.calls.append(("source_exists", source_id))
        return self._source_exists

    async def source_snapshot(self, **kwargs) -> SourceSnapshotRow:
        return SourceSnapshotRow(1, 1, 1, NOW)

    async def dynamics_run_rows(self, **kwargs) -> list[RunAggregateRow]:
        self.calls.append(("dynamics_run_rows", kwargs))
        return []

    async def dynamics_record_rows(self, **kwargs) -> list[RecordAggregateRow]:
        return []

    async def backlog_status_counts(self, **kwargs) -> dict[str, int]:
        return {"known": 2}

    async def quality_population_rows(self, **kwargs) -> list[QualityPopulationRow]:
        self.calls.append(("quality_population_rows", kwargs))
        return []

    async def attention_quality_rows(self, **kwargs) -> list[QualityPopulationRow]:
        self.calls.append(("attention_quality_rows", kwargs))
        return []

    async def source_attention_rows(self, **kwargs) -> list[SourceAttentionRow]:
        self.calls.append(("source_attention_rows", kwargs))
        return []

    async def latest_failed_run_rows(self, **kwargs) -> list[RunAttentionRow]:
        self.calls.append(("latest_failed_run_rows", kwargs))
        return []

    async def pending_import_rows(self, **kwargs) -> list[ImportAttentionRow]:
        self.calls.append(("pending_import_rows", kwargs))
        return []

    async def candidate_failure_rows(
        self, **kwargs
    ) -> list[CandidateFailureAttentionRow]:
        self.calls.append(("candidate_failure_rows", kwargs))
        return []

    async def latest_extraction_failure_rows(
        self, **kwargs
    ) -> list[ExtractionFailureAttentionRow]:
        self.calls.append(("latest_extraction_failure_rows", kwargs))
        return []


def test_service_rejects_unknown_source_before_queries() -> None:
    service = DashboardService(_FakeRepository(source_exists=False))
    with pytest.raises(DashboardSourceNotFoundError):
        asyncio.run(
            service.dynamics(
                from_=NOW - timedelta(days=1),
                to=NOW,
                source_id="src_missing",
            )
        )


def test_service_passes_maintenance_and_uses_unwindowed_backlog() -> None:
    repository = _FakeRepository()
    service = DashboardService(repository)
    view = asyncio.run(
        service.dynamics(
            from_=NOW - timedelta(days=1),
            to=NOW,
            include_maintenance=True,
        )
    )
    call = next(
        value for name, value in repository.calls if name == "dynamics_run_rows"
    )
    assert call["include_maintenance"] is True
    assert view.as_of == NOW
    assert repository.calls[0] == ("snapshot_as_of", None)
    assert view.backlog.status_counts["known"] == 2


def test_service_quality_summary_reuses_workspace_cache() -> None:
    async def exercise() -> list[tuple[str, object]]:
        repository = _FakeRepository()
        service = DashboardService(
            repository,
            cache=DashboardCache(),
            workspace_id="ws_default",
        )
        first = await service.quality_summary(
            rubric_version=CURRENT_RUBRIC_VERSION,
        )
        second = await service.quality_summary(
            rubric_version=CURRENT_RUBRIC_VERSION,
        )
        assert second is first
        return repository.calls

    assert asyncio.run(exercise()) == [
        ("snapshot_as_of", None),
        (
            "quality_population_rows",
            {
                "field": None,
                "level": None,
                "job_status": None,
                "rubric_version": CURRENT_RUBRIC_VERSION,
                "source_id": None,
            },
        ),
    ]


def test_service_attention_kind_skips_unrelated_queries() -> None:
    repository = _FakeRepository()
    service = DashboardService(repository)
    asyncio.run(
        service.attention_items(
            kind=AttentionKind.SOURCE_HEALTH,
            min_severity=AttentionSeverity.MINOR,
            page_size=1,
        )
    )
    assert [name for name, _ in repository.calls] == [
        "snapshot_as_of",
        "source_attention_rows",
    ]

    repository = _FakeRepository()
    service = DashboardService(repository)
    asyncio.run(
        service.attention_items(
            kind=AttentionKind.QUALITY_FINDING,
            min_severity=AttentionSeverity.CRITICAL,
            field="information_technology",
        )
    )
    assert [name for name, _ in repository.calls] == [
        "snapshot_as_of",
        "attention_quality_rows",
    ]
    quality_call = repository.calls[-1][1]
    assert quality_call["kind"] is AttentionKind.QUALITY_FINDING
    assert quality_call["min_severity"] is AttentionSeverity.CRITICAL
    assert quality_call["as_of"] == NOW


def _sql(statement: object) -> str:
    return str(
        statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )


def test_repository_dynamics_queries_compile_with_frozen_event_time_semantics() -> None:
    repository = object.__new__(DashboardRepository)
    run_sql = _sql(
        repository._dynamics_run_query(
            from_utc=NOW - timedelta(days=30),
            to_utc=NOW,
            bucket=DashboardTimeBucket.WEEK,
            timezone_name="Asia/Shanghai",
            source_id="src_1",
            include_maintenance=False,
        )
    )
    assert "date_trunc('week'" in run_sql
    assert "timezone('Asia/Shanghai'" in run_sql
    assert "crawl_runs.created_at >=" in run_sql
    assert "crawl_runs.created_at <" in run_sql
    assert "probe" not in run_sql
    assert "incremental" in run_sql

    hourly_sql = _sql(
        repository._dynamics_run_query(
            from_utc=NOW - timedelta(days=7),
            to_utc=NOW,
            bucket=DashboardTimeBucket.HOUR,
            timezone_name="Asia/Shanghai",
            source_id=None,
            include_maintenance=False,
        )
    )
    assert "date_bin(" in hourly_sql
    assert "1 hour" in hourly_sql
    assert "crawl_runs.created_at" in hourly_sql

    record_sql = _sql(
        repository._dynamics_record_query(
            from_utc=NOW - timedelta(days=30),
            to_utc=NOW,
            bucket=DashboardTimeBucket.DAY,
            timezone_name="UTC",
            source_id=None,
        )
    )
    assert "job_candidates.first_discovered_at" in record_sql
    assert "LEFT OUTER JOIN job_source_bindings" in record_sql
    assert "source_job_key" in record_sql

    backlog_sql = _sql(repository._backlog_query(source_id=None))
    assert "job_candidates.candidate_status" in backlog_sql
    # Backlog is the all-status current snapshot, not an unresolved-status subset.
    assert " IN (" not in backlog_sql


def test_repository_rejects_unscoped_workspace_reads() -> None:
    async def exercise() -> None:
        async with AsyncSession() as session:
            repository = DashboardRepository(session)
            with pytest.raises(WorkspaceScopeViolation):
                await repository.source_exists("src_outside_scope")

    asyncio.run(exercise())


def test_repository_snapshot_and_quality_population_queries_compile() -> None:
    repository = object.__new__(DashboardRepository)
    snapshot_sql = _sql(repository._source_snapshot_query(source_id="src_1"))
    assert "crawl_profiles" in snapshot_sql
    assert "data_source_endpoints" in snapshot_sql
    assert "profile_status = 'active'" in snapshot_sql
    assert "endpoint_status = 'active'" in snapshot_sql

    quality_sql = _sql(
        repository._quality_population_query(
            field="information_technology",
            level="senior",
            job_status="published",
            rubric_version=CURRENT_RUBRIC_VERSION,
            source_id="src_1",
        )
    )
    assert "row_number() OVER" in quality_sql
    assert "score_as_of DESC NULLS LAST" in quality_sql
    assert "as_of_comprehensive" in quality_sql
    assert "LEFT OUTER JOIN" in quality_sql
    assert "job_version_skills" in quality_sql
    assert "skills.status IN ('published', 'approved')" in quality_sql
    assert "job_version_sources" in quality_sql
    assert "raw_job_postings" in quality_sql
    assert "data_sources" in quality_sql
    assert "job_status_observations" in quality_sql
    assert "transaction_timestamp()" in quality_sql
    assert "LEFT OUTER JOIN LATERAL" in quality_sql

    compact_quality_sql = _sql(
        repository._quality_population_query(
            field=None,
            level=None,
            job_status=None,
            rubric_version=CURRENT_RUBRIC_VERSION,
            source_id=None,
            compact_findings=True,
        )
    )
    assert "jsonb_path_query_array" in compact_quality_sql
    assert "finding_dimensions" in compact_quality_sql
    assert "finding_severities" in compact_quality_sql

    attention_sql = _sql(
        repository._attention_quality_query(
            field="information_technology",
            level="senior",
            source_id="src_1",
            as_of=NOW,
            kind=None,
            min_severity=AttentionSeverity.MINOR,
        )
    )
    assert "dashboard_attention_quality_population" in attention_sql
    assert "valid_until <=" in attention_sql
    assert "score_status NOT IN ('scored', 'partial')" in attention_sql
    assert "evaluation_result @? CAST(" in attention_sql
    assert '@.severity == "major"' in attention_sql
    assert '@.severity == "critical"' in attention_sql
    assert "jsonb_build_object('findings'" in attention_sql

    critical_finding_sql = _sql(
        repository._attention_quality_query(
            field=None,
            level=None,
            source_id=None,
            as_of=NOW,
            kind=AttentionKind.QUALITY_FINDING,
            min_severity=AttentionSeverity.CRITICAL,
        )
    )
    assert '@.severity == "critical"' in critical_finding_sql
    assert '@.severity == "major"' not in critical_finding_sql


def test_repository_attention_queries_select_current_state_and_safe_fingerprints() -> (
    None
):
    repository = object.__new__(DashboardRepository)
    source_sql = _sql(repository._source_attention_query(source_id=None))
    assert "degraded" in source_sql
    assert "authorization_required" in source_sql
    assert "unsupported" in source_sql
    assert "archived" not in source_sql

    import_sql = _sql(repository._pending_import_query(source_id=None))
    assert "import_task_items" in import_sql
    assert "pending_review" in import_sql
    assert "import_tasks.origin = 'discovery'" in import_sql
    assert "import_tasks.review_status = 'pending'" in import_sql
    assert "preparing" not in import_sql

    run_sql = _sql(repository._latest_failed_run_query(source_id=None))
    assert "row_number() OVER" in run_sql
    assert "run_rank = 1" in run_sql
    assert "status = 'failed'" in run_sql

    candidate_sql = _sql(repository._candidate_failure_query(source_id=None))
    assert "md5(coalesce(job_candidates.last_error" in candidate_sql.lower()
    assert "GROUP BY" in candidate_sql
    assert (
        "GROUP BY job_candidates.source_id, job_candidates.crawl_run_id, coalesce("
        in (candidate_sql)
    )
    assert "permanent_failed" in candidate_sql

    extraction_sql = _sql(
        repository._latest_extraction_failure_query(
            source_id=None,
            field="information_technology",
            level="senior",
        )
    )
    assert "row_number() OVER" in extraction_sql
    assert "md5(coalesce(extraction_runs.error_message" in extraction_sql.lower()
    assert "latest_dashboard_extraction.extraction_rank = 1" in extraction_sql
    assert "latest_dashboard_extraction.job_field = 'information_technology'" in (
        extraction_sql
    )
    assert "GROUP BY current_dashboard_extraction_failure.source_id" in extraction_sql
    assert "max(current_dashboard_extraction_failure.observed_at)" in extraction_sql
    assert "affected_count" in extraction_sql


def test_dashboard_runtime_schema_uses_canonical_components_and_strict_models() -> None:
    app = FastAPI()
    app.include_router(router)
    document = app.openapi()
    components = document["components"]["schemas"]
    expected = {
        "DashboardTimeBucket",
        "QualityFindingSeverity",
        "DashboardAttentionKind",
        "DashboardAttentionResourceType",
        "JobQualityDimensionKey",
        "DashboardRateMetric",
        "CrawlRunStatusCounts",
        "CandidateStatusCounts",
        "DashboardRunMetrics",
        "DashboardRecordMetrics",
        "DashboardBacklogSnapshot",
        "DashboardDynamicsBucketItem",
        "DashboardMeanMetric",
        "QualitySeverityCounts",
        "DashboardAttentionPage",
        "DashboardAttentionItemListResponse",
    }
    assert expected <= set(components)
    assert components["DashboardRunMetrics"]["additionalProperties"] is False
    assert document["paths"]["/dashboard/dynamics"]["get"]["operationId"] == (
        "getDashboardDynamics"
    )
    assert (
        document["paths"]["/dashboard/attention-items"]["get"]["operationId"]
        == "listDashboardAttentionItems"
    )

    with pytest.raises(ValidationError):
        DashboardAttentionPage.model_validate(
            {
                "as_of": NOW,
                "summary": {
                    "total": 0,
                    "by_kind": dict.fromkeys(
                        (
                            "source_health",
                            "discovery_run_failure",
                            "import_review",
                            "candidate_failure",
                            "extraction_failure",
                            "quality_evaluation",
                            "quality_finding",
                        ),
                        0,
                    ),
                    "by_severity": dict.fromkeys(
                        ("info", "minor", "major", "critical"), 0
                    ),
                },
                "items": [],
                "page": 1,
                "page_size": 20,
                "total": 0,
                "has_next": False,
                "unexpected": True,
            }
        )
