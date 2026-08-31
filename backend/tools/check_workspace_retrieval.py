"""Inspect SQL, Evidence, Qdrant, and retrieval-only graph readiness."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from pathlib import Path

from artifex.core.settings import Settings
from artifex.ioc.container import create_container
from artifex.llm import EmbeddingProvider
from artifex.rag.graphrag.retriever import GraphRAGRetriever
from artifex.rag.graphrag.workspace import GraphRAGWorkspace
from artifex.rag.workspace_retrieval_readiness import WorkspaceRetrievalReadinessService
from artifex.storage.postgres.database import create_postgres_session_factory
from artifex.storage.postgres.workspace_scope import set_workspace_scope
from artifex.storage.qdrant import QdrantClientManager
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


async def run(workspace_id: str, version_id: str | None = None) -> dict[str, object]:
    container = create_container()
    try:
        async with container() as request:
            settings = await request.get(Settings)
            engine = await request.get(AsyncEngine)
            qdrant = await request.get(QdrantClientManager)
            embedding = await request.get(EmbeddingProvider)
            session = await request.get(AsyncSession)
            set_workspace_scope(session, workspace_id)
            graph_retriever = await request.get(GraphRAGRetriever)
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=workspace_id,
            )
            service = WorkspaceRetrievalReadinessService(
                session_factory,
                qdrant_manager=qdrant,
                embedding_provider=embedding,
                embedding_model=settings.embedding_model,
                embedding_dimension=settings.embedding_dimension,
                graph_workspace_factory=_workspace_factory(
                    settings.graphrag_storage_path,
                    settings.llm_profile("agent_planner"),
                ),
                graph_retriever=graph_retriever,
                evidence_collection_name=settings.evidence_qdrant_collection_name,
            )
            return (
                await service.check(
                    workspace_id=workspace_id,
                    version_id=version_id,
                )
            ).to_dict()
    finally:
        await container.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--version-id")
    args = parser.parse_args()
    result = asyncio.run(
        run(args.workspace, args.version_id), loop_factory=asyncio.SelectorEventLoop
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0 if result["overall"] == "ready" else 1


if __name__ == "__main__":
    raise SystemExit(main())
