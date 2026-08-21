"""Verify known backend static-analysis findings stay removed."""

from __future__ import annotations

import ast
import json
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _imports_name(path: Path, name: str) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return any(
        isinstance(node, ast.Import)
        and any(alias.name == name for alias in node.names)
        for node in tree.body
    )


def _function_has_argument(path: Path, function_name: str, argument: str) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
            node.name == function_name
        ):
            return argument in {
                item.arg
                for item in [*node.args.args, *node.args.kwonlyargs]
            }
    raise AssertionError(f"function not found: {function_name}")


if __name__ == "__main__":
    checks = {
        "run_dev_unused_selectors_removed": not _imports_name(
            BACKEND_ROOT / "run_dev.py",
            "selectors",
        ),
        "revision_response_unused_parameter_removed": not _function_has_argument(
            BACKEND_ROOT / "src/artifex/api/routers/extractions.py",
            "_revision_response",
            "response_model",
        ),
    }
    result = {
        "audit": "backend_static_cleanliness",
        "checks": checks,
        "passed": all(checks.values()),
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    raise SystemExit(0 if result["passed"] else 1)
