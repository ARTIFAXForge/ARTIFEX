"""Inspect SQL, Evidence, Qdrant, and GraphRAG readiness for one workspace."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from pathlib import Path

from artifex.core.settings import Settings
from artifex.llm import OpenAIEmbeddingProvider
from artifex.rag.graphrag.retriever import GraphRAGRetriever
from artifex.rag.graphrag.microsoft_adapter import MicrosoftGraphRAGAdapter
from artifex.rag.graphrag.workspace import GraphRAGWorkspace
from artifex.rag.workspace_retrieval_readiness import WorkspaceRetrievalReadinessService
from artifex.storage.postgres.database import create_postgres_engine, create_postgres_session_factory
from artifex.storage.qdrant import create_qdrant_client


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
    try:
        service = WorkspaceRetrievalReadinessService(
            session_factory,
            qdrant_manager=qdrant,
            embedding_provider=embedding,
            embedding_model=settings.embedding_model,
            embedding_dimension=settings.embedding_dimension,
            graph_workspace_factory=factory,
            graph_retriever=GraphRAGRetriever(factory, adapter=graph_adapter),
        )
        return (await service.check(workspace_id=workspace_id, version_id=version_id)).to_dict()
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
    return 0 if result["overall"] == "ready" else 1


if __name__ == "__main__":
    raise SystemExit(main())
