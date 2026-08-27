from __future__ import annotations

import asyncio
import inspect

import pytest

from artifex.rag.graphrag.exceptions import GraphRAGQueryError
from artifex.rag.graphrag.models import GraphRAGContext
from artifex.rag.graphrag.retriever import GraphRAGRetriever
from artifex.ioc.provider import AppProvider


class _Backend:
    name = "test"

    def __init__(
        self,
        result: GraphRAGContext | None = None,
        error: Exception | None = None,
        delay: float = 0.0,
    ) -> None:
        self.result = result or GraphRAGContext()
        self.error = error
        self.delay = delay
        self.version_id: str | None = None

    async def retrieve(
        self,
        *,
        workspace_id: str,
        query: str,
        top_k: int,
        version_id: str | None = None,
    ) -> GraphRAGContext:
        self.version_id = version_id
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return self.result


def test_online_retriever_is_always_retrieval_only_and_propagates_version() -> None:
    backend = _Backend(
        GraphRAGContext(
            direct_evidence=({"evidence_id": "ev-1", "text": "RAG evidence"},),
            timing={"total_retrieval_ms": 12.5},
        )
    )

    result = asyncio.run(
        GraphRAGRetriever(backend).local_search(
            "ws-1",
            "RAG",
            version_id="kver-1",
        )
    )

    assert result.answer is None
    assert result.documents[0]["evidence_id"] == "ev-1"
    assert result.metadata["mode"] == "retrieval_only"
    assert result.metadata["completion_llm_used"] is False
    assert result.metadata["answer_generated"] is False
    assert result.metadata["timing"]["answer_llm_ms"] is None
    assert backend.version_id == "kver-1"


def test_online_retriever_wraps_timeout_without_fallback() -> None:
    with pytest.raises(GraphRAGQueryError, match="timed out"):
        asyncio.run(
            GraphRAGRetriever(
                _Backend(delay=1),
                timeout_seconds=0.01,
            ).local_search("ws-1", "RAG")
        )


def test_online_retriever_wraps_backend_error_without_fallback() -> None:
    with pytest.raises(GraphRAGQueryError, match="error_type=RuntimeError"):
        asyncio.run(
            GraphRAGRetriever(
                _Backend(error=RuntimeError("backend failed"))
            ).local_search("ws-1", "RAG")
        )


def test_online_retriever_constructor_has_no_llm_or_fallback_dependency() -> None:
    parameters = inspect.signature(GraphRAGRetriever).parameters

    assert "runtime" not in parameters
    assert "answer_generator" not in parameters
    assert "selector" not in parameters
    assert "fallback" not in parameters


def test_application_provider_does_not_inject_llm_into_graph_retrieval() -> None:
    provider = AppProvider.provide_graph_rag_retriever.dependency_sources[0].source
    parameters = inspect.signature(provider).parameters

    assert "agent_llm_runtime" not in parameters
    assert all("llm" not in name.casefold() for name in parameters)
