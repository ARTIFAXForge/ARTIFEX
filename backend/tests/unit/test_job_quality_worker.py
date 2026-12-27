from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from sqlalchemy.dialects import postgresql

from artifex.evaluation import JobQualityEvaluationError
from artifex.ingestion.job_quality_worker import (
    JobQualityScoringWorker,
    NonRetryableJobQualityScoringError,
    QualityClaim,
    _provider_reset_delay,
    _revision_extraction_outcome,
)
from artifex.models.extraction import ExtractionRevision


def _source_snapshot() -> SimpleNamespace:
    return SimpleNamespace(base_run=None, evidences=())


def _payload(*, skills: list[dict]) -> dict:
    return {
        "title": "平台工程师",
        "field": "software_engineering",
        "level": "intermediate",
        "definition": {"text": "负责平台建设", "confidence": 0.9},
        "responsibilities": [],
        "application_scenarios": [],
        "skills": skills,
        "overall_confidence": 0.9,
        "warnings": [],
    }


class _Session:
    def __init__(self, revision: ExtractionRevision | None) -> None:
        self.info: dict[str, object] = {}
        self.revision = revision
        self.commits = 0

    async def __aenter__(self) -> "_Session":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    @asynccontextmanager
    async def begin(self):
        yield
        self.commits += 1

    async def scalar(self, _statement: object) -> object:
        return self.revision


def _settings(*, max_retries: int = 1) -> SimpleNamespace:
    return SimpleNamespace(
        import_worker_poll_interval_seconds=0.1,
        extraction_lease_seconds=60.0,
        extraction_lease_renew_interval_seconds=20.0,
        llm_profile=lambda _scenario: SimpleNamespace(max_retries=max_retries),
        job_quality_lexical_threshold=0.8,
        job_quality_trigram_recall_threshold=0.30,
        job_quality_lexical_candidate_limit=100,
        llm_concurrency=1,
    )


def _worker(session: _Session) -> JobQualityScoringWorker:
    return JobQualityScoringWorker(
        lambda: session,  # type: ignore[arg-type,return-value]
        SimpleNamespace(
            model_name="quality-model",
            prompt_version="quality-prompt/1",
            evaluator_version="quality-evaluator/1",
        ),  # type: ignore[arg-type]
        _settings(),  # type: ignore[arg-type]
        worker_id="job-quality-test",
    )


def _revision(**overrides: Any) -> ExtractionRevision:
    now = datetime.now(UTC)
    values = dict(
        workspace_id="ws_001",
        revision_id="exrev_001",
        job_id="job_001",
        resource_type="job",
        resource_id="job_001",
        revision_no=1,
        source="human",
        payload={"skills": []},
        payload_digest="a" * 64,
        schema_version="1.3.0",
        normalizer_version="v1",
        diff_version="v1",
        diff_summary="init",
        quality_status="pending",
        quality_owner="job-quality-test",
        quality_due_at=now + timedelta(seconds=60),
        quality_attempt=3,
        quality_retries=0,
    )
    values.update(overrides)
    return ExtractionRevision(**values)


def _claim(attempt_count: int = 3, retry_count: int = 0) -> QualityClaim:
    return QualityClaim(
        workspace_id="ws_001",
        job_id="job_001",
        job_version_id="jobv_001",
        revision_id="exrev_001",
        attempt_count=attempt_count,
        retry_count=retry_count,
    )


def test_claim_query_uses_current_published_revision_and_source_binding() -> None:
    statement = JobQualityScoringWorker._current_revision()
    compiled = str(
        statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    assert "extraction_revisions.quality_status = 'pending'" in compiled
    assert "jobs.current_extraction_revision_id = extraction_revisions.revision_id" in compiled
    assert "jobs.published_version = job_versions.version" in compiled


def test_retry_budget_fails_non_transient_errors_but_keeps_transient_pending() -> None:
    async def exercise() -> None:
        revision = _revision()
        worker = _worker(_Session(revision))
        await worker._settle(
            _claim(),
            error=JobQualityEvaluationError("持久化的岗位清洗结果不符合评分输入契约"),
        )
        assert revision.quality_status == "pending"
        assert revision.quality_retries == 1
        assert revision.quality_due_at is not None

        revision = _revision(quality_retries=1)
        worker = _worker(_Session(revision))
        await worker._settle(
            _claim(retry_count=1),
            error=JobQualityEvaluationError("invalid scoring payload"),
        )
        assert revision.quality_status == "failed"
        assert revision.quality_retries == 2

        revision = _revision(quality_retries=1)
        worker = _worker(_Session(revision))
        timeout_error = JobQualityEvaluationError("LLM JD 文本评分超时")
        timeout_error.__cause__ = TimeoutError()
        await worker._settle(_claim(retry_count=1), error=timeout_error)
        assert revision.quality_status == "pending"
        assert revision.quality_retries == 2

        revision = _revision()
        worker = _worker(_Session(revision))
        await worker._settle(
            _claim(),
            error=NonRetryableJobQualityScoringError("目标版本不存在"),
        )
        assert revision.quality_status == "failed"

    asyncio.run(exercise())


def test_rate_limit_failure_waits_for_provider_reset_timestamp() -> None:
    async def exercise() -> None:
        resets_at = datetime.now(UTC) + timedelta(hours=2)
        reset_ms = int(resets_at.timestamp() * 1000)
        revision = _revision(quality_retries=2)
        worker = _worker(_Session(revision))
        error = JobQualityEvaluationError(
            f"RateLimitError: 429 'X-RateLimit-Reset': '{reset_ms}'"
        )
        await worker._settle(_claim(retry_count=2), error=error)
        assert revision.quality_status == "pending"
        assert revision.quality_due_at is not None
        assert abs((revision.quality_due_at - resets_at).total_seconds()) < 2

    asyncio.run(exercise())


def test_success_settlement_marks_revision_succeeded_and_releases_lease() -> None:
    async def exercise() -> None:
        revision = _revision()
        worker = _worker(_Session(revision))
        assert await worker._settle(_claim(), success=True) is True
        assert revision.quality_status == "succeeded"
        assert revision.quality_owner is None
        assert revision.quality_due_at is None
        assert revision.quality_error is None

    asyncio.run(exercise())


def test_stale_or_expired_lease_cannot_settle() -> None:
    async def exercise() -> None:
        worker = _worker(_Session(None))
        assert await worker._settle(_claim(), success=True) is False
        assert await worker._settle(_claim(), error=RuntimeError("boom")) is False

    asyncio.run(exercise())


def test_provider_reset_delay_reads_headers_and_error_text() -> None:
    now = datetime.now(UTC)
    reset = now + timedelta(minutes=10)
    error = JobQualityEvaluationError(
        f"429 x-ratelimit-reset={int(reset.timestamp())}"
    )
    delay = _provider_reset_delay(error, now=now)
    assert delay is not None
    assert abs((delay - timedelta(minutes=10)).total_seconds()) < 2


def test_explicitly_empty_skill_list_does_not_reuse_base_skills() -> None:
    outcome = _revision_extraction_outcome(
        _payload(skills=[]),
        source=_source_snapshot(),
    )
    assert outcome is None


def test_published_revision_payload_becomes_scorable_extraction() -> None:
    outcome = _revision_extraction_outcome(
        _payload(
            skills=[
                {
                    "name": "Python",
                    "category": "programming_language",
                    "required": True,
                    "weight": 1.0,
                    "confidence": 0.9,
                    "evidence_ids": [],
                }
            ]
        ),
        source=_source_snapshot(),
    )
    assert outcome is not None
    assert [skill.name for skill in outcome.result.skills] == ["Python"]
