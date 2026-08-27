"""Explicit offline GraphRAG index orchestration."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from time import perf_counter
from typing import Protocol

from artifex.rag.graphrag.exporter import GraphRAGExporter
from artifex.rag.graphrag.provider import KnowledgeProjectionProvider
from artifex.rag.graphrag.workspace import GraphRAGWorkspace

logger = logging.getLogger(__name__)


class InitialIndexAdapter(Protocol):
    async def build(self, *, workspace: GraphRAGWorkspace) -> object: ...


@dataclass(frozen=True, slots=True)
class GraphRAGIndexResult:
    workspace_id: str
    document_count: int
    input_path: str
    artifacts: object | None = None
    duration_ms: int = 0


class GraphRAGIndexer:
    """Build an offline index through an explicitly selected adapter.

    Some adapters, including Microsoft GraphRAG, invoke completion models.
    Requiring the adapter at construction prevents a readiness or bootstrap
    caller from starting those calls accidentally.
    """

    def __init__(
        self,
        provider: KnowledgeProjectionProvider,
        workspace_factory,
        *,
        adapter: InitialIndexAdapter,
        exporter: GraphRAGExporter | None = None,
    ) -> None:
        self._provider = provider
        self._workspace_factory = workspace_factory
        self._exporter = exporter or GraphRAGExporter()
        self._adapter = adapter

    async def build(self, workspace_id: str) -> GraphRAGIndexResult:
        started = perf_counter()
        workspace = self._workspace_factory(workspace_id)
        workspace.prepare()
        documents = await self._provider.list_documents(workspace_id)
        count = self._exporter.export_jsonl(documents, workspace.documents_path)
        self._exporter.export_metadata(
            documents, workspace.metadata_dir / "document_metadata.jsonl"
        )
        logger.info(
            "graphrag_export_completed",
            extra={"workspace_id": workspace_id, "document_count": count},
        )
        artifacts = await self._adapter.build(workspace=workspace)
        logger.info(
            "graphrag_index_completed",
            extra={"workspace_id": workspace_id, "document_count": count},
        )
        return GraphRAGIndexResult(
            workspace_id,
            count,
            str(workspace.documents_path),
            artifacts,
            round((perf_counter() - started) * 1000),
        )

    async def update(self, *args, **kwargs):
        raise NotImplementedError("incremental GraphRAG update belongs to phase two")


__all__ = ["GraphRAGIndexResult", "GraphRAGIndexer", "InitialIndexAdapter"]
