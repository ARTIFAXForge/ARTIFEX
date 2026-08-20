"""Verify evaluation pipelines share one Jaccard similarity definition."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from _audit_regressions import run_regression_audit


BACKEND_ROOT = Path(__file__).resolve().parents[1]
MODULE_PATHS = (
    BACKEND_ROOT / "src" / "artifex" / "evaluation" / "dataset_builder.py",
    BACKEND_ROOT / "src" / "artifex" / "evaluation" / "dataset_clustering.py",
)
CHECKS = (
    "tests/unit/test_similarity.py",
    "tests/unit/test_extraction_dataset.py::test_near_duplicate_cluster_never_crosses_splits",
    "tests/unit/test_extraction_dataset.py::test_builder_supports_optional_repeat_consistency",
)


def verify_duplicate_jaccard_functions_are_absent() -> None:
    duplicates: list[str] = []
    shared_imports = 0
    for path in MODULE_PATHS:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                node.name == "_jaccard"
            ):
                duplicates.append(f"{path.relative_to(BACKEND_ROOT)}:{node.lineno}")
            if isinstance(node, ast.ImportFrom) and (
                node.module == "similarity"
                and node.level == 1
                and any(alias.name == "jaccard_similarity" for alias in node.names)
            ):
                shared_imports += 1
    if duplicates:
        raise AssertionError("duplicate Jaccard functions remain: " + ", ".join(duplicates))
    if shared_imports != len(MODULE_PATHS):
        raise AssertionError(
            "audited evaluation modules must import shared similarity: "
            f"expected={len(MODULE_PATHS)}, actual={shared_imports}"
        )
    print(
        json.dumps(
            {
                "duplicate_jaccard_functions": 0,
                "modules_using_shared_similarity": shared_imports,
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    verify_duplicate_jaccard_functions_are_absent()
    raise SystemExit(run_regression_audit("evaluation_similarity", CHECKS))
