"""Run the fixed Phase 5 Evidence evaluation through the live HTTP API."""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean, quantiles
from urllib.request import Request, urlopen


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    return quantiles(values, n=100, method="inclusive")[int(p) - 1]


def metrics(ids: list[str], relevant: set[str], top_k: int) -> dict[str, object]:
    hits = [rank for rank, evidence_id in enumerate(ids, 1) if evidence_id in relevant]
    hits5 = [rank for rank in hits if rank <= 5]
    hits10 = [rank for rank in hits if rank <= 10]
    return {
        "recall_at_5": len(hits5) / len(relevant) if relevant else 0.0,
        "recall_at_10": len(hits10) / len(relevant) if relevant else 0.0,
        "mrr": 1 / hits[0] if hits else 0.0,
        "precision_at_5": len(hits5) / 5,
        "hit_count_at_5": len(hits5),
        "returned_evidence_ids": ids[:top_k],
    }


def request(base_url: str, workspace_id: str, query: str, top_k: int) -> tuple[int, dict, float]:
    body = json.dumps({
        "workspace_id": workspace_id,
        "query": query,
        "top_k": top_k,
        "retrieval_mode": "hybrid",
    }).encode()
    started = time.perf_counter()
    response = urlopen(Request(
        f"{base_url.rstrip('/')}/api/v1/evidence/search",
        data=body,
        headers={"Content-Type": "application/json", "X-Workspace-ID": workspace_id},
        method="POST",
    ), timeout=180)
    return response.status, json.loads(response.read()), round((time.perf_counter() - started) * 1000)


def summarize(rows: list[dict]) -> dict[str, object]:
    numeric = ("recall_at_5", "recall_at_10", "mrr", "precision_at_5", "average_confidence_at_5")
    return {
        **{key: mean(float(row[key]) for row in rows) for key in numeric},
        "p50_total_latency_ms": percentile([float(row["total_latency_ms"]) for row in rows], 50),
        "p95_total_latency_ms": percentile([float(row["total_latency_ms"]) for row in rows], 95),
        "failure_count": sum(bool(row["rerank_failed"]) for row in rows),
        "degraded_count": sum(bool(row["rerank_degraded"]) for row in rows),
        "http_success_count": sum(row["http_status"] == 200 for row in rows),
    }


def run(base_url: str, label: str, dataset: dict, output: Path) -> None:
    all_rows: list[dict] = []
    for item in dataset["queries"]:
        status, payload, latency = request(base_url, dataset["workspace_id"], item["query"], dataset["evaluation"]["top_k"])
        data = payload.get("data") or {}
        results = data.get("results") or []
        retrievals = [result.get("retrieval") or {} for result in results]
        ids = [result.get("evidence_id") for result in results]
        scores = [retrieval.get("rerank_score") for retrieval in retrievals if retrieval.get("rerank_score") is not None]
        ranks = [retrieval.get("rerank_rank") for retrieval in retrievals if retrieval.get("rerank_rank") is not None]
        confidence = [float(result["confidence"]) for result in results[:5] if result.get("confidence") is not None]
        all_rows.append({
            "query_id": item["query_id"],
            "query": item["query"],
            "http_status": status,
            "top5_evidence_ids": ids[:5],
            "rerank_score": scores,
            "rerank_rank": ranks,
            "rerank_failed": "rerank_failed" in str(data.get("degraded_mode") or ""),
            "rerank_degraded": "rerank_degraded" in str(data.get("degraded_mode") or ""),
            "degraded_mode": data.get("degraded_mode"),
            "total_latency_ms": latency,
            "metrics": metrics(ids, set(item["relevant_evidence_ids"]), dataset["evaluation"]["top_k"]),
            "average_confidence_at_5": mean(confidence) if confidence else 0.0,
            "result_count": len(results),
        })
    serialized_rows = []
    for row in all_rows:
        serialized_rows.append({**row, **row.pop("metrics")})
    payload = {
        "acceptance": "ARTIFEX Phase 5 Reranker HTTP Acceptance",
        "run": label,
        "base_url": base_url,
        "executed_at": datetime.now(UTC).isoformat(),
        "dataset_name": dataset["dataset_name"],
        "workspace_id": dataset["workspace_id"],
        "top_k": dataset["evaluation"]["top_k"],
        "summary": summarize(serialized_rows),
        "queries": serialized_rows,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"run": label, "output": str(output), "summary": payload["summary"]}, ensure_ascii=False))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--dataset", type=Path, default=Path("evals/evidence/evidence_eval_v1.jsonl"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    dataset = {
        "dataset_name": "artifex_evidence_eval_v1",
        "workspace_id": "ws_default",
        "evaluation": {"top_k": 5},
        "queries": [json.loads(line) for line in args.dataset.read_text(encoding="utf-8").splitlines() if line.strip()],
    }
    run(args.base_url, args.label, dataset, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
