from __future__ import annotations

import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.ingestion.resume_worker import (
    ResumeWorker,
    _resume_file_deletion_object_keys,
)
from artifex.models.outbox import (
    RESUME_FILE_DELETION_MAX_OBJECT_KEYS,
    OutboxEventType,
)
from artifex.storage.files import ResumeFileStorage
from artifex.storage.postgres.outbox import OutboxEventClaim, OutboxRepository
from artifex.storage.postgres.workspace_scope import (
    SKIP_WORKSPACE_SCOPE,
    WORKSPACE_SESSION_KEY,
)


def _claim(
    *,
    payload: dict[str, object] | None = None,
    event_type: str = OutboxEventType.RESUME_FILE_DELETION_REQUESTED.value,
) -> OutboxEventClaim:
    return OutboxEventClaim(
        event_id="evt_resume_delete_1",
        event_type=event_type,
        aggregate_type="resume",
        aggregate_id="resume_1",
        payload=payload
        or {
            "schema_version": 1,
            "resume_id": "resume_1",
            "object_keys": [
                "resumes/resume_1/source.pdf",
                "resumes/resume_1/versions/2/source.pdf",
            ],
        },
        workspace_id="ws_1",
        retry_count=0,
        attempt_count=1,
        reclaimed=False,
    )


def test_resume_file_deletion_event_deduplicates_object_keys() -> None:
    claim = _claim(
        payload={
            "schema_version": 1,
            "resume_id": "resume_1",
            "object_keys": [
                "resumes/resume_1/source.pdf",
                "resumes/resume_1/source.pdf",
            ],
        }
    )

    assert _resume_file_deletion_object_keys(claim) == (
        "resumes/resume_1/source.pdf",
    )


def test_resume_file_deletion_event_rejects_cross_resume_path() -> None:
    claim = _claim(
        payload={
            "schema_version": 1,
            "resume_id": "resume_1",
            "object_keys": ["resumes/resume_1/../resume_2/source.pdf"],
        }
    )

    with pytest.raises(ValueError, match="outside"):
        _resume_file_deletion_object_keys(claim)


def test_outbox_repository_enqueues_resume_file_deletion_atomically() -> None:
    session = MagicMock()
    repository = OutboxRepository(session)

    events = repository.enqueue_resume_file_deletion_requested(
        resume_id="resume_1",
        object_keys=(
            "resumes/resume_1/source.pdf",
            "resumes/resume_1/versions/2/source.pdf",
        ),
    )

    assert len(events) == 1
    event = events[0]
    assert event.event_type == "resume.file.deletion.requested@1"
    assert event.aggregate_type == "resume"
    assert event.aggregate_id == "resume_1"
    assert event.payload == {
        "schema_version": 1,
        "resume_id": "resume_1",
        "object_keys": [
            "resumes/resume_1/source.pdf",
            "resumes/resume_1/versions/2/source.pdf",
        ],
    }
    session.add.assert_called_once_with(event)
    session.commit.assert_not_called()


def test_outbox_repository_splits_deletion_events_at_the_worker_cap() -> None:
    """入队上限必须和补偿 worker 的上限一致，否则会产生永远处理不掉的事件。"""

    session = MagicMock()
    repository = OutboxRepository(session)
    keys = tuple(
        f"resumes/resume_1/versions/{index}/source.pdf"
        for index in range(RESUME_FILE_DELETION_MAX_OBJECT_KEYS + 3)
    )

    events = repository.enqueue_resume_file_deletion_requested(
        resume_id="resume_1",
        object_keys=keys,
    )

    assert [len(event.payload["object_keys"]) for event in events] == [
        RESUME_FILE_DELETION_MAX_OBJECT_KEYS,
        3,
    ]
    # 每个分片都能通过 worker 的校验，没有一片会被拒收。
    for event in events:
        claim = _claim(payload=dict(event.payload))
        assert len(_resume_file_deletion_object_keys(claim)) == len(
            event.payload["object_keys"]
        )
    # 分片之间不重不漏。
    rebuilt = [key for event in events for key in event.payload["object_keys"]]
    assert tuple(rebuilt) == keys


def test_resume_worker_deletes_every_file_and_settles_outbox_claim() -> None:
    worker = object.__new__(ResumeWorker)
    worker._file_storage = MagicMock(spec=ResumeFileStorage)
    worker._file_storage.delete = AsyncMock()
    worker._settle_file_deletion = AsyncMock()
    claim = _claim()

    asyncio.run(worker._process_file_deletion(claim))

    assert worker._file_storage.delete.await_args_list == [
        call("resumes/resume_1/source.pdf"),
        call("resumes/resume_1/versions/2/source.pdf"),
    ]
    worker._settle_file_deletion.assert_awaited_once_with(claim)


def test_resume_worker_retries_file_deletion_after_storage_failure() -> None:
    worker = object.__new__(ResumeWorker)
    worker._file_storage = MagicMock(spec=ResumeFileStorage)
    failure = OSError("file is locked")
    worker._file_storage.delete = AsyncMock(side_effect=failure)
    worker._settle_file_deletion = AsyncMock()
    claim = _claim()

    asyncio.run(worker._process_file_deletion(claim))

    worker._settle_file_deletion.assert_awaited_once_with(
        claim,
        error=failure,
        retryable=True,
    )


def test_resume_worker_marks_invalid_file_deletion_event_non_retryable() -> None:
    worker = object.__new__(ResumeWorker)
    worker._file_storage = MagicMock(spec=ResumeFileStorage)
    worker._file_storage.delete = AsyncMock()
    worker._settle_file_deletion = AsyncMock()
    claim = _claim(
        payload={
            "schema_version": 1,
            "resume_id": "resume_1",
            "object_keys": [],
        },
    )

    asyncio.run(worker._process_file_deletion(claim))

    worker._file_storage.delete.assert_not_awaited()
    settle_call = worker._settle_file_deletion.await_args
    assert settle_call.args == (claim,)
    assert settle_call.kwargs["retryable"] is False
    assert isinstance(settle_call.kwargs["error"], ValueError)


def test_resume_worker_claims_file_deletion_with_cross_workspace_lease() -> None:
    worker = object.__new__(ResumeWorker)
    worker._worker_id = "resume-worker-1"
    worker._lease_seconds = 45
    session = MagicMock(spec=AsyncSession)
    session.info = {}
    session_context = MagicMock()
    session_context.__aenter__ = AsyncMock(return_value=session)
    session_context.__aexit__ = AsyncMock(return_value=False)
    transaction_context = MagicMock()
    transaction_context.__aenter__ = AsyncMock(return_value=None)
    transaction_context.__aexit__ = AsyncMock(return_value=False)
    session.begin.return_value = transaction_context
    worker._session_factory = MagicMock(return_value=session_context)
    repository = MagicMock(spec=OutboxRepository)
    claim = _claim()
    repository.claim_next_event_with_lease = AsyncMock(return_value=claim)

    with patch(
        "artifex.ingestion.resume_worker.OutboxRepository",
        return_value=repository,
    ):
        result = asyncio.run(worker._claim_next_file_deletion())

    assert result is claim
    assert session.info[SKIP_WORKSPACE_SCOPE] is True
    repository.claim_next_event_with_lease.assert_awaited_once_with(
        event_types=(OutboxEventType.RESUME_FILE_DELETION_REQUESTED,),
        worker_id="resume-worker-1",
        lease_duration=timedelta(seconds=45),
    )


def test_resume_worker_settles_only_its_active_workspace_claim() -> None:
    worker = object.__new__(ResumeWorker)
    worker._worker_id = "resume-worker-1"
    session = MagicMock(spec=AsyncSession)
    session.info = {}
    session_context = MagicMock()
    session_context.__aenter__ = AsyncMock(return_value=session)
    session_context.__aexit__ = AsyncMock(return_value=False)
    transaction_context = MagicMock()
    transaction_context.__aenter__ = AsyncMock(return_value=None)
    transaction_context.__aexit__ = AsyncMock(return_value=False)
    session.begin.return_value = transaction_context
    worker._session_factory = MagicMock(return_value=session_context)
    repository = MagicMock(spec=OutboxRepository)
    event = MagicMock()
    repository.lock_active_claim = AsyncMock(return_value=event)
    repository.flush = AsyncMock()
    claim = _claim()

    with patch(
        "artifex.ingestion.resume_worker.OutboxRepository",
        return_value=repository,
    ):
        asyncio.run(worker._settle_file_deletion(claim))

    assert session.info[WORKSPACE_SESSION_KEY] == "ws_1"
    assert repository.lock_active_claim.await_args.kwargs == {
        "event_id": claim.event_id,
        "worker_id": "resume-worker-1",
        "attempt_count": claim.attempt_count,
        "now": repository.mark_processed.call_args.kwargs["now"],
    }
    repository.mark_processed.assert_called_once_with(
        event,
        now=repository.lock_active_claim.await_args.kwargs["now"],
    )
    repository.mark_retry_or_failed.assert_not_called()
    repository.flush.assert_awaited_once_with()
