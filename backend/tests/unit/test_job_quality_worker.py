import asyncio
from types import SimpleNamespace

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
            llm_max_retries=0,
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
