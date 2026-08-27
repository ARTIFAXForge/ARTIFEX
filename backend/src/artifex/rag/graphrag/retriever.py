"""ARTIFEX retrieval-only result boundary.

Online RAG retrieves authoritative evidence and graph context.  It does not
generate an answer and therefore never needs a completion-model dependency.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import logging
from typing import Protocol

from artifex.rag.graphrag.exceptions import GraphRAGQueryError
from artifex.rag.graphrag.models import GraphRAGContext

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


class RetrievalOnlyGraphBackend(Protocol):
    name: str

    async def retrieve(
        self,
        *,
        workspace_id: str,
        query: str,
        top_k: int,
        version_id: str | None = None,
    ) -> GraphRAGContext: ...


class GraphRAGRetriever:
    """Retrieve graph context without invoking a completion model."""

    def __init__(
        self,
        backend: RetrievalOnlyGraphBackend,
        *,
        max_results: int = 10,
        timeout_seconds: float = 30.0,
    ) -> None:
        if max_results < 1:
            raise ValueError("GraphRAG max_results must be positive")
        if timeout_seconds <= 0:
            raise ValueError("GraphRAG timeout_seconds must be positive")
        self._backend = backend
        self._max_results = max_results
        self._timeout_seconds = timeout_seconds

    async def local_search(
        self,
        workspace_id: str,
        query: str,
        *,
        version_id: str | None = None,
    ) -> GraphRAGRetrievalResult:
        logger.info("graphrag_query_started", extra={"workspace_id": workspace_id})
        try:
            context = await asyncio.wait_for(
                self._backend.retrieve(
                    workspace_id=workspace_id,
                    query=query,
                    top_k=self._max_results,
                    version_id=version_id,
                ),
                timeout=self._timeout_seconds,
            )
        except TimeoutError as exc:
            raise GraphRAGQueryError(
                f"ARTIFEX graph retrieval timed out workspace_id={workspace_id}"
            ) from exc
        except GraphRAGQueryError:
            raise
        except Exception as exc:
            raise GraphRAGQueryError(
                "ARTIFEX graph retrieval failed "
                f"workspace_id={workspace_id} error_type={type(exc).__name__}"
            ) from exc
        if not isinstance(context, GraphRAGContext):
            raise GraphRAGQueryError(
                "ARTIFEX graph backend returned an invalid context "
                f"type={type(context).__name__}"
            )
        timing = {
            **context.timing,
            "answer_llm_ms": None,
            "request_total_ms": context.timing.get("total_retrieval_ms"),
        }
        metadata = {
            **context.retrieval_metadata,
            "backend": self._backend.name,
            "mode": "retrieval_only",
            "completion_llm_used": False,
            "embedding_model_used": (
                context.retrieval_metadata.get("degraded_mode") != "sparse_only"
            ),
            "answer_generated": False,
            "version_id": version_id,
            "timing": timing,
        }
        return GraphRAGRetrievalResult(
            query=query,
            workspace_id=workspace_id,
            documents=context.direct_evidence,
            answer=None,
            context=context,
            metadata=metadata,
            raw=context,
        )


__all__ = [
    "GraphRAGRetrievalResult",
    "GraphRAGRetriever",
    "RetrievalOnlyGraphBackend",
]
