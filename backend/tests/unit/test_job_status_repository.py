from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.ingestion.job_status import RefreshEnrollment, StatusRefreshPolicy
from artifex.models.job_comprehensive_quality import (
    JobStatusObservation,
    JobStatusRefreshState,
)
from artifex.storage.postgres.job_status import (
    JobStatusRepository,
    StatusRefreshClaim,
)


NOW = datetime(2026, 8, 22, 8, tzinfo=UTC)


def _state(**overrides: object) -> JobStatusRefreshState:
    values: dict[str, object] = {
        "workspace_id": "ws_default",
        "raw_posting_id": "raw_job_001",
        "refreshability": "eligible",
        "normalized_source_url": "https://jobs.example.com/job/123",
        "status": "running",
        "next_refresh_at": NOW,
        "last_attempt_at": NOW,
        "last_success_at": NOW - timedelta(days=1),
        "last_http_status": 200,
        "consecutive_failures": 0,
        "last_error_code": None,
        "pending_status": None,
        "pending_status_count": 0,
        "pending_status_first_seen_at": None,
        "etag": '"old"',
        "last_modified": "Fri, 21 Aug 2026 08:00:00 GMT",
        "locked_by": "worker-1",
        "locked_until": NOW + timedelta(minutes=1),
        "attempt_count": 3,
        "refresh_attempt_id": "jdrfr_001",
        "disabled_reason": None,
        "updated_at": NOW,
    }
    values.update(overrides)
    return JobStatusRefreshState(**values)  # type: ignore[arg-type]


def _claim(**overrides: object) -> StatusRefreshClaim:
    values: dict[str, object] = {
        "workspace_id": "ws_default",
        "raw_posting_id": "raw_job_001",
        "worker_id": "worker-1",
        "attempt_count": 3,
        "locked_until": NOW + timedelta(minutes=1),
        "refresh_attempt_id": "jdrfr_001",
        "source_url": "https://jobs.example.com/job/123",
        "etag": '"old"',
        "last_modified": "Fri, 21 Aug 2026 08:00:00 GMT",
        "external_id": "123",
        "title": "后端工程师",
        "company": "示例科技",
        "previous_status": "active",
        "previous_observed_at": NOW - timedelta(days=1),
        "pending_status": None,
        "pending_status_count": 0,
        "pending_status_first_seen_at": None,
        "reclaimed": False,
    }
    values.update(overrides)
    return StatusRefreshClaim(**values)  # type: ignore[arg-type]


def _observation() -> JobStatusObservation:
    return JobStatusObservation(
        workspace_id="ws_default",
        observation_id="jobobs_001",
        refresh_attempt_id="jdrfr_001",
        raw_posting_id="raw_job_001",
        observed_status="active",
        observed_at=NOW,
        evidence_type="page_marker",
        evidence_digest="a" * 64,
        evidence_payload={"http_status": 200},
        source_snapshot_ref=None,
        classification_policy_version="fixture-classifier-v1",
        confidence=Decimal("0.9900"),
        observation_origin="realtime",
    )


def test_claim_due_uses_skip_locked_and_due_ordering() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=None)
    repository = JobStatusRepository(session)

    result = asyncio.run(
        repository.claim_due(
            worker_id="worker-1",
            now=NOW,
            locked_until=NOW + timedelta(minutes=1),
        )
    )

    assert result is None
    statement = session.scalar.await_args.args[0]
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    assert "FOR UPDATE SKIP LOCKED" in sql
    assert "job_status_refresh_states.next_refresh_at <=" in sql
    assert "job_status_refresh_states.locked_until <=" in sql
    assert "ORDER BY job_status_refresh_states.next_refresh_at ASC" in sql


def test_reenrollment_does_not_unpause_unchanged_source_identity() -> None:
    paused = _state(
        refreshability="paused",
        status="suspended",
        next_refresh_at=None,
        locked_by=None,
        locked_until=None,
        consecutive_failures=5,
        last_error_code="HTTP_503",
        refresh_attempt_id="jdrfr_001",
        disabled_reason="MAX_CONSECUTIVE_FAILURES",
    )
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=paused)
    repository = JobStatusRepository(session)

    result = asyncio.run(
        repository.upsert_refresh_state(
            workspace_id="ws_default",
            raw_posting_id="raw_job_001",
            enrollment=RefreshEnrollment(
                refreshability="eligible",
                normalized_source_url="https://jobs.example.com/job/123",
                status="pending",
                next_refresh_at=NOW,
            ),
            now=NOW,
        )
    )

    assert result is paused
    assert result.refreshability == "paused"
    assert result.status == "suspended"
    assert result.consecutive_failures == 5
    assert result.disabled_reason == "MAX_CONSECUTIVE_FAILURES"


def test_reenrollment_changed_url_fences_old_claim_and_resets_failures() -> None:
    running = _state(consecutive_failures=2, last_error_code="HTTP_503")
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=running)
    repository = JobStatusRepository(session)

    result = asyncio.run(
        repository.upsert_refresh_state(
            workspace_id="ws_default",
            raw_posting_id="raw_job_001",
            enrollment=RefreshEnrollment(
                refreshability="eligible",
                normalized_source_url="https://jobs.example.com/job/456",
                status="pending",
                next_refresh_at=NOW,
            ),
            now=NOW,
        )
    )

    assert result.normalized_source_url.endswith("/456")
    assert result.status == "pending"
    assert result.locked_by is None
    assert result.locked_until is None
    assert result.refresh_attempt_id is None
    assert result.attempt_count == 3
    assert result.consecutive_failures == 0
    assert result.last_error_code is None


def test_retryable_failure_preserves_attempt_id_until_next_claim() -> None:
    state = _state()
    session = MagicMock(spec=AsyncSession)
    repository = JobStatusRepository(session)
    repository._lock_active_claim = AsyncMock(return_value=state)  # type: ignore[method-assign]

    result = asyncio.run(
        repository.record_retryable_failure(
            _claim(),
            now=NOW,
            error_code="HTTP_503",
            http_status=503,
            policy=StatusRefreshPolicy(),
        )
    )

    assert result == (1, False)
    assert state.status == "waiting"
    assert state.refresh_attempt_id == "jdrfr_001"
    assert state.locked_by is None
    assert state.next_refresh_at == NOW + timedelta(hours=1)


def test_complete_claim_uses_refresh_attempt_unique_constraint() -> None:
    state = _state()
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock()
    repository = JobStatusRepository(session)
    repository._lock_active_claim = AsyncMock(return_value=state)  # type: ignore[method-assign]

    persisted = asyncio.run(
        repository.complete_claim(
            _claim(),
            observation=_observation(),
            next_refresh_at=NOW + timedelta(days=1),
            now=NOW,
            http_status=200,
            etag='"new"',
            last_modified="Sat, 22 Aug 2026 08:00:00 GMT",
            pending_status=None,
            pending_status_count=0,
            pending_status_first_seen_at=None,
        )
    )

    assert persisted is True
    insert = session.execute.await_args.args[0]
    sql = str(insert.compile(dialect=postgresql.dialect()))
    assert (
        "ON CONFLICT ON CONSTRAINT uq_job_status_observations_refresh_attempt "
        "DO NOTHING"
    ) in sql
    assert state.status == "waiting"
    assert state.refresh_attempt_id is None
    assert state.last_success_at == NOW
    assert state.next_refresh_at == NOW + timedelta(days=1)


def test_retry_policy_pauses_after_bounded_consecutive_failures() -> None:
    state = _state(consecutive_failures=4)
    session = MagicMock(spec=AsyncSession)
    repository = JobStatusRepository(session)
    repository._lock_active_claim = AsyncMock(return_value=state)  # type: ignore[method-assign]

    result = asyncio.run(
        repository.record_retryable_failure(
            _claim(),
            now=NOW,
            error_code="HTTP_503",
            http_status=503,
            policy=StatusRefreshPolicy(),
        )
    )

    assert result == (5, True)
    assert state.refreshability == "paused"
    assert state.status == "suspended"
    assert state.next_refresh_at is None
    assert state.disabled_reason == "MAX_CONSECUTIVE_FAILURES"
