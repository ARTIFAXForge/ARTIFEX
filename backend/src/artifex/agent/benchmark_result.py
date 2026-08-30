"""Stable classification for live Agent benchmark outcomes."""

from __future__ import annotations


def classify_benchmark_result(
    *,
    passed: bool,
    actual_status: str | None,
    error_code: str | None,
    classification: str | None = None,
) -> str:
    """Separate Agent behavior, Runtime, Provider, and coverage outcomes."""

    if classification in {"requires_fault_injector", "not_covered"}:
        return "not_covered"
    if classification in {"fixture_missing", "missing_durable_run"}:
        return "fixture_unavailable"
    if passed:
        return "pass"
    code = (error_code or "").upper()
    if code.startswith(("PLANNER_PROVIDER_", "PROVIDER_")) or code in {
        "PLANNER_TIMEOUT",
        "PLANNER_RATE_LIMITED",
        "PLANNER_PROVIDER_ERROR",
        "PLANNER_PROVIDER_UNAVAILABLE",
        "PLANNER_PROVIDER_RATE_LIMITED",
        "PLANNER_PROVIDER_AUTHENTICATION_FAILED",
        "PLANNER_PROVIDER_PERMISSION_DENIED",
    }:
        return "fail_provider"
    if (
        code.startswith(("AGENT_RUN_", "AGENT_CHECKPOINT_", "AGENT_LEASE_"))
        or code in {"AGENT_COMPLETION_BOUNDARY_INVALID", "AGENT_TOOL_RESULT_BLOCKED"}
        or actual_status in {"harness_error", "harness_timeout"}
    ):
        return "fail_runtime"
    return "fail_agent"


__all__ = ["classify_benchmark_result"]
