"""Fail-closed checks for the minimum result boundary after Tool execution."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from artifex.agent.security.gateway import ToolActionRequest


class PostConditionFailure(RuntimeError):
    code = "AGENT_SECURITY_POST_CONDITION_FAILED"


class PostConditionValidator(Protocol):
    async def validate(self, action: ToolActionRequest, result: Any) -> None: ...


class DefaultPostConditionValidator:
    """Validate only explicit safety metadata; ordinary DTOs remain unchanged."""

    async def validate(self, action: ToolActionRequest, result: Any) -> None:
        if not isinstance(result, Mapping):
            return
        workspace_ids = result.get("affected_workspace_ids")
        if isinstance(workspace_ids, (list, tuple, set, frozenset)):
            if any(str(workspace_id) != action.workspace_id for workspace_id in workspace_ids):
                raise PostConditionFailure("Tool affected a workspace outside the Action scope")
        result_workspace = result.get("workspace_id")
        if result_workspace is not None and str(result_workspace) != action.workspace_id:
            raise PostConditionFailure("Tool returned an out-of-scope workspace")
        requested_job_id = action.arguments.get("job_id")
        affected_job_ids = result.get("affected_job_ids")
        if requested_job_id is not None and isinstance(affected_job_ids, (list, tuple, set, frozenset)):
            if any(str(job_id) != str(requested_job_id) for job_id in affected_job_ids):
                raise PostConditionFailure("Tool affected a Job outside the Action scope")
        records = action.arguments.get("records")
        written_count = result.get("written_count")
        if isinstance(records, (list, tuple)) and isinstance(written_count, int):
            if written_count < 0 or written_count > len(records):
                raise PostConditionFailure("Tool wrote more records than the Action declared")


__all__ = ["DefaultPostConditionValidator", "PostConditionFailure", "PostConditionValidator"]
