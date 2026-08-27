import asyncio
import sys
from types import SimpleNamespace
from types import ModuleType

from artifex.rag.hybrid_retrieval import HybridCandidate
from artifex.rag.reranker import (
    BGERerankerProvider,
    EvidenceReranker,
    RerankDocument,
    RerankResult,
)


def test_bge_provider_uses_one_normalized_batch_without_importing_real_model(monkeypatch) -> None:
    calls: list[tuple[int, bool]] = []

    class FakeFlagReranker:
        def __init__(self, model_name: str, *, use_fp16: bool, **kwargs) -> None:
            assert model_name == "BAAI/bge-reranker-v2-m3"

        def compute_score(self, pairs, *, batch_size: int, normalize: bool):
            calls.append((len(pairs), normalize))
            assert batch_size == 20
            return [0.2, 0.8]

    monkeypatch.setitem(sys.modules, "FlagEmbedding", ModuleType("FlagEmbedding"))
    sys.modules["FlagEmbedding"].FlagReranker = FakeFlagReranker
    provider = BGERerankerProvider(
        model_name="BAAI/bge-reranker-v2-m3",
        batch_size=20,
        use_fp16=False,
        timeout_ms=3000,
    )
    result = asyncio.run(provider.rerank(
        query="query",
        documents=[RerankDocument("a", "A"), RerankDocument("b", "B")],
        top_k=2,
    ))

    assert calls == [(2, True)]
    assert [item.evidence_id for item in result] == ["b", "a"]


def _candidate(evidence_id: str, text: str) -> HybridCandidate:
    return HybridCandidate(
        evidence_id=evidence_id,
        row=SimpleNamespace(
            evidence=SimpleNamespace(evidence_text=text),
            document=SimpleNamespace(title="Evidence"),
            entity=SimpleNamespace(canonical_name="Agent"),
            relation=None,
        ),
        sparse_rank=1,
        sparse_score=1.0,
        dense_rank=None,
        dense_score=None,
        rrf_score=1.0,
    )


class FakeRerankerProvider:
    def __init__(self, scores: dict[str, float] | None = None, error: Exception | None = None) -> None:
        self.scores = scores or {}
        self.error = error
        self.calls: list[list[RerankDocument]] = []

    async def rerank(self, *, query: str, documents: list[RerankDocument], top_k: int) -> list[RerankResult]:
        self.calls.append(documents)
        if self.error:
            raise self.error
        ranked = sorted(
            (RerankResult(document.evidence_id, None, self.scores[document.evidence_id], 0) for document in documents),
            key=lambda item: (-item.score, item.evidence_id),
        )
        return [result.__class__(result.evidence_id, result.raw_score, result.score, rank) for rank, result in enumerate(ranked[:top_k], start=1)]


def test_evidence_reranker_batches_candidates_and_orders_semantic_score() -> None:
    provider = FakeRerankerProvider({"keyword": 0.2, "semantic": 0.9})
    outcome = asyncio.run(EvidenceReranker(provider).rerank(
        query="Why does an agent need retrieval?",
        candidates=[_candidate("keyword", "RAG RAG RAG unrelated keyword"), _candidate("semantic", "Enterprise knowledge retrieval gives an agent external information")],
        top_k=2,
    ))

    assert [item.evidence_id for item in outcome.candidates] == ["semantic", "keyword"]
    assert len(provider.calls) == 1
    assert "RAG RAG" in provider.calls[0][0].text
    assert outcome.candidates[0].rerank_rank == 1
    assert outcome.candidates[0].rerank_score == 0.9


def test_evidence_reranker_failure_falls_back_to_rrf_candidates() -> None:
    candidates = [_candidate("a", "first"), _candidate("b", "second")]
    outcome = asyncio.run(EvidenceReranker(FakeRerankerProvider(error=RuntimeError("model failed"))).rerank(
        query="query", candidates=candidates, top_k=1
    ))

    assert outcome.degraded is True
    assert outcome.failed is True
    assert [item.evidence_id for item in outcome.candidates] == ["a"]


def test_evidence_reranker_empty_candidates_does_not_call_provider() -> None:
    provider = FakeRerankerProvider()
    outcome = asyncio.run(EvidenceReranker(provider).rerank(query="query", candidates=[], top_k=1))
    assert outcome.candidates == []
    assert provider.calls == []
