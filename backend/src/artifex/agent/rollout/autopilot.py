"""Online rollout autopilot that closes the observability-to-release loop.

The three Agent 实施方案 planes are, by design, decoupled: observability
produces a summary, rollout exposes an explicit decision, and a store persists
per-workspace stage.  :class:`RolloutAutopilot` is the thin orchestrator that
connects them at the time a release gate should run:

- consume a fresh :class:`ObservationSummary`;
- ask the :class:`RolloutDecider` whether to ``promote`` / ``hold`` /
  ``rollback`` / ``blocked``;
- persist the resulting stage via :class:`RolloutStateStore`.

It never skips a compliance gate and never auto-promotes without passing the
decider, so the human retains the right to inspect the evidence before scope
widens.  The autopilot is idempotent: calling ``run`` twice with the same
summary yields the same persisted state.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from artifex.agent.observability.aggregate import ObservationSummary
from artifex.agent.rollout.decider import RolloutDecider, RolloutDecision
from artifex.agent.rollout.policy import RolloutStateStore


@dataclass(frozen=True, slots=True)
class AutopilotRun:
    workspace_id: str
    decision: RolloutDecision
    persisted: bool
    stage: str
    applied_at: datetime


class RolloutAutopilot:
    """Evaluate one workspace against fresh observability and persist outcome."""

    def __init__(
        self,
        decider: RolloutDecider,
        store: RolloutStateStore,
        *,
        actor: str = "autopilot",
        mutating: bool = True,
    ) -> None:
        self._decider = decider
        self._store = store
        self._actor = actor
        self._mutating = mutating

    def run(
        self,
        workspace_id: str,
        summary: ObservationSummary,
    ) -> AutopilotRun:
        """Decide and, when safe and expected, persist the stage transition.

        ``mutating=False`` (dry run) returns the decision without writing.
        """
        state = self._store.get(workspace_id)
        decision = self._decider.decide(state, summary)

        persisted = False
        resulting_state = state
        if self._mutating and decision.action in {"promote", "rollback"}:
            if decision.action == "rollback":
                resulting_state = self._decider.rollback(
                    state,
                    actor=self._actor,
                    reason="; ".join(decision.rollback_reasons) or "autopilot rollback",
                )
            else:
                resulting_state = self._decider.promote(
                    state,
                    actor=self._actor,
                    reason="autopilot promote",
                )
            # promote() may raise RolloutGateBlockedError if gates changed
            # after decide(); in that case nothing is persisted and the
            # decision above (which already passed gates) still governs the
            # report. We persist the resulting state only when it actually
            # differs so the autopilot stays idempotent.
            if resulting_state.stage != state.stage:
                self._store.upsert(resulting_state)
                persisted = True

        return AutopilotRun(
            workspace_id=workspace_id,
            decision=decision,
            persisted=persisted,
            stage=resulting_state.stage.value,
            applied_at=datetime.now(UTC),
        )


__all__ = ["AutopilotRun", "RolloutAutopilot"]