"""Fail-closed integrity checks for exact production Agent Actions."""

from __future__ import annotations

from pydantic import BaseModel

from artifex.agent.contracts import (
    ActionDigestPayload,
    ProposedToolCall,
    RiskClassificationStatus,
    RiskLevel,
    SupervisionMode,
)
from artifex.agent.digest import action_digest
from artifex.agent.decisions import ActionDecisionContract
from artifex.agent.tools.data_sources import (
    CreateDataSourceToolInput,
    DATA_SOURCE_CREATE_TOOL,
    data_source_create_safe_summary,
)
from artifex.agent.tools.emerging_jobs import (
    EmergingAnalyzeActionResources,
    EmergingAnalyzeToolInput,
    EMERGING_ANALYZE_TOOL,
    validate_emerging_analyze_action_resources,
)
from artifex.agent.tools.graphs import (
    GenerateJobGraphToolInput,
    JOB_GRAPH_GENERATE_TOOL,
    JobGraphActionResources,
    validate_job_graph_action_resources,
)
from artifex.agent.tools.job_postings import (
    ImportJobPostingsToolInput,
    JOB_POSTINGS_IMPORT_TOOL,
    JobPostingsImportActionResources,
    validate_job_postings_import_action_resources,
)
from artifex.agent.tools.execution import invocation_signature
from artifex.agent.tools.matching import (
    CreateMatchToolInput,
    MATCHING_CREATE_TOOL,
    MatchingActionResources,
    validate_matching_action_resources,
)
from artifex.models.agent_action import (
    AgentActionDecision,
    AgentActionRequest,
    AgentDecisionStatus,
    AgentToolInvocation,
)


class AgentActionIntegrityError(RuntimeError):
    """A persisted invocation/action pair no longer matches its frozen contract."""


def validate_persisted_tool_action(
    invocation: AgentToolInvocation,
    action: AgentActionRequest,
) -> tuple[BaseModel, ActionDigestPayload]:
    """Dispatch only by an exact registered Tool name and version."""

    exact_ref = (invocation.tool_name, invocation.tool_version)
    if exact_ref == (
        DATA_SOURCE_CREATE_TOOL.spec.name,
        DATA_SOURCE_CREATE_TOOL.spec.version,
    ):
        return validate_data_source_create_action(invocation, action)
    if exact_ref == (
        MATCHING_CREATE_TOOL.spec.name,
        MATCHING_CREATE_TOOL.spec.version,
    ):
        value, payload, _ = validate_matching_create_action(invocation, action)
        return value, payload
    if exact_ref == (
        EMERGING_ANALYZE_TOOL.spec.name,
        EMERGING_ANALYZE_TOOL.spec.version,
    ):
        value, payload, _ = validate_emerging_analyze_action(invocation, action)
        return value, payload
    if exact_ref == (
        JOB_POSTINGS_IMPORT_TOOL.spec.name,
        JOB_POSTINGS_IMPORT_TOOL.spec.version,
    ):
        value, payload, _ = validate_job_postings_import_action(invocation, action)
        return value, payload
    if exact_ref == (
        JOB_GRAPH_GENERATE_TOOL.spec.name,
        JOB_GRAPH_GENERATE_TOOL.spec.version,
    ):
        value, payload, _ = validate_job_graph_generate_action(invocation, action)
        return value, payload
    raise AgentActionIntegrityError(
        "Persisted Agent Action references an unsupported exact Tool"
    )


def validate_data_source_create_action(
    invocation: AgentToolInvocation,
    action: AgentActionRequest,
) -> tuple[CreateDataSourceToolInput, ActionDigestPayload]:
    """Recompute every executable binding before approval or execution."""

    try:
        value = CreateDataSourceToolInput.model_validate(invocation.canonical_input)
        payload = ActionDigestPayload.model_validate(action.action_payload)
        recomputed_input_digest = invocation_signature(
            ProposedToolCall(
                call_id=invocation.call_id,
                tool_name=invocation.tool_name,
                tool_version=invocation.tool_version,
                arguments=value.model_dump(mode="json"),
            )
        )
        recomputed_action_digest = action_digest(payload)
    except (TypeError, ValueError) as error:
        raise AgentActionIntegrityError(
            "Persisted Agent Action violates its canonical contract"
        ) from error

    exact_tool = DATA_SOURCE_CREATE_TOOL.spec
    if (
        action.workspace_id != invocation.workspace_id
        or action.run_id != invocation.run_id
        or action.invocation_id != invocation.invocation_id
        or action.action_version != 1
        or action.input_digest != invocation.input_digest
        or invocation.input_digest != recomputed_input_digest
        or invocation.tool_name != exact_tool.name
        or invocation.tool_version != exact_tool.version
        or invocation.tool_spec_digest != exact_tool.digest
        or action.safe_summary != data_source_create_safe_summary(value)
        or payload.action_id != action.action_id
        or payload.invocation_id != invocation.invocation_id
        or payload.workspace_id != invocation.workspace_id
        or payload.run_id != invocation.run_id
        or payload.on_behalf_of_actor_id != invocation.actor_id
        or payload.effective_mode is not SupervisionMode.ASK_ME
        or payload.tool != exact_tool.exact_ref
        or payload.canonical_input_digest != invocation.input_digest
        or payload.purpose != invocation.purpose
        or payload.required_permissions != exact_tool.contract.required_permissions
        or payload.resource_bindings
        or payload.risk.status is not RiskClassificationStatus.CLASSIFIED
        or payload.risk.declared_risk is not RiskLevel.R2
        or payload.risk.classified_risk is not RiskLevel.R2
        or payload.risk.effective_risk is not RiskLevel.R2
        or payload.risk.classifier_ref.id != "declared_risk_classifier"
        or payload.risk.classifier_ref.revision != 1
        or action.action_digest != recomputed_action_digest
    ):
        raise AgentActionIntegrityError(
            "Persisted Agent Action binding no longer matches data_sources.create@1"
        )
    return value, payload


def validate_matching_create_action(
    invocation: AgentToolInvocation,
    action: AgentActionRequest,
) -> tuple[CreateMatchToolInput, ActionDigestPayload, MatchingActionResources]:
    """Recompute the exact matching Tool, preview, and resource bindings."""

    try:
        value = CreateMatchToolInput.model_validate(invocation.canonical_input)
        payload = ActionDigestPayload.model_validate(action.action_payload)
        resources = validate_matching_action_resources(
            value,
            payload.resource_bindings,
            action.safe_summary,
        )
        recomputed_input_digest = invocation_signature(
            ProposedToolCall(
                call_id=invocation.call_id,
                tool_name=invocation.tool_name,
                tool_version=invocation.tool_version,
                arguments=value.model_dump(mode="json"),
            )
        )
        recomputed_action_digest = action_digest(payload)
    except (TypeError, ValueError) as error:
        raise AgentActionIntegrityError(
            "Persisted matching Agent Action violates its canonical contract"
        ) from error

    exact_tool = MATCHING_CREATE_TOOL.spec
    if (
        action.workspace_id != invocation.workspace_id
        or action.run_id != invocation.run_id
        or action.invocation_id != invocation.invocation_id
        or action.action_version != 1
        or action.input_digest != invocation.input_digest
        or invocation.input_digest != recomputed_input_digest
        or invocation.tool_name != exact_tool.name
        or invocation.tool_version != exact_tool.version
        or invocation.tool_spec_digest != exact_tool.digest
        or payload.action_id != action.action_id
        or payload.invocation_id != invocation.invocation_id
        or payload.workspace_id != invocation.workspace_id
        or payload.run_id != invocation.run_id
        or payload.on_behalf_of_actor_id != invocation.actor_id
        or payload.effective_mode is not SupervisionMode.ASK_ME
        or payload.tool != exact_tool.exact_ref
        or payload.canonical_input_digest != invocation.input_digest
        or payload.purpose != invocation.purpose
        or payload.required_permissions != exact_tool.contract.required_permissions
        or payload.risk.status is not RiskClassificationStatus.CLASSIFIED
        or payload.risk.declared_risk is not RiskLevel.R2
        or payload.risk.classified_risk is not RiskLevel.R2
        or payload.risk.effective_risk is not RiskLevel.R2
        or payload.risk.classifier_ref.id != "declared_risk_classifier"
        or payload.risk.classifier_ref.revision != 1
        or action.action_digest != recomputed_action_digest
    ):
        raise AgentActionIntegrityError(
            "Persisted Agent Action binding no longer matches matching.create_match@1"
        )
    return value, payload, resources


def validate_emerging_analyze_action(
    invocation: AgentToolInvocation,
    action: AgentActionRequest,
) -> tuple[
    EmergingAnalyzeToolInput,
    ActionDigestPayload,
    EmergingAnalyzeActionResources,
]:
    """Recompute the exact emerging-analyze Tool, review, and input binding."""

    try:
        value = EmergingAnalyzeToolInput.model_validate(invocation.canonical_input)
        payload = ActionDigestPayload.model_validate(action.action_payload)
        resources = validate_emerging_analyze_action_resources(
            action.safe_summary,
            payload.resource_bindings,
        )
        recomputed_input_digest = invocation_signature(
            ProposedToolCall(
                call_id=invocation.call_id,
                tool_name=invocation.tool_name,
                tool_version=invocation.tool_version,
                arguments=value.model_dump(mode="json"),
            )
        )
        recomputed_action_digest = action_digest(payload)
    except (TypeError, ValueError) as error:
        raise AgentActionIntegrityError(
            "Persisted emerging-analyze Agent Action violates its canonical contract"
        ) from error

    exact_tool = EMERGING_ANALYZE_TOOL.spec
    if not _matches_exact_r2_action(
        invocation,
        action,
        payload,
        exact_tool=exact_tool,
        recomputed_input_digest=recomputed_input_digest,
        recomputed_action_digest=recomputed_action_digest,
    ):
        raise AgentActionIntegrityError(
            "Persisted Agent Action binding no longer matches emerging_jobs.analyze@1"
        )
    return value, payload, resources


def validate_job_postings_import_action(
    invocation: AgentToolInvocation,
    action: AgentActionRequest,
) -> tuple[
    ImportJobPostingsToolInput,
    ActionDigestPayload,
    JobPostingsImportActionResources,
]:
    """Recompute the exact JD import input, review, and source binding."""

    try:
        value = ImportJobPostingsToolInput.model_validate(invocation.canonical_input)
        payload = ActionDigestPayload.model_validate(action.action_payload)
        resources = validate_job_postings_import_action_resources(
            value,
            payload.resource_bindings,
            action.safe_summary,
        )
        recomputed_input_digest = invocation_signature(
            ProposedToolCall(
                call_id=invocation.call_id,
                tool_name=invocation.tool_name,
                tool_version=invocation.tool_version,
                arguments=value.model_dump(mode="json"),
            )
        )
        recomputed_action_digest = action_digest(payload)
    except (TypeError, ValueError) as error:
        raise AgentActionIntegrityError(
            "Persisted JD import Agent Action violates its canonical contract"
        ) from error

    exact_tool = JOB_POSTINGS_IMPORT_TOOL.spec
    if not _matches_exact_r2_action(
        invocation,
        action,
        payload,
        exact_tool=exact_tool,
        recomputed_input_digest=recomputed_input_digest,
        recomputed_action_digest=recomputed_action_digest,
    ):
        raise AgentActionIntegrityError(
            "Persisted Agent Action binding no longer matches job_postings.import@1"
        )
    return value, payload, resources


def validate_job_graph_generate_action(
    invocation: AgentToolInvocation,
    action: AgentActionRequest,
) -> tuple[
    GenerateJobGraphToolInput,
    ActionDigestPayload,
    JobGraphActionResources,
]:
    """Recompute the exact graph request, review, and JobVersion binding."""

    try:
        value = GenerateJobGraphToolInput.model_validate(invocation.canonical_input)
        payload = ActionDigestPayload.model_validate(action.action_payload)
        resources = validate_job_graph_action_resources(
            value,
            payload.resource_bindings,
            action.safe_summary,
        )
        recomputed_input_digest = invocation_signature(
            ProposedToolCall(
                call_id=invocation.call_id,
                tool_name=invocation.tool_name,
                tool_version=invocation.tool_version,
                arguments=value.model_dump(mode="json"),
            )
        )
        recomputed_action_digest = action_digest(payload)
    except (TypeError, ValueError) as error:
        raise AgentActionIntegrityError(
            "Persisted Job graph Agent Action violates its canonical contract"
        ) from error

    exact_tool = JOB_GRAPH_GENERATE_TOOL.spec
    if not _matches_exact_r2_action(
        invocation,
        action,
        payload,
        exact_tool=exact_tool,
        recomputed_input_digest=recomputed_input_digest,
        recomputed_action_digest=recomputed_action_digest,
    ):
        raise AgentActionIntegrityError(
            "Persisted Agent Action binding no longer matches graphs.generate_job@1"
        )
    return value, payload, resources


def _matches_exact_r2_action(
    invocation: AgentToolInvocation,
    action: AgentActionRequest,
    payload: ActionDigestPayload,
    *,
    exact_tool,
    recomputed_input_digest: str,
    recomputed_action_digest: str,
) -> bool:
    return (
        action.workspace_id == invocation.workspace_id
        and action.run_id == invocation.run_id
        and action.invocation_id == invocation.invocation_id
        and action.action_version == 1
        and action.input_digest == invocation.input_digest
        and invocation.input_digest == recomputed_input_digest
        and invocation.tool_name == exact_tool.name
        and invocation.tool_version == exact_tool.version
        and invocation.tool_spec_digest == exact_tool.digest
        and payload.action_id == action.action_id
        and payload.invocation_id == invocation.invocation_id
        and payload.workspace_id == invocation.workspace_id
        and payload.run_id == invocation.run_id
        and payload.on_behalf_of_actor_id == invocation.actor_id
        and payload.effective_mode is SupervisionMode.ASK_ME
        and payload.tool == exact_tool.exact_ref
        and payload.canonical_input_digest == invocation.input_digest
        and payload.purpose == invocation.purpose
        and payload.required_permissions == exact_tool.contract.required_permissions
        and payload.risk.status is RiskClassificationStatus.CLASSIFIED
        and payload.risk.declared_risk is RiskLevel.R2
        and payload.risk.classified_risk is RiskLevel.R2
        and payload.risk.effective_risk is RiskLevel.R2
        and payload.risk.classifier_ref.id == "declared_risk_classifier"
        and payload.risk.classifier_ref.revision == 1
        and action.action_digest == recomputed_action_digest
    )


def validate_persisted_action_decision(
    decision: AgentActionDecision,
    action: AgentActionRequest,
) -> ActionDecisionContract:
    """Revalidate signed content and its relational column projection."""

    try:
        contract = ActionDecisionContract.model_validate(decision.decision_contract)
    except ValueError as error:
        raise AgentActionIntegrityError(
            "Persisted Agent Decision violates its canonical contract"
        ) from error
    if (
        decision.workspace_id != action.workspace_id
        or decision.run_id != action.run_id
        or decision.action_id != action.action_id
        or decision.source != contract.actor.source.value
        or decision.outcome != contract.outcome.value
        or decision.decision_path != contract.decision_path.value
        or decision.decision_binding_digest != contract.decision_binding_digest
        or decision.decision_digest != contract.decision_digest
        or decision.valid_until != contract.valid_until
        or decision.status != AgentDecisionStatus.CURRENT.value
        or action.current_decision_id != decision.decision_id
    ):
        raise AgentActionIntegrityError(
            "Persisted Agent Decision columns violate its signed contract"
        )
    return contract


__all__ = [
    "AgentActionIntegrityError",
    "validate_emerging_analyze_action",
    "validate_data_source_create_action",
    "validate_job_graph_generate_action",
    "validate_job_postings_import_action",
    "validate_matching_create_action",
    "validate_persisted_action_decision",
    "validate_persisted_tool_action",
]
