"""Run against a disposable MySQL 8.4 database with the current schema."""
import asyncio
import json
import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from artifex.core.settings import Settings
from artifex.models import Base
from artifex.rag.evidence_projection_worker import EvidenceProjectionWorker
from artifex.storage.postgres.database import create_mysql_engine, create_postgres_session_factory


pytestmark = pytest.mark.skipif(
    not os.environ.get("ARTIFEX_TEST_MYSQL_PORT"),
    reason="requires isolated MySQL 8.4 (ARTIFEX_TEST_MYSQL_PORT)",
)

def database():
    settings = Settings(_env_file=None, mysql_host="127.0.0.1",
                        mysql_port=int(os.environ["ARTIFEX_TEST_MYSQL_PORT"]),
                        mysql_user="root", mysql_password="", mysql_db="artifex_async_test")
    engine = create_mysql_engine(settings)
    return engine, create_postgres_session_factory(engine)


def test_worker_schema():
    async def exercise():
        engine, _ = database()
        try:
            async with engine.connect() as conn:
                tables = set((await conn.execute(text("SHOW TABLES"))).scalars())
                assert {"outbox_events", "outbox_dlq_events"}.isdisjoint(tables | set(Base.metadata.tables))
                assert {"agent_runs", "agent_run_leases", "resumes", "resume_file_deletions",
                        "extraction_revisions", "cleaned_job_postings"} <= tables
        finally:
            await engine.dispose()
    asyncio.run(exercise())


@pytest.mark.parametrize("written", [False, True])
def test_replay_after_process_crash(written):
    async def exercise():
        engine, factory = database()
        points = {}
        crash = True
        async def project_job(workspace_id, job_id):
            if written or not crash:
                points[workspace_id, job_id] = "current"
            if crash:
                raise asyncio.CancelledError
        group = "test-" + uuid4().hex
        settings = Settings(_env_file=None, kafka_qdrant_consumer_group=group)
        def worker():
            return EvidenceProjectionWorker(factory, None, settings, catalog_projector=SimpleNamespace(project_job=project_job))
        records = [SimpleNamespace(topic="test", partition=0, offset=i, value=json.dumps({
            "table":"jobs","type":"UPDATE","id":i, "data":[{"workspace_id":"tenant", "job_id":"job"}]
        })) for i in range(2)]
        try:
            with pytest.raises(asyncio.CancelledError):
                await worker().process_kafka_records(records)
            crash = False
            assert (await worker().process_kafka_records(records)).jobs_projected == 1
            assert (await worker().process_kafka_records(records)).skipped_duplicates == 2
            assert points == {("tenant","job"):"current"}
        finally:
            await engine.dispose()
    asyncio.run(exercise())
