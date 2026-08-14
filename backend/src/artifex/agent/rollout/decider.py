"""Rollout decisions from observability metrics plus compliance gates.

The decider never promotes a workspace implicitly; it only answers three
questions: which supervision modes the current stage allows, whether the
compliance gates for the next stage pass, and whether the observability
summary triggers an automatic rollback (cost per accepted outcome above
budget, or success rate below the floor).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from artifex.agent.observability.aggregate import ObservationSummary
from artifex.agent.rollout.gates import ComplianceReporter
from artifex.agent.rollout.policy import (
    RolloutPolicy,
    RolloutStage,
    WorkspaceRolloutState,
)


@dataclass(frozen=True, slots=True)
class RolloutDecision:
    workspace_id: str
    stage: RolloutStage
    compliance_passed: bool
    rollback: bool
    rollback_reasons: tuple[str, ...]
    gate_failures: tuple[str, ...]
    action: Literal["promote", "hold", "rollback", "blocked"]


class RolloutDecider:
    """Compute the safe action for one workspace given current evidence."""

    def __init__(
        self,
        *,
        policy: RolloutPolicy | None = None,
        compliance: ComplianceReporter | None = None,
        max_cost_per_accepted_usd: Decimal = Decimal("5"),
        min_success_rate: float = 0.7,
    ) -> None:
        self._policy = policy or RolloutPolicy()
        self._compliance = compliance
        self._max_cost = max_cost_per_accepted_usd
        self._min_success = min_success_rate

    def decide(
        self,
        state: WorkspaceRolloutState,
        summary: ObservationSummary | None = None,
    ) -> RolloutDecision:
        failures: list[str] = []
        rollback_reasons: list[str] = []
        next_index = _STAGE_ORDER.index(state.stage) + 1
        # promote() 校验的是目标阶段门禁，这里保持同一口径，
        # 避免 decide 建议 promote 但 promote 被门禁拒绝。
        target = (
            _STAGE_ORDER[next_index]
            if next_index < len(_STAGE_ORDER)
            else state.stage
        )

        if self._compliance is not None:
            required = self._policy.require_gates(target)
            failures = [
                result.gate_id
                for result in self._compliance.check_all()
                if not result.passed and result.gate_id in required
            ]

        if summary is not None:
            if (
                summary.cost_per_accepted_usd is not None
                and summary.cost_per_accepted_usd > self._max_cost
            ):
                rollback_reasons.append(
                    f"每个被采纳结果成本 {summary.cost_per_accepted_usd:.4f} USD "
                    f"> 预算 {self._max_cost} USD"
                )
            if (
                summary.success_rate is not None
                and summary.success_rate < self._min_success
            ):
                rollback_reasons.append(
                    f"成功率 {summary.success_rate * 100:.2f}% "
                    f"< 下限 {self._min_success * 100:.2f}%"
                )

        if failures:
            return RolloutDecision(
                workspace_id=state.workspace_id,
                stage=state.stage,
                compliance_passed=False,
                rollback=False,
                rollback_reasons=(),
                gate_failures=tuple(failures),
                action="blocked",
            )

        if rollback_reasons:
            return RolloutDecision(
                workspace_id=state.workspace_id,
                stage=state.stage,
                compliance_passed=True,
                rollback=True,
                rollback_reasons=tuple(rollback_reasons),
                gate_failures=(),
                action="rollback",
            )

        if next_index >= len(_STAGE_ORDER):
            return RolloutDecision(
                workspace_id=state.workspace_id,
                stage=state.stage,
                compliance_passed=True,
                rollback=False,
                rollback_reasons=(),
                gate_failures=(),
                action="hold",
            )
        return RolloutDecision(
            workspace_id=state.workspace_id,
            stage=state.stage,
            compliance_passed=True,
            rollback=False,
            rollback_reasons=(),
            gate_failures=(),
            action="promote",
        )

    def promote(
        self,
        state: WorkspaceRolloutState,
        *,
        actor: str,
        reason: str,
    ) -> WorkspaceRolloutState:
        next_index = _STAGE_ORDER.index(state.stage) + 1
        if next_index >= len(_STAGE_ORDER):
            return state
        target = _STAGE_ORDER[next_index]
        required = self._policy.require_gates(target)
        if self._compliance is not None and not self._compliance.passed_for(
            target,
            required,
        ):
            raise RolloutGateBlockedError(target, required)
        return WorkspaceRolloutState(
            workspace_id=state.workspace_id,
            stage=target,
            updated_at=datetime.now(UTC),
            updated_by=actor,
            reason=reason,
            gate_evidence=dict(state.gate_evidence),
        )

    def rollback(
        self,
        state: WorkspaceRolloutState,
        *,
        actor: str,
        reason: str,
    ) -> WorkspaceRolloutState:
        previous_index = _STAGE_ORDER.index(state.stage) - 1
        previous = (
            _STAGE_ORDER[previous_index] if previous_index >= 0 else state.stage
        )
        return WorkspaceRolloutState(
            workspace_id=state.workspace_id,
            stage=previous,
            updated_at=datetime.now(UTC),
            updated_by=actor,
            reason=reason,
            gate_evidence=dict(state.gate_evidence),
        )


class RolloutGateBlockedError(RuntimeError):
    """A promote was rejected because the target stage's gates failed."""

    def __init__(self, stage: RolloutStage, required: tuple[str, ...]) -> None:
        super().__init__(f"晋升到 {stage} 需要合规门禁通过: {', '.join(required)}")
        self.stage = stage
        self.required = required


_STAGE_ORDER = (
    RolloutStage.SHADOW,
    RolloutStage.ASK_ME,
    RolloutStage.REVIEW_FOR_ME,
    RolloutStage.FULL_ACCESS,
)


__all__ = [
    "RolloutDecision",
    "RolloutDecider",
    "RolloutGateBlockedError",
]
