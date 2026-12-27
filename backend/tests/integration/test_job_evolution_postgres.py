"""岗位演化在隔离 PostgreSQL schema 中的归因、幂等与并发闭环。"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
import os
from typing import AsyncIterator
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from artifex.core.settings import Settings
from artifex.models import Base
from artifex.models.base import (
    DEFAULT_ORGANIZATION_ID,
    DEFAULT_WORKSPACE_ID,
)
from artifex.models.data_source import DataSource
from artifex.models.extraction import Evidence, ExtractionRun
from artifex.models.identity import Organization, Workspace
from artifex.models.import_task import CleanedJobPosting
from artifex.models.job import (
    Job,
    JobSkillEvidence,
    JobVersion,
    JobVersionSkill,
    JobVersionSource,
)
from artifex.models.occupation_field import OccupationField
from artifex.models.raw_job_posting import RawJobPosting
from artifex.models.skill import Skill
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.evolution import JobEvolutionRepository


_RUN_POSTGRES_INTEGRATION = "ARTIFEX_RUN_POSTGRES_INTEGRATION"
BASELINE_START = date(2025, 1, 1)
BASELINE_END = date(2025, 1, 30)
CURRENT_START = date(2025, 6, 1)
CURRENT_END = date(2025, 6, 30)


def _postgres_test_settings() -> Settings:
    if os.environ.get(_RUN_POSTGRES_INTEGRATION) != "1":
        pytest.skip(f"set {_RUN_POSTGRES_INTEGRATION}=1 with an isolated test database")
    settings = Settings()
    if settings.environment.casefold() in {"prod", "production"}:
        pytest.fail("Integration test refuses production")
    database = (
        settings.mysql_db
        if settings.db_dialect == "mysql"
        else settings.postgres_db
    )
    if "test" not in database.casefold():
        pytest.fail("Integration test requires the isolated database name to contain 'test'")
    return settings


async def _set_search_path(target: AsyncSession | AsyncConnection, schema: str) -> None:
    if not schema:
        return
    dialect = getattr(getattr(target, "dialect", None), "name", None)
    if dialect is None:
        dialect = target.get_bind().dialect.name
    if dialect == "mysql":
        return
    await target.execute(text(f"SET search_path TO {schema}"))


_MYSQL_TEST_TABLES = (
    Organization.__table__,
    Workspace.__table__,
    OccupationField.__table__,
    DataSource.__table__,
    Job.__table__,
    JobVersion.__table__,
    JobVersionSource.__table__,
    Skill.__table__,
    RawJobPosting.__table__,
    CleanedJobPosting.__table__,
    ExtractionRun.__table__,
    Evidence.__table__,
    JobVersionSkill.__table__,
    JobSkillEvidence.__table__,
)


async def _reset_mysql_tables(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        for table in _MYSQL_TEST_TABLES:
            await connection.execute(text(f"TRUNCATE TABLE `{table.name}`"))
        await connection.execute(text("SET FOREIGN_KEY_CHECKS=1"))


@asynccontextmanager
async def _isolated_postgres() -> AsyncIterator[tuple[AsyncEngine, str]]:
    engine = create_postgres_engine(_postgres_test_settings())
    if engine.dialect.name == "mysql":
        await _reset_mysql_tables(engine)
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    Organization.__table__.insert().values(
                        organization_id=DEFAULT_ORGANIZATION_ID,
                        name="ARTIFEX Test",
                        slug="default",
                    )
                )
                await connection.execute(
                    Workspace.__table__.insert().values(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        organization_id=DEFAULT_ORGANIZATION_ID,
                        name="Default Workspace",
                        slug="default",
                    )
                )
                await connection.execute(
                    OccupationField.__table__.insert().values(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        code="artificial_intelligence",
                        display_name="人工智能",
                        status="published",
                    )
                )
                await connection.execute(
                    DataSource.__table__.insert().values(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        source_id="src_evolution_test",
                        name="Evolution Test",
                        source_type="public_dataset",
                        trust_level="high",
                        status="active",
                    )
                )
            yield engine, ""
        finally:
            await _reset_mysql_tables(engine)
            await engine.dispose()
        return
    schema_name = f"artifex_evolution_test_{uuid4().hex}"
    quoted_schema = engine.dialect.identifier_preparer.quote(schema_name)
    try:
        async with engine.begin() as connection:
            await connection.execute(text(f"CREATE SCHEMA {quoted_schema}"))
            await connection.execute(text(f"SET LOCAL search_path TO {quoted_schema}"))
            await connection.run_sync(Base.metadata.create_all)
            await connection.execute(
                Organization.__table__.insert().values(
                    organization_id=DEFAULT_ORGANIZATION_ID,
                    name="ARTIFEX Test",
                    slug="default",
                )
            )
            await connection.execute(
                Workspace.__table__.insert().values(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    organization_id=DEFAULT_ORGANIZATION_ID,
                    name="Default Workspace",
                    slug="default",
                )
            )
            await connection.execute(
                OccupationField.__table__.insert().values(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    code="artificial_intelligence",
                    display_name="人工智能",
                    status="published",
                )
            )
            await connection.execute(
                DataSource.__table__.insert().values(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    source_id="src_evolution_test",
                    name="Evolution Test",
                    source_type="public_dataset",
                    trust_level="high",
                    status="active",
                )
            )
        yield engine, quoted_schema
    finally:
        async with engine.begin() as connection:
            await connection.execute(
                text(f"DROP SCHEMA IF EXISTS {quoted_schema} CASCADE")
            )
        await engine.dispose()


async def _seed_timeline(engine: AsyncEngine, schema: str) -> None:
    factory = create_postgres_session_factory(
        engine,
        workspace_id=DEFAULT_WORKSPACE_ID,
    )
    async with factory() as session:
        await _set_search_path(session, schema)
        session.add(
            Job(
                job_id="job_evolution_test",
                job_number="J-EVOLUTION-TEST",
                identity_type="concept",
                normalized_name="演化测试工程师",
                field="artificial_intelligence",
                level="senior",
                status="published",
                current_version=60,
                published_version=60,
            )
        )
        for skill_id, name in (
            ("skill_anchor", "工程实践"),
            ("skill_base", "Java"),
            ("skill_new", "大模型应用"),
            ("skill_python", "Python"),
            ("skill_python_programming", "Python编程"),
        ):
            session.add(
                Skill(
                    skill_id=skill_id,
                    name=name,
                    normalized_name=name.casefold(),
                    category="software_development",
                    status="published",
                )
            )
        await session.flush()

        evidence_links: list[tuple[str, str]] = []
        for sequence in range(60):
            is_current = sequence >= 30
            window_index = sequence - 30 if is_current else sequence
            published_at = datetime.combine(
                (CURRENT_START if is_current else BASELINE_START)
                + timedelta(days=window_index),
                datetime.min.time(),
                tzinfo=UTC,
            )
            raw_id = f"raw_evolution_{sequence:02d}"
            cleaned_id = f"clean_evolution_{sequence:02d}"
            version_id = f"jobv_evolution_{sequence + 1:02d}"
            content_hash = sha256(raw_id.encode()).hexdigest()
            session.add(
                RawJobPosting(
                    raw_posting_id=raw_id,
                    source_id="src_evolution_test",
                    external_id=f"external-{sequence}",
                    title="演化测试工程师",
                    raw_text=f"JD {sequence}",
                    content_hash=content_hash,
                    published_at=published_at,
                    collected_at=published_at + timedelta(hours=1),
                    processing_status="completed",
                )
            )
            session.add(
                JobVersion(
                    job_version_id=version_id,
                    job_id="job_evolution_test",
                    version=sequence + 1,
                    job_name="演化测试工程师",
                    definition="验证岗位演化闭环",
                    confidence=0.99,
                    review_status="published",
                    published_at=published_at,
                )
            )
            await session.flush()
            session.add(
                CleanedJobPosting(
                    cleaned_posting_id=cleaned_id,
                    raw_posting_id=raw_id,
                    content_hash=content_hash,
                    canonical_raw_posting_id=None,
                    dedup_status="canonical",
                    cleaning_result={},
                )
            )
            session.add(
                JobVersionSource(
                    job_version_id=version_id,
                    raw_posting_id=raw_id,
                    contribution_weight=1,
                )
            )
            await session.flush()
            extraction_id = f"extract_evolution_{sequence:02d}"
            session.add(
                ExtractionRun(
                    extraction_id=extraction_id,
                    raw_posting_id=raw_id,
                    cleaned_posting_id=cleaned_id,
                    job_version_id=version_id,
                    model_name="model-stable",
                    prompt_version="prompt-1",
                    schema_version="schema-1",
                    extraction_fingerprint=sha256(extraction_id.encode()).hexdigest(),
                    normalizer_version="normalizer-1",
                    status="succeeded",
                    finished_at=published_at + timedelta(hours=2),
                )
            )
            await session.flush()

            skill_ids = ["skill_anchor"]
            skill_ids.append(
                "skill_python" if is_current else "skill_python_programming"
            )
            if window_index < 15:
                skill_ids.append("skill_base")
            if is_current and window_index < 20:
                skill_ids.append("skill_new")
            for skill_id in skill_ids:
                relation_id = f"jobvs_evolution_{sequence:02d}_{skill_id}"
                evidence_id = f"ev_evolution_{sequence:02d}_{skill_id}"
                session.add(
                    JobVersionSkill(
                        job_version_skill_id=relation_id,
                        job_version_id=version_id,
                        skill_id=skill_id,
                        requirement_type="required",
                        weight=0.8,
                        confidence=0.99,
                    )
                )
                session.add(
                    Evidence(
                        evidence_id=evidence_id,
                        extraction_id=extraction_id,
                        raw_posting_id=raw_id,
                        cleaned_posting_id=cleaned_id,
                        segment_id=f"seg-{skill_id}",
                        text_span=skill_id,
                        source_text=skill_id,
                        source_order=0,
                        confidence=0.99,
                        extractor_version="extractor-1",
                    )
                )
                evidence_links.append((relation_id, evidence_id))
            await session.flush()

        session.add_all(
            JobSkillEvidence(
                job_version_skill_id=relation_id,
                evidence_id=evidence_id,
            )
            for relation_id, evidence_id in evidence_links
        )
        await session.commit()


def test_postgres_legacy_approval_cannot_mutate_job_version() -> None:
    async def _run() -> None:
        async with _isolated_postgres() as (engine, schema):
            await _seed_timeline(engine, schema)
            factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )

            async with factory() as session:
                await _set_search_path(session, schema)
                with pytest.raises(
                    RuntimeError,
                    match="legacy evolution approval is disabled",
                ):
                    await JobEvolutionRepository(session).approve(
                        job_id="job_evolution_test",
                        evolution_id="evol_legacy",
                        reviewer="integration-reviewer",
                        approved_change_ids=["change_legacy"],
                        rejected_change_ids=[],
                        review_note="must not mutate JobVersion",
                    )
                await session.rollback()

            async with factory() as session:
                await _set_search_path(session, schema)
                job = await session.scalar(
                    select(Job).where(Job.job_id == "job_evolution_test")
                )
                version_61_count = await session.scalar(
                    select(func.count())
                    .select_from(JobVersion)
                    .where(
                        JobVersion.job_id == "job_evolution_test",
                        JobVersion.version == 61,
                    )
                )
                job_version_count = await session.scalar(
                    select(func.count())
                    .select_from(JobVersion)
                    .where(JobVersion.job_id == "job_evolution_test")
                )

            assert job is not None
            assert job.current_version == 60
            assert job.published_version == 60
            assert version_61_count == 0
            assert job_version_count == 60

    asyncio.run(_run())
