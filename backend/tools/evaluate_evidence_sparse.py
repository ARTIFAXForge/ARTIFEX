"""Read-only evaluation of PostgreSQL sparse retrieval and evidence policy."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from statistics import mean
from time import perf_counter
from urllib.parse import urlsplit

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.evaluation.evidence_retrieval import evaluate_ranked_ids
from artifex.ioc.container import create_container
from artifex.rag.evidence_policy import (
    EvidenceRetrievalPolicy,
    evidence_content_fingerprint,
)
from artifex.rag.hybrid_retrieval import HybridCandidate, HybridEvidenceRetriever
from artifex.storage.postgres.evidence_retrieval import EvidenceRetrievalRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope
from artifex.storage.qdrant.evidence import DenseEvidenceRetriever


def _load_jsonl(path: Path) -> list[dict[str, object]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _diagnostics(candidates: list[HybridCandidate]) -> dict[str, float | int]:
    first_five = candidates[:5]
    fingerprints = [evidence_content_fingerprint(item) for item in first_five]
    nonempty_fingerprints = [item for item in fingerprints if item]
    domains = {
        urlsplit(str(getattr(item.row.evidence, "source_url", "") or "")).hostname
        or str(getattr(item.row.source, "source_id", "") or "")
        for item in first_five
    }
    documents = {
        str(getattr(item.row.document, "document_id", "") or "") for item in first_five
    }
    duplicate_count = len(nonempty_fingerprints) - len(set(nonempty_fingerprints))
    return {
        "duplicate_content_rate_at_5": (
            duplicate_count / len(first_five) if first_five else 0.0
        ),
        "unique_documents_at_5": len(documents - {""}),
        "unique_domains_at_5": len(domains - {""}),
    }


def _run_payload(
    candidates: list[HybridCandidate],
    relevant_ids: list[str],
    *,
    latency_ms: float,
) -> dict[str, object]:
    metrics = evaluate_ranked_ids(
        [item.evidence_id for item in candidates],
        relevant_ids,
    ).as_dict()
    return {
        **metrics,
        **_diagnostics(candidates),
        "latency_ms": latency_ms,
        "returned_evidence_ids": [item.evidence_id for item in candidates],
    }


def _summary(
    rows: list[dict[str, object]],
    run_name: str,
) -> dict[str, float]:
    runs = [row["runs"][run_name] for row in rows]  # type: ignore[index]
    keys = (
        "recall_at_5",
        "recall_at_10",
        "mrr",
        "ndcg_at_10",
        "precision_at_5",
        "duplicate_content_rate_at_5",
        "unique_documents_at_5",
        "unique_domains_at_5",
        "latency_ms",
    )
    return {key: mean(float(run[key]) for run in runs) for key in keys}


async def run(
    *,
    workspace_id: str,
    dataset_path: Path,
    top_k: int,
    candidate_k: int,
    include_hybrid: bool = False,
) -> dict[str, object]:
    dataset = _load_jsonl(dataset_path)
    container = create_container()
    try:
        async with container() as request:
            session = await request.get(AsyncSession)
            set_workspace_scope(session, workspace_id)
            repository = EvidenceRetrievalRepository(session)
            policy = await request.get(EvidenceRetrievalPolicy)
            dense = (
                await request.get(DenseEvidenceRetriever) if include_hybrid else None
            )
            hybrid = (
                await request.get(HybridEvidenceRetriever) if include_hybrid else None
            )
            results: list[dict[str, object]] = []
            for query in dataset:
                started = perf_counter()
                rows = await repository.search(
                    workspace_id=workspace_id,
                    query=str(query["query"]),
                    top_k=candidate_k,
                )
                sparse_ms = round((perf_counter() - started) * 1000, 3)
                candidates = [
                    HybridCandidate(
                        evidence_id=row.evidence_id,
                        row=row,
                        sparse_rank=rank,
                        sparse_score=row.sparse_score,
                        dense_rank=None,
                        dense_score=None,
                        rrf_score=1 / (60 + rank),
                    )
                    for rank, row in enumerate(rows, start=1)
                ]
                policy_started = perf_counter()
                selected = policy.apply(
                    candidates,
                    workspace_id=workspace_id,
                    top_k=top_k,
                )
                policy_ms = round((perf_counter() - policy_started) * 1000, 3)
                relevant_ids = list(query["relevant_evidence_ids"])
                runs = {
                    "sparse_raw": _run_payload(
                        candidates[:top_k],
                        relevant_ids,
                        latency_ms=sparse_ms,
                    ),
                    "sparse_policy": _run_payload(
                        selected,
                        relevant_ids,
                        latency_ms=round(sparse_ms + policy_ms, 3),
                    ),
                }
                if dense is not None and hybrid is not None:
                    dense_started = perf_counter()
                    dense_rows = await dense.search(
                        workspace_id=workspace_id,
                        query=str(query["query"]),
                        top_k=top_k,
                    )
                    dense_ms = round((perf_counter() - dense_started) * 1000, 3)
                    dense_candidates = [
                        HybridCandidate(
                            evidence_id=item.row.evidence_id,
                            row=item.row,
                            sparse_rank=None,
                            sparse_score=None,
                            dense_rank=item.dense_rank,
                            dense_score=item.dense_score,
                            rrf_score=1 / (60 + item.dense_rank),
                        )
                        for item in dense_rows
                    ]
                    runs["dense"] = _run_payload(
                        dense_candidates,
                        relevant_ids,
                        latency_ms=dense_ms,
                    )

                    hybrid_started = perf_counter()
                    hybrid_result = await hybrid.search(
                        workspace_id=workspace_id,
                        query=str(query["query"]),
                        top_k=candidate_k,
                    )
                    hybrid_ms = round((perf_counter() - hybrid_started) * 1000, 3)
                    hybrid_candidates = list(hybrid_result.candidates)
                    hybrid_policy_started = perf_counter()
                    hybrid_selected = policy.apply(
                        hybrid_candidates,
                        workspace_id=workspace_id,
                        top_k=top_k,
                    )
                    hybrid_policy_ms = round(
                        (perf_counter() - hybrid_policy_started) * 1000,
                        3,
                    )
                    runs["hybrid_raw"] = {
                        **_run_payload(
                            hybrid_candidates[:top_k],
                            relevant_ids,
                            latency_ms=hybrid_ms,
                        ),
                        "degraded_mode": hybrid_result.degraded_mode,
                    }
                    runs["hybrid_policy"] = {
                        **_run_payload(
                            hybrid_selected,
                            relevant_ids,
                            latency_ms=round(hybrid_ms + hybrid_policy_ms, 3),
                        ),
                        "degraded_mode": hybrid_result.degraded_mode,
                    }
                results.append(
                    {
                        "query_id": query["query_id"],
                        "language": query.get("language", "unknown"),
                        "category": query["category"],
                        "runs": runs,
                    }
                )
            run_names = ["sparse_raw", "sparse_policy"]
            if include_hybrid:
                run_names.extend(("dense", "hybrid_raw", "hybrid_policy"))
            summary = {run_name: _summary(results, run_name) for run_name in run_names}
            by_language: dict[str, dict[str, dict[str, float]]] = {}
            for language in sorted({str(row["language"]) for row in results}):
                language_rows = [row for row in results if row["language"] == language]
                by_language[language] = {
                    run_name: _summary(language_rows, run_name)
                    for run_name in run_names
                }
            await session.rollback()
            return {
                "dataset": str(dataset_path),
                "workspace_id": workspace_id,
                "query_count": len(results),
                "top_k": top_k,
                "candidate_k": candidate_k,
                "run_names": run_names,
                "summary": summary,
                "by_language": by_language,
                "queries": results,
            }
    finally:
        await container.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True)
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path("evals/evidence/evidence_eval_v2.jsonl"),
    )
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--candidate-k", type=int, default=20)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--summary-only", action="store_true")
    parser.add_argument("--include-hybrid", action="store_true")
    args = parser.parse_args()
    if args.top_k < 1 or args.candidate_k < args.top_k:
        parser.error("candidate-k must be >= top-k >= 1")
    payload = asyncio.run(
        run(
            workspace_id=args.workspace,
            dataset_path=args.dataset,
            top_k=args.top_k,
            candidate_k=args.candidate_k,
            include_hybrid=args.include_hybrid,
        ),
        loop_factory=asyncio.SelectorEventLoop,
    )
    presented = (
        {key: value for key, value in payload.items() if key != "queries"}
        if args.summary_only
        else payload
    )
    serialized = json.dumps(presented, ensure_ascii=False, indent=2)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized + "\n", encoding="utf-8")
    else:
        print(serialized)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
