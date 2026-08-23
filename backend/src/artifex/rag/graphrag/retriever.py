"""ARTIFEX retrieval result boundary; no vendor response leaks upward."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging

from artifex.rag.graphrag.microsoft_adapter import MicrosoftGraphRAGAdapter
from artifex.rag.graphrag.workspace import GraphRAGWorkspace

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class GraphRAGRetrievalResult:
    query: str
    workspace_id: str
    documents: tuple[dict[str, object], ...]
    answer: str | None = None
    context: object | None = None
    metadata: dict[str, object] = field(default_factory=dict)
    raw: object | None = None


class GraphRAGRetriever:
    def __init__(self, workspace_factory, *, adapter=None, max_results: int = 10) -> None:
        self._workspace_factory = workspace_factory
        self._adapter = adapter or MicrosoftGraphRAGAdapter()
        self._max_results = max_results

    async def local_search(self, workspace_id: str, query: str) -> GraphRAGRetrievalResult:
        logger.info("graphrag_query_started", extra={"workspace_id": workspace_id})
        workspace: GraphRAGWorkspace = self._workspace_factory(workspace_id)
        result = await self._adapter.local_search(workspace=workspace, query=query)
        return GraphRAGRetrievalResult(query, workspace_id, (), result.answer, result.context, dict(result.metadata), result)


__all__ = ["GraphRAGRetrievalResult", "GraphRAGRetriever"]
