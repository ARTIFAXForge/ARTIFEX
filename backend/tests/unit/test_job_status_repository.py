from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.ingestion.job_status import RefreshEnrollment, StatusRefreshPolicy
from artifex.models.job_comprehensive_quality import (
    JobStatusObservation,
    JobStatusRefreshState,
)
from artifex.storage.postgres.job_status import (
    DISCOVERY_LISTING_MONITORED_REASON,
    DISCOVERY_LISTING_STATUS_POLICY_VERSION,
    DiscoveryListingObservation,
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


def test_claim_due_copies_previous_page_fingerprint_and_result_metadata() -> None:
    state = _state(status="waiting", refresh_attempt_id=None)
    previous = _observation()
    previous.evidence_payload = {
        "body_digest": "sha256:page",
        "machine_reason_code": "LLM_PAGE_STATUS_ACTIVE",
        "matched_posting_identity": "123",
        "requested_url": "https://jobs.example.com/job/123",
        "final_url": "https://jobs.example.com/job/123",
    }
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(side_effect=[state, previous])
    session.get = AsyncMock(
        return_value=SimpleNamespace(
            external_id="123",
            title="后端工程师",
            company="示例科技",
        )
    )
    repository = JobStatusRepository(session)

    claim = asyncio.run(
        repository.claim_due(
            worker_id="worker-2",
            now=NOW,
            locked_until=NOW + timedelta(minutes=1),
        )
    )

    assert claim is not None
    assert claim.previous_observation_id == "jobobs_001"
    assert claim.previous_body_digest == "sha256:page"
    assert claim.previous_confidence == 0.99
    assert claim.previous_classification_policy_version == "fixture-classifier-v1"
    assert claim.previous_machine_reason_code == "LLM_PAGE_STATUS_ACTIVE"
    assert claim.previous_matched_posting_identity == "123"
    assert claim.previous_requested_url == "https://jobs.example.com/job/123"
    assert claim.previous_final_url == "https://jobs.example.com/job/123"


def test_discovery_listing_observation_is_idempotent_and_disables_page_refresh() -> None:
    inserted = MagicMock()
    inserted.scalars.return_value.all.return_value = ["jobobs_001"]
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock(side_effect=[inserted, MagicMock()])
    repository = JobStatusRepository(session)

    count = asyncio.run(
        repository.record_discovery_observations(
            workspace_id="ws_default",
            observations=(
                DiscoveryListingObservation(
                    raw_posting_id="raw_job_001",
                    source_id="src_001",
                    source_job_key="src_001:external_id:REQ-1",
                    crawl_run_id="crawl_001",
                    endpoint_id="endpoint_001",
                    observed_status="active",
                    observed_at=NOW,
                    listing_url="https://jobs.example.com/openings",
                ),
            ),
            now=NOW,
        )
    )

    assert count == 1
    insert = session.execute.await_args_list[0].args[0]
    insert_sql = str(insert.compile(dialect=postgresql.dialect()))
    assert (
        "ON CONFLICT ON CONSTRAINT uq_job_status_observations_refresh_attempt "
        "DO NOTHING"
    ) in insert_sql
    params = insert.compile(dialect=postgresql.dialect()).params
    assert params["observed_status_m0"] == "active"
    assert params["classification_policy_version_m0"] == (
        DISCOVERY_LISTING_STATUS_POLICY_VERSION
    )
    assert params["evidence_payload_m0"]["listing_presence"] is True

    disable = session.execute.await_args_list[1].args[0]
    disable_sql = str(
        disable.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    assert "job_status_refresh_states.workspace_id = 'ws_default'" in disable_sql
    assert "refreshability='disabled'" in disable_sql
    assert DISCOVERY_LISTING_MONITORED_REASON in disable_sql


def test_discovery_observation_replay_does_not_fence_a_newer_refresh_lease() -> None:
    inserted = MagicMock()
    inserted.scalars.return_value.all.return_value = []
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock(return_value=inserted)
    repository = JobStatusRepository(session)

    count = asyncio.run(
        repository.record_discovery_observations(
            workspace_id="ws_default",
            observations=(
                DiscoveryListingObservation(
                    raw_posting_id="raw_job_001",
                    source_id="src_001",
                    source_job_key="src_001:external_id:REQ-1",
                    crawl_run_id="crawl_001",
                    endpoint_id="endpoint_001",
                    observed_status="active",
                    observed_at=NOW,
                    listing_url="https://jobs.example.com/openings",
                ),
            ),
            now=NOW,
        )
    )

    assert count == 0
    assert session.execute.await_count == 1


def test_discovery_listing_cannot_mark_inactive_from_partial_scan() -> None:
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock()
    repository = JobStatusRepository(session)

    with pytest.raises(ValueError, match="完整岗位列表扫描"):
        asyncio.run(
            repository.record_discovery_observations(
                workspace_id="ws_default",
                observations=(
                    DiscoveryListingObservation(
                        raw_posting_id="raw_job_001",
                        source_id="src_001",
                        source_job_key="src_001:external_id:REQ-1",
                        crawl_run_id="crawl_001",
                        endpoint_id="endpoint_001",
                        observed_status="inactive",
                        observed_at=NOW,
                    ),
                ),
                now=NOW,
            )
        )

    session.execute.assert_not_awaited()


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


def test_discovery_reenrollment_replaces_unrefreshable_state_without_url() -> None:
    unrefreshable = _state(
        refreshability="unrefreshable",
        normalized_source_url=None,
        status="suspended",
        next_refresh_at=None,
        locked_by=None,
        locked_until=None,
        refresh_attempt_id=None,
        disabled_reason="SOURCE_URL_MISSING",
    )
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=unrefreshable)
    repository = JobStatusRepository(session)

    result = asyncio.run(
        repository.upsert_refresh_state(
            workspace_id="ws_default",
            raw_posting_id="raw_job_001",
            enrollment=RefreshEnrollment(
                refreshability="disabled",
                normalized_source_url=None,
                status="suspended",
                next_refresh_at=None,
                disabled_reason=DISCOVERY_LISTING_MONITORED_REASON,
            ),
            now=NOW,
        )
    )

    assert result.refreshability == "disabled"
    assert result.status == "suspended"
    assert result.disabled_reason == DISCOVERY_LISTING_MONITORED_REASON


def test_manual_reenrollment_replaces_discovery_state_without_url() -> None:
    discovery_state = _state(
        refreshability="disabled",
        normalized_source_url=None,
        status="suspended",
        next_refresh_at=None,
        locked_by=None,
        locked_until=None,
        refresh_attempt_id=None,
        disabled_reason=DISCOVERY_LISTING_MONITORED_REASON,
    )
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=discovery_state)
    repository = JobStatusRepository(session)

    result = asyncio.run(
        repository.upsert_refresh_state(
            workspace_id="ws_default",
            raw_posting_id="raw_job_001",
            enrollment=RefreshEnrollment(
                refreshability="unrefreshable",
                normalized_source_url=None,
                status="suspended",
                next_refresh_at=None,
                disabled_reason="SOURCE_URL_MISSING",
            ),
            now=NOW,
        )
    )

    assert result.refreshability == "unrefreshable"
    assert result.status == "suspended"
    assert result.disabled_reason == "SOURCE_URL_MISSING"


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
