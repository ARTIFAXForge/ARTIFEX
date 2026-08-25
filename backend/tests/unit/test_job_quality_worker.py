import asyncio
from types import SimpleNamespace

import pytest

import artifex.ingestion.job_quality_worker as job_quality_worker_module
from artifex.ingestion.job_quality_worker import (
    JobQualityScoringWorker,
    _revision_extraction_outcome,
)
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
