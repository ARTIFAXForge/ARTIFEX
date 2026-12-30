"""Kafka Qdrant Vector Indexer consuming standardized Outbox catalog events."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Mapping, Sequence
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
from artifex.core.retry import capped_exponential_backoff
from artifex.core.settings import Settings
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.rag.catalog_projection import CatalogProjectionBuilder
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.workspace_scope import set_workspace_scope_bypass
from artifex.storage.qdrant.evidence import EvidenceVectorProjectionBuilder


_INDEXED_AGGREGATES = frozenset(
    {
        "job",
        "job_version",
        "skill",
        "knowledge_document",
        "knowledge_version",
        "evidence",
        "entity_evidence",
    }
)


class NonRetryableEvidenceProjectionError(ValueError):
    pass


class EvidenceProjectionFailed(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class QdrantCdcBatchReport:
    processed_messages: int
    applied_events: int
    skipped_duplicates: int
    jobs_projected: int
    skills_projected: int
    documents_projected: int
    evidences_deleted: int
    dlq_routed: int


class EvidenceProjectionWorker:
    """Kafka consumer group `artifex-qdrant-indexer` syncing Outbox catalog events -> Qdrant v1.21.0."""

    def __init__(
        self,
        postgres_session_factory: AsyncSessionFactory,
        projector: EvidenceVectorProjectionBuilder,
        settings: Settings,
        *,
        catalog_projector: CatalogProjectionBuilder | None = None,
        worker_id: str | None = None,
    ) -> None:
        self._session_factory = postgres_session_factory
        self._projector = projector
        self._catalog_projector = catalog_projector
        self._kafka_enabled = getattr(settings, "kafka_enabled", True)
        self._bootstrap_servers = getattr(
            settings, "kafka_bootstrap_servers", "localhost:9092"
        )
        self._catalog_topic = getattr(
            settings, "kafka_catalog_events_topic", "artifex.events.catalog"
        )
        self._consumer_group = getattr(
            settings, "kafka_qdrant_consumer_group", "artifex-qdrant-indexer"
        )
        self._dlq_topic = getattr(
            settings, "kafka_dlq_topic", "artifex.events.DLQ"
        )
        self._batch_size = getattr(settings, "kafka_qdrant_batch_size", 64)
        self._poll_interval = settings.evidence_projection_poll_interval_seconds
        self._max_retries = settings.evidence_projection_max_retries
        self._retry_base = settings.evidence_projection_retry_base_seconds
        self._retry_max = settings.evidence_projection_retry_max_seconds
        self._worker_id = worker_id or (
            f"{socket.gethostname()}:{os.getpid()}:qdrant-kafka:{uuid4().hex[:8]}"
        )
        self._stop_event = asyncio.Event()

    async def run(self) -> None:
        if not self._kafka_enabled:
            logger.info(
                "Qdrant Kafka indexer disabled (ARTIFEX_KAFKA_ENABLED=false); worker idle"
            )
            await self._stop_event.wait()
            return

        logger.info(
            "Starting Kafka Qdrant indexer: worker_id={} group={} topic={} servers={}",
            self._worker_id,
            self._consumer_group,
            self._catalog_topic,
            self._bootstrap_servers,
        )
        while not self._stop_event.is_set():
            try:
                await self._consume()
            except Exception:
                logger.exception("Qdrant consumer restarting from committed offsets")
                await wait_for_event(self._stop_event, timeout=self._poll_interval)

    async def _consume(self) -> None:
        async with AIOKafkaConsumer(
            self._catalog_topic,
            bootstrap_servers=self._bootstrap_servers,
            group_id=self._consumer_group,
            enable_auto_commit=False,
            auto_offset_reset="earliest",
            max_poll_records=self._batch_size,
        ) as consumer, AIOKafkaProducer(
            bootstrap_servers=self._bootstrap_servers
        ) as producer:
            while not self._stop_event.is_set():
                batches = await consumer.getmany(
                    timeout_ms=int(max(self._poll_interval, 0.2) * 1000)
                )
                for tp, records in batches.items():
                    if records:
                        await self.process_kafka_records(records, dlq_producer=producer)
                        await consumer.commit({tp: records[-1].offset + 1})

    def stop(self) -> None:
        self._stop_event.set()

    async def process_kafka_records(
        self,
        records: Sequence[Any],
        *,
        dlq_producer: AIOKafkaProducer | None = None,
    ) -> QdrantCdcBatchReport:
        """Process a micro-batch of Outbox domain events with coalescing, retry & unified DLQ."""
        targets: dict[
            tuple[str, str, str], list[tuple[str, Any, dict[str, Any]]]
        ] = defaultdict(list)
        seen: set[str] = set()
        skipped = dlq = 0
        counts: defaultdict[str, int] = defaultdict(int)

        for record in records:
            msg: dict[str, Any] | None = None
            try:
                parsed = json.loads(record.value)
                if not isinstance(parsed, dict):
                    raise ValueError("Expected an Outbox domain event JSON object")
                msg = parsed
                aggregate_type = str(
                    msg.get("aggregate_type") or msg.get("aggregateType") or ""
                ).strip().lower()
                if aggregate_type not in _INDEXED_AGGREGATES:
                    continue

                workspace_id = str(
                    msg.get("workspace_id") or msg.get("workspaceId") or ""
                ).strip()
                if not workspace_id:
                    raise ValueError("Missing workspace_id in outbox event")

                aggregate_id = str(
                    msg.get("aggregate_id") or msg.get("aggregateId") or ""
                ).strip()
                if not aggregate_id:
                    raise ValueError("Missing aggregate_id in outbox event")

                event_type = str(
                    msg.get("event_type") or msg.get("eventType") or "domain.event"
                ).strip()
                event_id = _derive_outbox_event_id(msg, record)

                if event_id in seen or await self._completed(event_id):
                    skipped += 1
                    continue

                payload = msg.get("payload")
                if not isinstance(payload, Mapping):
                    payload = {}

                target = await self._target(
                    aggregate_type, workspace_id, aggregate_id, event_type, payload
                )
                if not target or not target[2]:
                    raise ValueError("Missing projection key")
                targets[target].append((event_id, record, msg))
                seen.add(event_id)
            except (ValueError, KeyError, TypeError) as exc:
                invalid_id = f"invalid:{record.topic}:{record.partition}:{record.offset}"
                await self._dead_letter(
                    record,
                    invalid_id,
                    msg or {},
                    DEFAULT_WORKSPACE_ID,
                    "unknown",
                    exc,
                    dlq_producer,
                )
                dlq += 1

        completed: list[tuple[str, Any, dict[str, Any]]] = []
        for (kind, ws, key), events in targets.items():
            for attempt in range(self._max_retries + 1):
                try:
                    await self._project(kind, ws, key)
                except Exception as exc:
                    if attempt < self._max_retries and not isinstance(
                        exc, NonRetryableEvidenceProjectionError
                    ):
                        await asyncio.sleep(
                            capped_exponential_backoff(
                                base_seconds=self._retry_base,
                                maximum_seconds=self._retry_max,
                                retry_count=attempt,
                            ).total_seconds()
                        )
                        continue
                    for event_id, record, msg in events:
                        await self._dead_letter(
                            record, event_id, msg, ws, key, exc, dlq_producer
                        )
                        dlq += 1
                else:
                    completed.extend(events)
                    counts[kind] += 1
                break

        if completed:
            async with self._session_factory() as session, session.begin():
                set_workspace_scope_bypass(session)
                for event_id, record, msg in sorted(
                    completed, key=lambda item: (item[1].partition, item[1].offset)
                ):
                    event_type = str(
                        msg.get("event_type") or msg.get("eventType") or "domain.event"
                    )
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
                            "topic": str(record.topic)[:128],
                            "event_type": event_type[:128],
                        },
                    )

        return QdrantCdcBatchReport(
            len(records),
            len(completed),
            skipped,
            counts["job"],
            counts["skill"],
            counts["document"],
            counts["delete"],
            dlq,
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

    async def _target(
        self,
        aggregate_type: str,
        workspace_id: str,
        aggregate_id: str,
        event_type: str,
        payload: Mapping[str, Any],
    ) -> tuple[str, str, str]:
        if aggregate_type == "job":
            return "job", workspace_id, aggregate_id
        if aggregate_type == "job_version":
            job_id = _opt_str(payload.get("job_id")) or await self._resolve_job_id_by_version(
                workspace_id, aggregate_id
            )
            return "job", workspace_id, job_id or ""
        if aggregate_type == "skill":
            return "skill", workspace_id, aggregate_id
        if aggregate_type in {"evidence", "entity_evidence"}:
            if event_type.lower().endswith(".deleted"):
                return "delete", workspace_id, aggregate_id
            doc_id = _opt_str(payload.get("document_id"))
            if doc_id:
                return "document", workspace_id, doc_id
            version_id = _opt_str(payload.get("version_id"))
            if not version_id:
                async with self._session_factory() as session:
                    set_workspace_scope_bypass(session)
                    version_id = await session.scalar(
                        text(
                            "SELECT version_id FROM entity_evidences "
                            "WHERE workspace_id = :ws AND evidence_id = :id"
                        ),
                        {"ws": workspace_id, "id": aggregate_id},
                    )
            if not version_id:
                return "delete", workspace_id, aggregate_id
            resolved = await self._resolve_document_id_by_version(
                workspace_id, str(version_id)
            )
            return "document", workspace_id, resolved or ""
        if aggregate_type == "knowledge_version":
            doc_id = _opt_str(
                payload.get("document_id")
            ) or await self._resolve_document_id_by_version(workspace_id, aggregate_id)
            return "document", workspace_id, doc_id or ""
        return "document", workspace_id, aggregate_id

    async def _project(self, kind: str, ws: str, key: str) -> None:
        if kind == "job":
            if self._catalog_projector is None:
                raise NonRetryableEvidenceProjectionError("catalog_projector is not configured")
            await self._catalog_projector.project_job(workspace_id=ws, job_id=key)
        elif kind == "skill":
            if self._catalog_projector is None:
                raise NonRetryableEvidenceProjectionError("catalog_projector is not configured")
            await self._catalog_projector.project_skills(workspace_id=ws, skill_ids=(key,))
        elif kind == "delete":
            await self._projector.delete_evidence(workspace_id=ws, evidence_ids=[key])
        else:
            report = await self._projector.project_document(
                workspace_id=ws, document_id=key
            )
            if report.failed:
                raise EvidenceProjectionFailed("; ".join(report.errors))

    async def _dead_letter(
        self,
        record: Any,
        event_id: str,
        msg: Mapping[str, Any],
        workspace_id: str,
        aggregate_id: str,
        error: Exception,
        producer: AIOKafkaProducer | None,
    ) -> None:
        raw = record.value
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="replace")
        raw_str = str(raw)
        event_type = str(
            msg.get("event_type") or msg.get("eventType") or "parse.error"
        )
        identity = f"{self._consumer_group}:{event_id}"
        dlq_id = "dlq_" + sha256(identity.encode()).hexdigest()[:48]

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
                    "payload": raw_str if _is_valid_json(raw_str) else json.dumps({"raw": raw_str}),
                    "error_message": f"{type(error).__name__}: {error}"[:2000],
                },
            )
            await session.commit()

        if producer is not None:
            try:
                await producer.send_and_wait(
                    self._dlq_topic,
                    key=aggregate_id.encode("utf-8") if aggregate_id else None,
                    value=raw_str.encode("utf-8"),
                )
            except Exception:
                logger.exception("Kafka DLQ unavailable, replay from MySQL {}", dlq_id)
        logger.error(
            "Qdrant Kafka indexer routed record to unified DLQ: dlq_id={} topic={} aggregate={} error={}",
            dlq_id,
            self._dlq_topic,
            aggregate_id,
            error,
        )

    async def _resolve_job_id_by_version(
        self, workspace_id: str, job_version_id: str
    ) -> str | None:
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            result = await session.execute(
                text(
                    "SELECT job_id FROM job_versions "
                    "WHERE workspace_id = :ws AND job_version_id = :jv LIMIT 1"
                ),
                {"ws": workspace_id, "jv": job_version_id},
            )
            row = result.first()
            return str(row[0]) if row and row[0] else None

    async def _resolve_document_id_by_version(
        self, workspace_id: str, version_id: str
    ) -> str | None:
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            result = await session.execute(
                text(
                    "SELECT document_id FROM knowledge_versions "
                    "WHERE workspace_id = :ws AND version_id = :vid LIMIT 1"
                ),
                {"ws": workspace_id, "vid": version_id},
            )
            row = result.first()
            return str(row[0]) if row and row[0] else None


def _derive_outbox_event_id(msg: Mapping[str, Any], record: Any) -> str:
    explicit = _opt_str(msg.get("event_id") or msg.get("eventId"))
    if explicit:
        return explicit
    return f"outbox:{record.topic}:{record.partition}:{record.offset}"


def _opt_str(value: Any) -> str | None:
    if value is None:
        return None
    text_val = str(value).strip()
    return text_val or None


def _is_valid_json(raw: str) -> bool:
    try:
        json.loads(raw)
        return True
    except Exception:
        return False


__all__ = [
    "EvidenceProjectionFailed",
    "EvidenceProjectionWorker",
    "NonRetryableEvidenceProjectionError",
    "QdrantCdcBatchReport",
]
