"""Real MySQL 8.4 -> Canal Server (TCP) -> Canal Adapter (Kafka plugin) -> Kafka.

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

TOPIC = os.environ.get("ARTIFEX_TEST_CANAL_TOPIC", "artifex.canal.binlog")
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


def test_real_mysql_canal_adapter_kafka_insert_update_delete_and_no_loopback() -> None:
    suffix = uuid4().hex[:10]
    job_id = f"job_canal_it_{suffix}"
    lock_key = f"canal_it_lock_{suffix}"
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
                cursor.execute("DELETE FROM jobs WHERE job_id=%s", (job_id,))
                cursor.execute("DELETE FROM import_tasks WHERE task_id=%s", (lock_key,))
                cursor.execute(
                    "INSERT INTO jobs (job_id, workspace_id, job_number, "
                    "normalized_name, field, level) VALUES (%s,%s,%s,%s,%s,%s)",
                    (
                        job_id,
                        f"ws_canal_{suffix}",
                        f"JOB-CANAL-{suffix}",
                        "canal probe",
                        "backend_engineering",
                        "intermediate",
                    ),
                )
                cursor.execute(
                    "UPDATE jobs SET normalized_name=%s WHERE job_id=%s",
                    ("canal probe updated", job_id),
                )
                cursor.execute("DELETE FROM jobs WHERE job_id=%s", (job_id,))
                # Writes to consumer-owned / non-subscribed tables must never
                # feed back into the Canal -> Kafka pipeline.
                cursor.execute(
                    "INSERT INTO mysql_advisory_locks (lock_key) VALUES (%s) "
                    "ON DUPLICATE KEY UPDATE lock_key=VALUES(lock_key)",
                    (lock_key,),
                )
                cursor.execute(
                    "INSERT INTO cdc_consumed_events "
                    "(consumer_group,event_id,table_name,event_type) "
                    "VALUES (%s,%s,'jobs','INSERT') "
                    "ON DUPLICATE KEY UPDATE event_id=VALUES(event_id)",
                    (consumer_group, f"it_{suffix}"),
                )

            expected_types = ["INSERT", "UPDATE", "DELETE"]
            seen: list[dict] = []
            loopback: list[dict] = []
            deadline = asyncio.get_running_loop().time() + 20
            while asyncio.get_running_loop().time() < deadline:
                batches = await consumer.getmany(timeout_ms=500)
                for records in batches.values():
                    for record in records:
                        msg = json.loads(record.value)
                        table = msg.get("table")
                        rows = msg.get("data") or []
                        if table in {"mysql_advisory_locks", "cdc_consumed_events"}:
                            loopback.append(msg)
                            continue
                        if table != "jobs":
                            continue
                        if rows and any(
                            row.get("job_id") == job_id for row in rows
                        ):
                            seen.append(
                                {
                                    "key": record.key.decode()
                                    if isinstance(record.key, bytes)
                                    else record.key,
                                    "partition": record.partition,
                                    "topic": record.topic,
                                    "msg": msg,
                                }
                            )
                if len(seen) >= 3:
                    break
            # Give the adapter extra time to emit any unwanted loopback event.
            if len(seen) >= 3:
                for _ in range(4):
                    batches = await consumer.getmany(timeout_ms=500)
                    for records in batches.values():
                        for record in records:
                            msg = json.loads(record.value)
                            table = msg.get("table")
                            rows = msg.get("data") or []
                            if table in {"mysql_advisory_locks", "cdc_consumed_events"}:
                                loopback.append(msg)
                            elif table == "jobs" and any(
                                row.get("job_id") == job_id for row in rows
                            ) and len(seen) < 4:
                                seen.append(
                                    {
                                        "key": record.key.decode()
                                        if isinstance(record.key, bytes)
                                        else record.key,
                                        "partition": record.partition,
                                        "topic": record.topic,
                                        "msg": msg,
                                    }
                                )

            assert loopback == []
            assert [item["msg"]["type"] for item in seen] == expected_types
            assert all(item["topic"] == TOPIC for item in seen)
            assert all(item["key"] == job_id for item in seen)
            assert len({item["partition"] for item in seen}) == 1
            for item in seen:
                msg = item["msg"]
                assert msg["database"] == os.environ.get(
                    "ARTIFEX_TEST_CANAL_DB", "artifex"
                )
                assert msg["table"] == "jobs"
                assert msg["pkNames"] == ["job_id"]
                assert msg["isDdl"] is False
                assert isinstance(msg["id"], int)
                assert msg["es"] is not None
                assert isinstance(msg["data"], list) and msg["data"]
            updated = seen[1]["msg"]["data"][0]
            assert updated["normalized_name"] == "canal probe updated"
            assert updated["job_id"] == job_id
        finally:
            await consumer.stop()
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM jobs WHERE job_id=%s", (job_id,))
                cursor.execute(
                    "DELETE FROM mysql_advisory_locks WHERE lock_key=%s",
                    (lock_key,),
                )
                cursor.execute(
                    "DELETE FROM cdc_consumed_events WHERE consumer_group=%s",
                    (consumer_group,),
                )
            connection.close()

    asyncio.run(exercise())
