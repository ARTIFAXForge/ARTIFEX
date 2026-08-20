"""Verify background retry schedules share one validated backoff policy."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from _audit_regressions import run_regression_audit


BACKEND_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = BACKEND_ROOT / "src" / "artifex"
WORKER_PATHS = (
    SOURCE_ROOT / "agent" / "worker.py",
    SOURCE_ROOT / "graph" / "projection_worker.py",
    SOURCE_ROOT / "graph" / "sync_worker.py",
    SOURCE_ROOT / "ontology" / "skill_resolution_worker.py",
)
CHECKS = (
    "tests/unit/test_retry.py",
    "tests/unit/test_agent_worker.py",
    "tests/unit/test_graph_projection_worker.py",
    "tests/unit/test_graph_sync_worker.py",
    "tests/unit/test_skill_resolution_worker.py",
)


def verify_duplicate_backoff_formulas_are_absent() -> None:
    retry_methods: list[str] = []
    power_formulas: list[str] = []
    shared_imports = 0
    for path in WORKER_PATHS:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                node.name == "_retry_delay"
            ):
                retry_methods.append(f"{path.relative_to(BACKEND_ROOT)}:{node.lineno}")
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
                power_formulas.append(
                    f"{path.relative_to(BACKEND_ROOT)}:{node.lineno}"
                )
            if isinstance(node, ast.ImportFrom) and (
                node.module == "artifex.core.retry"
                and any(
                    alias.name == "capped_exponential_backoff"
                    for alias in node.names
                )
            ):
                shared_imports += 1
    if retry_methods or power_formulas:
        raise AssertionError(
            "duplicate retry backoff remains: "
            + ", ".join([*retry_methods, *power_formulas])
        )
    if shared_imports != len(WORKER_PATHS):
        raise AssertionError(
            "audited Workers must import the shared backoff policy: "
            f"expected={len(WORKER_PATHS)}, actual={shared_imports}"
        )
    print(
        json.dumps(
            {
                "duplicate_retry_formulas": 0,
                "workers_using_shared_policy": shared_imports,
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    verify_duplicate_backoff_formulas_are_absent()
    raise SystemExit(run_regression_audit("retry_backoff", CHECKS))
