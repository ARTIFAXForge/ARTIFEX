from __future__ import annotations

from datetime import UTC, datetime
from math import inf, nan

from pydantic import ValidationError
import pytest

from artifex.agent.contracts import (
    AgentRunRequest,
    ActionDigestPayload,
    DecisionOutcome,
    DecisionPath,
    DecisionSource,
    EvidenceHashRef,
    ExactToolRef,
    ResourceBinding,
    RiskAssessment,
    RiskClassificationStatus,
    RiskLevel,
    SupervisionMode,
    VersionedRef,
)
from artifex.agent.decisions import (
    AIDecisionActor,
    DecisionCapabilities,
    HumanDecisionInput,
    PolicyDecisionActor,
    create_action_decision,
    decision_authorizes_execution,
    verify_action_decision,
)
from artifex.agent.digest import action_digest, canonical_json
from artifex.agent.errors import (
    DecisionIntegrityError,
    DecisionSourceDisabledError,
)
from artifex.identity.permissions import Permission


SHA_A = "a" * 64
SHA_B = "b" * 64


def test_canonical_json_is_stable_and_rejects_non_finite_numbers() -> None:
    first = {"z": {3, 1, 2}, "text": "候选人", "number": 1.2500}
    second = {"number": 1.25, "text": "候选人", "z": {2, 3, 1}}

    assert canonical_json(first) == canonical_json(second)
    assert canonical_json(first) == '{"number":1.25,"text":"候选人","z":[1,2,3]}'
    with pytest.raises(ValueError, match="NaN or Infinity"):
        canonical_json(nan)
    with pytest.raises(ValueError, match="NaN or Infinity"):
        canonical_json(inf)
    payload = EvidenceHashRef(
        evidence_id="evidence-a",
        version="1",
        content_hash=SHA_A,
    )
    assert canonical_json(payload) == canonical_json(
        payload.model_dump(mode="python")
    )


def test_action_digest_binds_exact_tool_and_resource_versions() -> None:
    payload = _action_payload()

    original = action_digest(payload)
    changed_tool = payload.model_copy(
        update={
            "tool": payload.tool.model_copy(update={"version": "2"}),
        }
    )
    changed_resource = payload.model_copy(
        update={
            "resource_bindings": (
                payload.resource_bindings[0].model_copy(update={"version": "8"}),
            ),
        }
    )

    assert original == action_digest(_action_payload())
    assert original != action_digest(changed_tool)
    assert original != action_digest(changed_resource)
    with pytest.raises(TypeError, match="ActionDigestPayload"):
        action_digest({"arbitrary": "payload"})


def test_ai_is_a_formal_decider_but_disabled_by_default_in_f0() -> None:
    actor = AIDecisionActor(
        authority_ref=VersionedRef(id="authority", revision=3),
        mode_grant_ref=VersionedRef(id="mode-grant", revision=2),
        run_decision_grant_ref=VersionedRef(id="run-grant", revision=1),
        reviewer_ref=VersionedRef(id="reviewer", revision=4),
        prompt_version="reviewer-1",
        output_schema_version="1",
        review_generation=1,
        review_nonce="nonce-1",
    )
    evidence_a = EvidenceHashRef(
        evidence_id="evidence-a",
        version="2",
        content_hash=SHA_A,
    )
    evidence_b = EvidenceHashRef(
        evidence_id="evidence-b",
        version="1",
        content_hash=SHA_B,
    )
    decision = create_action_decision(
        decision_id="decision-1",
        action_id="action-1",
        action_digest_value=SHA_A,
        decision_path=DecisionPath.AI_REVIEW,
        supervision_ref=VersionedRef(id="supervision", revision=2),
        workspace_authz_epoch=4,
        policy_ref=VersionedRef(id="workspace-policy", revision=3),
        actor=actor,
        outcome=DecisionOutcome.APPROVE,
        reason_codes=("z-check", "a-check"),
        evidence_refs=(evidence_b, evidence_a),
        valid_until=datetime(2030, 1, 1, tzinfo=UTC),
    )

    assert decision.reason_codes == ("a-check", "z-check")
    assert [item.evidence_id for item in decision.evidence_refs] == [
        "evidence-a",
        "evidence-b",
    ]
    verify_action_decision(decision)
    with pytest.raises(DecisionSourceDisabledError):
        _authorizes(decision, DecisionCapabilities())
    assert decision_authorizes_execution(
        decision,
        DecisionCapabilities(enabled_sources=(DecisionSource.AI,)),
        expected_action_id="action-1",
        expected_action_digest=SHA_A,
        current_workspace_authz_epoch=4,
        current_time=datetime(2029, 1, 1, tzinfo=UTC),
        live_validator=lambda value: value is decision,
    )
    assert not decision_authorizes_execution(
        decision,
        DecisionCapabilities(enabled_sources=(DecisionSource.AI,)),
        expected_action_id="action-1",
        expected_action_digest=SHA_A,
        current_workspace_authz_epoch=4,
        current_time=datetime(2031, 1, 1, tzinfo=UTC),
        live_validator=lambda value: value is decision,
    )
    with pytest.raises(DecisionIntegrityError, match="epoch"):
        decision_authorizes_execution(
            decision,
            DecisionCapabilities(enabled_sources=(DecisionSource.AI,)),
            expected_action_id="action-1",
            expected_action_digest=SHA_A,
            current_workspace_authz_epoch=5,
            current_time=datetime(2029, 1, 1, tzinfo=UTC),
            live_validator=lambda value: value is decision,
        )


def test_decision_digest_tampering_is_rejected() -> None:
    actor = AIDecisionActor(
        authority_ref=VersionedRef(id="authority", revision=1),
        mode_grant_ref=VersionedRef(id="mode-grant", revision=1),
        run_decision_grant_ref=VersionedRef(id="run-grant", revision=1),
        reviewer_ref=VersionedRef(id="reviewer", revision=1),
        prompt_version="1",
        output_schema_version="1",
        review_generation=1,
        review_nonce="nonce-1",
    )
    decision = create_action_decision(
        decision_id="decision-1",
        action_id="action-1",
        action_digest_value=SHA_A,
        decision_path=DecisionPath.AI_REVIEW,
        supervision_ref=VersionedRef(id="supervision", revision=1),
        workspace_authz_epoch=1,
        policy_ref=VersionedRef(id="workspace-policy", revision=1),
        actor=actor,
        outcome=DecisionOutcome.DENY,
        reason_codes=("policy-failed",),
    )
    tampered = decision.model_copy(update={"action_digest": SHA_B})

    with pytest.raises(DecisionIntegrityError, match="digest mismatch"):
        verify_action_decision(tampered)
    tampered_outcome = decision.model_copy(
        update={"outcome": DecisionOutcome.APPROVE}
    )
    with pytest.raises(DecisionIntegrityError, match="digest mismatch"):
        _authorizes(
            tampered_outcome,
            DecisionCapabilities(enabled_sources=(DecisionSource.AI,)),
        )


def test_policy_deny_is_formal_but_never_authorizes_execution() -> None:
    actor = PolicyDecisionActor(
        policy_ref=VersionedRef(id="workspace-policy", revision=2),
        rule_ref=VersionedRef(id="hard-deny", revision=5),
        capability="deny_only",
    )
    decision = create_action_decision(
        decision_id="decision-1",
        action_id="action-1",
        action_digest_value=SHA_A,
        decision_path=DecisionPath.POLICY_DENY,
        supervision_ref=VersionedRef(id="supervision", revision=1),
        workspace_authz_epoch=1,
        policy_ref=VersionedRef(id="workspace-policy", revision=2),
        actor=actor,
        outcome=DecisionOutcome.DENY,
        reason_codes=("hard-deny",),
    )

    assert not _authorizes(
        decision,
        DecisionCapabilities(enabled_sources=(DecisionSource.POLICY,)),
    )
    with pytest.raises(ValidationError, match="execution grant"):
        PolicyDecisionActor(
            policy_ref=VersionedRef(id="workspace-policy", revision=2),
            rule_ref=VersionedRef(id="allow", revision=1),
            capability="approve_with_run_grant",
        )


def _authorizes(decision, capabilities: DecisionCapabilities) -> bool:
    return decision_authorizes_execution(
        decision,
        capabilities,
        expected_action_id="action-1",
        expected_action_digest=SHA_A,
        current_workspace_authz_epoch=decision.workspace_authz_epoch,
        current_time=datetime(2029, 1, 1, tzinfo=UTC),
        live_validator=lambda value: value is decision,
    )


def test_human_decision_input_cannot_inject_server_owned_identity() -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        HumanDecisionInput.model_validate(
            {
                "outcome": "approve",
                "expected_action_digest": SHA_A,
                "expected_action_version": 1,
                "idempotency_key": "idem-1",
                "actor_id": "forged-actor",
            }
        )


def test_public_run_command_cannot_inject_identity_or_permissions() -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        AgentRunRequest.model_validate(
            {
                "run_id": "run-1",
                "session_id": "session-1",
                "workflow_name": "person_job_matching",
                "workflow_version": "1",
                "purpose": "Review a match",
                "user_message": "Start",
                "actor_id": "forged",
                "workspace_id": "forged",
                "permissions": ["agent.run", "analysis.run"],
            }
        )


def _action_payload() -> ActionDigestPayload:
    return ActionDigestPayload(
        action_id="action-1",
        invocation_id="invocation-1",
        workspace_id="workspace-1",
        run_id="run-1",
        on_behalf_of_actor_id="actor-1",
        effective_mode=SupervisionMode.ASK_ME,
        tool=ExactToolRef(
            name="matching.create_match",
            version="1",
            impact_class="matching_record",
            tool_spec_digest=SHA_A,
            declared_risk=RiskLevel.R2,
            required_permissions=(Permission.ANALYSIS_RUN,),
        ),
        canonical_input_digest=SHA_B,
        purpose="Create a reviewable match record",
        risk=RiskAssessment(
            declared_risk=RiskLevel.R2,
            classifier_ref=VersionedRef(id="risk-classifier", revision=1),
            status=RiskClassificationStatus.CLASSIFIED,
            classified_risk=RiskLevel.R2,
            effective_risk=RiskLevel.R2,
            reason_code="declared-risk",
        ),
        resource_bindings=(
            ResourceBinding(
                resource_type="job-version",
                resource_id="job-version-1",
                version="7",
                content_hash=SHA_A,
            ),
        ),
        required_permissions=(Permission.ANALYSIS_RUN,),
    )
