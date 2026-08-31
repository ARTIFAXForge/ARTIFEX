"""Backfill evidence and catalog indexes; Microsoft LLM indexing is opt-in."""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict
import json
import re
from pathlib import Path

from artifex.core.settings import Settings
from artifex.ioc.container import create_container
from artifex.llm import EmbeddingProvider
from artifex.rag.catalog_projection import CatalogProjectionBuilder
from artifex.rag.graphrag.indexer import GraphRAGIndexer
from artifex.rag.graphrag.microsoft_adapter import MicrosoftGraphRAGAdapter
from artifex.rag.graphrag.provider import DynamicKnowledgeProjectionProvider
from artifex.rag.graphrag.retriever import GraphRAGRetriever
from artifex.rag.graphrag.workspace import GraphRAGWorkspace
from artifex.rag.workspace_retrieval_readiness import (
    WorkspaceRetrievalBootstrapService,
    WorkspaceRetrievalReadinessService,
)
from artifex.storage.postgres.database import create_postgres_session_factory
from artifex.storage.postgres.knowledge_store import KnowledgeStoreRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope
from artifex.storage.qdrant import EvidenceVectorProjectionBuilder, QdrantClientManager
from artifex.storage.qdrant.catalog import CatalogSemanticIndex
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession


_SAFE_WORKSPACE = re.compile(r"^[A-Za-z0-9._:-]+$")


def _workspace_factory(root: Path, llm_profile=None):
    base = root.resolve()

    def factory(workspace_id: str) -> GraphRAGWorkspace:
        if not _SAFE_WORKSPACE.fullmatch(workspace_id):
            raise ValueError("invalid workspace_id")
        workspace_root = (base / workspace_id).resolve()
        if workspace_root.parent != base:
            raise ValueError("workspace path escaped configured root")
        return GraphRAGWorkspace(workspace_root, llm_profile=llm_profile)

    return factory


class DatabaseKnowledgeProjectionProvider:
    """Reuse DynamicKnowledgeProjectionProvider with short DB sessions."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    async def list_documents(self, workspace_id: str | None = None):
        async with self._session_factory() as session:
            return await DynamicKnowledgeProjectionProvider(
                KnowledgeStoreRepository(session)
            ).list_documents(workspace_id)


async def run(
    workspace_id: str,
    version_id: str | None = None,
    *,
    with_microsoft_index: bool = False,
) -> dict[str, object]:
    container = create_container()
    try:
        async with container() as request:
            settings = await request.get(Settings)
            engine = await request.get(AsyncEngine)
            qdrant = await request.get(QdrantClientManager)
            catalog_index = await request.get(CatalogSemanticIndex)
            embedding = await request.get(EmbeddingProvider)
            session = await request.get(AsyncSession)
            set_workspace_scope(session, workspace_id)
            graph_retriever = await request.get(GraphRAGRetriever)
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=workspace_id,
            )
            factory = _workspace_factory(
                settings.graphrag_storage_path,
                settings.llm_profile("agent_planner"),
            )
            source_provider = DatabaseKnowledgeProjectionProvider(session_factory)
            readiness = WorkspaceRetrievalReadinessService(
                session_factory,
                qdrant_manager=qdrant,
                embedding_provider=embedding,
                embedding_model=settings.embedding_model,
                embedding_dimension=settings.embedding_dimension,
                graph_workspace_factory=factory,
                graph_retriever=graph_retriever,
                evidence_collection_name=settings.evidence_qdrant_collection_name,
            )
            projector = EvidenceVectorProjectionBuilder(
                session_factory,
                qdrant,
                embedding,
                model=settings.embedding_model,
                dimension=settings.embedding_dimension,
                collection_name=settings.evidence_qdrant_collection_name,
            )
            indexer = None
            if with_microsoft_index:
                graph_adapter = MicrosoftGraphRAGAdapter(settings=settings)
                indexer = GraphRAGIndexer(
                    source_provider,
                    factory,
                    adapter=graph_adapter,
                )
            result = await WorkspaceRetrievalBootstrapService(
                readiness,
                evidence_projector=projector,
                graph_source_provider=source_provider,
                graph_indexer=indexer,
                enable_offline_graph_index=with_microsoft_index,
            ).bootstrap(workspace_id=workspace_id, version_id=version_id)
            catalog_result = await CatalogProjectionBuilder(
                session_factory,
                catalog_index,
            ).project_workspace(workspace_id=workspace_id)
            payload = result.to_dict()
            payload["catalog_projection"] = asdict(catalog_result)
            return payload
    finally:
        await container.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--version-id")
    parser.add_argument(
        "--with-microsoft-index",
        action="store_true",
        help="explicitly build the offline Microsoft GraphRAG index; this calls completion models",
    )
    args = parser.parse_args()
    result = asyncio.run(
        run(
            args.workspace,
            args.version_id,
            with_microsoft_index=args.with_microsoft_index,
        ),
        loop_factory=asyncio.SelectorEventLoop,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0 if not result["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
