"""Fail-closed Tool admission independent of HTTP and persistence."""

from __future__ import annotations

import asyncio

from pydantic import BaseModel

from artifex.agent.contracts import (
    AdmissionRoute,
    DecisionSource,
    Identifier,
    RiskAssessment,
    RiskClassificationStatus,
    RiskLevel,
    StrictContract,
    SupervisionMode,
    ToolExecutionContext,
)
from artifex.agent.tools.spec import RegisteredTool
from artifex.identity.permissions import Permission


class AdmissionDecision(StrictContract):
    route: AdmissionRoute
    risk: RiskAssessment | None = None
    error_code: Identifier | None = None
    reason: str | None = None


class ToolAdmissionService:
    async def decide(
        self,
        tool: RegisteredTool,
        value: BaseModel,
        *,
        context: ToolExecutionContext,
    ) -> AdmissionDecision:
        contract = tool.spec.contract
        granted = frozenset(context.permissions)
        if Permission.AGENT_RUN not in granted:
            return _deny("AGENT_PERMISSION_MISSING", "agent.run permission is required")
        missing = frozenset(contract.required_permissions) - granted
        if missing:
            return _deny(
                "TOOL_PERMISSION_MISSING",
                "required business permission is missing",
            )
        if context.mode not in contract.allowed_modes:
            return _deny("TOOL_MODE_NOT_ALLOWED", "Tool is not allowed in this mode")

        try:
            risk = await tool.risk_classifier.classify(
                tool.spec,
                value,
                context=context,
            )
            risk = RiskAssessment.model_validate(risk.model_dump(mode="python"))
        except asyncio.CancelledError:
            raise
        except (AttributeError, TypeError, ValueError):
            return _deny(
                "RISK_CLASSIFICATION_ERROR",
                "risk classifier failed closed",
            )
        except Exception:
            return _deny(
                "RISK_CLASSIFICATION_ERROR",
                "risk classifier failed closed",
            )
        if risk.declared_risk != contract.risk_level:
            return _deny(
                "RISK_SPEC_MISMATCH",
                "risk classifier changed the declared Tool risk",
            )
        if risk.status is not RiskClassificationStatus.CLASSIFIED:
            return _deny("RISK_UNCLASSIFIED", "risk classification is not authoritative")
        if risk.effective_risk > context.maximum_tool_risk:
            return AdmissionDecision(
                route=AdmissionRoute.DENY,
                risk=risk,
                error_code="RISK_CAPABILITY_EXCEEDED",
                reason="Tool risk exceeds the runtime capability boundary",
            )
        if risk.effective_risk >= RiskLevel.R3:
            return AdmissionDecision(
                route=AdmissionRoute.DENY,
                risk=risk,
                error_code="RISK_NOT_ALLOWED",
                reason="R3 actions are outside the Agent Tool boundary",
            )
        if risk.effective_risk <= RiskLevel.R1:
            return AdmissionDecision(route=AdmissionRoute.EXECUTE_NOW, risk=risk)

        allowed_sources = frozenset(contract.allowed_decision_sources)
        enabled_sources = frozenset(context.enabled_decision_sources)
        if context.mode is SupervisionMode.ASK_ME:
            if DecisionSource.HUMAN not in allowed_sources:
                return _deny(
                    "DECISION_SOURCE_NOT_ALLOWED",
                    "Tool does not allow Human decisions",
                )
            return AdmissionDecision(route=AdmissionRoute.REQUIRE_HUMAN, risk=risk)
        if context.mode is SupervisionMode.REVIEW_FOR_ME:
            if (
                DecisionSource.AI in allowed_sources
                and DecisionSource.AI in enabled_sources
            ):
                return AdmissionDecision(route=AdmissionRoute.REQUIRE_AI, risk=risk)
            if DecisionSource.HUMAN in allowed_sources:
                return AdmissionDecision(route=AdmissionRoute.REQUIRE_HUMAN, risk=risk)
            return _deny(
                "DECISION_SOURCE_DISABLED",
                "AI decision source is not enabled",
            )
        return _deny(
            "FULL_ACCESS_DISABLED",
            "full_access requires a separately implemented execution grant",
        )


def _deny(code: str, reason: str) -> AdmissionDecision:
    return AdmissionDecision(
        route=AdmissionRoute.DENY,
        error_code=code,
        reason=reason,
    )


__all__ = ["AdmissionDecision", "ToolAdmissionService"]
