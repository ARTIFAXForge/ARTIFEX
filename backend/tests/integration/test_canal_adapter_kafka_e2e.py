"""Real MySQL 8.4 -> Canal Server (TCP) -> Canal Adapter (Outbox Event Router) -> Kafka.

Requires a running isolated stack (see deployments/canal and
deployments/canal-adapter) and ARTIFEX_TEST_CANAL_E2E=1 plus the isolated
MySQL/Kafka environment variables used by the other integration tests.
"""

from __future__ import annotations

import asyncio
import json
import os
from uuid import uuid4

import pymysql
import pytest
from aiokafka import AIOKafkaConsumer

pytestmark = pytest.mark.skipif(
    os.environ.get("ARTIFEX_TEST_CANAL_E2E") != "1",
    reason="requires running Canal Server + Canal Adapter + Kafka stack",
)

TOPIC = os.environ.get("ARTIFEX_TEST_CANAL_TOPIC", "artifex.events.catalog")
KAFKA_BOOTSTRAP = os.environ.get("ARTIFEX_TEST_KAFKA_BOOTSTRAP", "127.0.0.1:9092")


def _mysql():
    return pymysql.connect(
        host=os.environ.get("ARTIFEX_TEST_MYSQL_HOST", "127.0.0.1"),
        port=int(os.environ["ARTIFEX_TEST_MYSQL_PORT"]),
        user=os.environ.get("ARTIFEX_TEST_MYSQL_USER", "root"),
        password=os.environ.get("ARTIFEX_TEST_MYSQL_PASSWORD", ""),
        database=os.environ.get("ARTIFEX_TEST_CANAL_DB", "artifex"),
        autocommit=True,
    )


def test_real_mysql_canal_outbox_router_emits_insert_only_and_no_loopback() -> None:
    suffix = uuid4().hex[:10]
    event_id = f"evt_canal_it_{suffix}"
    job_id = f"job_canal_it_{suffix}"
    ws_id = f"ws_canal_{suffix}"
    consumer_group = f"canal-adapter-it-{suffix}"

    async def exercise() -> None:
        connection = _mysql()
        consumer = AIOKafkaConsumer(
            TOPIC,
            bootstrap_servers=KAFKA_BOOTSTRAP,
            group_id=consumer_group,
            auto_offset_reset="earliest",
            enable_auto_commit=False,
        )
        await consumer.start()
        try:
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM outbox_events WHERE event_id=%s", (event_id,))
                cursor.execute(
                    """
                    INSERT INTO outbox_events (
                        event_id, workspace_id, topic, event_type, aggregate_type, aggregate_id,
                        payload, status, retry_count, created_at
                    ) VALUES (%s, %s, %s, 'job.created', 'job', %s, CAST(%s AS JSON), 'pending', 0, NOW(6))
                    """,
                    (
                        event_id,
                        ws_id,
                        TOPIC,
                        job_id,
                        json.dumps({"job_id": job_id, "probe": "canal_outbox_router"}),
                    ),
                )
                # Status UPDATE on outbox_events and INSERT on consumed_events must NOT re-emit
                cursor.execute(
                    "UPDATE outbox_events SET status='processed' WHERE event_id=%s",
                    (event_id,),
                )
                cursor.execute(
                    "INSERT IGNORE INTO consumed_events "
                    "(consumer_group, event_id, topic, event_type, consumed_at) "
                    "VALUES (%s, %s, %s, 'job.created', NOW(6))",
                    (consumer_group, event_id, TOPIC),
                )

            seen: list[dict] = []
            deadline = asyncio.get_running_loop().time() + 20
            while asyncio.get_running_loop().time() < deadline:
                batches = await consumer.getmany(timeout_ms=500)
                for records in batches.values():
                    for record in records:
                        msg = json.loads(record.value)
                        if msg.get("event_id") == event_id:
                            seen.append(
                                {
                                    "key": record.key.decode()
                                    if isinstance(record.key, bytes)
                                    else record.key,
                                    "topic": record.topic,
                                    "msg": msg,
                                }
                            )
                if seen:
                    break

            # Extra quiet window to verify UPDATE/consumed_events caused zero duplicate emissions
            for _ in range(4):
                batches = await consumer.getmany(timeout_ms=500)
                for records in batches.values():
                    for record in records:
                        msg = json.loads(record.value)
                        if msg.get("event_id") == event_id:
                            seen.append({"key": record.key, "topic": record.topic, "msg": msg})

            assert len(seen) == 1
            emitted = seen[0]
            assert emitted["topic"] == TOPIC
            assert emitted["key"] == job_id
            assert emitted["msg"]["workspace_id"] == ws_id
            assert emitted["msg"]["aggregate_type"] == "job"
            assert emitted["msg"]["aggregate_id"] == job_id
            assert emitted["msg"]["event_type"] == "job.created"
            assert emitted["msg"]["payload"]["job_id"] == job_id
        finally:
            await consumer.stop()
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM outbox_events WHERE event_id=%s", (event_id,))
                cursor.execute(
                    "DELETE FROM consumed_events WHERE consumer_group=%s",
                    (consumer_group,),
                )
            connection.close()

    asyncio.run(exercise())
