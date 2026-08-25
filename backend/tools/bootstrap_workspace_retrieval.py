"""Idempotently prepare existing Evidence and GraphRAG retrieval artifacts."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from pathlib import Path

from artifex.core.settings import Settings
from artifex.llm import OpenAIEmbeddingProvider
from artifex.rag.graphrag.indexer import GraphRAGIndexer
from artifex.rag.graphrag.microsoft_adapter import MicrosoftGraphRAGAdapter
from artifex.rag.graphrag.provider import DynamicKnowledgeProjectionProvider
from artifex.rag.graphrag.retriever import GraphRAGRetriever
from artifex.rag.graphrag.workspace import GraphRAGWorkspace
from artifex.rag.workspace_retrieval_readiness import (
    WorkspaceRetrievalBootstrapService,
    WorkspaceRetrievalReadinessService,
)
from artifex.storage.postgres.database import create_postgres_engine, create_postgres_session_factory
from artifex.storage.postgres.knowledge_store import KnowledgeStoreRepository
from artifex.storage.qdrant import EvidenceVectorProjectionBuilder, create_qdrant_client


_SAFE_WORKSPACE = re.compile(r"^[A-Za-z0-9._:-]+$")


def _workspace_factory(root: Path):
    base = root.resolve()

    def factory(workspace_id: str) -> GraphRAGWorkspace:
        if not _SAFE_WORKSPACE.fullmatch(workspace_id):
            raise ValueError("invalid workspace_id")
        workspace_root = (base / workspace_id).resolve()
        if workspace_root.parent != base:
            raise ValueError("workspace path escaped configured root")
        return GraphRAGWorkspace(workspace_root)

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


async def run(workspace_id: str, version_id: str | None = None) -> dict[str, object]:
    settings = Settings()
    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(engine, workspace_id=workspace_id)
    qdrant = create_qdrant_client(settings)
    embedding = OpenAIEmbeddingProvider(
        base_url=settings.embedding_base_url,
        api_key=settings.embedding_api_key.get_secret_value() if settings.embedding_api_key else None,
        model=settings.embedding_model,
        dimension=settings.embedding_dimension,
        timeout_seconds=settings.embedding_timeout_seconds,
    )
    factory = _workspace_factory(settings.graphrag_storage_path)
    graph_adapter = MicrosoftGraphRAGAdapter(settings=settings)
    source_provider = DatabaseKnowledgeProjectionProvider(session_factory)
    try:
        readiness = WorkspaceRetrievalReadinessService(
            session_factory,
            qdrant_manager=qdrant,
            embedding_provider=embedding,
            embedding_model=settings.embedding_model,
            embedding_dimension=settings.embedding_dimension,
            graph_workspace_factory=factory,
            graph_retriever=GraphRAGRetriever(factory, adapter=graph_adapter),
        )
        projector = EvidenceVectorProjectionBuilder(
            session_factory,
            qdrant,
            embedding,
            model=settings.embedding_model,
            dimension=settings.embedding_dimension,
        )
        indexer = GraphRAGIndexer(source_provider, factory, adapter=graph_adapter)
        result = await WorkspaceRetrievalBootstrapService(
            readiness,
            evidence_projector=projector,
            graph_indexer=indexer,
            graph_source_provider=source_provider,
        ).bootstrap(workspace_id=workspace_id, version_id=version_id)
        return result.to_dict()
    finally:
        await embedding.close()
        await qdrant.client.close()
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--version-id")
    args = parser.parse_args()
    result = asyncio.run(run(args.workspace, args.version_id), loop_factory=asyncio.SelectorEventLoop)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0 if not result["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
