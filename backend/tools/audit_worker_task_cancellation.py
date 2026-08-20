"""Verify equivalent Worker task cancellation paths share one primitive."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from _audit_regressions import run_regression_audit


BACKEND_ROOT = Path(__file__).resolve().parents[1]
WORKER_PATHS = (
    BACKEND_ROOT / "src" / "artifex" / "ingestion" / "import_worker.py",
    BACKEND_ROOT / "src" / "artifex" / "graph" / "projection_worker.py",
    BACKEND_ROOT / "src" / "artifex" / "graph" / "sync_worker.py",
)
CHECKS = (
    "tests/unit/test_async_wait.py",
    "tests/unit/test_graph_projection_worker.py",
    "tests/unit/test_graph_sync_worker.py",
    "tests/unit/test_extraction.py::test_import_worker_cancellation_releases_item_and_task_leases",
)


def verify_duplicate_cancellation_helpers_are_absent() -> None:
    duplicates: list[str] = []
    shared_imports = 0
    for path in WORKER_PATHS:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                node.name == "_cancel_background_task"
            ):
                duplicates.append(f"{path.relative_to(BACKEND_ROOT)}:{node.lineno}")
            if isinstance(node, ast.ImportFrom) and (
                node.module == "artifex.core.async_wait"
                and any(alias.name == "cancel_and_wait" for alias in node.names)
            ):
                shared_imports += 1
    if duplicates:
        raise AssertionError(
            "duplicate cancellation helpers remain: " + ", ".join(duplicates)
        )
    if shared_imports != len(WORKER_PATHS):
        raise AssertionError(
            "audited Workers must import cancel_and_wait: "
            f"expected={len(WORKER_PATHS)}, actual={shared_imports}"
        )
    print(
        json.dumps(
            {
                "duplicate_cancellation_helpers": 0,
                "workers_using_shared_helper": shared_imports,
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    verify_duplicate_cancellation_helpers_are_absent()
    raise SystemExit(run_regression_audit("worker_task_cancellation", CHECKS))
