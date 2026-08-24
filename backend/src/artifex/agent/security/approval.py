"""Approval is bound to one exact action, never to a Tool name alone."""

from __future__ import annotations

from typing import Protocol
from artifex.agent.contracts import RiskLevel, StrictContract
from artifex.agent.security.fingerprints import action_fingerprint


class ApprovalBinding(StrictContract):
    tool_name: str
    canonical_arguments_hash: str
    target_resource: str | None = None
    risk_level: RiskLevel
    scope: str | None = None
    preview_hash: str | None = None
    approval_id: str

    @classmethod
    def for_action(cls, *, approval_id: str, tool_name: str, arguments: dict, target_resource: str | None, risk_level: RiskLevel, scope: str | None = None, preview_hash: str | None = None) -> "ApprovalBinding":
        return cls(approval_id=approval_id, tool_name=tool_name, canonical_arguments_hash=action_fingerprint(tool_name, arguments, target_resource, scope), target_resource=target_resource, risk_level=risk_level, scope=scope, preview_hash=preview_hash)


class ApprovalStore(Protocol):
    def matches(self, binding: ApprovalBinding, *, tool_name: str, arguments: dict, target_resource: str | None, risk_level: RiskLevel, scope: str | None, preview_hash: str | None) -> bool: ...


class InMemoryApprovalStore:
    def __init__(self) -> None:
        self._bindings: dict[str, ApprovalBinding] = {}

    def add(self, binding: ApprovalBinding) -> None:
        self._bindings[binding.approval_id] = binding

    def matches(self, binding: ApprovalBinding, *, tool_name: str, arguments: dict, target_resource: str | None, risk_level: RiskLevel, scope: str | None, preview_hash: str | None) -> bool:
        stored = self._bindings.get(binding.approval_id)
        if stored is None:
            return False
        expected_hash = action_fingerprint(tool_name, arguments, target_resource, scope)
        return (
            stored == binding
            and stored.tool_name == tool_name
            and stored.canonical_arguments_hash == expected_hash
            and stored.target_resource == target_resource
            and stored.risk_level == risk_level
            and stored.scope == scope
            and stored.preview_hash == preview_hash
        )
