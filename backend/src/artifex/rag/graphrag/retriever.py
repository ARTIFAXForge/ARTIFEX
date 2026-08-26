"""ARTIFEX retrieval result boundary; no vendor response leaks upward."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import logging
from time import perf_counter

from artifex.rag.graphrag.microsoft_adapter import MicrosoftGraphRAGAdapter
from artifex.rag.graphrag.selector import GraphRAGBackendSelector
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


class GraphRAGAnswerGenerator:
    """Generate an answer only from the already-authoritative context."""

    def __init__(self, runtime) -> None:
        self._runtime = runtime

    async def generate(self, *, query: str, context: object) -> tuple[str, float]:
        evidence = "\n\n".join(
            f"[{item.get('evidence_id')}] {str(item.get('text', ''))[:3000]}"
            for item in context.direct_evidence
        )
        graph = "\n".join(
            str(item.get("properties", item))[:1500]
            for item in (*context.graph_entities, *context.graph_relationships)
        )
        prompt = (
            "回答用户问题，只能使用给定证据和图上下文。不要编造事实、URL 或引用。"
            "如果证据不足，请明确说明。用中文回答，并在相关句末保留 [evidence_id] 引用。\n\n"
            f"用户问题：{query}\n\n证据：{evidence}\n\n图上下文：{graph}"
        )
        started = perf_counter()
        result = await self._runtime.complete_text(prompt)
        return result.content.strip(), round((perf_counter() - started) * 1000, 2)


class GraphRAGRetriever:
    def __init__(self, workspace_factory, *, adapter=None, selector: GraphRAGBackendSelector | None = None, answer_generator: GraphRAGAnswerGenerator | None = None, max_results: int = 10) -> None:
        self._workspace_factory = workspace_factory
        self._adapter = adapter or MicrosoftGraphRAGAdapter()
        self._selector = selector
        self._answer_generator = answer_generator
        self._max_results = max_results

    async def local_search(self, workspace_id: str, query: str, *, generate_answer: bool = True) -> GraphRAGRetrievalResult:
        logger.info("graphrag_query_started", extra={"workspace_id": workspace_id})
        workspace: GraphRAGWorkspace = self._workspace_factory(workspace_id)
        if self._selector is not None:
            backend, context, policy = await self._selector.retrieve(workspace_id=workspace_id, query=query, top_k=self._max_results)
            metadata = {**context.retrieval_metadata, **policy, "backend": backend}
            answer = None
            if generate_answer and backend == "artifex" and self._answer_generator is not None:
                answer, answer_ms = await self._answer_generator.generate(query=query, context=context)
                timing = {**context.timing, "answer_llm_ms": answer_ms, "request_total_ms": round(context.timing.get("total_retrieval_ms", 0.0) + answer_ms, 2)}
                context = replace(context, timing=timing, retrieval_metadata={**context.retrieval_metadata, "timing": timing})
                metadata = {**metadata, "timing": timing, "answer_llm_ms": answer_ms}
            else:
                metadata.setdefault("timing", {**context.timing, "answer_llm_ms": None, "request_total_ms": context.timing.get("total_retrieval_ms")})
            return GraphRAGRetrievalResult(query, workspace_id, context.direct_evidence, answer, context, metadata, context)
        result = await self._adapter.local_search(workspace=workspace, query=query)
        return GraphRAGRetrievalResult(query, workspace_id, (), result.answer, result.context, dict(result.metadata), result)


__all__ = ["GraphRAGAnswerGenerator", "GraphRAGRetrievalResult", "GraphRAGRetriever"]
