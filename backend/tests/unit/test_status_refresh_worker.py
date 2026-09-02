from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from artifex.ingestion.job_status import (
    JobStatusClassification,
    PermanentStatusFetchError,
    RetryableStatusFetchError,
)
from artifex.ingestion.status_refresh_worker import StatusRefreshWorker
from artifex.storage.postgres.job_status import StatusRefreshClaim
from artifex.websearch import WebFetchRequest, WebFetchResponse


NOW = datetime(2026, 8, 22, 8, tzinfo=UTC)


class FakeSession:
    def __init__(self, factory: FakeSessionFactory) -> None:
        self.factory = factory
        self.info: dict[str, object] = {}
        self.commit = AsyncMock()
        self.rollback = AsyncMock()
        self.open = False

    async def __aenter__(self) -> FakeSession:
        self.open = True
        self.factory.peak_active = max(
            self.factory.peak_active,
            self.factory.active_count,
        )
        return self

    async def __aexit__(self, *_args: object) -> None:
        self.open = False


class FakeSessionFactory:
    def __init__(self) -> None:
        self.sessions: list[FakeSession] = []
        self.peak_active = 0

    def __call__(self) -> FakeSession:
        session = FakeSession(self)
        self.sessions.append(session)
        return session

    @property
    def active_count(self) -> int:
        return sum(session.open for session in self.sessions)


class FakeStatusRepository:
    def __init__(self, claim: StatusRefreshClaim | None) -> None:
        self.next_claim = claim
        self.claim_calls: list[dict[str, object]] = []
        self.completed: list[dict[str, object]] = []
        self.retry_failures: list[dict[str, object]] = []
        self.suspensions: list[dict[str, object]] = []
        self.releases: list[StatusRefreshClaim] = []
        self.renewals: list[StatusRefreshClaim] = []
        self.renewed = asyncio.Event()
        self.complete_result = True
        self.complete_error: Exception | None = None
        self.renew_result = True

    async def claim_due(self, **kwargs: object) -> StatusRefreshClaim | None:
        self.claim_calls.append(kwargs)
        claim, self.next_claim = self.next_claim, None
        return claim

    async def complete_claim(
        self,
        claim: StatusRefreshClaim,
        **kwargs: object,
    ) -> bool:
        if self.complete_error is not None:
            raise self.complete_error
        self.completed.append({"claim": claim, **kwargs})
        return self.complete_result

    async def record_retryable_failure(
        self,
        claim: StatusRefreshClaim,
        **kwargs: object,
    ) -> tuple[int, bool]:
        self.retry_failures.append({"claim": claim, **kwargs})
        return 1, False

    async def suspend_claim(
        self,
        claim: StatusRefreshClaim,
        **kwargs: object,
    ) -> bool:
        self.suspensions.append({"claim": claim, **kwargs})
        return True

    async def release_claim(
        self,
        claim: StatusRefreshClaim,
        **_kwargs: object,
    ) -> bool:
        self.releases.append(claim)
        return True

    async def renew_claim(
        self,
        claim: StatusRefreshClaim,
        **_kwargs: object,
    ) -> bool:
        self.renewals.append(claim)
        self.renewed.set()
        return self.renew_result


class FakeFetcher:
    def __init__(
        self,
        factory: FakeSessionFactory,
        outcome: WebFetchResponse | Exception,
    ) -> None:
        self.factory = factory
        self.outcome = outcome
        self.requests: list[WebFetchRequest] = []

    async def fetch_page(self, request: WebFetchRequest) -> WebFetchResponse:
        assert self.factory.active_count == 0
        self.requests.append(request)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


class BlockingFetcher(FakeFetcher):
    def __init__(self, factory: FakeSessionFactory) -> None:
        super().__init__(factory, _fetched())
        self.started = asyncio.Event()

    async def fetch_page(self, request: WebFetchRequest) -> WebFetchResponse:
        assert self.factory.active_count == 0
        self.requests.append(request)
        self.started.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


class StaticClassifier:
    version = "fixture-classifier-v1"

    def __init__(self, outcome: JobStatusClassification | Exception) -> None:
        self.outcome = outcome
        self.calls = 0

    def classify(self, **_kwargs: object) -> JobStatusClassification:
        self.calls += 1
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


class AsyncClassifier(StaticClassifier):
    def __init__(
        self,
        factory: FakeSessionFactory,
        outcome: JobStatusClassification,
    ) -> None:
        super().__init__(outcome)
        self.factory = factory

    async def classify(self, **_kwargs: object) -> JobStatusClassification:
        assert self.factory.active_count == 0
        await asyncio.sleep(0)
        self.calls += 1
        return self.outcome


def _settings() -> SimpleNamespace:
    return SimpleNamespace(
        status_refresh_poll_interval_seconds=0.01,
        status_refresh_lease_seconds=60.0,
        status_refresh_lease_renew_interval_seconds=20.0,
    )


def _claim(**overrides: object) -> StatusRefreshClaim:
    values: dict[str, object] = {
        "workspace_id": "ws_default",
        "raw_posting_id": "raw_job_001",
        "worker_id": "status-worker-1",
        "attempt_count": 1,
        "locked_until": NOW + timedelta(minutes=1),
        "refresh_attempt_id": "jdrfr_001",
        "source_url": "https://jobs.example.com/job/job-123?token=secret",
        "etag": '"old"',
        "last_modified": "Fri, 21 Aug 2026 08:00:00 GMT",
        "external_id": "job-123",
        "title": "高级后端工程师",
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


def _fetched() -> WebFetchResponse:
    body = b"<html>open</html>"
    return WebFetchResponse(
        requested_url="https://jobs.example.com/job/job-123?token=secret",
        final_url="https://jobs.example.com/job/job-123?token=other",
        fetched_at=NOW,
        status_code=200,
        content_type="text/html",
        headers={"content-type": "text/html"},
        content=body,
        content_digest=f"sha256:{sha256(body).hexdigest()}",
        etag='"new"',
        last_modified="Sat, 22 Aug 2026 08:00:00 GMT",
        redirect_chain=(),
        outcome="success",
    )


def _active_classification() -> JobStatusClassification:
    return JobStatusClassification(
        observed_status="active",
        evidence_type="page_marker",
        machine_reason_code="POSTING_OPEN_AND_APPLY_AVAILABLE",
        matched_marker_ids=("posting-id", "open-status", "apply-action"),
        matched_posting_identity="job-123",
        evidence_excerpt=(
            "<script>token=script-secret</script> 职位开放 "
            "token=top-secret owner@example.com 13800138000"
        ),
        confidence=0.99,
    )


def _worker(
    *,
    factory: FakeSessionFactory,
    repository: FakeStatusRepository,
    fetcher: FakeFetcher,
    classifier: StaticClassifier,
) -> StatusRefreshWorker:
    return StatusRefreshWorker(
        factory,  # type: ignore[arg-type]
        fetcher,  # type: ignore[arg-type]
        classifier,
        _settings(),  # type: ignore[arg-type]
        repository_factory=lambda _session: repository,  # type: ignore[arg-type]
        worker_id="status-worker-1",
    )


def test_worker_fetches_without_database_session_and_appends_bounded_evidence() -> None:
    factory = FakeSessionFactory()
    repository = FakeStatusRepository(_claim())
    fetcher = FakeFetcher(factory, _fetched())
    classifier = StaticClassifier(_active_classification())
    worker = _worker(
        factory=factory,
        repository=repository,
        fetcher=fetcher,
        classifier=classifier,
    )

    assert asyncio.run(worker.run_once()) is True

    assert factory.active_count == 0
    assert factory.peak_active == 1
    assert len(fetcher.requests) == 1
    assert fetcher.requests[0].url == _claim().source_url
    assert fetcher.requests[0].etag == '"old"'
    assert len(repository.completed) == 1
    observation = repository.completed[0]["observation"]
    assert observation.refresh_attempt_id == "jdrfr_001"
    assert observation.observation_id.startswith("jobobs_")
    assert observation.observed_status == "active"
    assert observation.classification_policy_version == "fixture-classifier-v1"
    assert len(observation.evidence_digest) == 64
    evidence = observation.evidence_payload
    assert evidence["requested_url"] == ("https://jobs.example.com/job/job-123")
    assert evidence["final_url"] == "https://jobs.example.com/job/job-123"
    excerpt = evidence["evidence_excerpt"]
    assert "script-secret" not in excerpt
    assert "top-secret" not in excerpt
    assert "owner@example.com" not in excerpt
    assert "13800138000" not in excerpt
    assert "<redacted>" in excerpt
    assert evidence["llm"] is None
    assert factory.sessions[0].commit.await_count == 1
    assert factory.sessions[1].commit.await_count == 1


def test_worker_awaits_async_classifier_without_database_session() -> None:
    factory = FakeSessionFactory()
    repository = FakeStatusRepository(_claim())
    classifier = AsyncClassifier(factory, _active_classification())
    worker = _worker(
        factory=factory,
        repository=repository,
        fetcher=FakeFetcher(factory, _fetched()),
        classifier=classifier,  # type: ignore[arg-type]
    )

    assert asyncio.run(worker.run_once()) is True

    assert classifier.calls == 1
    assert repository.completed[0]["observation"].observed_status == "active"
    assert factory.active_count == 0


def test_worker_inherits_unchanged_page_without_calling_classifier() -> None:
    factory = FakeSessionFactory()
    fetched = _fetched()
    claim = _claim(
        previous_observation_id="jobobs_previous",
        previous_body_digest=fetched.content_digest,
        previous_confidence=0.91,
        previous_classification_policy_version="fixture-classifier-v1",
        previous_machine_reason_code="LLM_PAGE_STATUS_ACTIVE",
        previous_matched_posting_identity="job-123",
        previous_requested_url="https://jobs.example.com/job/job-123",
        previous_final_url="https://jobs.example.com/job/job-123",
    )
    repository = FakeStatusRepository(claim)
    classifier = StaticClassifier(ValueError("classifier must not run"))
    worker = _worker(
        factory=factory,
        repository=repository,
        fetcher=FakeFetcher(factory, fetched),
        classifier=classifier,
    )

    assert asyncio.run(worker.run_once()) is True

    assert classifier.calls == 0
    assert len(repository.completed) == 1
    observation = repository.completed[0]["observation"]
    assert observation.observed_status == "active"
    evidence = observation.evidence_payload
    assert evidence["body_digest"] == fetched.content_digest
    assert evidence["machine_reason_code"] == "PAGE_CONTENT_UNCHANGED"
    assert evidence["inheritance"] == {
        "observation_id": "jobobs_previous",
        "machine_reason_code": "LLM_PAGE_STATUS_ACTIVE",
    }
    assert evidence["llm"] is None


def test_worker_retries_llm_after_previous_llm_unavailable() -> None:
    factory = FakeSessionFactory()
    fetched = _fetched()
    repository = FakeStatusRepository(
        _claim(
            previous_observation_id="jobobs_previous",
            previous_body_digest=fetched.content_digest,
            previous_classification_policy_version="fixture-classifier-v1",
            previous_machine_reason_code="LLM_STATUS_UNAVAILABLE",
            previous_requested_url="https://jobs.example.com/job/job-123",
            previous_final_url="https://jobs.example.com/job/job-123",
        )
    )
    classifier = StaticClassifier(_active_classification())
    worker = _worker(
        factory=factory,
        repository=repository,
        fetcher=FakeFetcher(factory, fetched),
        classifier=classifier,
    )

    assert asyncio.run(worker.run_once()) is True

    assert classifier.calls == 1
    assert (
        repository.completed[0]["observation"].evidence_payload["machine_reason_code"]
        == "POSTING_OPEN_AND_APPLY_AVAILABLE"
    )


def test_worker_preserves_previous_page_fingerprint_after_http_304() -> None:
    factory = FakeSessionFactory()
    fetched = replace(
        _fetched(),
        status_code=304,
        content=b"",
        content_digest=f"sha256:{sha256(b'').hexdigest()}",
        outcome="not_modified",
    )
    repository = FakeStatusRepository(
        _claim(
            previous_observation_id="jobobs_previous",
            previous_body_digest="sha256:original-page",
            previous_confidence=0.99,
            previous_machine_reason_code="POSTING_OPEN_AND_APPLY_AVAILABLE",
            previous_matched_posting_identity="job-123",
        )
    )
    classification = JobStatusClassification(
        observed_status="active",
        evidence_type="http_state",
        machine_reason_code="SOURCE_NOT_MODIFIED",
        matched_marker_ids=("http-304",),
    )
    classifier = StaticClassifier(classification)
    worker = _worker(
        factory=factory,
        repository=repository,
        fetcher=FakeFetcher(factory, fetched),
        classifier=classifier,
    )

    assert asyncio.run(worker.run_once()) is True

    evidence = repository.completed[0]["observation"].evidence_payload
    assert evidence["body_digest"] == "sha256:original-page"
    assert evidence["inheritance"]["observation_id"] == "jobobs_previous"


def test_worker_persists_llm_usage_in_bounded_evidence() -> None:
    factory = FakeSessionFactory()
    repository = FakeStatusRepository(_claim())
    classification = replace(
        _active_classification(),
        llm_model_name="agent-model",
        llm_prompt_version="1.0.0",
        llm_requests=1,
        llm_input_tokens=120,
        llm_output_tokens=12,
        llm_latency_ms=345.6,
    )
    worker = _worker(
        factory=factory,
        repository=repository,
        fetcher=FakeFetcher(factory, _fetched()),
        classifier=StaticClassifier(classification),
    )

    assert asyncio.run(worker.run_once()) is True

    evidence = repository.completed[0]["observation"].evidence_payload
    assert evidence["llm"] == {
        "model_name": "agent-model",
        "prompt_version": "1.0.0",
        "requests": 1,
        "input_tokens": 120,
        "output_tokens": 12,
        "latency_ms": 345.6,
    }


def test_worker_converts_classifier_failure_to_retryable_failure() -> None:
    factory = FakeSessionFactory()
    repository = FakeStatusRepository(_claim())
    fetcher = FakeFetcher(factory, _fetched())
    worker = _worker(
        factory=factory,
        repository=repository,
        fetcher=fetcher,
        classifier=StaticClassifier(ValueError("broken fixture")),
    )

    assert asyncio.run(worker.run_once()) is True

    assert not repository.completed
    assert repository.retry_failures[0]["error_code"] == (
        "STATUS_CLASSIFICATION_FAILED"
    )


@pytest.mark.parametrize(
    ("error", "target", "expected_code"),
    [
        (
            RetryableStatusFetchError("HTTP_503", "unavailable", http_status=503),
            "retry_failures",
            "HTTP_503",
        ),
        (
            PermanentStatusFetchError("CONTENT_TYPE_NOT_ALLOWED", "bad"),
            "suspensions",
            "CONTENT_TYPE_NOT_ALLOWED",
        ),
    ],
)
def test_worker_separates_retryable_and_permanent_fetch_failures(
    error: Exception,
    target: str,
    expected_code: str,
) -> None:
    factory = FakeSessionFactory()
    repository = FakeStatusRepository(_claim())
    worker = _worker(
        factory=factory,
        repository=repository,
        fetcher=FakeFetcher(factory, error),
        classifier=StaticClassifier(_active_classification()),
    )

    assert asyncio.run(worker.run_once()) is True

    records = getattr(repository, target)
    assert len(records) == 1
    assert records[0]["error_code"] == expected_code
    assert not repository.completed


def test_worker_does_not_relabel_database_persistence_failure() -> None:
    factory = FakeSessionFactory()
    repository = FakeStatusRepository(_claim())
    repository.complete_error = RuntimeError("database unavailable")
    worker = _worker(
        factory=factory,
        repository=repository,
        fetcher=FakeFetcher(factory, _fetched()),
        classifier=StaticClassifier(_active_classification()),
    )

    with pytest.raises(RuntimeError, match="database unavailable"):
        asyncio.run(worker.run_once())

    assert not repository.retry_failures
    assert factory.sessions[1].rollback.await_count == 1


def test_worker_cancellation_releases_only_the_exact_claim() -> None:
    async def exercise() -> tuple[FakeStatusRepository, BlockingFetcher]:
        factory = FakeSessionFactory()
        repository = FakeStatusRepository(_claim())
        fetcher = BlockingFetcher(factory)
        worker = _worker(
            factory=factory,
            repository=repository,
            fetcher=fetcher,
            classifier=StaticClassifier(_active_classification()),
        )
        task = asyncio.create_task(worker.run_once())
        await asyncio.wait_for(fetcher.started.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return repository, fetcher

    repository, fetcher = asyncio.run(exercise())

    assert len(fetcher.requests) == 1
    assert repository.releases == [_claim()]
    assert not repository.completed


def test_worker_renews_the_exact_claim_during_a_slow_fetch() -> None:
    async def exercise() -> FakeStatusRepository:
        factory = FakeSessionFactory()
        repository = FakeStatusRepository(_claim())
        fetcher = BlockingFetcher(factory)
        worker = _worker(
            factory=factory,
            repository=repository,
            fetcher=fetcher,
            classifier=StaticClassifier(_active_classification()),
        )
        worker._lease_renew_interval = 0.01
        task = asyncio.create_task(worker.run_once())
        await asyncio.wait_for(fetcher.started.wait(), timeout=1)
        await asyncio.wait_for(repository.renewed.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return repository

    repository = asyncio.run(exercise())

    assert repository.renewals
    assert all(renewal == _claim() for renewal in repository.renewals)
    assert repository.releases == [_claim()]


def test_worker_cancels_in_flight_refresh_after_lease_is_fenced() -> None:
    async def exercise() -> tuple[FakeStatusRepository, BlockingFetcher]:
        factory = FakeSessionFactory()
        repository = FakeStatusRepository(_claim())
        repository.renew_result = False
        fetcher = BlockingFetcher(factory)
        worker = _worker(
            factory=factory,
            repository=repository,
            fetcher=fetcher,
            classifier=StaticClassifier(_active_classification()),
        )
        worker._lease_renew_interval = 0.01

        assert await asyncio.wait_for(worker.run_once(), timeout=1) is True
        return repository, fetcher

    repository, fetcher = asyncio.run(exercise())

    assert len(fetcher.requests) == 1
    assert repository.renewals == [_claim()]
    assert repository.completed == []
    assert repository.releases == []


def test_closed_status_requires_two_time_separated_confirmations() -> None:
    factory = FakeSessionFactory()
    repository = FakeStatusRepository(None)
    worker = _worker(
        factory=factory,
        repository=repository,
        fetcher=FakeFetcher(factory, _fetched()),
        classifier=StaticClassifier(_active_classification()),
    )
    closed = JobStatusClassification(
        observed_status="closed",
        evidence_type="http_state",
        machine_reason_code="HTTP_404_CONFIRMATION_REQUIRED",
        confidence=0.8,
        requires_confirmation=True,
    )

    first = worker._apply_confirmation_policy(_claim(), closed, now=NOW)
    second_claim = replace(
        _claim(),
        pending_status="closed",
        pending_status_count=1,
        pending_status_first_seen_at=NOW,
    )
    second = worker._apply_confirmation_policy(
        second_claim,
        closed,
        now=NOW + timedelta(hours=1),
    )

    assert first[0].observed_status == "unknown"
    assert first[0].machine_reason_code == "STATUS_CONFIRMATION_PENDING"
    assert first[1:4] == ("closed", 1, NOW)
    assert first[4] == NOW + timedelta(hours=1)
    assert second[0].observed_status == "closed"
    assert second[1:4] == (None, 0, None)
    assert second[4] > NOW + timedelta(days=6)


def test_worker_returns_false_when_no_refresh_is_due() -> None:
    factory = FakeSessionFactory()
    repository = FakeStatusRepository(None)
    worker = _worker(
        factory=factory,
        repository=repository,
        fetcher=FakeFetcher(factory, _fetched()),
        classifier=StaticClassifier(_active_classification()),
    )

    assert asyncio.run(worker.run_once()) is False
    assert factory.sessions[0].rollback.await_count == 1
