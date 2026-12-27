"""Real isolated Qdrant v1.21.0 BM25 + MySQL projection tests.

Requires ARTIFEX_TEST_QDRANT_URL (for example http://127.0.0.1:23874) and the
same isolated MySQL environment variables as the other async task tests.
Embedding vectors are deterministic fixed fixtures; no paid inference is used.
"""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from qdrant_client import AsyncQdrantClient
from qdrant_client.http import models as qdrant_models
from sqlalchemy import text

from artifex.core.settings import Settings
from artifex.models.job import Job, JobVersion, JobVersionSkill
from artifex.models.knowledge_store import (
    EntityEvidence,
    KnowledgeDocument,
    KnowledgeEntity,
    KnowledgeRelation,
    KnowledgeSource,
    KnowledgeVersion,
)
from artifex.models.skill import Skill
from artifex.rag.catalog_projection import CatalogProjectionBuilder
from artifex.rag.graphrag.artifex_adapter import ArtifexGraphRAGAdapter
from artifex.rag.graphrag.retriever import GraphRAGRetriever
from artifex.rag.hybrid_retrieval import HybridEvidenceRetriever
from artifex.storage.postgres.database import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.evidence_retrieval import EvidenceRetrievalRepository
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)
from artifex.storage.qdrant.catalog import (
    CatalogCorpus,
    CatalogSemanticIndex,
)
from artifex.storage.qdrant.evidence import (
    BM25_MODEL_NAME,
    SPARSE_BM25_VECTOR_NAME,
    EvidenceVectorProjectionBuilder,
    SparseBm25EvidenceRetriever,
)

pytestmark = pytest.mark.skipif(
    not os.environ.get("ARTIFEX_TEST_QDRANT_URL"),
    reason="requires isolated Qdrant v1.21.0 (ARTIFEX_TEST_QDRANT_URL)",
)


class FixedEmbeddingProvider:
    model = "fixed-test"

    async def embed_documents(self, texts):
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]

    async def embed_queries(self, texts):
        return [[0.0, 1.0, 0.0, 0.0] for _ in texts]

    async def embed(self, texts):
        return await self.embed_documents(texts)


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        mysql_host=os.environ.get("ARTIFEX_TEST_MYSQL_HOST", "127.0.0.1"),
        mysql_port=int(os.environ["ARTIFEX_TEST_MYSQL_PORT"]),
        mysql_user=os.environ.get("ARTIFEX_TEST_MYSQL_USER", "root"),
        mysql_password=os.environ.get("ARTIFEX_TEST_MYSQL_PASSWORD", ""),
        mysql_db=os.environ.get("ARTIFEX_TEST_MYSQL_DB", "artifex_async_test"),
    )


def _database():
    settings = _settings()
    engine = create_postgres_engine(settings)
    return engine, create_postgres_session_factory(engine)


def _ws(prefix: str) -> str:
    return f"ws_{prefix}_{uuid4().hex[:10]}"


def test_real_qdrant_evidence_projection_update_delete_and_sparse_bm25() -> None:
    qdrant_url = os.environ["ARTIFEX_TEST_QDRANT_URL"]

    async def exercise() -> None:
        engine, factory = _database()
        client = AsyncQdrantClient(url=qdrant_url, timeout=10)
        manager = SimpleNamespace(client=client, prefer_grpc=False)
        suffix = uuid4().hex[:10]
        ws = _ws("qev")
        collection = f"artifex_evidence_it_{suffix}"
        source_id = f"ksrc_{suffix}"
        document_id = f"kdoc_{suffix}"
        version_id = f"kver_{suffix}"
        entity_id = f"kent_{suffix}"
        relation_id = f"krel_{suffix}"
        evidence_id = f"kev_{suffix}"
        now = datetime.now(UTC)
        try:
            async with factory() as session, session.begin():
                set_workspace_scope(session, ws)
                session.add(
                    KnowledgeSource(
                        workspace_id=ws,
                        source_id=source_id,
                        name="IT Knowledge Source",
                        domains=["engineering"],
                        source_type="docs",
                        trust_score=0.9,
                        knowledge_domains=["engineering"],
                        status="active",
                    )
                )
                session.add(
                    KnowledgeDocument(
                        workspace_id=ws,
                        document_id=document_id,
                        source_id=source_id,
                        url=f"https://example.test/{suffix}",
                        canonical_url=f"https://example.test/{suffix}",
                        title="Canal Kafka Guide",
                        content_hash="h1",
                        content_location=None,
                        published_at=now,
                        updated_at=now,
                        first_seen_at=now,
                        fetched_at=now,
                        status="active",
                        metadata_json={},
                    )
                )
                session.add(
                    KnowledgeVersion(
                        workspace_id=ws,
                        document_id=document_id,
                        version_id=version_id,
                        version_no=1,
                        content_hash="h1",
                        quality_score=0.9,
                        extraction_model="fixed",
                        prompt_version="p1",
                        schema_version="v1",
                        valid_from=now,
                        valid_to=None,
                        status="active",
                    )
                )
                session.add(
                    KnowledgeEntity(
                        workspace_id=ws,
                        entity_id=entity_id,
                        canonical_name="Canal",
                        entity_type="TECHNOLOGY",
                        knowledge_class="dynamic",
                        description=None,
                        aliases=[],
                        confidence=0.9,
                        trust_score=0.9,
                        freshness_score=1,
                        quality_score=0.9,
                        first_seen_at=now,
                        last_seen_at=now,
                        status="active",
                        metadata_json={},
                    )
                )
                session.add(
                    KnowledgeRelation(
                        workspace_id=ws,
                        relation_id=relation_id,
                        source_entity_id=entity_id,
                        target_entity_id=entity_id,
                        relation_type="REQUIRES",
                        version_id=version_id,
                        confidence=0.9,
                        evidence_text="Canal streams MySQL binlog to Kafka",
                        valid_from=now,
                        valid_to=None,
                    )
                )
                session.add(
                    EntityEvidence(
                        workspace_id=ws,
                        evidence_id=evidence_id,
                        relation_id=relation_id,
                        version_id=version_id,
                        evidence_text="Canal streams MySQL binlog into Kafka topics",
                        source_url=f"https://example.test/{suffix}",
                        content_hash="evh1",
                        extraction_model="fixed",
                        prompt_version="p1",
                        schema_version="v1",
                        locator_json={},
                    )
                )

            provider = FixedEmbeddingProvider()
            builder = EvidenceVectorProjectionBuilder(
                factory,
                manager,  # type: ignore[arg-type]
                provider,  # type: ignore[arg-type]
                model="fixed-test",
                dimension=4,
                collection_name=collection,
            )
            report = await builder.project_document(workspace_id=ws, document_id=document_id)
            assert report.eligible_evidence == 1
            assert report.upserted == 1

            def bm25_query(text_value: str):
                return client.query_points(
                    collection_name=collection,
                    query=qdrant_models.Document(
                        text=text_value, model=BM25_MODEL_NAME
                    ),
                    using=SPARSE_BM25_VECTOR_NAME,
                    query_filter=qdrant_models.Filter(
                        must=[
                            qdrant_models.FieldCondition(
                                key="workspace_id",
                                match=qdrant_models.MatchValue(value=ws),
                            )
                        ]
                    ),
                    limit=5,
                    with_payload=True,
                )

            hits = (await bm25_query("Canal binlog Kafka")).points
            assert [hit.payload["evidence_id"] for hit in hits] == [evidence_id]
            point_id = hits[0].id

            # Sparse BM25 retrieval hydrates authoritative rows from MySQL.
            async with factory() as session:
                set_workspace_scope(session, ws)
                repository = EvidenceRetrievalRepository(session)
                sparse = SparseBm25EvidenceRetriever(
                    repository,
                    manager,  # type: ignore[arg-type]
                    collection_name=collection,
                    bm25_model=BM25_MODEL_NAME,
                    sparse_vector_name=SPARSE_BM25_VECTOR_NAME,
                )
                rows = await sparse.search(
                    workspace_id=ws,
                    query="Canal binlog Kafka",
                    top_k=5,
                )
                assert [row.evidence_id for row in rows] == [evidence_id]
                assert rows[0].sparse_score is not None
                assert rows[0].sparse_score > 0

                class DenseUnavailable:
                    async def search(self, **_kwargs):
                        raise RuntimeError("dense disabled for sparse test")

                hybrid = HybridEvidenceRetriever(
                    repository,
                    DenseUnavailable(),  # type: ignore[arg-type]
                    sparse_retriever=sparse,
                    sparse_top_k=5,
                    dense_top_k=5,
                )
                adapter = ArtifexGraphRAGAdapter(
                    hybrid,
                    graph_expander=None,
                    provenance_resolver=None,
                    reranker=None,
                    evidence_policy=None,
                )
                graphrag = GraphRAGRetriever(adapter, max_results=5)
                result = await graphrag.local_search(
                    ws, "Canal binlog Kafka"
                )
                assert result.metadata["degraded_mode"] == "sparse_only"
                assert [item["evidence_id"] for item in result.documents] == [
                    evidence_id
                ]

            # Update: stable point id receives new content and server-side BM25.
            async with factory() as session, session.begin():
                set_workspace_scope(session, ws)
                evidence = await session.get(EntityEvidence, evidence_id)
                assert evidence is not None
                evidence.evidence_text = "Zeppelin airship telemetry pipeline"
                evidence.content_hash = "evh2"
            updated = await builder.project_document(
                workspace_id=ws, document_id=document_id
            )
            assert updated.upserted == 1
            hits = (await bm25_query("Zeppelin")).points
            assert len(hits) == 1
            assert hits[0].id == point_id
            assert "Zeppelin" in hits[0].payload["search_text"]
            old_hits = (await bm25_query("streams MySQL topics")).points
            assert old_hits == []

            # Delete removes the stable point.
            deleted = await builder.delete_evidence(
                workspace_id=ws, evidence_ids=[evidence_id]
            )
            assert deleted == 1
            points = await client.retrieve(
                collection_name=collection, ids=[point_id], with_payload=True
            )
            assert points == []
        finally:
            try:
                await client.delete_collection(collection_name=collection)
            except Exception:
                pass
            await client.close()
            async with factory() as session, session.begin():
                set_workspace_scope_bypass(session)
                for table in (
                    "entity_evidences",
                    "knowledge_relations",
                    "knowledge_entities",
                    "knowledge_versions",
                    "knowledge_documents",
                    "knowledge_sources",
                ):
                    await session.execute(
                        text(f"DELETE FROM {table} WHERE workspace_id=:ws"),
                        {"ws": ws},
                    )
            await engine.dispose()

    asyncio.run(exercise())


def test_real_qdrant_catalog_projection_bm25_hybrid_update_and_archive() -> None:
    qdrant_url = os.environ["ARTIFEX_TEST_QDRANT_URL"]

    async def exercise() -> None:
        engine, factory = _database()
        client = AsyncQdrantClient(url=qdrant_url, timeout=10)
        manager = SimpleNamespace(client=client, prefer_grpc=False)
        suffix = uuid4().hex[:10]
        ws = _ws("qcat")
        collections = {
            CatalogCorpus.JOB: f"artifex_jobs_it_{suffix}",
            CatalogCorpus.SKILL: f"artifex_skills_it_{suffix}",
            CatalogCorpus.ECOSYSTEM: f"artifex_eco_it_{suffix}",
        }
        job_id = f"job_it_{suffix}"
        version_id = f"jobv_it_{suffix}"
        skill_id = f"skill_it_{suffix}"
        try:
            now = datetime.now(UTC)
            async with factory() as session, session.begin():
                set_workspace_scope(session, ws)
                session.add(
                    Skill(
                        workspace_id=ws,
                        skill_id=skill_id,
                        name="Kafka",
                        normalized_name=f"kafka {suffix}",
                        category="software_development",
                        status="published",
                    )
                )
                session.add(
                    Job(
                        workspace_id=ws,
                        job_id=job_id,
                        job_number=f"JOB-C-{suffix}",
                        identity_type="concept",
                        normalized_name=f"canal engineer {suffix}",
                        field="software_development",
                        level="senior",
                        status="published",
                        current_version=1,
                        published_version=1,
                    )
                )
                session.add(
                    JobVersion(
                        workspace_id=ws,
                        job_version_id=version_id,
                        job_id=job_id,
                        version=1,
                        job_name="Canal Kafka 工程师",
                        definition="负责 MySQL binlog CDC 管道",
                        confidence=0.9,
                        review_status="published",
                        published_at=now,
                    )
                )
                await session.flush()
                session.add(
                    JobVersionSkill(
                        workspace_id=ws,
                        job_version_skill_id=f"jvs_it_{suffix}",
                        job_version_id=version_id,
                        skill_id=skill_id,
                        requirement_type="required",
                        weight=1.0,
                        confidence=0.9,
                    )
                )

            index = CatalogSemanticIndex(
                manager,  # type: ignore[arg-type]
                FixedEmbeddingProvider(),  # type: ignore[arg-type]
                model="fixed-test",
                dimension=4,
                collections=collections,
            )
            builder = CatalogProjectionBuilder(factory, index)
            assert await builder.project_job(workspace_id=ws, job_id=job_id) is True
            bm25_hits = await index.search_bm25(
                corpus=CatalogCorpus.JOB,
                workspace_id=ws,
                query="MySQL binlog Kafka",
                top_k=5,
            )
            assert [hit.document_id for hit in bm25_hits] == [job_id]
            assert bm25_hits[0].version_id == version_id
            hybrid_hits = await index.search_hybrid(
                corpus=CatalogCorpus.JOB,
                workspace_id=ws,
                query="MySQL binlog Kafka",
                top_k=5,
            )
            assert [hit.document_id for hit in hybrid_hits] == [job_id]

            # Update job version text -> stable catalog point gets refreshed.
            async with factory() as session, session.begin():
                set_workspace_scope(session, ws)
                version = await session.get(JobVersion, version_id)
                assert version is not None
                version.definition = "负责 Zeppelin airflow 调度"
            assert await builder.project_job(workspace_id=ws, job_id=job_id) is True
            bm25_hits = await index.search_bm25(
                corpus=CatalogCorpus.JOB,
                workspace_id=ws,
                query="Zeppelin airflow",
                top_k=5,
            )
            assert [hit.document_id for hit in bm25_hits] == [job_id]

            # Archive -> catalog projection removes the point.
            async with factory() as session, session.begin():
                set_workspace_scope(session, ws)
                job = await session.get(Job, job_id)
                assert job is not None
                job.status = "archived"
                job.published_version = None
            assert await builder.project_job(workspace_id=ws, job_id=job_id) is False
            bm25_hits = await index.search_bm25(
                corpus=CatalogCorpus.JOB,
                workspace_id=ws,
                query="Zeppelin airflow",
                top_k=5,
            )
            assert bm25_hits == ()
        finally:
            for collection in collections.values():
                try:
                    await client.delete_collection(collection_name=collection)
                except Exception:
                    pass
            await client.close()
            async with factory() as session, session.begin():
                set_workspace_scope_bypass(session)
                for table in (
                    "job_version_skills",
                    "job_versions",
                    "jobs",
                    "skills",
                ):
                    await session.execute(
                        text(f"DELETE FROM {table} WHERE workspace_id=:ws"),
                        {"ws": ws},
                    )
            await engine.dispose()

    asyncio.run(exercise())
