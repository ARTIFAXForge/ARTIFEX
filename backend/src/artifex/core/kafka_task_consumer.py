"""Kafka task event consumer waking Python AI workers in real time.

Subscribes to ``artifex.events.tasks`` (published by Canal Outbox Event Router
when Java creates/retries an import task, resume parse run, extraction revision,
or evaluation run) and wakes the corresponding Python worker immediately while
preserving MySQL-backed lease durability and ``consumed_events`` idempotency.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
import json
import os
import socket
from typing import Any
from uuid import uuid4

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from loguru import logger
from sqlalchemy import text

from artifex.core.async_wait import wait_for_event
from artifex.core.settings import Settings
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.workspace_scope import set_workspace_scope_bypass


@dataclass(frozen=True, slots=True)
class TaskDispatchBatchReport:
    processed_messages: int
    dispatched_events: int
    skipped_duplicates: int
    import_wakeups: int
    resume_wakeups: int
    evaluation_wakeups: int
    dlq_routed: int


class KafkaTaskEventConsumer:
    """Consumes ``artifex.events.tasks`` to dispatch work to Python AI workers."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        settings: Settings,
        *,
        on_import_work: Callable[[], None] | None = None,
        on_resume_work: Callable[[], None] | None = None,
        on_evaluation_work: Callable[[], None] | None = None,
        worker_id: str | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._kafka_enabled = getattr(settings, "kafka_enabled", True)
        self._bootstrap_servers = getattr(
            settings, "kafka_bootstrap_servers", "localhost:9092"
        )
        self._tasks_topic = getattr(
            settings, "kafka_task_events_topic", "artifex.events.tasks"
        )
        self._consumer_group = getattr(
            settings, "kafka_task_consumer_group", "artifex-python-task-dispatcher"
        )
        self._dlq_topic = getattr(
            settings, "kafka_dlq_topic", "artifex.events.DLQ"
        )
        self._poll_interval = 1.0
        self._on_import_work = on_import_work
        self._on_resume_work = on_resume_work
        self._on_evaluation_work = on_evaluation_work
        self._worker_id = worker_id or (
            f"{socket.gethostname()}:{os.getpid()}:task-kafka:{uuid4().hex[:8]}"
        )
        self._stop_event = asyncio.Event()

    def stop(self) -> None:
        self._stop_event.set()

    async def run(self) -> None:
        if not self._kafka_enabled:
            logger.info(
                "Kafka task dispatcher disabled (ARTIFEX_KAFKA_ENABLED=false); consumer idle"
            )
            await self._stop_event.wait()
            return

        logger.info(
            "Starting Kafka task event consumer: worker_id={} group={} topic={} servers={}",
            self._worker_id,
            self._consumer_group,
            self._tasks_topic,
            self._bootstrap_servers,
        )
        while not self._stop_event.is_set():
            try:
                await self._consume()
            except Exception:
                logger.exception("Kafka task consumer restarting from committed offsets")
                await wait_for_event(self._stop_event, timeout=self._poll_interval)

    async def _consume(self) -> None:
        async with AIOKafkaConsumer(
            self._tasks_topic,
            bootstrap_servers=self._bootstrap_servers,
            group_id=self._consumer_group,
            enable_auto_commit=False,
            auto_offset_reset="earliest",
            max_poll_records=64,
        ) as consumer, AIOKafkaProducer(
            bootstrap_servers=self._bootstrap_servers
        ) as producer:
            while not self._stop_event.is_set():
                batches = await consumer.getmany(timeout_ms=500)
                for tp, records in batches.items():
                    if records:
                        await self.process_kafka_records(records, dlq_producer=producer)
                        await consumer.commit({tp: records[-1].offset + 1})

    async def process_kafka_records(
        self,
        records: Sequence[Any],
        *,
        dlq_producer: AIOKafkaProducer | None = None,
    ) -> TaskDispatchBatchReport:
        dispatched = skipped = dlq = 0
        import_wakeups = resume_wakeups = evaluation_wakeups = 0
        seen: set[str] = set()
        consumed_rows: list[tuple[str, str, str]] = []

        for record in records:
            msg: dict[str, Any] | None = None
            try:
                parsed = json.loads(record.value)
                if not isinstance(parsed, dict):
                    raise ValueError("Expected JSON object for task outbox event")
                msg = parsed
                event_id = str(
                    msg.get("event_id")
                    or msg.get("eventId")
                    or f"task:{record.topic}:{record.partition}:{record.offset}"
                ).strip()
                event_type = str(
                    msg.get("event_type") or msg.get("eventType") or ""
                ).strip().lower()
                aggregate_type = str(
                    msg.get("aggregate_type") or msg.get("aggregateType") or ""
                ).strip().lower()
                if not event_type:
                    raise ValueError("Missing event_type in task outbox event")

                if event_id in seen or await self._completed(event_id):
                    skipped += 1
                    continue

                if event_type.startswith(("import.", "extraction.")) or aggregate_type in {
                    "import_task",
                    "extraction_revision",
                }:
                    if self._on_import_work is not None:
                        self._on_import_work()
                    import_wakeups += 1
                elif event_type.startswith("resume.") or aggregate_type == "resume":
                    if self._on_resume_work is not None:
                        self._on_resume_work()
                    resume_wakeups += 1
                elif event_type.startswith("evaluation.") or aggregate_type == "evaluation_run":
                    if self._on_evaluation_work is not None:
                        self._on_evaluation_work()
                    evaluation_wakeups += 1

                seen.add(event_id)
                consumed_rows.append((event_id, str(record.topic), event_type))
                dispatched += 1
            except Exception as exc:
                dlq += 1
                await self._dead_letter(record, msg or {}, exc, dlq_producer)

        if consumed_rows:
            async with self._session_factory() as session, session.begin():
                set_workspace_scope_bypass(session)
                for event_id, topic, event_type in consumed_rows:
                    await session.execute(
                        text(
                            """
                            INSERT INTO consumed_events (
                                consumer_group, event_id, topic, event_type, consumed_at
                            ) VALUES (
                                :g, :id, :topic, :event_type, NOW(6)
                            )
                            ON DUPLICATE KEY UPDATE event_id = event_id
                            """
                        ),
                        {
                            "g": self._consumer_group,
                            "id": event_id[:160],
                            "topic": topic[:128],
                            "event_type": event_type[:128],
                        },
                    )

        return TaskDispatchBatchReport(
            processed_messages=len(records),
            dispatched_events=dispatched,
            skipped_duplicates=skipped,
            import_wakeups=import_wakeups,
            resume_wakeups=resume_wakeups,
            evaluation_wakeups=evaluation_wakeups,
            dlq_routed=dlq,
        )

    async def _completed(self, event_id: str) -> bool:
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            return bool(
                await session.scalar(
                    text(
                        "SELECT 1 FROM consumed_events "
                        "WHERE consumer_group = :g AND event_id = :id"
                    ),
                    {"g": self._consumer_group, "id": event_id[:160]},
                )
            )

    async def _dead_letter(
        self,
        record: Any,
        msg: Mapping[str, Any],
        error: Exception,
        producer: AIOKafkaProducer | None,
    ) -> None:
        raw = record.value
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="replace")
        raw_str = str(raw)
        event_id = str(
            msg.get("event_id")
            or msg.get("eventId")
            or f"invalid:{record.topic}:{record.partition}:{record.offset}"
        )
        workspace_id = str(
            msg.get("workspace_id") or msg.get("workspaceId") or DEFAULT_WORKSPACE_ID
        )
        aggregate_id = str(
            msg.get("aggregate_id") or msg.get("aggregateId") or "unknown"
        )
        event_type = str(
            msg.get("event_type") or msg.get("eventType") or "task.parse_error"
        )
        dlq_id = "dlq_" + sha256(
            f"{self._consumer_group}:{event_id}".encode()
        ).hexdigest()[:48]
        try:
            json.loads(raw_str)
            safe_payload = raw_str
        except Exception:
            safe_payload = json.dumps({"raw": raw_str})

        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            await session.execute(
                text(
                    """
                    INSERT INTO outbox_dlq_events (
                        dlq_id, event_id, workspace_id, source_topic, dlq_topic,
                        event_type, aggregate_id, payload, error_message,
                        status, created_at, updated_at
                    ) VALUES (
                        :dlq_id, :event_id, :workspace_id, :source_topic, :dlq_topic,
                        :event_type, :aggregate_id, CAST(:payload AS JSON), :error_message,
                        'pending_replay', NOW(6), NOW(6)
                    ) ON DUPLICATE KEY UPDATE
                        status = 'pending_replay',
                        error_message = VALUES(error_message),
                        updated_at = NOW(6)
                    """
                ),
                {
                    "dlq_id": dlq_id,
                    "event_id": event_id[:64],
                    "workspace_id": workspace_id,
                    "source_topic": str(record.topic)[:128],
                    "dlq_topic": self._dlq_topic[:128],
                    "event_type": event_type[:128],
                    "aggregate_id": aggregate_id[:128],
                    "payload": safe_payload,
                    "error_message": f"{type(error).__name__}: {error}"[:2000],
                },
            )
            await session.commit()

        if producer is not None:
            try:
                await producer.send_and_wait(
                    self._dlq_topic,
                    key=aggregate_id.encode("utf-8"),
                    value=raw_str.encode("utf-8"),
                )
            except Exception:
                logger.exception("Kafka DLQ unavailable, replay from MySQL {}", dlq_id)


__all__ = ["KafkaTaskEventConsumer", "TaskDispatchBatchReport"]
