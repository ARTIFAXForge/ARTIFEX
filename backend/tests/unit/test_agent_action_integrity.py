from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.agent.action_integrity import (
    AgentActionIntegrityError,
    validate_data_source_create_action,
    validate_job_graph_generate_action,
    validate_job_postings_import_action,
    validate_matching_create_action,
    validate_persisted_action_decision,
)
from artifex.agent.action_runtime import _supervised_decision_is_live
from artifex.agent.action_service import (
    AgentActionService,
    HumanActionDecisionCommand,
)
from artifex.agent.contracts import (
    ActionDigestPayload,
    DecisionOutcome,
    DecisionPath,
    ProposedToolCall,
    RiskAssessment,
    RiskClassificationStatus,
    RiskLevel,
    SupervisionMode,
    VersionedRef,
)
from artifex.agent.decisions import HumanDecisionActor, create_action_decision
from artifex.agent.control import AgentRuntimeReadiness
from artifex.agent.digest import action_digest
from artifex.agent.tools.data_sources import (
    CreateDataSourceToolInput,
    DATA_SOURCE_CREATE_TOOL,
    data_source_create_safe_summary,
)
from artifex.agent.tools.execution import invocation_signature
from artifex.agent.tools.graphs import (
    GenerateJobGraphToolInput,
    JOB_GRAPH_GENERATE_TOOL,
    job_graph_generate_resource_bindings,
    job_graph_generate_safe_summary,
)
from artifex.agent.tools.job_postings import (
    ImportJobPostingsToolInput,
    JOB_POSTINGS_IMPORT_TOOL,
    JobPostingImportItemInput,
    job_postings_import_resource_bindings,
    job_postings_import_safe_summary,
)
from artifex.agent.tools.matching import (
    CreateMatchToolInput,
    MATCHING_CREATE_TOOL,
    matching_create_resource_bindings,
    matching_create_safe_summary,
)
from artifex.identity.permissions import Permission
from artifex.matching.service import BoundMatchPreparation, MatchDetailResult
from artifex.models.agent_action import (
    AgentActionDecision,
    AgentActionRequest,
    AgentActionStatus,
    AgentDecisionStatus,
    AgentToolInvocation,
)
from artifex.models.matching import MatchLevel
from artifex.models.job import Job, JobVersion, JobVersionSkill
from artifex.storage.postgres.agent import AgentControlRepository
from artifex.storage.postgres.agent_actions import AgentActionRepository
from artifex.storage.postgres.jobs import JobDetailRow
from artifex.storage.postgres.outbox import OutboxRepository


NOW = datetime(2026, 8, 16, 8, 0, tzinfo=UTC)


def test_persisted_data_source_action_recomputes_all_exact_bindings() -> None:
    invocation, action = _action_bundle()

    value, payload = validate_data_source_create_action(invocation, action)

    assert value.name == "示例招聘站"
    assert payload.tool == DATA_SOURCE_CREATE_TOOL.spec.exact_ref
    assert payload.required_permissions == (Permission.DATA_MANAGE,)


@pytest.mark.parametrize(
    "tamper",
    [
        lambda invocation, action: setattr(action, "run_id", "run_other"),
        lambda invocation, action: setattr(invocation, "tool_version", "2"),
        lambda invocation, action: setattr(action, "action_digest", "f" * 64),
        lambda invocation, action: setattr(
            action, "safe_summary", {"name": "被替换的数据源"}
        ),
        lambda invocation, action: invocation.canonical_input.update(
            {"trust_level": "low"}
        ),
    ],
)
def test_persisted_data_source_action_fails_closed_on_tampering(tamper) -> None:
    invocation, action = _action_bundle()
    tamper(invocation, action)

    with pytest.raises(AgentActionIntegrityError):
        validate_data_source_create_action(invocation, action)


def test_persisted_matching_action_binds_resources_and_review_summary() -> None:
    invocation, action = _matching_action_bundle()

    value, payload, resources = validate_matching_create_action(invocation, action)

    assert value.target_job_id == "job_1"
    assert payload.tool == MATCHING_CREATE_TOOL.spec.exact_ref
    assert resources.job_version_id == "jobv_1"
    assert resources.resume_parse_run_id == "parse_1"

    action.safe_summary = {**action.safe_summary, "overall_score": 0.01}
    with pytest.raises(AgentActionIntegrityError):
        validate_matching_create_action(invocation, action)


def test_persisted_jd_import_action_binds_hashed_input_and_source_version() -> None:
    value = ImportJobPostingsToolInput(
        source_id="src_1",
        items=(JobPostingImportItemInput(raw_jd="负责 Python 平台"),),
    )
    summary = job_postings_import_safe_summary(
        value,
        source_id="src_1",
        source_name="招聘站",
        source_type="job_board",
        trust_level="high",
        source_status="active",
        source_updated_at=NOW,
    )
    invocation, action = _generic_r2_action_bundle(
        tool=JOB_POSTINGS_IMPORT_TOOL,
        value=value,
        summary=summary,
        resource_bindings=job_postings_import_resource_bindings(summary),
        action_id="agact_import_1",
        invocation_id="aginv_import_1",
        call_id="call_import_1",
        purpose="导入用户提供的 JD",
    )

    validated, payload, resources = validate_job_postings_import_action(
        invocation,
        action,
    )

    assert validated == value
    assert payload.tool == JOB_POSTINGS_IMPORT_TOOL.spec.exact_ref
    assert resources.source_id == "src_1"
    assert "负责 Python 平台" not in str(action.safe_summary)

    action.safe_summary["submitted_count"] = 2
    with pytest.raises(AgentActionIntegrityError):
        validate_job_postings_import_action(invocation, action)


def test_persisted_job_graph_action_binds_exact_published_version() -> None:
    detail = _job_graph_detail()
    value = GenerateJobGraphToolInput(job_id="job_1")
    summary = job_graph_generate_safe_summary(detail)
    invocation, action = _generic_r2_action_bundle(
        tool=JOB_GRAPH_GENERATE_TOOL,
        value=value,
        summary=summary,
        resource_bindings=job_graph_generate_resource_bindings(detail, summary),
        action_id="agact_graph_1",
        invocation_id="aginv_graph_1",
        call_id="call_graph_1",
        purpose="重新生成岗位图谱",
    )

    validated, payload, resources = validate_job_graph_generate_action(
        invocation,
        action,
    )

    assert validated == value
    assert payload.tool == JOB_GRAPH_GENERATE_TOOL.spec.exact_ref
    assert resources.job_version_id == "jobv_1"

    invocation.tool_spec_digest = "f" * 64
    with pytest.raises(AgentActionIntegrityError):
        validate_job_graph_generate_action(invocation, action)


def test_persisted_decision_revalidates_signed_contract_and_current_projection() -> None:
    invocation, action = _action_bundle()
    del invocation
    decision = _decision(action)

    contract = validate_persisted_action_decision(decision, action)
    assert contract.outcome is DecisionOutcome.APPROVE

    decision.outcome = DecisionOutcome.DENY.value
    with pytest.raises(AgentActionIntegrityError):
        validate_persisted_action_decision(decision, action)


def test_human_decision_is_formal_atomic_wakeup_and_never_executes_tool() -> None:
    invocation, action = _action_bundle(actor_id="dev:local")
    run = SimpleNamespace(
        workspace_id="workspace_1",
        run_id="run_1",
        session_id="session_1",
        status="waiting_decision",
        state_version=3,
        event_sequence=2,
        last_event_hash="d" * 64,
        next_attempt_at=None,
        updated_at=NOW,
    )
    supervision = _supervision(action)
    repository = MagicMock(spec=AgentActionRepository)
    repository.get_owned_action_bundle = AsyncMock(
        return_value=(run, supervision, invocation, action)
    )
    repository.get_idempotent_decision = AsyncMock(return_value=None)
    repository.get_current_decision = AsyncMock(return_value=None)
    repository.flush = AsyncMock()
    control_repository = MagicMock(spec=AgentControlRepository)
    outbox_repository = MagicMock(spec=OutboxRepository)
    session = MagicMock()
    session.scalar = AsyncMock(
        return_value=SimpleNamespace(
            workspace_id="workspace_1",
            deleted_at=None,
            updated_at=NOW,
            reviewer_can_run_agent=False,
        )
    )
    readiness = AgentRuntimeReadiness(
        worker_ready=True,
        checkpointer_ready=True,
        run_lease_ready=True,
    )
    service = AgentActionService(
        repository,
        control_repository,
        outbox_repository,
        session,
        readiness,
        environment="development",
        auth_mode="dev_auto_login",
        dev_workspace_id="workspace_1",
    )

    snapshot = asyncio.run(
        service.decide(
            HumanActionDecisionCommand(
                workspace_id="workspace_1",
                actor_type="development",
                actor_id="dev:local",
                action_id=action.action_id,
                outcome=DecisionOutcome.APPROVE,
                expected_action_digest=action.action_digest,
                expected_action_version=1,
                idempotency_key="decision_1",
                reason="确认创建",
                request_id="request_1",
            )
        )
    )

    persisted = repository.add_decision.call_args.args[0]
    contract = validate_persisted_action_decision(persisted, action)
    assert contract.actor.source.value == "human"
    assert contract.outcome is DecisionOutcome.APPROVE
    assert snapshot.status is AgentActionStatus.APPROVED
    assert run.status == "queued"
    assert supervision.status == "active"
    assert supervision.pending_action_id is None
    assert control_repository.add_event.call_count == 1
    outbox_repository.enqueue_agent_run_wakeup.assert_called_once_with("run_1")
    repository.flush.assert_awaited_once()


def test_matching_action_decision_uses_exact_analysis_permission() -> None:
    invocation, action = _matching_action_bundle()
    run = SimpleNamespace(
        workspace_id="workspace_1",
        run_id="run_1",
        session_id="session_1",
        status="waiting_decision",
        state_version=3,
        event_sequence=2,
        last_event_hash="d" * 64,
        next_attempt_at=None,
        updated_at=NOW,
    )
    supervision = _supervision(action)
    repository = MagicMock(spec=AgentActionRepository)
    repository.get_owned_action_bundle = AsyncMock(
        return_value=(run, supervision, invocation, action)
    )
    repository.get_idempotent_decision = AsyncMock(return_value=None)
    repository.get_current_decision = AsyncMock(return_value=None)
    repository.flush = AsyncMock()
    workspace = SimpleNamespace(
        workspace_id="workspace_1",
        deleted_at=None,
        updated_at=NOW,
        reviewer_can_run_agent=False,
    )
    user = SimpleNamespace(user_id="user_1", status="active", updated_at=NOW)
    membership = SimpleNamespace(role="analyst", updated_at=NOW)
    session = MagicMock()
    session.scalar = AsyncMock(side_effect=[workspace, user, membership])
    service = AgentActionService(
        repository,
        MagicMock(spec=AgentControlRepository),
        MagicMock(spec=OutboxRepository),
        session,
        AgentRuntimeReadiness(
            worker_ready=True,
            checkpointer_ready=True,
            run_lease_ready=True,
        ),
        environment="test",
        auth_mode="session",
        dev_workspace_id="workspace_1",
    )

    snapshot = asyncio.run(
        service.decide(
            HumanActionDecisionCommand(
                workspace_id="workspace_1",
                actor_type="user",
                actor_id="user_1",
                action_id=action.action_id,
                outcome=DecisionOutcome.APPROVE,
                expected_action_digest=action.action_digest,
                expected_action_version=1,
                idempotency_key="approve_match_1",
            )
        )
    )

    assert snapshot.status is AgentActionStatus.APPROVED
    persisted = repository.add_decision.call_args.args[0]
    assert persisted.permission_snapshot["permissions"] == [
        "workspace.read",
        "data.read",
        "catalog.read",
        "analysis.run",
        "agent.run",
    ]


# ---------------------------------------------------------------------------
# F061 审批与运行控制解耦：approve → pause → resume 之后批准仍然有效
# ---------------------------------------------------------------------------


def _approve(supervision: SimpleNamespace) -> tuple[
    AgentToolInvocation,
    AgentActionRequest,
    AgentActionDecision,
]:
    """走真实的 AgentActionService.decide 落一次人工批准，返回决策与 Action。"""

    invocation, action = _action_bundle(actor_id="dev:local")
    supervision.pending_action_id = action.action_id
    supervision.pending_action_version = action.action_version
    run = SimpleNamespace(
        workspace_id="workspace_1",
        run_id="run_1",
        session_id="session_1",
        status="waiting_decision",
        state_version=3,
        event_sequence=2,
        last_event_hash="d" * 64,
        next_attempt_at=None,
        updated_at=NOW,
    )
    repository = MagicMock(spec=AgentActionRepository)
    repository.get_owned_action_bundle = AsyncMock(
        return_value=(run, supervision, invocation, action)
    )
    repository.get_idempotent_decision = AsyncMock(return_value=None)
    repository.get_current_decision = AsyncMock(return_value=None)
    repository.flush = AsyncMock()
    session = MagicMock()
    session.scalar = AsyncMock(
        return_value=SimpleNamespace(
            workspace_id="workspace_1",
            deleted_at=None,
            updated_at=NOW,
            reviewer_can_run_agent=False,
        )
    )
    service = AgentActionService(
        repository,
        MagicMock(spec=AgentControlRepository),
        MagicMock(spec=OutboxRepository),
        session,
        AgentRuntimeReadiness(
            worker_ready=True,
            checkpointer_ready=True,
            run_lease_ready=True,
        ),
        environment="development",
        auth_mode="dev_auto_login",
        dev_workspace_id="workspace_1",
    )
    asyncio.run(
        service.decide(
            HumanActionDecisionCommand(
                workspace_id="workspace_1",
                actor_type="development",
                actor_id="dev:local",
                action_id=action.action_id,
                outcome=DecisionOutcome.APPROVE,
                expected_action_digest=action.action_digest,
                expected_action_version=1,
                idempotency_key="decision_1",
                reason="确认创建",
                request_id="request_1",
            )
        )
    )
    return invocation, action, repository.add_decision.call_args.args[0]


def test_approval_binds_the_decision_boundary_not_the_command_counter() -> None:
    # F061：决策契约绑定 decision_sequence。运行控制命令已经把 command_sequence
    # 推到 5，本次批准的契约修订号仍然只跟决策边界走（2 → 3）。
    supervision = _supervision(
        _action_bundle()[1], command_sequence=5, decision_sequence=2
    )

    _, _, decision = _approve(supervision)

    contract = validate_persisted_action_decision(decision, _current_action(decision))
    assert contract.supervision_ref.revision == 3
    assert supervision.decision_sequence == 3
    # command_sequence 的对外语义不变，仍然逐条命令前移。
    assert supervision.command_sequence == 6


def test_approved_action_survives_pause_and_resume_and_still_executes() -> None:
    # F061：approve → pause → resume 之后，执行前的活体校验必须仍然认这次批准。
    # 此前它比对的是 command_sequence，pause / resume 各推进一次就让批准永久失效。
    supervision = _supervision(_action_bundle()[1])
    _, action, decision = _approve(supervision)
    contract = validate_persisted_action_decision(decision, action)

    # pause + resume：RunControlService 只前移 command_sequence
    # （见 test_agent_control.py::test_pause_and_resume_do_not_move_the_decision_boundary）。
    supervision.command_sequence += 2

    assert (
        _supervised_decision_is_live(
            contract,
            decision=decision,
            action=action,
            supervision=supervision,
        )
        is True
    )


@pytest.mark.parametrize(
    ("mutate", "why"),
    [
        # 取消运行关闭挂起的决策边界：已批准未执行的 Action 不得再执行。
        (
            lambda supervision, decision, action: setattr(
                supervision, "decision_sequence", supervision.decision_sequence + 1
            ),
            "决策边界前移",
        ),
        # 决策被后续决策取代（不再是 current）。
        (
            lambda supervision, decision, action: setattr(
                decision, "status", AgentDecisionStatus.SUPERSEDED.value
            ),
            "决策不再是 current",
        ),
        # Action 的当前决策已经换成了另一条。
        (
            lambda supervision, decision, action: setattr(
                action, "current_decision_id", "agdec_other"
            ),
            "Action 换了当前决策",
        ),
    ],
)
def test_genuinely_stale_approval_is_still_rejected(mutate, why: str) -> None:
    supervision = _supervision(_action_bundle()[1])
    _, action, decision = _approve(supervision)
    contract = validate_persisted_action_decision(decision, action)
    mutate(supervision, decision, action)

    assert (
        _supervised_decision_is_live(
            contract,
            decision=decision,
            action=action,
            supervision=supervision,
        )
        is False
    ), why


def _current_action(decision: AgentActionDecision) -> AgentActionRequest:
    """从落库决策反查它所属的 Action（decide 已把 Action 改成 approved）。"""

    _, action = _action_bundle(actor_id="dev:local")
    action.current_decision_id = decision.decision_id
    action.status = AgentActionStatus.APPROVED.value
    return action


def _supervision(
    action: AgentActionRequest,
    *,
    command_sequence: int = 0,
    decision_sequence: int | None = None,
) -> SimpleNamespace:
    """待决策的监督会话。

    ``decision_sequence`` 是与 ``command_sequence`` 解耦的决策边界修订号：
    pause / resume 只前移后者，不能让已批准但尚未执行的 Action 过期（F061）。
    默认与 command_sequence 相同，模拟迁移回填后的常见状态。
    """

    return SimpleNamespace(
        supervision_session_id="supervision_1",
        status="waiting_decision",
        command_sequence=command_sequence,
        decision_sequence=(
            command_sequence if decision_sequence is None else decision_sequence
        ),
        pending_action_id=action.action_id,
        pending_action_version=action.action_version,
        updated_at=NOW,
    )


def _action_bundle(
    *,
    actor_id: str = "user_1",
) -> tuple[AgentToolInvocation, AgentActionRequest]:
    value = CreateDataSourceToolInput(
        name="示例招聘站",
        source_type="job_board",
        base_url="https://jobs.example.com",
        license="authorized",
        trust_level="high",
        description="经授权的职位数据源",
    )
    call = ProposedToolCall(
        call_id="call_create_source_1",
        tool_name=DATA_SOURCE_CREATE_TOOL.spec.name,
        tool_version=DATA_SOURCE_CREATE_TOOL.spec.version,
        arguments=value.model_dump(mode="json"),
    )
    input_digest = invocation_signature(call)
    invocation = AgentToolInvocation(
        invocation_id="aginv_1",
        workspace_id="workspace_1",
        run_id="run_1",
        call_id=call.call_id,
        tool_name=call.tool_name,
        tool_version=call.tool_version,
        tool_spec_digest=DATA_SOURCE_CREATE_TOOL.spec.digest,
        canonical_input=value.model_dump(mode="json"),
        input_digest=input_digest,
        purpose="创建经批准的数据源",
        actor_id=actor_id,
        authorization_snapshot_id="authz_1",
        authorization_snapshot_revision=1,
        created_at=NOW,
    )
    payload = ActionDigestPayload(
        action_id="agact_1",
        invocation_id=invocation.invocation_id,
        workspace_id=invocation.workspace_id,
        run_id=invocation.run_id,
        on_behalf_of_actor_id=invocation.actor_id,
        effective_mode=SupervisionMode.ASK_ME,
        tool=DATA_SOURCE_CREATE_TOOL.spec.exact_ref,
        canonical_input_digest=input_digest,
        purpose=invocation.purpose,
        risk=RiskAssessment(
            declared_risk=RiskLevel.R2,
            classifier_ref=VersionedRef(
                id="declared_risk_classifier",
                revision=1,
            ),
            status=RiskClassificationStatus.CLASSIFIED,
            classified_risk=RiskLevel.R2,
            effective_risk=RiskLevel.R2,
            reason_code="declared_risk",
        ),
        resource_bindings=(),
        required_permissions=(Permission.DATA_MANAGE,),
    )
    action = AgentActionRequest(
        action_id=payload.action_id,
        workspace_id=payload.workspace_id,
        run_id=payload.run_id,
        invocation_id=payload.invocation_id,
        action_version=1,
        action_digest=action_digest(payload),
        action_payload=payload.model_dump(mode="json"),
        input_digest=input_digest,
        safe_summary=data_source_create_safe_summary(value),
        status=AgentActionStatus.WAITING_DECISION.value,
        current_decision_id=None,
        row_version=1,
        created_at=NOW,
        updated_at=NOW,
    )
    return invocation, action


def _matching_action_bundle() -> tuple[AgentToolInvocation, AgentActionRequest]:
    value = CreateMatchToolInput(
        target_job_id="job_1",
        resume_id="resume_1",
    )
    detail = MatchDetailResult(
        match_id="match_preview",
        target_job_id="job_1",
        resume_id="resume_1",
        candidate_name=None,
        overall_score=0.75,
        dimension_scores={
            "required_skills": 0.8,
            "preferred_skills": 0.7,
            "project_experience": 0.78,
            "domain_experience": 0.77,
        },
        matched_skills=[],
        missing_skills=[],
        advantage_skills=[],
        status="succeeded",
        error_message=None,
        match_level=MatchLevel.GOOD,
        created_at=NOW,
        updated_at=NOW,
    )
    preparation = BoundMatchPreparation(
        workspace_id="workspace_1",
        target_job_id="job_1",
        job_version_id="jobv_1",
        job_version_number=1,
        job_title="AI 工程师",
        resume_id="resume_1",
        resume_parse_run_id="parse_1",
        resume_run_no=1,
        algorithm_version="e0.1",
        job_snapshot={"job_version_id": "jobv_1", "skills": []},
        resume_snapshot={"parse_run_id": "parse_1", "skills": []},
        detail=detail,
    )
    summary = matching_create_safe_summary(preparation)
    call = ProposedToolCall(
        call_id="call_match_1",
        tool_name=MATCHING_CREATE_TOOL.spec.name,
        tool_version=MATCHING_CREATE_TOOL.spec.version,
        arguments=value.model_dump(mode="json"),
    )
    input_digest = invocation_signature(call)
    invocation = AgentToolInvocation(
        invocation_id="aginv_match_1",
        workspace_id="workspace_1",
        run_id="run_1",
        call_id=call.call_id,
        tool_name=call.tool_name,
        tool_version=call.tool_version,
        tool_spec_digest=MATCHING_CREATE_TOOL.spec.digest,
        canonical_input=value.model_dump(mode="json"),
        input_digest=input_digest,
        purpose="创建匹配诊断记录",
        actor_id="user_1",
        authorization_snapshot_id="authz_1",
        authorization_snapshot_revision=1,
        created_at=NOW,
    )
    payload = ActionDigestPayload(
        action_id="agact_match_1",
        invocation_id=invocation.invocation_id,
        workspace_id=invocation.workspace_id,
        run_id=invocation.run_id,
        on_behalf_of_actor_id=invocation.actor_id,
        effective_mode=SupervisionMode.ASK_ME,
        tool=MATCHING_CREATE_TOOL.spec.exact_ref,
        canonical_input_digest=input_digest,
        purpose=invocation.purpose,
        risk=RiskAssessment(
            declared_risk=RiskLevel.R2,
            classifier_ref=VersionedRef(
                id="declared_risk_classifier",
                revision=1,
            ),
            status=RiskClassificationStatus.CLASSIFIED,
            classified_risk=RiskLevel.R2,
            effective_risk=RiskLevel.R2,
            reason_code="declared_risk",
        ),
        resource_bindings=matching_create_resource_bindings(preparation, summary),
        required_permissions=MATCHING_CREATE_TOOL.spec.contract.required_permissions,
    )
    action = AgentActionRequest(
        action_id=payload.action_id,
        workspace_id=invocation.workspace_id,
        run_id=invocation.run_id,
        invocation_id=invocation.invocation_id,
        action_version=1,
        action_digest=action_digest(payload),
        action_payload=payload.model_dump(mode="json"),
        input_digest=input_digest,
        safe_summary=summary,
        status=AgentActionStatus.WAITING_DECISION.value,
        row_version=1,
        created_at=NOW,
        updated_at=NOW,
    )
    return invocation, action


def _generic_r2_action_bundle(
    *,
    tool,
    value,
    summary: dict[str, object],
    resource_bindings,
    action_id: str,
    invocation_id: str,
    call_id: str,
    purpose: str,
) -> tuple[AgentToolInvocation, AgentActionRequest]:
    call = ProposedToolCall(
        call_id=call_id,
        tool_name=tool.spec.name,
        tool_version=tool.spec.version,
        arguments=value.model_dump(mode="json"),
    )
    input_digest = invocation_signature(call)
    invocation = AgentToolInvocation(
        invocation_id=invocation_id,
        workspace_id="workspace_1",
        run_id="run_1",
        call_id=call.call_id,
        tool_name=call.tool_name,
        tool_version=call.tool_version,
        tool_spec_digest=tool.spec.digest,
        canonical_input=value.model_dump(mode="json"),
        input_digest=input_digest,
        purpose=purpose,
        actor_id="user_1",
        authorization_snapshot_id="authz_1",
        authorization_snapshot_revision=1,
        created_at=NOW,
    )
    payload = ActionDigestPayload(
        action_id=action_id,
        invocation_id=invocation_id,
        workspace_id="workspace_1",
        run_id="run_1",
        on_behalf_of_actor_id="user_1",
        effective_mode=SupervisionMode.ASK_ME,
        tool=tool.spec.exact_ref,
        canonical_input_digest=input_digest,
        purpose=purpose,
        risk=RiskAssessment(
            declared_risk=RiskLevel.R2,
            classifier_ref=VersionedRef(
                id="declared_risk_classifier",
                revision=1,
            ),
            status=RiskClassificationStatus.CLASSIFIED,
            classified_risk=RiskLevel.R2,
            effective_risk=RiskLevel.R2,
            reason_code="declared_risk",
        ),
        resource_bindings=resource_bindings,
        required_permissions=tool.spec.contract.required_permissions,
    )
    action = AgentActionRequest(
        action_id=action_id,
        workspace_id="workspace_1",
        run_id="run_1",
        invocation_id=invocation_id,
        action_version=1,
        action_digest=action_digest(payload),
        action_payload=payload.model_dump(mode="json"),
        input_digest=input_digest,
        safe_summary=summary,
        status=AgentActionStatus.WAITING_DECISION.value,
        row_version=1,
        created_at=NOW,
        updated_at=NOW,
    )
    return invocation, action


def _job_graph_detail() -> JobDetailRow:
    job = Job(
        job_id="job_1",
        job_number="JOB-000001",
        identity_type="concept",
        normalized_name="ai_engineer",
        field="data_ai",
        level="senior",
        status="published",
        current_version=1,
        published_version=1,
        current_extraction_revision_id="exrev_1",
        extraction_revision_no=1,
        created_at=NOW,
        updated_at=NOW,
    )
    version = JobVersion(
        job_version_id="jobv_1",
        job_id="job_1",
        version=1,
        job_name="AI 工程师",
        definition="负责 AI 平台",
        confidence=Decimal("0.9"),
        review_status="published",
        published_at=NOW,
    )
    relation = JobVersionSkill(
        job_version_skill_id="jobvskill_1",
        job_version_id="jobv_1",
        skill_id="skill_python",
        requirement_type="required",
        weight=Decimal("1"),
        confidence=Decimal("0.9"),
    )
    relation.evidences = []
    version.skills = [relation]
    return JobDetailRow(job=job, version=version)


def _decision(action: AgentActionRequest) -> AgentActionDecision:
    contract = create_action_decision(
        decision_id="agdec_1",
        action_id=action.action_id,
        action_digest_value=action.action_digest,
        decision_path=DecisionPath.HUMAN_REVIEW,
        supervision_ref=VersionedRef(id="supervision_1", revision=1),
        workspace_authz_epoch=1,
        policy_ref=VersionedRef(id="agent_policy_ask_me", revision=1),
        actor=HumanDecisionActor(
            actor_id="user_1",
            permission_snapshot_ref=VersionedRef(id="authz_1", revision=1),
            decision_nonce="nonce_1",
        ),
        outcome=DecisionOutcome.APPROVE,
        reason_codes=("human_approved",),
    )
    action.current_decision_id = contract.decision_id
    action.status = AgentActionStatus.APPROVED.value
    return AgentActionDecision(
        decision_id=contract.decision_id,
        workspace_id=action.workspace_id,
        run_id=action.run_id,
        action_id=action.action_id,
        source=contract.actor.source.value,
        outcome=contract.outcome.value,
        decision_path=contract.decision_path.value,
        actor_type="user",
        actor_id="user_1",
        reason_text=None,
        decision_contract=contract.model_dump(mode="json"),
        permission_snapshot={"permissions": ["agent.run", "data.manage"]},
        decision_binding_digest=contract.decision_binding_digest,
        decision_digest=contract.decision_digest,
        idempotency_key="decision_1",
        request_digest="c" * 64,
        status=AgentDecisionStatus.CURRENT.value,
        valid_until=None,
        created_at=NOW,
    )
