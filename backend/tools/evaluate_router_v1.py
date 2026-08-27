"""Evaluate deterministic Phase 7 routing without invoking retrieval backends."""

from __future__ import annotations

import json
from pathlib import Path

from artifex.rag.unified_retrieval import RuleQueryRouter


def evaluate(path: Path) -> dict[str, float | int]:
    router = RuleQueryRouter()
    total = exact = under = over = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        expected = set(item["expected_routes"])
        actual = {route.value for route in router.route(item["query"]).routes}
        total += 1
        exact += int(actual == expected)
        under += int(bool(expected - actual))
        over += int(bool(actual - expected))
    return {
        "total": total,
        "exact_route_accuracy": exact / total if total else 0.0,
        "under_routing_rate": under / total if total else 0.0,
        "over_routing_rate": over / total if total else 0.0,
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(Path(__file__).parents[1] / "evals/retrieval/router_eval_v1.jsonl"), ensure_ascii=False))
