"""跨轮次开放世界主题发现的真实 PostgreSQL 持久化闭环。"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
import os
from typing import AsyncIterator
from uuid import uuid4

from pydantic import SecretStr
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from artifex.core.settings import LLMProfileSettings, Settings
from artifex.evolution.ecosystem_discovery import discover_topics
from artifex.evolution.ecosystem_scan import run_ecosystem_scan
from artifex.evolution.ecosystem_schema import EcosystemEvidence, SourceCollectionResult
from artifex.evolution.ecosystem_topic_modeler import EcosystemTopicModeler
from artifex.models import Base
from artifex.models.ecosystem_trend import (
    EcosystemTrendNoveltyCandidate,
    EcosystemTrendTopic,
    EcosystemTrendTopicAlias,
    EcosystemTrendTopicEvidence,
    EcosystemTrendTopicSnapshot,
)
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.ecosystem_trends import EcosystemTrendRepository
from tests.fakes import FakeStructuredLLMRuntime


NOW = datetime(2026, 8, 25, 8, tzinfo=UTC)
_RUN_POSTGRES_INTEGRATION = "ARTIFEX_RUN_POSTGRES_INTEGRATION"


def _postgres_test_settings() -> Settings:
    if os.environ.get(_RUN_POSTGRES_INTEGRATION) != "1":
        pytest.skip(
            f"set {_RUN_POSTGRES_INTEGRATION}=1 with an isolated local test database"
        )
    settings = Settings()
    if settings.environment.casefold() in {"prod", "production"}:
        pytest.fail("ecosystem integration test refuses production")
    host = settings.mysql_host if settings.db_dialect == "mysql" else settings.postgres_host
    database = settings.mysql_db if settings.db_dialect == "mysql" else settings.postgres_db
    if "test" not in database.casefold():
        pytest.fail("ecosystem integration test requires the database name to contain 'test'")
    if host not in {"", "localhost", "127.0.0.1", "::1"}:
        pytest.fail("ecosystem integration test refuses a non-local database host")
    return settings


async def _reset_mysql_ecosystem_tables(engine: AsyncEngine) -> None:
    tables = [
        table.name
        for table in Base.metadata.sorted_tables
        if table.name.startswith("ecosystem_")
    ]
    async with engine.begin() as connection:
        await connection.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        for table in tables:
            await connection.execute(text(f"TRUNCATE TABLE `{table}`"))
        await connection.execute(text("SET FOREIGN_KEY_CHECKS=1"))


@asynccontextmanager
async def _isolated_postgres() -> AsyncIterator[tuple[AsyncEngine, str]]:
    engine = create_postgres_engine(_postgres_test_settings())
    if engine.dialect.name == "mysql":
        await _reset_mysql_ecosystem_tables(engine)
        try:
            yield engine, ""
        finally:
            await _reset_mysql_ecosystem_tables(engine)
            await engine.dispose()
        return
    schema = f"ecosystem_open_world_test_{uuid4().hex}"
    quoted_schema = engine.dialect.identifier_preparer.quote(schema)
    try:
        async with engine.begin() as connection:
            await connection.execute(text(f"CREATE SCHEMA {quoted_schema}"))
            await connection.execute(text(f"SET LOCAL search_path TO {quoted_schema}"))
            await connection.run_sync(
                lambda sync_connection: Base.metadata.create_all(
                    sync_connection,
                    tables=[
                        table
                        for name, table in Base.metadata.tables.items()
                        if name.startswith("ecosystem_")
                    ],
                )
            )
        yield engine, quoted_schema
    finally:
        async with engine.begin() as connection:
            await connection.execute(
                text(f"DROP SCHEMA IF EXISTS {quoted_schema} CASCADE")
            )
        await engine.dispose()


@dataclass(frozen=True, slots=True)
class _EvidenceAdapter:
    source_type: str
    evidence: tuple[EcosystemEvidence, ...]

    async def collect(self, fetcher, *, now: datetime, max_items: int):
        del fetcher, now
        return SourceCollectionResult(
            source_type=self.source_type,  # type: ignore[arg-type]
            status="succeeded",
            evidence=self.evidence[:max_items],
        )


class _NeverFetched:
    async def get(self, *_args, **_kwargs):
        raise AssertionError("deterministic adapters do not perform network requests")


class _FixedEmbeddingProvider:
    model = "isolated-embedding/3d"

    def __init__(self) -> None:
        self.batches: list[list[str]] = []

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.batches.append(list(texts))
        return [[1.0, 0.0, 0.0] for _ in texts]


def _profile() -> LLMProfileSettings:
    return LLMProfileSettings(
        base_url="https://llm.example.test/v1",
        api_key=SecretStr("unit-test"),
        model="ecosystem-postgres-test",
        timeout_seconds=30,
        max_retries=1,
        temperature=0,
    )


def _evidence(
    item_id: str,
    *,
    source_type: str,
    source_role: str,
    observed_at: datetime,
) -> EcosystemEvidence:
    return EcosystemEvidence(
        source_type=source_type,  # type: ignore[arg-type]
        source_role=source_role,  # type: ignore[arg-type]
        source_item_id=item_id,
        url=f"https://example.test/{item_id}",
        title="NovaGlide specialized architecture for novel engineering",
        raw_text="NovaGlide specialized architecture for novel engineering",
        published_at=observed_at,
        collected_at=observed_at,
        time_window="weekly",
        rank=1,
        canonical_entity="independent/novaglide",
        entity_type="project",
    )


def test_unknown_evidence_is_promoted_across_real_postgres_scan_transactions() -> None:
    async def run() -> None:
        async with _isolated_postgres() as (engine, schema):
            raw_factory = create_postgres_session_factory(engine)

            @asynccontextmanager
            async def session_factory() -> AsyncIterator[AsyncSession]:
                async with raw_factory() as session:
                    if schema and session.get_bind().dialect.name != "mysql":
                        await session.execute(text(f"SET search_path TO {schema}"))
                    yield session

            original = _evidence(
                "novaglide-project",
                source_type="github",
                source_role="project_discovery",
                observed_at=NOW,
            )
            corroboration = _evidence(
                "novaglide-practice",
                source_type="devto",
                source_role="practitioner_adoption",
                observed_at=NOW + timedelta(days=1),
            )
            first = await run_ecosystem_scan(
                fetcher=_NeverFetched(),  # type: ignore[arg-type]
                session_factory=session_factory,  # type: ignore[arg-type]
                adapters=(
                    _EvidenceAdapter("github", (original,)),  # type: ignore[arg-type]
                ),
                now=NOW,
                scan_run_id="ecoscan_open_world_first",
            )
            assert first.evidence_count == 1
            assert first.matched_evidence_count == 0
            assert first.novel_evidence_count == 1
            assert first.topic_count == 0

            async with session_factory() as session:
                pending = await EcosystemTrendRepository(
                    session
                ).load_pending_novelty_evidence(now=NOW + timedelta(days=1))
                assert [item.evidence_id for item in pending] == [original.evidence_id]

            synthetic = discover_topics(
                (original, corroboration),
                now=NOW + timedelta(days=1),
                semantic_vectors={
                    original.evidence_id: (1.0, 0.0, 0.0),
                    corroboration.evidence_id: (1.0, 0.0, 0.0),
                },
                embedding_model="isolated-embedding/3d",
            )
            proposed = next(
                item
                for item in synthetic.definitions
                if item.created_by == "evidence_discovery"
            )
            runtime = FakeStructuredLLMRuntime(
                {
                    "decisions": [
                        {
                            "candidate_id": proposed.topic_id,
                            "decision": "KEEP",
                            "canonical_name": "NovaGlide",
                            "display_name": "NovaGlide",
                            "description": "Evidence-grounded NovaGlide engineering topic",
                            "topic_type": "entity",
                            "parent_topic_id": None,
                            "aliases": ["novaglide"],
                            "ecosystems": [],
                            "categories": [],
                            "concepts": [],
                            "use_cases": [],
                            "evidence_ids": [
                                original.evidence_id,
                                corroboration.evidence_id,
                            ],
                            "confidence": 0.89,
                        }
                    ]
                },
                input_tokens=17,
                output_tokens=9,
            )
            provider = _FixedEmbeddingProvider()
            second = await run_ecosystem_scan(
                fetcher=_NeverFetched(),  # type: ignore[arg-type]
                session_factory=session_factory,  # type: ignore[arg-type]
                adapters=(
                    _EvidenceAdapter("devto", (corroboration,)),  # type: ignore[arg-type]
                ),
                now=NOW + timedelta(days=1),
                scan_run_id="ecoscan_open_world_second",
                embedding_provider=provider,
                topic_modeler=EcosystemTopicModeler(runtime, _profile()),
            )

            assert second.evidence_count == 1
            assert second.matched_evidence_count == 1
            assert second.novel_evidence_count == 1
            assert second.discovered_topic_count == 1
            assert second.topic_count == 1
            assert second.llm_request_count == 1
            assert second.llm_tokens == 26
            assert len(provider.batches) == 1
            assert len(provider.batches[0]) == 2

            async with session_factory() as session:
                repository = EcosystemTrendRepository(session)
                assert (
                    await repository.load_pending_novelty_evidence(
                        now=NOW + timedelta(days=2)
                    )
                    == ()
                )
                definitions = await repository.load_topic_definitions()
                definition = next(
                    item for item in definitions if item.topic_id == proposed.topic_id
                )
                assert definition.topic_name == "NovaGlide"
                assert definition.created_by == "llm_topic_modeler"
                assert definition.embedding == (1.0, 0.0, 0.0)

                topic = await session.get(EcosystemTrendTopic, proposed.topic_id)
                assert topic is not None
                assert topic.discovery_method == "llm_induction"
                aliases = (
                    await session.scalars(
                        select(EcosystemTrendTopicAlias.alias).where(
                            EcosystemTrendTopicAlias.topic_id == proposed.topic_id
                        )
                    )
                ).all()
                assert any(alias.casefold() == "novaglide" for alias in aliases)
                matching_signals, matching_total = await repository.search_signals(
                    scan_run_id="ecoscan_open_world_second",
                    lifecycle_state=second.signals[0].lifecycle_state,
                    name_query="NOVAGLIDE",
                    limit=1,
                )
                assert matching_total == 1
                assert [item.topic_id for item in matching_signals] == [
                    proposed.topic_id
                ]

                original_analysis = await repository.get_evidence_semantic(
                    original.evidence_id
                )
                corroboration_analysis = await repository.get_evidence_semantic(
                    corroboration.evidence_id
                )
                assert original_analysis is not None
                assert corroboration_analysis is not None
                assert original_analysis.resolution_state == "existing_topic"
                assert original_analysis.embedding_model == "isolated-embedding/3d"
                assert corroboration_analysis.matched_topic_ids == (proposed.topic_id,)

                history = (
                    await session.scalars(
                        select(EcosystemTrendNoveltyCandidate.status)
                        .where(
                            EcosystemTrendNoveltyCandidate.evidence_id
                            == original.evidence_id
                        )
                        .order_by(EcosystemTrendNoveltyCandidate.created_at)
                    )
                ).all()
                assert history == ["pending", "promoted"]

                snapshot = await session.scalar(
                    select(EcosystemTrendTopicSnapshot).where(
                        EcosystemTrendTopicSnapshot.scan_run_id
                        == "ecoscan_open_world_second",
                        EcosystemTrendTopicSnapshot.topic_id == proposed.topic_id,
                    )
                )
                assert snapshot is not None
                lineage = (
                    await session.scalars(
                        select(EcosystemTrendTopicEvidence.evidence_id).where(
                            EcosystemTrendTopicEvidence.topic_snapshot_id
                            == snapshot.topic_snapshot_id
                        )
                    )
                ).all()
                assert set(lineage) == {
                    original.evidence_id,
                    corroboration.evidence_id,
                }

    asyncio.run(run())


def test_model_timeout_persists_raw_evidence_and_defers_unreviewed_topic() -> None:
    async def run() -> None:
        async with _isolated_postgres() as (engine, schema):
            raw_factory = create_postgres_session_factory(engine)

            @asynccontextmanager
            async def session_factory() -> AsyncIterator[AsyncSession]:
                async with raw_factory() as session:
                    if schema and session.get_bind().dialect.name != "mysql":
                        await session.execute(text(f"SET search_path TO {schema}"))
                    yield session

            evidence = replace(
                _evidence(
                    "amberflux-release",
                    source_type="github",
                    source_role="project_discovery",
                    observed_at=NOW,
                ),
                title="AmberFlux released with a novel technical architecture",
                raw_text="OpenAI released AmberFlux with a novel technical architecture",
                canonical_entity="openai/amberflux",
            )
            runtime = FakeStructuredLLMRuntime(TimeoutError("provider timeout"))

            report = await run_ecosystem_scan(
                fetcher=_NeverFetched(),  # type: ignore[arg-type]
                session_factory=session_factory,  # type: ignore[arg-type]
                adapters=(
                    _EvidenceAdapter("github", (evidence,)),  # type: ignore[arg-type]
                ),
                now=NOW,
                scan_run_id="ecoscan_open_world_model_timeout",
                topic_modeler=EcosystemTopicModeler(runtime, _profile()),
            )

            assert report.status == "partial"
            assert report.evidence_count == 1
            assert report.novel_evidence_count == 1
            assert report.discovered_topic_count == 0
            assert report.topic_modeling_error == "TimeoutError: provider timeout"

            async with session_factory() as session:
                repository = EcosystemTrendRepository(session)
                latest = await repository.latest_scan_run()
                assert latest is not None
                assert latest.error_code == "ECOSYSTEM_TOPIC_MODELING_TIMEOUT"
                assert latest.error_message == report.topic_modeling_error
                assert await repository.get_evidence(evidence.evidence_id) is not None

                semantic = await repository.get_evidence_semantic(evidence.evidence_id)
                assert semantic is not None
                assert semantic.resolution_state == "novel_candidate"
                assert "topic_modeling_unavailable" in semantic.reason_codes

                candidate = await session.scalar(
                    select(EcosystemTrendNoveltyCandidate).where(
                        EcosystemTrendNoveltyCandidate.evidence_id
                        == evidence.evidence_id
                    )
                )
                assert candidate is not None
                assert candidate.status == "pending"
                assert candidate.proposed_topic_id is None

    asyncio.run(run())


def test_later_model_timeout_persists_previously_confirmed_topics() -> None:
    async def run() -> None:
        async with _isolated_postgres() as (engine, schema):
            raw_factory = create_postgres_session_factory(engine)

            @asynccontextmanager
            async def session_factory() -> AsyncIterator[AsyncSession]:
                async with raw_factory() as session:
                    if schema and session.get_bind().dialect.name != "mysql":
                        await session.execute(text(f"SET search_path TO {schema}"))
                    yield session

            names = (
                "amberflux",
                "bronzelight",
                "cinderwave",
                "dawnthread",
                "emberloom",
                "frostmesh",
            )
            evidence = tuple(
                replace(
                    _evidence(
                        f"{name}-release",
                        source_type="github",
                        source_role="project_discovery",
                        observed_at=NOW,
                    ),
                    title=f"{name} released with a novel technical architecture",
                    raw_text=(
                        f"OpenAI released {name} with a novel technical architecture"
                    ),
                    canonical_entity=f"openai/{name}",
                )
                for name in names
            )
            evidence_by_name = {
                item.canonical_entity.rsplit("/", 1)[-1]: item for item in evidence
            }
            synthetic = discover_topics(evidence, now=NOW)
            candidates = tuple(
                item
                for item in synthetic.definitions
                if item.created_by == "evidence_discovery"
            )
            assert len(candidates) == 6
            runtime = FakeStructuredLLMRuntime(
                responses=[
                    {
                        "decisions": [
                            {
                                "candidate_id": candidate.topic_id,
                                "decision": "KEEP",
                                "canonical_name": candidate.topic_name,
                                "display_name": candidate.topic_name,
                                "description": (
                                    "An evidence-grounded engineering topic"
                                ),
                                "topic_type": candidate.topic_type,
                                "parent_topic_id": candidate.parent_topic_id,
                                "aliases": [candidate.topic_name],
                                "ecosystems": list(candidate.ecosystems),
                                "categories": list(candidate.categories),
                                "concepts": list(candidate.concepts),
                                "use_cases": list(candidate.use_cases),
                                "evidence_ids": [
                                    evidence_by_name[
                                        candidate.topic_name
                                    ].evidence_id
                                ],
                                "confidence": 0.87,
                            }
                            for candidate in candidates[:5]
                        ]
                    },
                    TimeoutError("provider timeout"),
                ]
            )

            report = await run_ecosystem_scan(
                fetcher=_NeverFetched(),  # type: ignore[arg-type]
                session_factory=session_factory,  # type: ignore[arg-type]
                adapters=(
                    _EvidenceAdapter("github", evidence),  # type: ignore[arg-type]
                ),
                now=NOW,
                scan_run_id="ecoscan_open_world_later_model_timeout",
                topic_modeler=EcosystemTopicModeler(runtime, _profile()),
            )

            assert report.status == "partial"
            assert report.evidence_count == 6
            assert report.discovered_topic_count == 5
            assert report.llm_request_count == 1
            assert report.llm_tokens == 15
            assert report.topic_modeling_error == "TimeoutError: provider timeout"

            confirmed_ids = {item.topic_id for item in candidates[:5]}
            deferred_evidence = evidence_by_name[candidates[5].topic_name]
            async with session_factory() as session:
                repository = EcosystemTrendRepository(session)
                latest = await repository.latest_scan_run()
                assert latest is not None
                assert latest.error_code == "ECOSYSTEM_TOPIC_MODELING_TIMEOUT"
                assert latest.error_message == report.topic_modeling_error

                topics = (
                    await session.scalars(
                        select(EcosystemTrendTopic.topic_id).where(
                            EcosystemTrendTopic.topic_id.in_(confirmed_ids)
                        )
                    )
                ).all()
                assert set(topics) == confirmed_ids

                snapshots = (
                    await session.scalars(
                        select(EcosystemTrendTopicSnapshot.topic_id).where(
                            EcosystemTrendTopicSnapshot.scan_run_id
                            == "ecoscan_open_world_later_model_timeout"
                        )
                    )
                ).all()
                assert set(snapshots) == confirmed_ids

                candidate = await session.scalar(
                    select(EcosystemTrendNoveltyCandidate).where(
                        EcosystemTrendNoveltyCandidate.evidence_id
                        == deferred_evidence.evidence_id
                    )
                )
                assert candidate is not None
                assert candidate.status == "pending"
                assert candidate.proposed_topic_id is None
                assert "topic_modeling_unavailable" in candidate.reason_codes

    asyncio.run(run())
