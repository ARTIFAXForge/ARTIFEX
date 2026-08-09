from __future__ import annotations

from dataclasses import dataclass

from artifex.identity.permissions import WorkspaceRole


@dataclass(frozen=True, slots=True)
class Principal:
    auth_kind: str
    actor_id: str
    user_id: str | None = None
    session_id: str | None = None
    api_key_id: str | None = None
    bootstrap_restricted: bool = False

    @property
    def audit_actor_type(self) -> str:
        if self.auth_kind == "api_key":
            return "api_key"
        if self.auth_kind == "development":
            return "development"
        return "user"


@dataclass(frozen=True, slots=True)
class WorkspaceContext:
    workspace_id: str
    organization_id: str
    role: WorkspaceRole
    reviewer_can_run_agent: bool


__all__ = ["Principal", "WorkspaceContext"]
