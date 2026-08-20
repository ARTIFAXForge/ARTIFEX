"""Compliance gates for Agent rollout.

Each gate maps to a hard requirement from the Agent 实施方案 (第 10 章合规清单):

- ``hitl``：自动决策必须有 HITL 与申诉渠道（PIPL 第 24 条 / GDPR Art.22，
  也是 DeepSeek 等模型许可证的硬性要求）；
- ``audit_retention``：PIPL 影响评估与审计留存 >= 3 年；
- ``model_attribution``：模型署名/登记义务已落实（如 GLM "Built with glm-4"）；
- ``r3_disabled``：R3 高影响 Tool 未注册为 Agent 工具。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from artifex.agent.rollout.policy import RolloutStage


PIPL_RETENTION_DAYS = 365 * 3
COMPLIANCE_SCHEMA_VERSION = "artifex-agent-compliance/1.0"
COMPLIANCE_GATE_IDS = (
    "hitl",
    "audit_retention",
    "model_attribution",
    "sbom",
    "r3_disabled",
)


class ComplianceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = COMPLIANCE_SCHEMA_VERSION
    hitl_enabled: bool = False
    audit_retention_days: int = 0
    model_attributions: tuple[str, ...] = ()
    sbom_path: str | None = None
    r3_tool_registered: bool = False


@dataclass(frozen=True, slots=True)
class ComplianceGateResult:
    gate_id: str
    passed: bool
    detail: str

    def to_dict(self) -> dict[str, object]:
        return {"gate_id": self.gate_id, "passed": self.passed, "detail": self.detail}


class ComplianceReporter:
    """Evaluate every gate against a :class:`ComplianceConfig`."""

    def __init__(self, config: ComplianceConfig) -> None:
        self._config = config

    def check(self, gate_id: str) -> ComplianceGateResult:
        if gate_id == "hitl":
            return ComplianceGateResult(
                gate_id=gate_id,
                passed=self._config.hitl_enabled,
                detail="自动决策具备人工复核与申诉渠道（HITL）"
                if self._config.hitl_enabled
                else "未启用 HITL：自动决策缺少人工复核与申诉渠道",
            )
        if gate_id == "audit_retention":
            passed = self._config.audit_retention_days >= PIPL_RETENTION_DAYS
            return ComplianceGateResult(
                gate_id=gate_id,
                passed=passed,
                detail=(
                    f"审计留存 {self._config.audit_retention_days} 天"
                    if passed
                    else f"审计留存 {self._config.audit_retention_days} 天 < "
                    f"PIPL 要求 {PIPL_RETENTION_DAYS} 天"
                ),
            )
        if gate_id == "model_attribution":
            passed = bool(self._config.model_attributions)
            return ComplianceGateResult(
                gate_id=gate_id,
                passed=passed,
                detail=(
                    "模型署名/登记义务已落实：" + "、".join(self._config.model_attributions)
                    if passed
                    else "未登记模型署名/登记义务（如 GLM 'Built with glm-4'）"
                ),
            )
        if gate_id == "sbom":
            path = Path(self._config.sbom_path) if self._config.sbom_path else None
            passed = path is not None and path.exists()
            return ComplianceGateResult(
                gate_id=gate_id,
                passed=passed,
                detail=f"SBOM/LICENSE/NOTICE 清单存在（{path}）"
                if passed
                else "缺少 SBOM/LICENSE/NOTICE 清单",
            )
        if gate_id == "r3_disabled":
            passed = not self._config.r3_tool_registered
            return ComplianceGateResult(
                gate_id=gate_id,
                passed=passed,
                detail="R3 高影响 Tool 未注册" if passed else "R3 高影响 Tool 已注册（禁止）",
            )
        raise KeyError(f"未知合规门禁: {gate_id}")

    def check_all(self) -> list[ComplianceGateResult]:
        return [self.check(gate_id) for gate_id in COMPLIANCE_GATE_IDS]

    def passed_for(self, stage: RolloutStage, required: tuple[str, ...]) -> bool:
        return all(self.check(gate_id).passed for gate_id in required)


__all__ = [
    "COMPLIANCE_GATE_IDS",
    "COMPLIANCE_SCHEMA_VERSION",
    "ComplianceConfig",
    "ComplianceGateResult",
    "ComplianceReporter",
    "PIPL_RETENTION_DAYS",
]
