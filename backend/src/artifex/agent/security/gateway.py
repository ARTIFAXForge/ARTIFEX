"""The deterministic Safety Gateway between Planner proposals and execution."""

from __future__ import annotations

from enum import StrEnum
from artifex.agent.contracts import RiskLevel, StrictContract
from artifex.agent.security.approval import ApprovalBinding, ApprovalStore
from artifex.agent.security.audit import AuditEvent, AuditSink
from artifex.agent.security.capability import AgentCapability, NetworkPolicy
from artifex.agent.security.data_egress import validate_query
from artifex.agent.security.fingerprints import action_fingerprint
from artifex.agent.security.manifests import ToolSecurityManifest
from artifex.agent.security.risk import RiskEvaluator


class SafetyDecision(StrEnum):
    ALLOW = "allow"
    DENY = "deny"
    ASK_USER = "ask_user"
    ASK_GUARDIAN = "ask_guardian"


class ToolActionRequest(StrictContract):
    action_id: str
    run_id: str
    session_id: str | None = None
    workspace_id: str
    tool_name: str
    arguments: dict[str, object]
    requested_by: str = "planner"
    user_intent: str | None = None
    target_resource: str | None = None
    idempotency_key: str | None = None
    preview_hash: str | None = None


class SafetyEvaluation(StrictContract):
    decision: SafetyDecision
    reason_code: str
    message: str
    risk_level: RiskLevel
    action_fingerprint: str
    approval_required: bool = False
    approval_id: str | None = None


class SafetyGateway:
    def __init__(self, *, manifests: dict[str, ToolSecurityManifest], audit: AuditSink | None = None, approvals: ApprovalStore | None = None, risk_evaluator: RiskEvaluator | None = None) -> None:
        self._manifests = dict(manifests)
        self._audit = audit
        self._approvals = approvals
        self._risk = risk_evaluator or RiskEvaluator()
        self._seen: dict[str, set[str]] = {}
        self._counts: dict[str, dict[str, int]] = {}

    @property
    def audit_sink(self):
        return self._audit

    async def evaluate_action(self, action: ToolActionRequest, capability: AgentCapability, *, approval: ApprovalBinding | None = None) -> SafetyEvaluation:
        manifest = self._manifests.get(action.tool_name)
        fingerprint = action_fingerprint(action.tool_name, action.arguments, action.target_resource, action.workspace_id)
        if manifest is None:
            return self._finish(action, capability, SafetyEvaluation(decision=SafetyDecision.DENY, reason_code="AGENT_TOOL_NOT_GRANTED", message="Tool has no registered security manifest", risk_level=RiskLevel.R4, action_fingerprint=fingerprint))
        risk = self._risk.evaluate(manifest, action.arguments)
        if action.tool_name not in capability.allowed_tools:
            return self._finish(action, capability, self._evaluation(action, SafetyDecision.DENY, "AGENT_TOOL_NOT_GRANTED", "Tool is not granted by the runtime capability", risk, fingerprint))
        if capability.allowed_workspace_ids and action.workspace_id not in capability.allowed_workspace_ids:
            return self._finish(action, capability, self._evaluation(action, SafetyDecision.DENY, "AGENT_WORKSPACE_SCOPE_DENIED", "Workspace is outside the runtime capability", risk, fingerprint))
        if risk > capability.max_risk_level:
            return self._finish(action, capability, self._evaluation(action, SafetyDecision.DENY, "AGENT_RISK_LEVEL_DENIED", "Risk exceeds the runtime capability", risk, fingerprint))
        if manifest.write_resources and not manifest.write_resources.issubset(capability.writable_resources):
            return self._finish(action, capability, self._evaluation(action, SafetyDecision.DENY, "AGENT_RESOURCE_SCOPE_DENIED", "Writable resource is outside the capability", risk, fingerprint))
        if manifest.read_resources and not manifest.read_resources.issubset(capability.readable_resources | capability.writable_resources):
            return self._finish(action, capability, self._evaluation(action, SafetyDecision.DENY, "AGENT_RESOURCE_SCOPE_DENIED", "Readable resource is outside the capability", risk, fingerprint))
        if manifest.network_required and capability.network_policy is NetworkPolicy.NONE:
            return self._finish(action, capability, self._evaluation(action, SafetyDecision.DENY, "AGENT_NETWORK_ACCESS_DENIED", "Network access is not granted", risk, fingerprint))
        if action.tool_name == "web.search":
            query = str(action.arguments.get("query", ""))
            allowed, kind = validate_query(query, capability.data_egress_policy)
            if not allowed:
                return self._finish(action, capability, self._evaluation(action, SafetyDecision.DENY, "AGENT_DATA_EGRESS_DENIED", f"Sensitive {kind} data cannot be sent to the external provider", risk, fingerprint))
        run_seen = self._seen.setdefault(action.run_id, set())
        # Exact replay protection is mandatory for writes and network egress.
        # Local read projections are idempotent and may be repeated when the
        # user explicitly asks for consistency; logical Agent budgets still
        # bound their count and stop accidental loops.
        if fingerprint in run_seen and (
            manifest.write_resources or manifest.network_required
        ):
            return self._finish(action, capability, self._evaluation(action, SafetyDecision.DENY, "AGENT_REPEATED_ACTION", "The same canonical action was already evaluated", risk, fingerprint))
        counts = self._counts.setdefault(action.run_id, {"tools": 0, "web": 0, "writes": 0})
        if counts["tools"] >= capability.max_tool_calls:
            return self._finish(action, capability, self._evaluation(action, SafetyDecision.DENY, "AGENT_BUDGET_EXCEEDED", "Tool-call budget is exhausted", risk, fingerprint))
        if manifest.network_required and counts["web"] >= capability.max_web_calls:
            return self._finish(action, capability, self._evaluation(action, SafetyDecision.DENY, "AGENT_BUDGET_EXCEEDED", "Web-call budget is exhausted", risk, fingerprint))
        if manifest.write_resources and counts["writes"] >= capability.max_write_calls:
            return self._finish(action, capability, self._evaluation(action, SafetyDecision.DENY, "AGENT_BUDGET_EXCEEDED", "Write-call budget is exhausted", risk, fingerprint))
        if manifest.destructive or action.arguments.get("delete") is True or action.arguments.get("modify_permissions") is True:
            return self._finish(action, capability, self._evaluation(action, SafetyDecision.DENY, "AGENT_RISK_LEVEL_DENIED", "Destructive or control-plane actions are denied", RiskLevel.R4, fingerprint))
        if manifest.supports_preview and risk >= RiskLevel.R3 and action.preview_hash is None:
            return self._finish(action, capability, self._evaluation(action, SafetyDecision.ASK_USER, "AGENT_APPROVAL_REQUIRED", "A validated preview is required before this write", risk, fingerprint, approval_required=True))
        if manifest.approval_required or risk >= RiskLevel.R2:
            if approval is None or self._approvals is None or not self._approvals.matches(approval, tool_name=action.tool_name, arguments=action.arguments, target_resource=action.target_resource, risk_level=risk, scope=action.workspace_id, preview_hash=action.preview_hash):
                return self._finish(action, capability, self._evaluation(action, SafetyDecision.ASK_USER, "AGENT_APPROVAL_REQUIRED", "This exact action requires user approval", risk, fingerprint, approval_required=True))
        run_seen.add(fingerprint)
        counts["tools"] += 1
        counts["web"] += int(manifest.network_required)
        counts["writes"] += int(bool(manifest.write_resources))
        return self._finish(action, capability, self._evaluation(action, SafetyDecision.ALLOW, "ALLOW", "Action passed the Safety Boundary", risk, fingerprint, approval_id=approval.approval_id if approval else None))

    def _evaluation(self, action, decision, code, message, risk, fingerprint, **kwargs):
        return SafetyEvaluation(decision=decision, reason_code=code, message=message, risk_level=risk, action_fingerprint=fingerprint, **kwargs)

    def _finish(self, action, capability, evaluation):
        if self._audit:
            self._audit.record(AuditEvent(action_id=action.action_id, run_id=action.run_id, session_id=action.session_id, workspace_id=action.workspace_id, tool_name=action.tool_name, action_fingerprint=evaluation.action_fingerprint, risk_level=evaluation.risk_level, capability_check=evaluation.reason_code, resource_scope_check=evaluation.reason_code, network_check=evaluation.reason_code, data_egress_check=evaluation.reason_code, repeat_check=evaluation.reason_code, budget_check=evaluation.reason_code, policy_decision=evaluation.decision.value, approval_required=evaluation.approval_required, approval_id=evaluation.approval_id, target_resource=action.target_resource, operation_type=self._manifests.get(action.tool_name, ToolSecurityManifest(tool=action.tool_name, operation="unknown", default_risk=evaluation.risk_level)).operation, idempotency_key=action.idempotency_key))
        return evaluation
