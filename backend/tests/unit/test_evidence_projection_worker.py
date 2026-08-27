import asyncio
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, MagicMock

import pytest

from artifex.models.outbox import OutboxEventType
from artifex.rag.evidence_projection_worker import (
    EvidenceProjectionFailed,
    EvidenceProjectionWorker,
    NonRetryableEvidenceProjectionError,
)
from artifex.storage.postgres.outbox import OutboxEventClaim


def _settings() -> SimpleNamespace:
    return SimpleNamespace(
        evidence_projection_poll_interval_seconds=1.0,
        evidence_projection_lease_seconds=120.0,
        evidence_projection_lease_renew_interval_seconds=30.0,
        evidence_projection_max_retries=10,
        evidence_projection_retry_base_seconds=2.0,
        evidence_projection_retry_max_seconds=300.0,
    )


def _claim(
    event_type: OutboxEventType,
    *,
    payload: dict[str, object] | None = None,
) -> OutboxEventClaim:
    return OutboxEventClaim(
        event_id="evt_1",
        event_type=event_type.value,
        aggregate_type="knowledge_document",
        aggregate_id="kdoc_1",
        payload=payload or {"document_id": "kdoc_1", "version_id": "kver_1"},
        workspace_id="ws_a",
        retry_count=0,
        attempt_count=1,
        reclaimed=False,
    )


def test_updated_event_reconciles_one_document() -> None:
    async def exercise() -> None:
        projector = SimpleNamespace(
            project_document=AsyncMock(
                return_value=SimpleNamespace(failed=0, errors=())
            ),
            delete_evidence=AsyncMock(),
        )
        worker = EvidenceProjectionWorker(AsyncMock(), projector, _settings())

        await worker._process_event(_claim(OutboxEventType.KNOWLEDGE_UPDATED))

        projector.project_document.assert_awaited_once_with(
            workspace_id="ws_a",
            document_id="kdoc_1",
        )

    asyncio.run(exercise())


def test_projection_report_failure_is_retryable() -> None:
    async def exercise() -> None:
        projector = SimpleNamespace(
            project_document=AsyncMock(
                return_value=SimpleNamespace(failed=1, errors=("embedding 401",))
            ),
            delete_evidence=AsyncMock(),
        )
        worker = EvidenceProjectionWorker(AsyncMock(), projector, _settings())

        with pytest.raises(EvidenceProjectionFailed, match="embedding 401"):
            await worker._process_event(_claim(OutboxEventType.KNOWLEDGE_UPDATED))

    asyncio.run(exercise())


def test_deleted_event_removes_explicit_evidence_ids() -> None:
    async def exercise() -> None:
        projector = SimpleNamespace(
            project_document=AsyncMock(),
            delete_evidence=AsyncMock(return_value=2),
        )
        worker = EvidenceProjectionWorker(AsyncMock(), projector, _settings())

        await worker._process_event(
            _claim(
                OutboxEventType.KNOWLEDGE_DELETED,
                payload={
                    "document_id": "kdoc_1",
                    "evidence_ids": ["kev_1", "kev_1", "kev_2"],
                },
            )
        )

        projector.delete_evidence.assert_awaited_once_with(
            evidence_ids=["kev_1", "kev_2"]
        )

    asyncio.run(exercise())


def test_malformed_aggregate_is_non_retryable() -> None:
    async def exercise() -> None:
        projector = SimpleNamespace(
            project_document=AsyncMock(),
            delete_evidence=AsyncMock(),
        )
        worker = EvidenceProjectionWorker(AsyncMock(), projector, _settings())
        claim = _claim(OutboxEventType.KNOWLEDGE_UPDATED)
        claim = OutboxEventClaim(
            **{
                field: getattr(claim, field)
                for field in claim.__dataclass_fields__
                if field != "aggregate_id"
            },
            aggregate_id="wrong",
        )

        with pytest.raises(NonRetryableEvidenceProjectionError):
            await worker._process_event(claim)

    asyncio.run(exercise())


def test_run_once_commits_claim_before_projection_and_fences_completion() -> None:
    async def exercise() -> None:
        sessions: list[SimpleNamespace] = []

        class Session:
            def __init__(self) -> None:
                self.info: dict[str, object] = {}
                self.commit = AsyncMock()
                self.rollback = AsyncMock()

            async def __aenter__(self):
                sessions.append(self)
                return self

            async def __aexit__(self, *_args):
                return None

        repository = SimpleNamespace(
            claim_next_event_with_lease=AsyncMock(
                return_value=_claim(OutboxEventType.KNOWLEDGE_UPDATED)
            ),
            lock_active_claim=AsyncMock(return_value=SimpleNamespace()),
            mark_processed=MagicMock(),
        )
        projector = SimpleNamespace(
            project_document=AsyncMock(
                return_value=SimpleNamespace(failed=0, errors=())
            ),
            delete_evidence=AsyncMock(),
        )
        worker = EvidenceProjectionWorker(
            Session,
            projector,
            _settings(),
            outbox_repository_factory=lambda _session: repository,
            worker_id="worker-1",
        )

        assert await worker.run_once() is True

        assert len(sessions) == 2
        sessions[0].commit.assert_awaited_once_with()
        projector.project_document.assert_awaited_once()
        repository.lock_active_claim.assert_awaited_once_with(
            event_id="evt_1",
            worker_id="worker-1",
            attempt_count=1,
            now=ANY,
        )
        repository.mark_processed.assert_called_once()
        sessions[1].commit.assert_awaited_once_with()

    asyncio.run(exercise())


def test_catalog_projection_events_use_dedicated_event_types() -> None:
    async def exercise() -> None:
        evidence_projector = SimpleNamespace(
            project_document=AsyncMock(),
            delete_evidence=AsyncMock(),
        )
        catalog_projector = SimpleNamespace(
            project_job=AsyncMock(return_value=True),
            project_skills=AsyncMock(return_value=(1, 1)),
        )
        worker = EvidenceProjectionWorker(
            AsyncMock(),
            evidence_projector,
            _settings(),
            catalog_projector=catalog_projector,
        )
        job = OutboxEventClaim(
            event_id="evt_job",
            event_type=OutboxEventType.JOB_RETRIEVAL_UPDATED.value,
            aggregate_type="job",
            aggregate_id="job_1",
            payload={"job_id": "job_1", "job_version_id": "jobv_1"},
            workspace_id="ws_a",
            retry_count=0,
            attempt_count=1,
            reclaimed=False,
        )
        skills = OutboxEventClaim(
            event_id="evt_skill",
            event_type=OutboxEventType.SKILL_RETRIEVAL_UPDATED.value,
            aggregate_type="skill",
            aggregate_id="skill_target",
            payload={"skill_ids": ["skill_target", "skill_merged"]},
            workspace_id="ws_a",
            retry_count=0,
            attempt_count=1,
            reclaimed=False,
        )

        await worker._process_event(job)
        await worker._process_event(skills)

        catalog_projector.project_job.assert_awaited_once_with(
            workspace_id="ws_a",
            job_id="job_1",
            expected_version_id="jobv_1",
        )
        catalog_projector.project_skills.assert_awaited_once_with(
            workspace_id="ws_a",
            skill_ids=("skill_target", "skill_merged"),
        )
        assert OutboxEventType.JOB_RETRIEVAL_UPDATED in worker._event_types
        assert OutboxEventType.SKILL_RETRIEVAL_UPDATED in worker._event_types

    asyncio.run(exercise())
