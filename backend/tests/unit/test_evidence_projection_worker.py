from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from artifex.core.kafka_task_consumer import KafkaTaskEventConsumer
from artifex.rag.evidence_projection_worker import (
    EvidenceProjectionWorker,
    _derive_outbox_event_id,
    _is_valid_json,
)


def _record(
    payload: dict[str, object] | str,
    *,
    topic: str = "artifex.events.catalog",
    offset: int = 1,
) -> SimpleNamespace:
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    return SimpleNamespace(topic=topic, partition=0, offset=offset, value=raw)


class _DummySessionCtx:
    def __init__(self, *, already_consumed: set[str]) -> None:
        self._already_consumed = already_consumed
        self.executed: list[tuple[str, dict[str, object]]] = []

    async def __aenter__(self) -> _DummySessionCtx:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    def begin(self) -> _DummySessionCtx:
        return self

    async def scalar(self, stmt: object, params: dict[str, object] | None = None) -> int | None:
        event_id = str((params or {}).get("id") or "")
        return 1 if event_id in self._already_consumed else None

    async def execute(self, stmt: object, params: dict[str, object] | None = None) -> MagicMock:
        sql = str(stmt)
        self.executed.append((sql, dict(params or {})))
        if "INSERT INTO consumed_events" in sql and params:
            self._already_consumed.add(str(params.get("id") or ""))
        return MagicMock()

    async def commit(self) -> None:
        return None


def _session_factory(already_consumed: set[str]):
    ctx = _DummySessionCtx(already_consumed=already_consumed)
    return lambda: ctx, ctx


def test_outbox_event_id_and_json_validation() -> None:
    rec = _record({}, offset=7)
    assert _derive_outbox_event_id({"event_id": "evt_123"}, rec) == "evt_123"
    assert _derive_outbox_event_id({"eventId": "evt_456"}, rec) == "evt_456"
    assert _derive_outbox_event_id({}, rec) == "outbox:artifex.events.catalog:0:7"
    assert _is_valid_json('{"a": 1}') is True
    assert _is_valid_json("not-json") is False


def test_qdrant_worker_coalesces_catalog_outbox_events_and_deduplicates() -> None:
    async def _run() -> None:
        consumed: set[str] = set()
        factory, _ctx = _session_factory(consumed)
        settings = SimpleNamespace(
            kafka_enabled=True,
            kafka_bootstrap_servers="127.0.0.1:9092",
            kafka_catalog_events_topic="artifex.events.catalog",
            kafka_qdrant_consumer_group="artifex-qdrant-unit",
            kafka_dlq_topic="artifex.events.DLQ",
            kafka_qdrant_batch_size=64,
            evidence_projection_poll_interval_seconds=0.1,
            evidence_projection_max_retries=1,
            evidence_projection_retry_base_seconds=0.01,
            evidence_projection_retry_max_seconds=0.05,
        )
        evidence_projector = SimpleNamespace(
            project_document=AsyncMock(return_value=SimpleNamespace(failed=0, errors=())),
            delete_evidence=AsyncMock(return_value=1),
        )
        catalog_projector = SimpleNamespace(
            project_job=AsyncMock(return_value=True),
            project_skills=AsyncMock(return_value=1),
        )
        worker = EvidenceProjectionWorker(
            factory,
            evidence_projector,
            settings,
            catalog_projector=catalog_projector,
        )
        records = [
            _record(
                {
                    "event_id": "evt_j1",
                    "workspace_id": "ws_a",
                    "aggregate_type": "job",
                    "aggregate_id": "job_1",
                    "event_type": "job.created",
                    "payload": {},
                },
                offset=1,
            ),
            _record(
                {
                    "event_id": "evt_j2",
                    "workspace_id": "ws_a",
                    "aggregate_type": "job",
                    "aggregate_id": "job_1",
                    "event_type": "job.updated",
                    "payload": {},
                },
                offset=2,
            ),
            _record(
                {
                    "event_id": "evt_s1",
                    "workspace_id": "ws_a",
                    "aggregate_type": "skill",
                    "aggregate_id": "skill_1",
                    "event_type": "skill.created",
                    "payload": {},
                },
                offset=3,
            ),
            _record(
                {
                    "event_id": "evt_d1",
                    "workspace_id": "ws_a",
                    "aggregate_type": "knowledge_document",
                    "aggregate_id": "kdoc_1",
                    "event_type": "knowledge_document.upserted",
                    "payload": {},
                },
                offset=4,
            ),
            _record(
                {
                    "event_id": "evt_e1",
                    "workspace_id": "ws_a",
                    "aggregate_type": "evidence",
                    "aggregate_id": "ev_1",
                    "event_type": "evidence.deleted",
                    "payload": {},
                },
                offset=5,
            ),
        ]

        report1 = await worker.process_kafka_records(records)
        assert report1.applied_events == 5
        assert report1.jobs_projected == 1
        assert report1.skills_projected == 1
        assert report1.documents_projected == 1
        assert report1.evidences_deleted == 1
        assert report1.dlq_routed == 0
        catalog_projector.project_job.assert_awaited_once_with(
            workspace_id="ws_a", job_id="job_1"
        )
        evidence_projector.project_document.assert_awaited_once_with(
            workspace_id="ws_a", document_id="kdoc_1"
        )
        evidence_projector.delete_evidence.assert_awaited_once_with(
            workspace_id="ws_a", evidence_ids=["ev_1"]
        )

        # Replay exact same records -> 100% deduplicated
        report2 = await worker.process_kafka_records(records)
        assert report2.applied_events == 0
        assert report2.skipped_duplicates == 5

    asyncio.run(_run())


def test_kafka_task_consumer_wakes_workers_and_routes_invalid_to_dlq() -> None:
    async def _run() -> None:
        consumed: set[str] = set()
        factory, _ctx = _session_factory(consumed)
        settings = SimpleNamespace(
            kafka_enabled=True,
            kafka_bootstrap_servers="127.0.0.1:9092",
            kafka_task_events_topic="artifex.events.tasks",
            kafka_task_consumer_group="artifex-task-unit",
            kafka_dlq_topic="artifex.events.DLQ",
        )
        import_cb = MagicMock()
        resume_cb = MagicMock()
        eval_cb = MagicMock()
        consumer = KafkaTaskEventConsumer(
            factory,
            settings,
            on_import_work=import_cb,
            on_resume_work=resume_cb,
            on_evaluation_work=eval_cb,
        )
        records = [
            _record(
                {
                    "event_id": "evt_t1",
                    "workspace_id": "ws_a",
                    "aggregate_type": "import_task",
                    "aggregate_id": "task_1",
                    "event_type": "import.task_created",
                },
                topic="artifex.events.tasks",
                offset=1,
            ),
            _record(
                {
                    "event_id": "evt_t2",
                    "workspace_id": "ws_a",
                    "aggregate_type": "resume",
                    "aggregate_id": "res_1",
                    "event_type": "resume.parse_queued",
                },
                topic="artifex.events.tasks",
                offset=2,
            ),
            _record(
                {
                    "event_id": "evt_t3",
                    "workspace_id": "ws_a",
                    "aggregate_type": "evaluation_run",
                    "aggregate_id": "eval_1",
                    "event_type": "evaluation.run_created",
                },
                topic="artifex.events.tasks",
                offset=3,
            ),
            _record("not-json", topic="artifex.events.tasks", offset=4),
        ]

        report = await consumer.process_kafka_records(records)
        assert report.dispatched_events == 3
        assert report.import_wakeups == 1
        assert report.resume_wakeups == 1
        assert report.evaluation_wakeups == 1
        assert report.dlq_routed == 1
        import_cb.assert_called_once()
        resume_cb.assert_called_once()
        eval_cb.assert_called_once()

        # Replaying the 3 valid records deduplicates them
        replay = await consumer.process_kafka_records(records[:3])
        assert replay.dispatched_events == 0
        assert replay.skipped_duplicates == 3

    asyncio.run(_run())
