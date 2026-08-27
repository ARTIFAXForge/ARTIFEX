"""Evaluate saved Evidence retrieval runs against the checked-in gold set.

Usage: uv run python tools/evaluate_evidence_metrics.py --results exports/run.json
"""

import argparse
import json
from pathlib import Path

from artifex.evaluation.evidence_retrieval import evaluate_ranked_ids


def _load_jsonl(path: Path) -> dict[str, dict]:
    return {
        row["query_id"]: row
        for row in (
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path("evals/evidence/evidence_eval_v2.jsonl"),
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    gold = _load_jsonl(args.dataset)
    saved = json.loads(args.results.read_text(encoding="utf-8"))
    rows = []
    by_run: dict[str, list[dict[str, float | int]]] = {}
    for query in saved.get("queries", []):
        gold_row = gold.get(query["query_id"])
        if gold_row is None:
            continue
        for run_name, run in query.get("runs", {}).items():
            metrics = evaluate_ranked_ids(
                run.get("returned_evidence_ids", []),
                gold_row["relevant_evidence_ids"],
            ).as_dict()
            rows.append({"query_id": query["query_id"], "run": run_name, **metrics})
            by_run.setdefault(run_name, []).append(metrics)
    summary = {
        name: {
            key: sum(item[key] for item in metrics) / len(metrics) for key in metrics[0]
        }
        for name, metrics in by_run.items()
        if metrics
    }
    payload = {"dataset": str(args.dataset), "summary": summary, "queries": rows}
    serialized = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(serialized + "\n", encoding="utf-8")
    else:
        print(serialized)


if __name__ == "__main__":
    main()
