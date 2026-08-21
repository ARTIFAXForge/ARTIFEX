"""Formal Human, AI, and Policy decision contracts.

F0 freezes and verifies these shapes but deliberately enables no decision
source at runtime. Later slices can enable Human and AI without changing the
signed contract or treating raw model output as an executable decision.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal, Protocol

from pydantic import Field, PositiveInt, field_validator, model_validator

from artifex.agent.contracts import (
    DecisionOutcome,
    DecisionPath,
    DecisionSource,
    EvidenceHashRef,
    Identifier,
    NonEmptyString,
    Sha256Hex,
    StrictContract,
    VersionedRef,
)
from artifex.agent.digest import decision_binding_digest, decision_digest
from artifex.agent.errors import (
    DecisionIntegrityError,
    DecisionSourceDisabledError,
)


class HumanDecisionActor(StrictContract):
    source: Literal[DecisionSource.HUMAN] = DecisionSource.HUMAN
    actor_id: Identifier
    permission_snapshot_ref: VersionedRef
    decision_nonce: Identifier


class AIDecisionActor(StrictContract):
    source: Literal[DecisionSource.AI] = DecisionSource.AI
    authority_ref: VersionedRef
    mode_grant_ref: VersionedRef
    run_decision_grant_ref: VersionedRef
    reviewer_ref: VersionedRef
    prompt_version: NonEmptyString
    output_schema_version: NonEmptyString
    review_generation: PositiveInt
    review_nonce: Identifier


class PolicyDecisionActor(StrictContract):
    source: Literal[DecisionSource.POLICY] = DecisionSource.POLICY
    policy_ref: VersionedRef
    rule_ref: VersionedRef
    capability: Literal["deny_only", "approve_with_run_grant"]
    run_execution_grant_ref: VersionedRef | None = None

    @model_validator(mode="after")
    def validate_policy_capability(self) -> PolicyDecisionActor:
        if self.capability == "deny_only":
            if self.run_execution_grant_ref is not None:
                raise ValueError("deny-only policy cannot carry an execution grant")
            return self
        if self.run_execution_grant_ref is None:
            raise ValueError("policy approval requires a run execution grant")
        return self


DecisionActor = Annotated[
    HumanDecisionActor | AIDecisionActor | PolicyDecisionActor,
    Field(discriminator="source"),
]


class DecisionBindingPayload(StrictContract):
    action_digest: Sha256Hex
    decision_path: DecisionPath
    supervision_ref: VersionedRef
    workspace_authz_epoch: int = Field(ge=0)
    policy_ref: VersionedRef
    actor: DecisionActor


class DecisionDigestPayload(StrictContract):
    decision_id: Identifier
    action_id: Identifier
    action_digest: Sha256Hex
    decision_binding_digest: Sha256Hex
    outcome: DecisionOutcome
    reason_codes: tuple[Identifier, ...]
    evidence_refs: tuple[EvidenceHashRef, ...]
    valid_until: datetime | None = None


class ActionDecisionContract(StrictContract):
    schema_version: Literal["artifex-decision/1.0"] = "artifex-decision/1.0"
    decision_id: Identifier
    action_id: Identifier
    action_digest: Sha256Hex
    decision_path: DecisionPath
    supervision_ref: VersionedRef
    workspace_authz_epoch: int = Field(ge=0)
    policy_ref: VersionedRef
    actor: DecisionActor
    decision_binding_digest: Sha256Hex
    outcome: DecisionOutcome
    reason_codes: tuple[Identifier, ...]
    evidence_refs: tuple[EvidenceHashRef, ...] = ()
    valid_until: datetime | None = None
    decision_digest: Sha256Hex

    @field_validator("reason_codes")
    @classmethod
    def normalize_reason_codes(
        cls,
        values: tuple[str, ...],
    ) -> tuple[str, ...]:
        if not values:
            raise ValueError("a formal decision requires at least one reason code")
        if len(values) != len(set(values)):
            raise ValueError("decision reason codes must be unique")
        return tuple(sorted(values))

    @field_validator("evidence_refs")
    @classmethod
    def normalize_evidence_refs(
        cls,
        values: tuple[EvidenceHashRef, ...],
    ) -> tuple[EvidenceHashRef, ...]:
        keys = [(item.evidence_id, item.version) for item in values]
        if len(keys) != len(set(keys)):
            raise ValueError("decision evidence refs must be unique")
        return tuple(sorted(values, key=lambda item: (item.evidence_id, item.version)))

    @model_validator(mode="after")
    def validate_decision_integrity(self) -> ActionDecisionContract:
        _validate_actor_route_and_outcome(self)
        if self.valid_until is not None and (
            self.valid_until.tzinfo is None or self.valid_until.utcoffset() is None
        ):
            raise ValueError("valid_until must be timezone-aware")
        expected_binding = decision_binding_digest(
            DecisionBindingPayload(
                action_digest=self.action_digest,
                decision_path=self.decision_path,
                supervision_ref=self.supervision_ref,
                workspace_authz_epoch=self.workspace_authz_epoch,
                policy_ref=self.policy_ref,
                actor=self.actor,
            )
        )
        if self.decision_binding_digest != expected_binding:
            raise ValueError("decision binding digest mismatch")
        expected_decision = decision_digest(self.digest_payload())
        if self.decision_digest != expected_decision:
            raise ValueError("decision digest mismatch")
        return self

    def digest_payload(self) -> DecisionDigestPayload:
        return DecisionDigestPayload(
            decision_id=self.decision_id,
            action_id=self.action_id,
            action_digest=self.action_digest,
            decision_binding_digest=self.decision_binding_digest,
            outcome=self.outcome,
            reason_codes=self.reason_codes,
            evidence_refs=self.evidence_refs,
            valid_until=self.valid_until,
        )


class HumanDecisionInput(StrictContract):
    """Untrusted public shape; identity and digests are server-owned."""

    outcome: Literal[DecisionOutcome.APPROVE, DecisionOutcome.DENY]
    expected_action_digest: Sha256Hex
    expected_action_version: PositiveInt
    idempotency_key: Identifier
    reason: NonEmptyString | None = None


class DecisionCapabilities(StrictContract):
    enabled_sources: tuple[DecisionSource, ...] = ()

    @field_validator("enabled_sources")
    @classmethod
    def require_unique_sources(
        cls,
        values: tuple[DecisionSource, ...],
    ) -> tuple[DecisionSource, ...]:
        if len(values) != len(set(values)):
            raise ValueError("enabled decision sources must be unique")
        return values


class LiveDecisionValidator(Protocol):
    def __call__(self, decision: ActionDecisionContract) -> bool: ...


def create_action_decision(
    *,
    decision_id: str,
    action_id: str,
    action_digest_value: str,
    decision_path: DecisionPath,
    supervision_ref: VersionedRef,
    workspace_authz_epoch: int,
    policy_ref: VersionedRef,
    actor: DecisionActor,
    outcome: DecisionOutcome,
    reason_codes: tuple[str, ...],
    evidence_refs: tuple[EvidenceHashRef, ...] = (),
    valid_until: datetime | None = None,
) -> ActionDecisionContract:
    """Create a formal decision and both server-owned integrity digests."""

    normalized_reason_codes = tuple(sorted(reason_codes))
    normalized_evidence_refs = tuple(
        sorted(evidence_refs, key=lambda item: (item.evidence_id, item.version))
    )
    binding = DecisionBindingPayload(
        action_digest=action_digest_value,
        decision_path=decision_path,
        supervision_ref=supervision_ref,
        workspace_authz_epoch=workspace_authz_epoch,
        policy_ref=policy_ref,
        actor=actor,
    )
    binding_digest = decision_binding_digest(binding)
    payload = DecisionDigestPayload(
        decision_id=decision_id,
        action_id=action_id,
        action_digest=action_digest_value,
        decision_binding_digest=binding_digest,
        outcome=outcome,
        reason_codes=normalized_reason_codes,
        evidence_refs=normalized_evidence_refs,
        valid_until=valid_until,
    )
    return ActionDecisionContract(
        decision_id=decision_id,
        action_id=action_id,
        action_digest=action_digest_value,
        decision_path=decision_path,
        supervision_ref=supervision_ref,
        workspace_authz_epoch=workspace_authz_epoch,
        policy_ref=policy_ref,
        actor=actor,
        decision_binding_digest=binding_digest,
        outcome=outcome,
        reason_codes=normalized_reason_codes,
        evidence_refs=normalized_evidence_refs,
        valid_until=valid_until,
        decision_digest=decision_digest(payload),
    )


def decision_authorizes_execution(
    decision: ActionDecisionContract,
    capabilities: DecisionCapabilities,
    *,
    expected_action_id: str,
    expected_action_digest: str,
    current_workspace_authz_epoch: int,
    current_time: datetime | None = None,
    live_validator: LiveDecisionValidator,
) -> bool:
    """Fail closed before a later persistent executor accepts a Decision.

    The injected validator is the F0 seam for the future transactional check of
    Authority, Grants, supervision, policy, permissions, purpose and resources.
    """

    verify_action_decision(decision)
    source = DecisionSource(decision.actor.source)
    if source not in capabilities.enabled_sources:
        raise DecisionSourceDisabledError(source.value)
    if decision.outcome is not DecisionOutcome.APPROVE:
        return False
    if decision.action_id != expected_action_id:
        raise DecisionIntegrityError("decision action id is not current")
    if decision.action_digest != expected_action_digest:
        raise DecisionIntegrityError("decision action digest is not current")
    if decision.workspace_authz_epoch != current_workspace_authz_epoch:
        raise DecisionIntegrityError("decision authorization epoch is not current")
    now = current_time or datetime.now(UTC)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("current_time must be timezone-aware")
    if decision.valid_until is not None and decision.valid_until <= now:
        return False
    if (
        isinstance(decision.actor, PolicyDecisionActor)
        and decision.actor.capability != "approve_with_run_grant"
    ):
        return False
    return live_validator(decision)


def verify_action_decision(decision: ActionDecisionContract) -> None:
    """Recompute both digests for data loaded from an untrusted boundary."""

    try:
        ActionDecisionContract.model_validate(decision.model_dump(mode="python"))
    except ValueError as error:
        raise DecisionIntegrityError(str(error)) from error


def _validate_actor_route_and_outcome(decision: ActionDecisionContract) -> None:
    actor = decision.actor
    if isinstance(actor, HumanDecisionActor):
        if decision.decision_path is not DecisionPath.HUMAN_REVIEW:
            raise ValueError("human actor requires human_review path")
        if decision.outcome not in {DecisionOutcome.APPROVE, DecisionOutcome.DENY}:
            raise ValueError("human decision must approve or deny")
        return
    if isinstance(actor, AIDecisionActor):
        if decision.decision_path is not DecisionPath.AI_REVIEW:
            raise ValueError("AI actor requires ai_review path")
        return
    if actor.capability == "deny_only":
        if decision.decision_path is not DecisionPath.POLICY_DENY:
            raise ValueError("deny-only policy requires policy_deny path")
        if decision.outcome is not DecisionOutcome.DENY:
            raise ValueError("deny-only policy can only deny")
        return
    if decision.decision_path is not DecisionPath.POLICY_APPROVE:
        raise ValueError("policy approval requires policy_approve path")
    if decision.outcome is not DecisionOutcome.APPROVE:
        raise ValueError("policy approval path can only approve")


__all__ = [
    "AIDecisionActor",
    "ActionDecisionContract",
    "DecisionActor",
    "DecisionBindingPayload",
    "DecisionCapabilities",
    "DecisionDigestPayload",
    "HumanDecisionActor",
    "HumanDecisionInput",
    "PolicyDecisionActor",
    "create_action_decision",
    "decision_authorizes_execution",
    "verify_action_decision",
]
