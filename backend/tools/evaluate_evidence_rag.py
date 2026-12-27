"""Run the Phase 3-4 mini evaluation against the live evidence stores."""

from __future__ import annotations

import argparse
import asyncio
import json
from time import perf_counter
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean

from artifex.core.settings import Settings
from artifex.ioc.container import create_container
from artifex.llm import EmbeddingProvider
from artifex.rag.evidence_policy import EvidencePolicySettings, EvidenceRetrievalPolicy
from artifex.rag.hybrid_retrieval import HybridEvidenceRetriever
from artifex.rag.reranker import BGERerankerProvider, EvidenceReranker
from artifex.storage.postgres.database import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.evidence_retrieval import EvidenceRetrievalRepository
from artifex.storage.qdrant import DenseEvidenceRetriever, SparseBm25EvidenceRetriever, create_qdrant_client

if __import__("sys").platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def _freshness(value: datetime | None, unknown: float = 0.70) -> float:
    if value is None:
        return unknown
    age = max((datetime.now(UTC) - value.astimezone(UTC)).days, 0)
    return (
        1.0
        if age <= 30
        else 0.90
        if age <= 90
        else 0.80
        if age <= 180
        else 0.65
        if age <= 365
        else 0.50
    )


def _quality(items: list[object]) -> dict[str, float]:
    if not items:
        return {
            "average_confidence_at_5": 0.0,
            "average_source_trust_at_5": 0.0,
            "average_freshness_at_5": 0.0,
        }
    confidences = []
    trusts = []
    freshness = []
    for item in items:
        row = item.row if hasattr(item, "row") else item
        confidence = (
            row.relation.confidence
            if row.relation
            else row.entity.confidence
            if row.entity
            else row.version.quality_score
        )
        confidences.append(float(confidence))
        trusts.append(float(row.source.trust_score))
        freshness.append(
            _freshness(
                row.document.published_at
                or row.document.fetched_at
                or row.evidence.created_at
            )
        )
    return {
        "average_confidence_at_5": mean(confidences),
        "average_source_trust_at_5": mean(trusts),
        "average_freshness_at_5": mean(freshness),
    }


def _metrics(ids: list[str], relevant: set[str]) -> dict[str, object]:
    hits = [
        index
        for index, evidence_id in enumerate(ids, start=1)
        if evidence_id in relevant
    ]
    hits_at_5 = [index for index in hits if index <= 5]
    hits_at_10 = [index for index in hits if index <= 10]
    return {
        "recall_at_5": len(hits_at_5) / len(relevant) if relevant else 0.0,
        "recall_at_10": len(hits_at_10) / len(relevant) if relevant else 0.0,
        "precision_at_5": len(hits_at_5) / 5,
        "mrr": 1 / hits[0] if hits else 0.0,
        "hit_count_at_5": len(hits_at_5),
        "returned_evidence_ids": ids,
    }


async def run(dataset_path: Path, output_path: Path) -> None:
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    settings = Settings()
    engine = create_postgres_engine(settings)
    factory = create_postgres_session_factory(
        engine, workspace_id=dataset["workspace_id"]
    )
    manager = create_qdrant_client(settings)
    container = create_container()
    provider = await container.get(EmbeddingProvider)
    policy = EvidenceRetrievalPolicy(EvidencePolicySettings())
    reranker_provider = BGERerankerProvider(
        model_name=settings.evidence_rerank_model,
        batch_size=settings.evidence_rerank_batch_size,
        use_fp16=settings.evidence_rerank_use_fp16,
        timeout_ms=settings.evidence_rerank_timeout_ms,
    )
    reranker = EvidenceReranker(reranker_provider)
    results: list[dict[str, object]] = []
    try:
        await reranker_provider.warmup()
        async with factory() as session:
            repository = EvidenceRetrievalRepository(session)
            dense = DenseEvidenceRetriever(
                repository,
                manager,
                provider,
                model=settings.embedding_model,
                dimension=settings.embedding_dimension,
                collection_name=settings.evidence_qdrant_collection_name,
            )
            sparse = SparseBm25EvidenceRetriever(
                repository,
                manager,
                collection_name=settings.evidence_qdrant_collection_name,
                bm25_model=settings.qdrant_bm25_model,
                sparse_vector_name=settings.qdrant_bm25_vector_name,
            )
            hybrid = HybridEvidenceRetriever(
                repository,
                dense,
                sparse_retriever=sparse,
                sparse_top_k=20,
                dense_top_k=20,
                rrf_k=settings.evidence_rrf_k,
            )
            for query in dataset["queries"]:
                relevant = set(query["relevant_evidence_ids"])
                runs: dict[str, dict[str, object]] = {}
                started = perf_counter()
                sparse_rows = await sparse.search(
                    workspace_id=dataset["workspace_id"], query=query["query"], top_k=5
                )
                sparse_latency_ms = round((perf_counter() - started) * 1000)
                runs["sparse"] = {
                    **_metrics([row.evidence_id for row in sparse_rows], relevant),
                    **_quality(sparse_rows),
                    "sparse_latency_ms": sparse_latency_ms,
                }
                started = perf_counter()
                dense_rows = await dense.search(
                    workspace_id=dataset["workspace_id"], query=query["query"], top_k=5
                )
                dense_latency_ms = round((perf_counter() - started) * 1000)
                runs["dense"] = {
                    **_metrics([item.row.evidence_id for item in dense_rows], relevant),
                    **_quality(dense_rows),
                    "dense_latency_ms": dense_latency_ms,
                }
                started = perf_counter()
                hybrid_result = await hybrid.search(
                    workspace_id=dataset["workspace_id"],
                    query=query["query"],
                    top_k=settings.evidence_rerank_candidate_k,
                )
                hybrid_latency_ms = round((perf_counter() - started) * 1000)
                off = hybrid_result.candidates[:5]
                runs["hybrid_policy_off"] = {
                    **_metrics([item.evidence_id for item in off], relevant),
                    **_quality(off),
                    "rrf_latency_ms": hybrid_latency_ms,
                    "total_latency_ms": hybrid_latency_ms,
                }
                started = perf_counter()
                on = policy.apply(
                    hybrid_result.candidates,
                    workspace_id=dataset["workspace_id"],
                    top_k=5,
                )
                policy_latency_ms = round((perf_counter() - started) * 1000)
                runs["hybrid_policy_on"] = {
                    **_metrics([item.evidence_id for item in on], relevant),
                    **_quality(on),
                    "rrf_latency_ms": hybrid_latency_ms,
                    "policy_latency_ms": policy_latency_ms,
                    "total_latency_ms": hybrid_latency_ms + policy_latency_ms,
                }
                hard_filtered = policy.filter_candidates(
                    hybrid_result.candidates, workspace_id=dataset["workspace_id"]
                )
                started = perf_counter()
                rerank_outcome = await reranker.rerank(
                    query=query["query"],
                    candidates=hard_filtered,
                    top_k=settings.evidence_rerank_output_k,
                )
                rerank_latency_ms = rerank_outcome.latency_ms
                started_policy = perf_counter()
                reranked_on = policy.apply(
                    rerank_outcome.candidates,
                    workspace_id=dataset["workspace_id"],
                    top_k=5,
                )
                rerank_policy_latency_ms = round(
                    (perf_counter() - started_policy) * 1000
                )
                runs["hybrid_reranker_on"] = {
                    **_metrics([item.evidence_id for item in reranked_on], relevant),
                    **_quality(reranked_on),
                    "rrf_latency_ms": hybrid_latency_ms,
                    "reranker_latency_ms": rerank_latency_ms,
                    "policy_latency_ms": rerank_policy_latency_ms,
                    "total_latency_ms": hybrid_latency_ms
                    + rerank_latency_ms
                    + rerank_policy_latency_ms,
                    "rerank_degraded": rerank_outcome.degraded,
                    "rerank_failed": rerank_outcome.failed,
                }
                results.append(
                    {
                        "query_id": query["query_id"],
                        "category": query["category"],
                        "difficulty": query["difficulty"],
                        "runs": runs,
                    }
                )
    finally:
        await container.close()
        await manager.client.close()
        await engine.dispose()
    summary = {}
    run_names = list(dataset["evaluation"]["retrieval_runs"])
    if "hybrid_reranker_on" not in run_names:
        run_names.append("hybrid_reranker_on")
    for run_name in run_names:
        values = [item["runs"][run_name] for item in results]
        summary[run_name] = {
            key: mean(float(value[key]) for value in values)
            for key in (
                "recall_at_5",
                "recall_at_10",
                "mrr",
                "precision_at_5",
                "average_confidence_at_5",
                "average_source_trust_at_5",
                "average_freshness_at_5",
            )
        }
        for key in (
            "sparse_latency_ms",
            "dense_latency_ms",
            "rrf_latency_ms",
            "reranker_latency_ms",
            "policy_latency_ms",
            "total_latency_ms",
        ):
            if any(key in value for value in values):
                summary[run_name][key] = mean(
                    float(value.get(key, 0)) for value in values
                )
    payload = {
        "dataset_name": dataset["dataset_name"],
        "workspace_id": dataset["workspace_id"],
        "top_k": dataset["evaluation"]["top_k"],
        "summary": summary,
        "queries": results,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {"output": str(output_path), "query_count": len(results)},
            ensure_ascii=False,
        )
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(run(args.dataset, args.output), loop_factory=asyncio.SelectorEventLoop)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
