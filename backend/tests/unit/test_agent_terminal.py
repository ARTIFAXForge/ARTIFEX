import pytest

from artifex.agent.terminal import (
    TerminalTransitionError,
    resolve_terminal_state,
    validate_terminal_transition,
)


def test_failed_tool_cannot_become_completed_from_planner_final() -> None:
    result = resolve_terminal_state(
        {
            "observations": [
                {"status": "failed", "error_code": "TOOL_BACKEND_ERROR"}
            ]
        },
        proposed_final_response="工具失败，但我已经完成了。",
    )

    assert result == {
        "terminal_reason": "failed",
        "final_response": None,
        "error_code": "TOOL_BACKEND_ERROR",
    }


def test_pending_approval_cannot_become_completed_from_planner_final() -> None:
    result = resolve_terminal_state(
        {"pending_action": {"action_id": "action-1"}},
        proposed_final_response="已完成。",
    )

    assert result["terminal_reason"] is None
    assert result["final_response"] is None


def test_valid_final_requires_non_empty_response() -> None:
    result = resolve_terminal_state({}, proposed_final_response="  ")

    assert result["terminal_reason"] == "failed"
    assert result["error_code"] == "AGENT_COMPLETION_BOUNDARY_INVALID"


def test_clean_final_can_be_completed() -> None:
    result = resolve_terminal_state({}, proposed_final_response="已完成。")

    assert result == {
        "terminal_reason": "completed",
        "final_response": "已完成。",
        "error_code": None,
    }


def test_resolved_approval_observation_does_not_strand_completion() -> None:
    result = resolve_terminal_state(
        {
            "observations": [
                {"status": "waiting_human", "error_code": "APPROVAL_REQUIRED"},
                {"status": "succeeded", "output": {"import_id": "imp_1"}},
            ]
        },
        proposed_final_response="已完成导入。",
    )

    assert result["terminal_reason"] == "completed"


def test_transition_guard_rejects_pending_approval_to_completed() -> None:
    with pytest.raises(TerminalTransitionError):
        validate_terminal_transition(
            "waiting_decision",
            "completed",
            {"pending_action": {"action_id": "action-1"}},
        )


def test_transition_guard_accepts_clean_running_to_completed() -> None:
    validate_terminal_transition("running", "completed", {})


def test_historical_failure_does_not_hide_later_success() -> None:
    result = resolve_terminal_state(
        {
            "observations": [
                {"status": "failed", "error_code": "TOOL_TIMEOUT"},
                {"status": "succeeded", "output": {"items": []}},
            ]
        },
        proposed_final_response="查询完成。",
    )

    assert result["terminal_reason"] == "completed"
