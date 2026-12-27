"""Reconcile authoritative MySQL rows, then persist completion before Kafka ACK."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from collections import defaultdict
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


_INDEXED_TABLES = frozenset(
    {
        "jobs",
        "job_versions",
        "job_version_skills",
        "skills",
        "knowledge_documents",
        "knowledge_versions",
        "entity_evidences",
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
    """Kafka consumer group `artifex-qdrant-indexer` syncing MySQL Canal CDC -> Qdrant v1.21.0."""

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
        self._binlog_topic = getattr(
            settings, "kafka_binlog_topic", "artifex.canal.binlog"
        )
        self._consumer_group = getattr(
            settings, "kafka_qdrant_consumer_group", "artifex-qdrant-indexer"
        )
        self._dlq_topic = getattr(
            settings, "kafka_qdrant_dlq_topic", "artifex.qdrant.indexer.DLQ"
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
            self._binlog_topic,
            self._bootstrap_servers,
        )
        while not self._stop_event.is_set():
            try:
                await self._consume()
            except Exception:
                # Rejoin from committed offsets. getmany advances *all* fetched
                # partitions, even when processing the first partition failed.
                logger.exception("Qdrant consumer restarting from committed offsets")
                await wait_for_event(self._stop_event, timeout=self._poll_interval)

    async def _consume(self) -> None:
        async with AIOKafkaConsumer(
            self._binlog_topic, bootstrap_servers=self._bootstrap_servers,
            group_id=self._consumer_group, enable_auto_commit=False,
            auto_offset_reset="earliest", max_poll_records=self._batch_size,
        ) as consumer, AIOKafkaProducer(bootstrap_servers=self._bootstrap_servers) as producer:
            while not self._stop_event.is_set():
                batches = await consumer.getmany(timeout_ms=int(max(self._poll_interval, 0.2)*1000))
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
        """Process a micro-batch of Kafka ConsumerRecords with coalescing, retry & DLQ.

        Projection happens before any completion record is committed. A crash
        between Qdrant and MySQL therefore replays the same stable-ID upsert,
        and a replay after the consumed marker skips only events whose Qdrant
        projection already completed.
        """
        targets: dict[tuple[str, str, str], list[tuple[str, Any, dict[str, Any]]]] = defaultdict(list)
        seen: set[str] = set()
        skipped = dlq = 0
        counts: defaultdict[str, int] = defaultdict(int)
        terminal: list[tuple[Any, dict[str, Any] | None, str | None]] = []
        last_event_by_partition: dict[int, str] = {}
        for record in records:
            msg: dict[str, Any] | None = None
            last_event_id: str | None = None
            try:
                parsed = json.loads(record.value)
                if not isinstance(parsed, dict):
                    raise ValueError("Expected a Canal FlatMessage")
                msg = parsed
                table = str(msg.get("table", "")).lower()
                if msg.get("isDdl") or table not in _INDEXED_TABLES:
                    terminal.append((record, msg, None))
                    continue
                if msg.get("type") not in {"INSERT", "UPDATE", "DELETE"}:
                    terminal.append((record, msg, None))
                    continue
                rows = msg["data"]
                if not isinstance(rows, list) or not rows:
                    raise ValueError("Missing Canal rows")
                record_events: list[tuple[tuple[str, str, str], tuple[str, Any, dict[str, Any]]]] = []
                record_seen: set[str] = set()
                record_skipped = 0
                for idx, row in enumerate(rows):
                    ws = row["workspace_id"]
                    if not isinstance(ws, str) or not ws:
                        raise ValueError("Missing workspace")
                    event_id = _derive_canal_event_id(msg, idx, row, record)
                    last_event_id = event_id
                    if event_id in seen or event_id in record_seen or await self._completed(event_id):
                        record_skipped += 1
                        continue
                    target = await self._target(table, ws, row)
                    if not target[2]:
                        raise ValueError("Missing projection key")
                    record_events.append((target, (event_id, record, msg)))
                    record_seen.add(event_id)
                for target, event in record_events:
                    targets[target].append(event)
                seen.update(record_seen)
                skipped += record_skipped
                terminal.append((record, msg, last_event_id))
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
                last_event_id = invalid_id
                terminal.append((record, msg, last_event_id))
            if last_event_id:
                last_event_by_partition[record.partition] = last_event_id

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
                        last_event_by_partition[record.partition] = event_id
                else:
                    completed.extend(events)
                    counts[kind] += 1
                    for event_id, record, _msg in events:
                        last_event_by_partition[record.partition] = event_id
                break

        completed_by_partition: defaultdict[int, int] = defaultdict(int)
        async with self._session_factory() as session, session.begin():
            for event_id, record, msg in sorted(
                completed, key=lambda item: (item[1].partition, item[1].offset)
            ):
                await session.execute(
                    text(
                        """
                        INSERT INTO cdc_consumed_events
                        (consumer_group,event_id,table_name,event_type,binlog_file,binlog_offset,gtid)
                        VALUES (:g,:id,:tbl,:op,:file,:pos,:gtid)
                        ON DUPLICATE KEY UPDATE event_id=event_id
                        """
                    ),
                    dict(
                        g=self._consumer_group,
                        id=event_id,
                        tbl=msg["table"],
                        op=msg["type"],
                        file=msg.get("logfileName"),
                        pos=msg.get("logfileOffset"),
                        gtid=msg.get("gtid"),
                    ),
                )
                completed_by_partition[record.partition] += 1
            # Every record in the batch has reached a terminal disposition:
            # projected (consumed marker), already consumed, ignored or durably
            # dead-lettered. Persist per-partition checkpoints before returning
            # so the caller may commit the contiguous Kafka offsets.
            by_partition: dict[int, tuple[Any, dict[str, Any] | None]] = {}
            for record, msg, _event_id in terminal:
                current = by_partition.get(record.partition)
                if current is None or record.offset > current[0].offset:
                    by_partition[record.partition] = (record, msg)
            for partition_id, (record, msg) in by_partition.items():
                await self._upsert_checkpoint(
                    session=session,
                    topic=record.topic,
                    partition_id=partition_id,
                    kafka_offset=record.offset,
                    binlog_file=msg.get("logfileName") if msg else None,
                    binlog_offset=msg.get("logfileOffset") if msg else None,
                    gtid=msg.get("gtid") if msg else None,
                    last_event_id=last_event_by_partition.get(partition_id),
                    processed_delta=completed_by_partition.get(partition_id, 0),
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
            return bool(await session.scalar(text(
                "SELECT 1 FROM cdc_consumed_events WHERE consumer_group=:g AND event_id=:id"
            ), {"g":self._consumer_group,"id":event_id}))

    async def _target(self, table, ws, row):
        if table in {"jobs", "job_versions"}:
            return "job", ws, row["job_id"]
        if table == "job_version_skills":
            return "job", ws, await self._resolve_job_id_by_version(ws,row["job_version_id"])
        if table == "skills":
            return "skill", ws, row["skill_id"]
        if table == "entity_evidences":
            # A late DELETE may refer to a now-recreated evidence.
            async with self._session_factory() as session:
                version = await session.scalar(text(
                    "SELECT version_id FROM entity_evidences WHERE workspace_id=:ws AND evidence_id=:id"
                ), {"ws":ws,"id":row["evidence_id"]})
            if not version:
                return "delete", ws, row["evidence_id"]
            return "document", ws, await self._resolve_document_id_by_version(ws,version)
        return "document", ws, row["document_id"]

    async def _project(self, kind, ws, key):
        if kind == "job":
            await self._catalog_projector.project_job(workspace_id=ws, job_id=key)
        elif kind == "skill":
            await self._catalog_projector.project_skills(workspace_id=ws, skill_ids=(key,))
        elif kind == "delete":
            await self._projector.delete_evidence(workspace_id=ws, evidence_ids=[key])
        else:
            report = await self._projector.project_document(workspace_id=ws,document_id=key)
            if report.failed:
                raise EvidenceProjectionFailed("; ".join(report.errors))

    async def _dead_letter(self, record, event_id, msg, ws, key, error, producer):
        raw = record.value
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="replace")
        await self._send_to_dlq(dlq_producer=producer,source_topic=record.topic,
            key=key,raw_payload=raw,table_name=msg.get("table","unknown"),
            event_type=msg.get("type","PARSE_ERROR"),workspace_id=ws,aggregate_id=key,
            event_id=event_id,binlog_file=msg.get("logfileName"),binlog_offset=msg.get("logfileOffset"),
            error=error)

    async def _upsert_checkpoint(
        self, session,
        *,
        topic: str,
        partition_id: int,
        kafka_offset: int,
        binlog_file: str | None,
        binlog_offset: int | None,
        gtid: str | None,
        last_event_id: str,
        processed_delta: int,
    ) -> None:
        await session.execute(
            text(
                """
                INSERT INTO cdc_consumer_checkpoints (
                    consumer_group, topic, partition_id, kafka_offset,
                    binlog_file, binlog_offset, gtid, last_event_id,
                    processed_events, updated_at
                ) VALUES (
                    :group_id, :topic, :partition_id, :kafka_offset,
                    :binlog_file, :binlog_offset, :gtid, :last_event_id,
                    :delta, NOW(6)
                )
                ON DUPLICATE KEY UPDATE
                    kafka_offset = GREATEST(kafka_offset, VALUES(kafka_offset)),
                    binlog_file = COALESCE(VALUES(binlog_file), binlog_file),
                    binlog_offset = COALESCE(VALUES(binlog_offset), binlog_offset),
                    gtid = COALESCE(VALUES(gtid), gtid),
                    last_event_id = COALESCE(VALUES(last_event_id), last_event_id),
                    processed_events = processed_events + VALUES(processed_events),
                    updated_at = NOW(6)
                """
            ),
            {
                "group_id": self._consumer_group,
                "topic": topic,
                "partition_id": partition_id,
                "kafka_offset": kafka_offset,
                "binlog_file": binlog_file,
                "binlog_offset": binlog_offset,
                "gtid": gtid,
                "last_event_id": last_event_id,
                "delta": processed_delta,
            },
        )

    async def _send_to_dlq(
        self,
        *,
        dlq_producer: AIOKafkaProducer | None,
        source_topic: str,
        key: str | None,
        raw_payload: str,
        table_name: str,
        event_type: str,
        workspace_id: str,
        aggregate_id: str,
        event_id: str,
        binlog_file: str | None,
        binlog_offset: int | None,
        error: Exception,
    ) -> None:
        identity = f"{self._consumer_group}:{event_id}"
        dlq_id = "qdlq_" + sha256(identity.encode()).hexdigest()[:48]
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            await session.execute(
                text(
                    """
                    INSERT INTO cdc_dlq_events (
                        dlq_id, event_id, source_topic, dlq_topic, table_name, event_type,
                        workspace_id, aggregate_id, binlog_file, binlog_offset,
                        payload, error_message, status, replay_count, created_at
                    ) VALUES (
                        :dlq_id, :event_id, :source_topic, :dlq_topic, :table_name, :event_type,
                        :workspace_id, :aggregate_id, :binlog_file, :binlog_offset,
                        CAST(:payload AS JSON), :error_message, 'pending_replay', 0, NOW(6)
                    ) ON DUPLICATE KEY UPDATE status='pending_replay', error_message=VALUES(error_message)
                    """
                ),
                {
                    "dlq_id": dlq_id,
                    "event_id": event_id[:160],
                    "source_topic": source_topic,
                    "dlq_topic": self._dlq_topic,
                    "table_name": table_name[:64],
                    "event_type": event_type[:32],
                    "workspace_id": workspace_id,
                    "aggregate_id": aggregate_id[:128],
                    "binlog_file": binlog_file,
                    "binlog_offset": binlog_offset,
                    "payload": raw_payload if _is_valid_json(raw_payload) else json.dumps({"raw": raw_payload}),
                    "error_message": f"{type(error).__name__}: {error}"[:2000],
                },
            )
            await session.commit()
        if dlq_producer is not None:
            try:
                await dlq_producer.send_and_wait(self._dlq_topic, key=key.encode() if key else None, value=raw_payload.encode())
            except Exception:
                logger.exception("Kafka DLQ unavailable, replay from MySQL {}", dlq_id)
        logger.error(
            "Qdrant Kafka indexer routed record to DLQ: dlq_id={} table={} aggregate={} error={}",
            dlq_id,
            table_name,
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


def _derive_canal_event_id(
    msg: Mapping[str, Any], row_index: int, row: Mapping[str, Any], record: Any
) -> str:
    db = str(msg.get("database") or "artifex")
    table = str(msg.get("table") or "unknown")
    op = str(msg.get("type") or "UNKNOWN").upper()
    pk = _extract_pk(msg.get("pkNames"), row)
    logfile = msg.get("logfileName")
    offset = msg.get("logfileOffset")
    if logfile and offset is not None:
        coord = f"{logfile}:{offset}"
    elif msg.get("id") is not None:
        # Canal Adapter Kafka plugin emits a deterministic FlatMessage id; use
        # it so an adapter batch replay is deduplicated even when Kafka assigns
        # a new record offset. Older FlatMessages without binlog coordinates
        # keep falling back to the Kafka record coordinate.
        coord = f"id={msg.get('id')}:es={msg.get('es')}"
    elif msg.get("gtid"):
        coord = f"gtid:{msg.get('gtid')}"
    else:
        coord = f"{record.topic}:{record.partition}:{record.offset}"
    raw = f"{db}|{row['workspace_id']}|{table}|{op}|{coord}|{pk}|{row_index}"
    if len(raw) <= 140:
        return f"qcdc:{raw}"
    digest = sha256(raw.encode("utf-8")).hexdigest()[:32]
    return f"qcdc:{table}:{digest}"


def _extract_pk(pk_names: Any, row: Mapping[str, Any]) -> str:
    if isinstance(pk_names, list) and pk_names:
        parts = [str(row[k]) for k in pk_names if k in row and row[k] is not None]
        if parts:
            return ":".join(parts)
    for key in (
        "job_id",
        "job_version_id",
        "job_version_skill_id",
        "skill_id",
        "document_id",
        "version_id",
        "evidence_id",
    ):
        val = row.get(key)
        if val is not None and str(val).strip():
            return str(val)
    return "row"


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
