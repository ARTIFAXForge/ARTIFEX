import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql

import artifex.ingestion.job_quality_worker as job_quality_worker_module
from artifex.evaluation import JobQualityEvaluationError
from artifex.ingestion.job_quality_worker import (
    JobQualityScoringWorker,
    NonRetryableJobQualityScoringError,
    _revision_extraction_outcome,
)
from artifex.models.outbox import OutboxEvent, OutboxEventType, OutboxStatus
from artifex.storage.postgres.outbox import OutboxEventClaim, OutboxRepository
from artifex.storage.postgres.workspace_scope import SKIP_WORKSPACE_SCOPE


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


def _worker(
    session: object,
    *,
    repository: object | None = None,
    max_retries: int = 2,
) -> JobQualityScoringWorker:
    return JobQualityScoringWorker(
        lambda: session,  # type: ignore[arg-type,return-value]
        SimpleNamespace(),  # type: ignore[arg-type]
        SimpleNamespace(
            import_worker_poll_interval_seconds=0.1,
            extraction_lease_seconds=60.0,
            extraction_lease_renew_interval_seconds=20.0,
            llm_profile=lambda _scenario: SimpleNamespace(max_retries=max_retries),
            job_quality_lexical_threshold=0.8,
            llm_concurrency=1,
        ),  # type: ignore[arg-type]
        outbox_repository_factory=(
            (lambda _session: repository)
            if repository is not None
            else OutboxRepository
        ),  # type: ignore[arg-type]
        worker_id="job-quality-test",
    )


def _session() -> MagicMock:
    session = MagicMock()
    session.info = {}
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=None)
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    return session


def _scoring_event(
    *,
    status: OutboxStatus = OutboxStatus.PENDING,
    retry_count: int = 2,
    last_error: str | None = None,
) -> OutboxEvent:
    now = datetime.now(UTC)
    return OutboxEvent(
        event_id="evt_quality_001",
        event_type=OutboxEventType.JOB_QUALITY_SCORING_REQUESTED.value,
        aggregate_type="job",
        aggregate_id="job_001",
        payload={
            "job_id": "job_001",
            "job_version_id": "jobv_001",
            "revision_id": "exrev_001",
        },
        workspace_id="ws_001",
        status=status.value,
        retry_count=retry_count,
        attempt_count=3,
        locked_by="job-quality-test" if status == OutboxStatus.PENDING else None,
        locked_until=(
            now + timedelta(minutes=1) if status == OutboxStatus.PENDING else None
        ),
        available_at=now,
        created_at=now,
        last_error=last_error,
    )


def _claim(event: OutboxEvent) -> OutboxEventClaim:
    return OutboxEventClaim(
        event_id=event.event_id,
        event_type=event.event_type,
        aggregate_type=event.aggregate_type,
        aggregate_id=event.aggregate_id,
        payload=dict(event.payload),
        workspace_id=event.workspace_id,
        retry_count=event.retry_count,
        attempt_count=event.attempt_count,
        reclaimed=False,
    )


def _failure_repository(event: OutboxEvent) -> MagicMock:
    repository = MagicMock()
    repository.lock_active_claim = AsyncMock(return_value=event)
    repository.mark_failed.side_effect = OutboxRepository.mark_failed
    repository.mark_retry_or_failed.side_effect = OutboxRepository.mark_retry_or_failed
    return repository


def test_claim_scans_outbox_with_explicit_cross_workspace_scope() -> None:
    class FakeSession:
        def __init__(self) -> None:
            self.info: dict[str, object] = {}
            self.commits = 0
            self.rollbacks = 0

        async def __aenter__(self) -> "FakeSession":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def commit(self) -> None:
            self.commits += 1

        async def rollback(self) -> None:
            self.rollbacks += 1

    class ScopeAwareRepository:
        def __init__(self, session: FakeSession) -> None:
            self._session = session

        async def claim_next_event_with_lease(self, **_kwargs: object) -> None:
            assert self._session.info[SKIP_WORKSPACE_SCOPE] is True
            return None

    session = FakeSession()
    worker = JobQualityScoringWorker(
        lambda: session,  # type: ignore[arg-type,return-value]
        SimpleNamespace(),  # type: ignore[arg-type]
        SimpleNamespace(
            import_worker_poll_interval_seconds=0.1,
            extraction_lease_seconds=60.0,
            extraction_lease_renew_interval_seconds=20.0,
            llm_profile=lambda _scenario: SimpleNamespace(max_retries=0),
            job_quality_lexical_threshold=0.8,
            llm_concurrency=1,
        ),  # type: ignore[arg-type]
        outbox_repository_factory=ScopeAwareRepository,  # type: ignore[arg-type]
        worker_id="job-quality-test",
    )

    assert asyncio.run(worker._claim_next_event()) is None
    assert session.commits == 0
    assert session.rollbacks == 1


def test_rate_limited_scoring_stays_pending_until_provider_quota_resets() -> None:
    session = _session()
    event = _scoring_event(retry_count=2)
    repository = _failure_repository(event)
    worker = _worker(session, repository=repository)
    resets_at = datetime.now(UTC) + timedelta(hours=2)
    reset_milliseconds = int(resets_at.timestamp() * 1000)
    error = JobQualityEvaluationError(
        "LLM JD 文本评分失败：RateLimitError: Error code: 429 - "
        f"{{'headers': {{'X-RateLimit-Reset': '{reset_milliseconds}'}}}}"
    )

    asyncio.run(worker._record_failure(_claim(event), error))

    assert event.status == OutboxStatus.PENDING.value
    assert event.retry_count == 3
    assert abs((event.available_at - resets_at).total_seconds()) < 1
    assert event.last_error is not None and "429" in event.last_error
    assert event.locked_by is None
    assert event.locked_until is None
    session.commit.assert_awaited_once_with()


def test_timeout_scoring_remains_pending_after_ordinary_retry_budget() -> None:
    session = _session()
    event = _scoring_event(retry_count=2)
    repository = _failure_repository(event)
    worker = _worker(session, repository=repository)
    error = JobQualityEvaluationError("LLM JD 文本评分超时：完整调用超过 180 秒")
    error.__cause__ = TimeoutError()

    asyncio.run(worker._record_failure(_claim(event), error))

    assert event.status == OutboxStatus.PENDING.value
    assert event.retry_count == 3
    assert event.available_at > datetime.now(UTC)
    assert event.last_error is not None and "超时" in event.last_error


def test_invalid_scoring_input_still_exhausts_the_bounded_retry_budget() -> None:
    session = _session()
    event = _scoring_event(retry_count=2)
    repository = _failure_repository(event)
    worker = _worker(session, repository=repository)
    error = JobQualityEvaluationError("持久化的岗位清洗结果不符合评分输入契约")

    asyncio.run(worker._record_failure(_claim(event), error))

    assert event.status == OutboxStatus.FAILED.value
    assert event.retry_count == 3


def test_non_retryable_scoring_event_fails_without_provider_recovery() -> None:
    session = _session()
    event = _scoring_event(retry_count=0)
    repository = _failure_repository(event)
    worker = _worker(session, repository=repository)
    error = NonRetryableJobQualityScoringError("评分事件引用的岗位版本不存在")

    asyncio.run(worker._record_failure(_claim(event), error))

    assert event.status == OutboxStatus.FAILED.value
    assert event.retry_count == 0
    repository.mark_retry_or_failed.assert_not_called()


def test_failed_current_version_scoring_is_recovered_on_worker_startup() -> None:
    session = _session()
    resets_at = datetime.now(UTC) + timedelta(hours=1)
    reset_milliseconds = int(resets_at.timestamp() * 1000)
    event = _scoring_event(
        status=OutboxStatus.FAILED,
        retry_count=3,
        last_error=(
            "JobQualityEvaluationError: RateLimitError: 429 "
            f"'X-RateLimit-Reset': '{reset_milliseconds}'"
        ),
    )
    result = MagicMock()
    result.all.return_value = [event]
    session.scalars = AsyncMock(return_value=result)
    repository = MagicMock()
    repository.requeue_failed.side_effect = OutboxRepository.requeue_failed
    worker = _worker(session, repository=repository)

    recovered = asyncio.run(worker._recover_failed_scoring_events())

    assert recovered == 1
    assert session.info[SKIP_WORKSPACE_SCOPE] is True
    assert event.status == OutboxStatus.PENDING.value
    assert event.retry_count == 0
    assert abs((event.available_at - resets_at).total_seconds()) < 1
    assert event.last_error is not None and "RateLimitError" in event.last_error
    session.commit.assert_awaited_once_with()
    statement = session.scalars.await_args.args[0]
    compiled = str(
        statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    assert "outbox_events.status = 'failed'" in compiled
    assert "job.quality.scoring.requested" in compiled
    assert "jobs.current_version = job_versions.version" in compiled
    assert "jobs.current_extraction_revision_id" in compiled
    assert "job_quality_evaluations" in compiled
    assert "job_version_sources" in compiled
    assert "FOR UPDATE OF outbox_events SKIP LOCKED" in compiled


def test_worker_recovers_failed_scoring_before_processing_pending_events() -> None:
    worker = _worker(_session())
    worker._recover_failed_scoring_events = AsyncMock(return_value=1)

    async def stop_after_first_iteration() -> bool:
        worker.stop()
        return False

    worker.run_once = AsyncMock(side_effect=stop_after_first_iteration)

    asyncio.run(worker.run())

    worker._recover_failed_scoring_events.assert_awaited_once_with()
    worker.run_once.assert_awaited_once_with()


def test_worker_cancels_scoring_after_lease_ownership_is_lost() -> None:
    async def exercise() -> None:
        event = _scoring_event()
        claim = _claim(event)
        session = _session()
        repository = MagicMock()
        repository.renew_claim = AsyncMock(return_value=False)
        repository.release_claim = AsyncMock(return_value=False)
        worker = _worker(session, repository=repository)
        worker._lease_renew_interval = 0.01
        worker._claim_next_event = AsyncMock(return_value=claim)
        worker._mark_processed = AsyncMock(return_value=False)
        worker._record_failure = AsyncMock()
        scoring_started = asyncio.Event()
        scoring_cancelled = asyncio.Event()

        async def block_scoring(_claim: OutboxEventClaim) -> None:
            scoring_started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                scoring_cancelled.set()
                raise

        worker._process_event = block_scoring  # type: ignore[method-assign]

        task = asyncio.create_task(worker.run_once())
        await asyncio.wait_for(scoring_started.wait(), timeout=1)

        assert await asyncio.wait_for(task, timeout=0.5) is True
        assert scoring_cancelled.is_set()
        worker._mark_processed.assert_not_awaited()
        worker._record_failure.assert_not_awaited()
        repository.release_claim.assert_not_awaited()

    asyncio.run(exercise())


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


def test_event_snapshot_batches_base_runs_and_evidences_for_all_sources() -> None:
    now = datetime.now(UTC)
    revision = SimpleNamespace(payload={"definition": {"text": "平台建设"}})
    version = SimpleNamespace(job_version_id="jobv_001")

    def raw(index: int) -> SimpleNamespace:
        return SimpleNamespace(
            raw_posting_id=f"raw_{index}",
            source_id=f"source_{index}",
            external_id=f"external_{index}",
            title=f"平台工程师 {index}",
            company="示例科技",
            location="上海",
            raw_text="负责平台建设",
            source_url=f"https://example.com/jobs/{index}",
            content_hash=f"{index:064x}",
            published_at=now,
            collected_at=now,
        )

    def cleaned(index: int) -> SimpleNamespace:
        return SimpleNamespace(
            cleaned_posting_id=f"cleaned_{index}",
            content_hash=f"{index + 10:064x}",
            canonical_raw_posting_id=None,
            dedup_status="canonical",
            cleaning_result={"segments": []},
        )

    def base_run(index: int) -> SimpleNamespace:
        return SimpleNamespace(
            raw_posting_id=f"raw_{index}",
            extraction_id=f"ext_{index}",
            model_name="extractor-model",
            prompt_version="prompt/1",
            parsed_result={},
            raw_response={},
            input_tokens=1,
            output_tokens=1,
            latency_ms=1,
        )

    def evidence(index: int) -> SimpleNamespace:
        return SimpleNamespace(
            raw_posting_id=f"raw_{index}",
            extraction_id=f"ext_{index}",
            evidence_id=f"evidence_{index}",
            segment_id=f"segment_{index}",
            start_offset=0,
            end_offset=4,
            text_span="平台",
            source_text="平台",
            source_order=0,
            confidence=0.9,
            extractor_version="extractor/1",
        )

    class FakeResult:
        def __init__(self, values: list[object]) -> None:
            self._values = values

        def all(self) -> list[object]:
            return self._values

    class FakeSession:
        def __init__(self) -> None:
            self.info: dict[str, object] = {}
            self.scalar_calls = 0
            self.scalars_calls = 0
            self.base_scalar_calls = 0
            self.evidence_scalars_calls = 0
            self.batch_base_loaded = False

        async def __aenter__(self) -> "FakeSession":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def scalar(self, statement: object) -> object:
            self.scalar_calls += 1
            sql = str(statement)
            if "extraction_revisions" in sql:
                return revision
            if "job_versions" in sql:
                return version
            if "extraction_runs" in sql:
                self.base_scalar_calls += 1
                return base_run(self.base_scalar_calls)
            raise AssertionError(sql)

        async def execute(self, _statement: object) -> FakeResult:
            return FakeResult(
                [
                    (raw(1), cleaned(1), SimpleNamespace(name="源 1", source_type="job_board")),
                    (raw(2), cleaned(2), SimpleNamespace(name="源 2", source_type="job_board")),
                ]
            )

        async def scalars(self, statement: object) -> FakeResult:
            self.scalars_calls += 1
            sql = str(statement)
            if "extraction_runs" in sql:
                self.batch_base_loaded = True
                return FakeResult([base_run(1), base_run(2)])
            if "evidences" in sql:
                if self.batch_base_loaded:
                    return FakeResult([evidence(1), evidence(2)])
                self.evidence_scalars_calls += 1
                return FakeResult([evidence(self.evidence_scalars_calls)])
            raise AssertionError(sql)

        async def rollback(self) -> None:
            return None

    session = FakeSession()
    worker = _worker(session)

    _, sources = asyncio.run(
        worker._load_event_snapshot(
            workspace_id="ws_001",
            job_id="job_001",
            job_version_id="jobv_001",
            revision_id="rev_001",
        )
    )

    assert [source.base_run.extraction_id for source in sources if source.base_run] == [
        "ext_1",
        "ext_2",
    ]
    assert [[item.evidence_id for item in source.evidences] for source in sources] == [
        ["evidence_1"],
        ["evidence_2"],
    ]
    assert session.scalar_calls == 2
    assert session.scalars_calls == 2


def test_persist_score_flushes_extraction_run_before_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[object] = []

    class FakeSession:
        def __init__(self) -> None:
            self.info: dict[str, object] = {}

        async def __aenter__(self) -> "FakeSession":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def scalar(self, _statement: object) -> None:
            events.append("find_extraction_run")
            return None

        def add(self, value: object) -> None:
            events.append(("add", type(value).__name__))

        async def flush(self) -> None:
            events.append("flush")

        def add_all(self, values: object) -> None:
            materialized = list(values)  # type: ignore[arg-type]
            events.append(
                ("add_all", tuple(type(value).__name__ for value in materialized))
            )

        async def commit(self) -> None:
            events.append("commit")

        async def rollback(self) -> None:
            events.append("rollback")

    class FakeQualityRepository:
        def __init__(self, _session: FakeSession) -> None:
            return None

        async def find_evaluation(self, **_kwargs: object) -> None:
            events.append("find_evaluation")
            return None

        def add(self, _value: object) -> None:
            events.append("add_quality_evaluation")

    async def fake_persist_quality_evidence(**_kwargs: object) -> None:
        events.append("persist_quality_evidence")

    monkeypatch.setattr(
        job_quality_worker_module,
        "JobQualityEvaluationRepository",
        FakeQualityRepository,
    )
    monkeypatch.setattr(
        job_quality_worker_module,
        "_build_quality_evaluation",
        lambda **_kwargs: object(),
    )

    session = FakeSession()
    quality_evaluator = SimpleNamespace(
        model_name="quality-model",
        prompt_version="quality-prompt/1",
        evaluator_version="quality-evaluator/1",
    )
    active_claim = _claim(_scoring_event())
    outbox_repository = MagicMock()
    outbox_repository.lock_active_claim = AsyncMock(return_value=object())
    worker = JobQualityScoringWorker(
        lambda: session,  # type: ignore[arg-type,return-value]
        quality_evaluator,  # type: ignore[arg-type]
        SimpleNamespace(
            import_worker_poll_interval_seconds=0.1,
            extraction_lease_seconds=60.0,
            extraction_lease_renew_interval_seconds=20.0,
            llm_profile=lambda _scenario: SimpleNamespace(max_retries=0),
            job_quality_lexical_threshold=0.8,
            llm_concurrency=1,
        ),  # type: ignore[arg-type]
        outbox_repository_factory=lambda _session: outbox_repository,
        worker_id="job-quality-test",
    )
    monkeypatch.setattr(
        worker,
        "_persist_quality_evidence",
        fake_persist_quality_evidence,
    )
    source = SimpleNamespace(
        raw_posting_id="raw_job_001",
        cleaned_posting_id="cleaned_job_001",
        cleaned_content_hash="a" * 64,
        base_run=None,
        evidences=(
            SimpleNamespace(
                segment_id="seg_001",
                start_offset=0,
                end_offset=4,
                text_span="Python",
                source_text="Python",
                source_order=0,
                confidence=0.9,
                extractor_version="extractor/1",
            ),
        ),
    )
    extraction = SimpleNamespace(
        result=SimpleNamespace(
            schema_version="1.3.0",
            model_dump=lambda **_kwargs: {"schema_version": "1.3.0"},
        ),
        input_tokens=10,
        output_tokens=5,
        latency_ms=20,
    )

    asyncio.run(
        worker._persist_score(
            claim=active_claim,
            workspace_id="ws_001",
            job_version_id="jobv_001",
            revision_id="rev_001",
            source=source,  # type: ignore[arg-type]
            extraction=extraction,  # type: ignore[arg-type]
            static_quality=SimpleNamespace(),  # type: ignore[arg-type]
            comprehensive=SimpleNamespace(result=SimpleNamespace()),  # type: ignore[arg-type]
        )
    )

    assert events.index("flush") < next(
        index
        for index, event in enumerate(events)
        if isinstance(event, tuple) and event[0] == "add_all"
    )
    assert events[-1] == "commit"


def test_persist_score_rejects_stale_claim_before_quality_writes() -> None:
    session = _session()
    repository = MagicMock()
    repository.lock_active_claim = AsyncMock(return_value=None)
    worker = _worker(session, repository=repository)
    worker._quality_evaluator = SimpleNamespace(
        model_name="quality-model",
        prompt_version="quality-prompt/1",
        evaluator_version="quality-evaluator/1",
    )

    persisted = asyncio.run(
        worker._persist_score(
            claim=_claim(_scoring_event()),
            workspace_id="ws_001",
            job_version_id="jobv_001",
            revision_id="rev_001",
            source=SimpleNamespace(raw_posting_id="raw_job_001"),  # type: ignore[arg-type]
            extraction=SimpleNamespace(),  # type: ignore[arg-type]
            static_quality=SimpleNamespace(),  # type: ignore[arg-type]
            comprehensive=SimpleNamespace(),  # type: ignore[arg-type]
        )
    )

    assert persisted is False
    repository.lock_active_claim.assert_awaited_once()
    session.rollback.assert_awaited_once_with()
    session.commit.assert_not_awaited()
