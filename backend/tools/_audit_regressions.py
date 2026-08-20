"""Shared runner for one-problem backend regression audit scripts."""

from __future__ import annotations

from collections.abc import Sequence
import json
import os
from pathlib import Path

import pytest


BACKEND_ROOT = Path(__file__).resolve().parents[1]


def run_regression_audit(name: str, checks: Sequence[str]) -> int:
    if not checks:
        raise ValueError("audit requires at least one regression check")
    os.environ.setdefault("ARTIFEX_LOG_FILE_ENABLED", "false")
    previous_cwd = Path.cwd()
    try:
        os.chdir(BACKEND_ROOT)
        exit_code = pytest.main(["-q", *checks])
    finally:
        os.chdir(previous_cwd)
    report = {
        "audit": name,
        "checks": list(checks),
        "passed": exit_code == pytest.ExitCode.OK,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return int(exit_code)


__all__ = ["run_regression_audit"]
