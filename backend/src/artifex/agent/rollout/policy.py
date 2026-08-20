"""Per-workspace Agent rollout stages and transition rules.

Rollout follows ``shadow -> ask_me -> review_for_me -> full_access``. Stages
may be skipped forward, but never backward implicitly: moving back requires an
explicit demote, which is what the :class:`RolloutDecider` produces when
observability metrics or compliance gates fail.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from artifex.agent.contracts import SupervisionMode


ROLLOUT_STATE_SCHEMA_VERSION = "artifex-agent-rollout/1.0"


class RolloutStage(StrEnum):
    SHADOW = "shadow"
    ASK_ME = "ask_me"
    REVIEW_FOR_ME = "review_for_me"
    FULL_ACCESS = "full_access"


_STAGE_ORDER = (
    RolloutStage.SHADOW,
    RolloutStage.ASK_ME,
    RolloutStage.REVIEW_FOR_ME,
    RolloutStage.FULL_ACCESS,
)


class RolloutPolicyError(ValueError):
    """A transition violates the rollout policy."""


class WorkspaceRolloutState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workspace_id: str
    stage: RolloutStage = RolloutStage.SHADOW
    updated_at: datetime
    updated_by: str | None = None
    reason: str | None = None
    gate_evidence: dict[str, bool] = {}


class RolloutPolicy:
    """Stage ordering and the compliance gates each stage requires."""

    def allowed_transition(self, current: RolloutStage, target: RolloutStage) -> bool:
        return _STAGE_ORDER.index(target) >= _STAGE_ORDER.index(current)

    def require_gates(self, stage: RolloutStage) -> tuple[str, ...]:
        if stage is RolloutStage.FULL_ACCESS:
            return (
                "hitl",
                "audit_retention",
                "model_attribution",
                "r3_disabled",
            )
        if stage is RolloutStage.REVIEW_FOR_ME:
            return ("hitl", "r3_disabled")
        return ()

    def allowed_modes(self, stage: RolloutStage) -> tuple[SupervisionMode, ...]:
        if stage is RolloutStage.FULL_ACCESS:
            return (
                SupervisionMode.ASK_ME,
                SupervisionMode.REVIEW_FOR_ME,
                SupervisionMode.FULL_ACCESS,
            )
        if stage is RolloutStage.REVIEW_FOR_ME:
            return (SupervisionMode.ASK_ME, SupervisionMode.REVIEW_FOR_ME)
        return (SupervisionMode.ASK_ME,)


class RolloutStateStore:
    """JSONL persistence for per-workspace rollout state (no DB migration)."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def load_all(self) -> dict[str, WorkspaceRolloutState]:
        if not self._path.exists():
            return {}
        states: dict[str, WorkspaceRolloutState] = {}
        for line_no, raw in enumerate(
            self._path.read_text(encoding="utf-8").splitlines(),
            start=1,
        ):
            if not raw.strip():
                continue
            try:
                state = WorkspaceRolloutState.model_validate_json(raw)
            except ValueError as error:
                raise RolloutPolicyError(
                    f"rollout 状态文件第 {line_no} 行非法: {error}"
                ) from error
            states[state.workspace_id] = state
        return states

    def get(self, workspace_id: str) -> WorkspaceRolloutState:
        return self.load_all().get(
            workspace_id,
            WorkspaceRolloutState(
                workspace_id=workspace_id,
                updated_at=datetime.now(UTC),
            ),
        )

    def upsert(self, state: WorkspaceRolloutState) -> None:
        states = self.load_all()
        states[state.workspace_id] = state
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("w", encoding="utf-8") as handle:
            for item in sorted(states.values(), key=lambda s: s.workspace_id):
                handle.write(
                    json.dumps(
                        item.model_dump(mode="json"),
                        ensure_ascii=False,
                    )
                    + "\n"
                )


__all__ = [
    "ROLLOUT_STATE_SCHEMA_VERSION",
    "RolloutPolicy",
    "RolloutPolicyError",
    "RolloutStage",
    "RolloutStateStore",
    "WorkspaceRolloutState",
]
