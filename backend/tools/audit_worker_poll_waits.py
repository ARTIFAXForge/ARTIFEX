"""Verify Worker poll waits use the shared cancellation-aware primitive."""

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
    SOURCE_ROOT / "ingestion" / "import_worker.py",
    SOURCE_ROOT / "ingestion" / "resume_worker.py",
)
REMOVED_METHODS = {"_wait_for_next_poll", "_wait_for_stop"}
CHECKS = (
    "tests/unit/test_async_wait.py",
    "tests/unit/test_agent_worker.py",
    "tests/unit/test_graph_projection_worker.py",
    "tests/unit/test_graph_sync_worker.py",
    "tests/unit/test_resumes.py::test_resume_worker_continues_after_claim_and_processing_failures",
)


def verify_duplicate_poll_waits_are_absent() -> None:
    duplicate_methods: list[str] = []
    shared_helper_imports = 0
    for path in WORKER_PATHS:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                node.name in REMOVED_METHODS
            ):
                duplicate_methods.append(
                    f"{path.relative_to(BACKEND_ROOT)}:{node.lineno}:{node.name}"
                )
            if isinstance(node, ast.ImportFrom) and (
                node.module == "artifex.core.async_wait"
            ):
                shared_helper_imports += 1
    if duplicate_methods:
        raise AssertionError(
            "duplicate Worker poll waits remain: " + ", ".join(duplicate_methods)
        )
    if shared_helper_imports != len(WORKER_PATHS):
        raise AssertionError(
            "every audited Worker must import the shared wait primitive: "
            f"expected={len(WORKER_PATHS)}, actual={shared_helper_imports}"
        )
    print(
        json.dumps(
            {
                "duplicate_poll_wait_methods": 0,
                "workers_using_shared_helper": shared_helper_imports,
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    verify_duplicate_poll_waits_are_absent()
    raise SystemExit(run_regression_audit("worker_poll_waits", CHECKS))
