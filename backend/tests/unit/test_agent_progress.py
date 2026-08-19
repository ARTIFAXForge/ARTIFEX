from __future__ import annotations

import pytest
from pydantic import ValidationError

from artifex.agent.progress import AgentProgressPayload


def test_progress_payload_is_bounded_and_redacted() -> None:
    payload = AgentProgressPayload.model_validate(
        {
            "phase": "tool",
            "summary": "正在调用工具 analysis.read@1",
            "call_id": "call-1",
            "tool_name": "analysis.read",
            "tool_version": "1",
            "status": "started",
            "input_digest": "a" * 64,
            "risk_level": 1,
        }
    )

    dumped = payload.model_dump(mode="json", exclude_none=True)
    assert dumped["summary"] == "正在调用工具 analysis.read@1"
    assert "arguments" not in dumped
    assert "output" not in dumped


@pytest.mark.parametrize(
    "extra",
    [
        {"arguments": {"resume_text": "secret"}},
        {"output": {"ssn": "secret"}},
        {"error_code": "provider timed out with prompt=secret"},
    ],
)
def test_progress_payload_rejects_raw_or_unbounded_fields(
    extra: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        AgentProgressPayload.model_validate(
            {
                "phase": "tool",
                "summary": "工具调用已完成",
                **extra,
            }
        )
