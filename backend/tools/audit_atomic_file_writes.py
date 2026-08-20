"""Verify backend atomic file writes share one failure-safe implementation."""

from __future__ import annotations

import ast
from pathlib import Path

from _audit_regressions import run_regression_audit


BACKEND_ROOT = Path(__file__).resolve().parents[1]
REMOVED_HELPERS = {
    "src/artifex/evaluation/dataset_io.py": {"_atomic_write"},
    "src/artifex/evaluation/dataset_export.py": {"_atomic_text"},
    "src/artifex/evaluation/label_studio/service.py": {"_atomic_lines"},
}
CHECKS = (
    "tests/unit/test_atomic_files.py",
    "tests/unit/test_extraction_dataset.py",
    "tests/unit/test_label_studio_dataset.py",
    "tests/unit/test_reclassify_training_labels.py",
    "tests/unit/test_resumes.py::test_service_accepts_images_with_real_storage",
)


def verify_duplicate_writers_are_absent() -> None:
    stale: list[str] = []
    for relative_path, names in REMOVED_HELPERS.items():
        path = BACKEND_ROOT / relative_path
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name in names
            ):
                stale.append(f"{relative_path}:{node.lineno}:{node.name}")
    if stale:
        raise AssertionError("duplicate atomic writers remain: " + ", ".join(stale))


if __name__ == "__main__":
    verify_duplicate_writers_are_absent()
    raise SystemExit(run_regression_audit("atomic_file_writes", CHECKS))
