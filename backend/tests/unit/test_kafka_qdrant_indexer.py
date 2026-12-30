from __future__ import annotations

import asyncio
import json
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from artifex.rag.evidence_projection_worker import EvidenceProjectionWorker


pytestmark = pytest.mark.skipif(
    not os.environ.get("ARTIFEX_TEST_KAFKA_BOOTSTRAP"),
    reason="requires isolated Kafka and MySQL (ARTIFEX_TEST_KAFKA_BOOTSTRAP)",
)
MYSQL_PORT = int(os.environ.get("ARTIFEX_TEST_MYSQL_PORT", "3306"))
MYSQL_USER = os.environ.get("ARTIFEX_TEST_MYSQL_USER", "root")
MYSQL_PASSWORD = os.environ.get("ARTIFEX_TEST_MYSQL_PASSWORD", "")
MYSQL_DB = os.environ.get("ARTIFEX_TEST_MYSQL_DB", "artifex")
KAFKA_BOOTSTRAP = os.environ.get("ARTIFEX_TEST_KAFKA_BOOTSTRAP", "127.0.0.1:9092")


def _make_settings(group_id: str, topic: str) -> SimpleNamespace:
    return SimpleNamespace(
        kafka_enabled=True,
        kafka_bootstrap_servers=KAFKA_BOOTSTRAP,
        kafka_catalog_events_topic=topic,
        kafka_qdrant_consumer_group=group_id,
        kafka_dlq_topic="artifex.events.DLQ",
        kafka_qdrant_batch_size=64,
        evidence_projection_poll_interval_seconds=0.2,
        evidence_projection_max_retries=2,
        evidence_projection_retry_base_seconds=0.05,
        evidence_projection_retry_max_seconds=0.1,
    )


def test_qdrant_indexer_consumes_real_kafka_outbox_events_coalesces_and_deduplicates() -> None:
    """End-to-end test against real local Apache Kafka + MySQL 8.4:
    1. Publishes Canal Outbox Router domain events (jobs, skills, evidence.deleted) into Kafka.
    2. Consumes via EvidenceProjectionWorker (artifex-qdrant-indexer group).
    3. Verifies micro-batch coalescing (duplicate job updates -> 1 Qdrant upsert),
       strict idempotency via consumed_events, and unified DLQ routing on downstream error.
    """
    asyncio.run(_run_e2e())


async def _run_e2e() -> None:
    group_id = f"artifex-qdrant-it-{uuid4().hex[:8]}"
    topic = f"artifex.events.catalog.it.{uuid4().hex[:8]}"
    dlq_topic = "artifex.events.DLQ"

    engine = create_async_engine(
        f"mysql+aiomysql://{MYSQL_USER}:{MYSQL_PASSWORD}@127.0.0.1:{MYSQL_PORT}/{MYSQL_DB}?charset=utf8mb4"
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    evidence_projector = SimpleNamespace(
        project_document=AsyncMock(return_value=SimpleNamespace(failed=0, errors=())),
        delete_evidence=AsyncMock(return_value=1),
    )
    catalog_projector = SimpleNamespace(
        project_job=AsyncMock(return_value=True),
        project_skills=AsyncMock(return_value=1),
    )

    settings = _make_settings(group_id, topic)
    worker = EvidenceProjectionWorker(
        session_factory,
        evidence_projector,
        settings,
        catalog_projector=catalog_projector,
    )

    producer = AIOKafkaProducer(bootstrap_servers=KAFKA_BOOTSTRAP)
    await producer.start()
    try:
        messages = [
            {
                "event_id": f"evt_j1_{group_id}",
                "workspace_id": "ws_bench",
                "topic": topic,
                "event_type": "job.created",
                "aggregate_type": "job",
                "aggregate_id": "job_bench_0001",
                "payload": {"status": "published"},
            },
            {
                "event_id": f"evt_j2_{group_id}",
                "workspace_id": "ws_bench",
                "topic": topic,
                "event_type": "job.updated",
                "aggregate_type": "job",
                "aggregate_id": "job_bench_0001",
                "payload": {"status": "published"},
            },
            {
                "event_id": f"evt_s1_{group_id}",
                "workspace_id": "ws_bench",
                "topic": topic,
                "event_type": "skill.created",
                "aggregate_type": "skill",
                "aggregate_id": "skill_bench_0001",
                "payload": {},
            },
            {
                "event_id": f"evt_e1_{group_id}",
                "workspace_id": "ws_bench",
                "topic": topic,
                "event_type": "evidence.deleted",
                "aggregate_type": "evidence",
                "aggregate_id": "ev_del_01",
                "payload": {},
            },
        ]
        for msg in messages:
            await producer.send_and_wait(topic, json.dumps(msg).encode("utf-8"))

        consumer = AIOKafkaConsumer(
            topic,
            bootstrap_servers=KAFKA_BOOTSTRAP,
            group_id=group_id,
            enable_auto_commit=False,
            auto_offset_reset="earliest",
        )
        await consumer.start()
        try:
            collected = []
            for _ in range(15):
                batches = await consumer.getmany(timeout_ms=500, max_records=64)
                for recs in batches.values():
                    collected.extend(recs)
                if len(collected) >= len(messages):
                    break

            assert len(collected) == 4
            report1 = await worker.process_kafka_records(collected, dlq_producer=producer)
            assert report1.applied_events == 4
            assert report1.skipped_duplicates == 0
            assert report1.jobs_projected == 1
            assert report1.skills_projected == 1
            assert report1.evidences_deleted == 1
            assert report1.dlq_routed == 0
            catalog_projector.project_job.assert_awaited_once_with(
                workspace_id="ws_bench", job_id="job_bench_0001"
            )
            evidence_projector.delete_evidence.assert_awaited_once_with(
                workspace_id="ws_bench", evidence_ids=["ev_del_01"]
            )

            report2 = await worker.process_kafka_records(collected, dlq_producer=producer)
            assert report2.applied_events == 0
            assert report2.skipped_duplicates == 4

            catalog_projector.project_job = AsyncMock(side_effect=RuntimeError("Simulated Qdrant timeout"))
            bad_record = SimpleNamespace(
                topic=topic,
                partition=0,
                offset=99,
                value=json.dumps(
                    {
                        "event_id": f"evt_dlq_{group_id}",
                        "workspace_id": "ws_bench",
                        "topic": topic,
                        "event_type": "job.updated",
                        "aggregate_type": "job",
                        "aggregate_id": "job_dlq_test",
                        "payload": {},
                    }
                ).encode("utf-8"),
            )
            dlq_report = await worker.process_kafka_records([bad_record], dlq_producer=producer)
            assert dlq_report.dlq_routed == 1
        finally:
            await consumer.stop()
    finally:
        await producer.stop()
        async with session_factory() as session:
            await session.execute(
                text("DELETE FROM consumed_events WHERE consumer_group = :g"),
                {"g": group_id},
            )
            await session.execute(
                text("DELETE FROM outbox_dlq_events WHERE dlq_topic = :d AND aggregate_id = 'job_dlq_test'"),
                {"d": dlq_topic},
            )
            await session.commit()
        await engine.dispose()
