"""Argument-aware deterministic risk evaluation."""

from __future__ import annotations

from artifex.agent.contracts import RiskLevel
from artifex.agent.security.manifests import ToolSecurityManifest


class RiskEvaluator:
    def evaluate(self, manifest: ToolSecurityManifest, arguments: dict[str, object]) -> RiskLevel:
        risk = manifest.default_risk
        if arguments.get("overwrite") is True or arguments.get("delete") is True or arguments.get("all") is True or arguments.get("all_jobs") is True:
            return RiskLevel.R3
        records = arguments.get("records") or arguments.get("items")
        if isinstance(records, list) and len(records) > 1:
            risk = max(risk, RiskLevel.R3 if manifest.persistent_side_effect else risk)
        if arguments.get("bulk") is True:
            risk = max(risk, RiskLevel.R3)
        return risk
