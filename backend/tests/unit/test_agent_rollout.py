from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from artifex.agent.observability import ObservationAggregator
from artifex.agent.observability import ObservationSummary
from artifex.agent.observability import UsageRecord
from artifex.agent.rollout import (
    ComplianceConfig,
    ComplianceReporter,
    RolloutAutopilot,
    RolloutDecider,
    RolloutGateBlockedError,
    RolloutPolicy,
    RolloutStage,
    RolloutStateStore,
    WorkspaceRolloutState,
)

NOW = datetime(2026, 8, 13, 8, 0, tzinfo=UTC)


def _state(stage: RolloutStage = RolloutStage.SHADOW) -> WorkspaceRolloutState:
    return WorkspaceRolloutState(
        workspace_id="ws_default",
        stage=stage,
        updated_at=NOW,
        updated_by="admin",
        reason="测试",
    )


class TestRolloutPolicy:
    def test_forward_and_skip(self) -> None:
        policy = RolloutPolicy()
        assert policy.allowed_transition(RolloutStage.SHADOW, RolloutStage.ASK_ME)
        assert policy.allowed_transition(RolloutStage.SHADOW, RolloutStage.FULL_ACCESS)

    def test_backward_rejected(self) -> None:
        policy = RolloutPolicy()
        assert not policy.allowed_transition(RolloutStage.ASK_ME, RolloutStage.SHADOW)

    def test_gates_by_stage(self) -> None:
        policy = RolloutPolicy()
        assert policy.require_gates(RolloutStage.SHADOW) == ()
        assert policy.require_gates(RolloutStage.ASK_ME) == ()
        assert "hitl" in policy.require_gates(RolloutStage.REVIEW_FOR_ME)
        required = policy.require_gates(RolloutStage.FULL_ACCESS)
        assert {"hitl", "audit_retention", "model_attribution", "r3_disabled"} <= set(
            required
        )

    def test_allowed_modes(self) -> None:
        policy = RolloutPolicy()
        assert policy.allowed_modes(RolloutStage.SHADOW) == ("ask_me",)
        assert policy.allowed_modes(RolloutStage.REVIEW_FOR_ME) == (
            "ask_me",
            "review_for_me",
        )
        assert "full_access" in policy.allowed_modes(RolloutStage.FULL_ACCESS)


class TestComplianceReporter:
    def test_hitl_gate(self) -> None:
        reporter = ComplianceReporter(ComplianceConfig(hitl_enabled=False))
        result = reporter.check("hitl")
        assert result.passed is False

    def test_audit_retention_requires_3_years(self) -> None:
        reporter = ComplianceReporter(
            ComplianceConfig(audit_retention_days=365 * 3)
        )
        assert reporter.check("audit_retention").passed is True
        reporter = ComplianceReporter(ComplianceConfig(audit_retention_days=100))
        assert reporter.check("audit_retention").passed is False

    def test_unknown_gate_raises(self) -> None:
        reporter = ComplianceReporter(ComplianceConfig())
        with pytest.raises(KeyError):
            reporter.check("no_such_gate")

    def test_yaml_with_schema_version_loads(self) -> None:
        # agent_compliance.yaml 顶层含 schema_version，必须能通过严格模型校验
        config = ComplianceConfig.model_validate(
            {
                "schema_version": "artifex-agent-compliance/1.0",
                "hitl_enabled": False,
                "audit_retention_days": 0,
                "model_attributions": [],
                "sbom_path": None,
                "r3_tool_registered": False,
            }
        )
        assert config.schema_version == "artifex-agent-compliance/1.0"


class TestRolloutDecider:
    def _summary(self, *, cost_per_accepted: Decimal, success_rate: float):
        records = [
            UsageRecord(
                record_id="r1",
                occurred_at=NOW,
                workspace_id="ws_default",
                model="m1",
                provider="test",
                input_tokens=1000,
                output_tokens=100,
                accepted=True,
                outcome="succeeded",
            ),
            UsageRecord(
                record_id="r2",
                occurred_at=NOW,
                workspace_id="ws_default",
                model="m1",
                provider="test",
                input_tokens=1000,
                output_tokens=100,
                accepted=success_rate >= 1.0,
                outcome="succeeded" if success_rate >= 1.0 else "failed",
            ),
        ]
        from artifex.agent.observability import CostCalculator, PriceTable, TokenPrice

        calculator = CostCalculator(
            PriceTable(
                version="test/1.0",
                entries={
                    "test/m1": TokenPrice(
                        input_per_million=Decimal("1"),
                        output_per_million=Decimal("2"),
                    )
                },
            )
        )
        return ObservationAggregator(records, calculator).summarize()

    def test_promote_when_healthy(self) -> None:
        decider = RolloutDecider(
            max_cost_per_accepted_rmb=Decimal("5"),
            min_success_rate=0.7,
        )
        summary = self._summary(cost_per_accepted=Decimal("1"), success_rate=1.0)
        decision = decider.decide(_state(RolloutStage.SHADOW), summary)
        assert decision.action == "promote"
        assert decision.rollback is False

    def test_rollback_on_cost_over_budget(self) -> None:
        decider = RolloutDecider(
            max_cost_per_accepted_rmb=Decimal("0.001"),
            min_success_rate=0.0,
        )
        summary = self._summary(cost_per_accepted=Decimal("10"), success_rate=1.0)
        decision = decider.decide(_state(RolloutStage.ASK_ME), summary)
        assert decision.action == "rollback"
        assert bool(decision.rollback_reasons)

    def test_blocked_when_compliance_fails(self) -> None:
        compliance = ComplianceReporter(ComplianceConfig(hitl_enabled=False))
        decider = RolloutDecider(compliance=compliance)
        summary = self._summary(cost_per_accepted=Decimal("1"), success_rate=1.0)
        decision = decider.decide(_state(RolloutStage.REVIEW_FOR_ME), summary)
        assert decision.action == "blocked"
        assert "hitl" in decision.gate_failures

    def test_promote_requires_gates(self) -> None:
        compliance = ComplianceReporter(ComplianceConfig(hitl_enabled=False))
        decider = RolloutDecider(compliance=compliance)
        with pytest.raises(RolloutGateBlockedError):
            decider.promote(
                _state(RolloutStage.REVIEW_FOR_ME),
                actor="admin",
                reason="promote",
            )

    def test_decide_checks_next_stage_gates_like_promote(self) -> None:
        # REVIEW_FOR_ME 的当前门禁（hitl/r3_disabled）通过，但 FULL_ACCESS
        # 需要的 audit_retention/model_attribution 未配置：
        # decide 不得建议 promote（与 promote() 的拒绝口径一致）。
        compliance = ComplianceReporter(
            ComplianceConfig(
                hitl_enabled=True,
                audit_retention_days=100,
                model_attributions=(),
                r3_tool_registered=False,
            )
        )
        decider = RolloutDecider(compliance=compliance)
        summary = self._summary(cost_per_accepted=Decimal("1"), success_rate=1.0)
        decision = decider.decide(_state(RolloutStage.REVIEW_FOR_ME), summary)
        assert decision.action == "blocked"
        assert "audit_retention" in decision.gate_failures
        assert "model_attribution" in decision.gate_failures

    def test_demote(self) -> None:
        decider = RolloutDecider()
        state = decider.rollback(_state(RolloutStage.ASK_ME), actor="admin", reason="x")
        assert state.stage is RolloutStage.SHADOW


class TestRolloutStateStore:
    def test_upsert_and_load(self, tmp_path: Path) -> None:
        path = tmp_path / "state.jsonl"
        store = RolloutStateStore(path)
        store.upsert(_state(RolloutStage.ASK_ME))
        store.upsert(
            WorkspaceRolloutState(
                workspace_id="ws_b",
                stage=RolloutStage.SHADOW,
                updated_at=NOW,
            )
        )
        loaded = store.load_all()
        assert loaded["ws_default"].stage is RolloutStage.ASK_ME
        assert loaded["ws_b"].stage is RolloutStage.SHADOW

    def test_get_defaults_shadow(self, tmp_path: Path) -> None:
        store = RolloutStateStore(tmp_path / "state.jsonl")
        state = store.get("ws_unknown")
        assert state.stage is RolloutStage.SHADOW


class TestRolloutAutopilot:
    def _decider(
        self,
        *,
        max_cost: Decimal = Decimal("5"),
        min_success: float = 0.7,
    ) -> RolloutDecider:
        return RolloutDecider(
            max_cost_per_accepted_rmb=max_cost,
            min_success_rate=min_success,
        )

    def _summary(self) -> ObservationSummary:
        return ObservationSummary(
            total_records=2,
            accepted_count=2,
            cost_per_accepted_rmb=Decimal("1"),
            success_rate=1.0,
        )

    def test_promote_persists_next_stage(self, tmp_path: Path) -> None:
        path = tmp_path / "state.jsonl"
        store = RolloutStateStore(path)
        store.upsert(_state(RolloutStage.SHADOW))
        autopilot = RolloutAutopilot(self._decider(), store)
        run = autopilot.run("ws_default", self._summary())
        assert run.decision.action == "promote"
        assert run.persisted is True
        assert run.stage == "ask_me"
        persisted = store.load_all()["ws_default"]
        assert persisted.stage is RolloutStage.ASK_ME

    def test_rollback_persists_previous_stage(self, tmp_path: Path) -> None:
        path = tmp_path / "state.jsonl"
        store = RolloutStateStore(path)
        store.upsert(_state(RolloutStage.ASK_ME))
        autopilot = RolloutAutopilot(
            self._decider(
                max_cost=Decimal("0.001"),
                min_success=0.0,
            ),
            store,
        )
        run = autopilot.run("ws_default", self._summary())
        assert run.decision.action == "rollback"
        assert run.persisted is True
        assert run.stage == "shadow"

    def test_dry_run_persists_nothing(self, tmp_path: Path) -> None:
        path = tmp_path / "state.jsonl"
        store = RolloutStateStore(path)
        store.upsert(_state(RolloutStage.SHADOW))
        autopilot = RolloutAutopilot(self._decider(), store, mutating=False)
        run = autopilot.run("ws_default", self._summary())
        assert run.decision.action == "promote"
        assert run.persisted is False
        assert store.load_all()["ws_default"].stage is RolloutStage.SHADOW

    def test_hold_when_at_final_stage(self, tmp_path: Path) -> None:
        path = tmp_path / "state.jsonl"
        store = RolloutStateStore(path)
        store.upsert(_state(RolloutStage.FULL_ACCESS))
        autopilot = RolloutAutopilot(self._decider(), store)
        run = autopilot.run("ws_default", self._summary())
        assert run.decision.action == "hold"
        assert run.persisted is False
