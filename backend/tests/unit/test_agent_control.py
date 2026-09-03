from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from artifex.agent.contracts import (
    AgentBudget,
    ApprovalPolicy,
    BudgetState,
    SupervisionMode,
)
from artifex.agent.control import (
    F1A_RUNTIME_NOT_READY,
    AgentControlIntegrityError,
    AgentRunConflictError,
    AgentRunIdempotencyConflictError,
    AgentRuntimeReadiness,
    AgentModelOption,
    AgentRunsUnavailableError,
    AgentSessionConfigurationRevisionConflictError,
    CreateAgentRunCommand,
    CreateAgentSessionCommand,
    RunControlCommand,
    RunControlService,
    SubmitAgentMessageCommand,
    UpdateAgentSessionConfigurationCommand,
)
from artifex.agent.events import agent_message_content_hash, agent_run_event_hash
from artifex.core.reasoning import ReasoningEffort
from artifex.models.agent import (
    AgentMessage,
    AgentMessageRole,
    AgentMessageType,
    AgentRun,
    AgentRunEvent,
    AgentRunStatus,
    AgentSession,
    AgentSupervisionSession,
    AgentSupervisionStatus,
)
from artifex.storage.postgres.agent import AgentControlRepository
from artifex.storage.postgres.outbox import OutboxRepository


NOW = datetime(2026, 8, 13, 8, 0, tzinfo=UTC)
READY = AgentRuntimeReadiness(
    worker_ready=True,
    checkpointer_ready=True,
    run_lease_ready=True,
)


def _repository() -> MagicMock:
    repository = MagicMock(spec=AgentControlRepository)
    repository.flush = AsyncMock()
    repository.get_session_for_owner = AsyncMock()
    repository.get_run_for_owner = AsyncMock()
    repository.get_idempotent_run = AsyncMock(return_value=None)
    repository.get_nonterminal_run_for_session = AsyncMock(return_value=None)
    repository.get_latest_session_configuration = AsyncMock(return_value=None)
    repository.get_initial_run_message = AsyncMock(return_value=None)
    repository.list_runs_for_session = AsyncMock(return_value=())
    repository.get_supervision_for_run = AsyncMock()
    repository.list_events = AsyncMock(return_value=())
    repository.list_messages = AsyncMock(return_value=())
    repository.get_message_by_idempotency_key = AsyncMock(return_value=None)
    repository.get_pending_input_request = AsyncMock()
    repository.get_pending_input_response = AsyncMock()
    repository.get_control_receipt = AsyncMock(return_value=None)
    repository.get_session = AsyncMock()
    repository.invalidate_waiting_actions_for_run = AsyncMock(return_value=())
    return repository


def _outbox() -> MagicMock:
    return MagicMock(spec=OutboxRepository)


def _service(
    repository: MagicMock,
    outbox: MagicMock,
    *,
    readiness: AgentRuntimeReadiness = READY,
    default_model: str = "agent-planner",
    available_models: tuple[AgentModelOption, ...] | None = None,
    default_reasoning_effort: ReasoningEffort | None = None,
    supported_reasoning_efforts: tuple[ReasoningEffort, ...] | None = None,
) -> RunControlService:
    return RunControlService(
        repository,
        outbox,
        readiness,
        default_model=default_model,
        available_models=available_models,
        default_reasoning_effort=default_reasoning_effort,
        supported_reasoning_efforts=supported_reasoning_efforts,
    )


def _run_command(**overrides: object) -> CreateAgentRunCommand:
    values: dict[str, object] = {
        "workspace_id": "ws_001",
        "actor_type": "user",
        "actor_id": "user_001",
        "session_id": "agsess_001",
        "idempotency_key": "create-001",
        "workflow_name": "person_job_matching",
        "workflow_version": "1",
        "purpose": "分析人岗匹配",
        "mode": SupervisionMode.ASK_ME,
        "user_message": "请分析候选人与岗位",
        "request_id": "request_001",
    }
    values.update(overrides)
    return CreateAgentRunCommand(**values)  # type: ignore[arg-type]


def _session() -> AgentSession:
    return AgentSession(
        session_id="agsess_001",
        workspace_id="ws_001",
        owner_actor_type="user",
        owner_actor_id="user_001",
        title="人岗匹配",
        message_sequence=0,
        created_at=NOW,
        updated_at=NOW,
    )


def _run(
    *,
    status: AgentRunStatus = AgentRunStatus.QUEUED,
) -> AgentRun:
    terminal = status in {
        AgentRunStatus.COMPLETED,
        AgentRunStatus.FAILED,
        AgentRunStatus.MANUAL_REPAIR,
        AgentRunStatus.CANCELLED,
    }
    return AgentRun(
        run_id="agrun_001",
        workspace_id="ws_001",
        session_id="agsess_001",
        created_by_actor_type="user",
        created_by_actor_id="user_001",
        contract_version="artifex-agent/1.0",
        workflow_name="person_job_matching",
        workflow_version="1",
        purpose="分析人岗匹配",
        requested_mode="ask_me",
        effective_mode="ask_me",
        status=status.value,
        state_version=1,
        request_idempotency_key="create-001",
        request_digest="a" * 64,
        budget_schema_version="artifex-agent-budget/1.0",
        budget_limits=AgentBudget().model_dump(mode="json"),
        budget_state=BudgetState().model_dump(mode="json"),
        event_sequence=1,
        last_event_hash="b" * 64,
        terminal_reason=status.value if terminal else None,
        finished_at=NOW if terminal else None,
        created_at=NOW,
        updated_at=NOW,
    )


def _supervision(
    *,
    status: AgentSupervisionStatus = AgentSupervisionStatus.ACTIVE,
) -> AgentSupervisionSession:
    terminal = status in {
        AgentSupervisionStatus.COMPLETED,
        AgentSupervisionStatus.FAILED,
        AgentSupervisionStatus.MANUAL_REPAIR,
        AgentSupervisionStatus.CANCELLED,
    }
    return AgentSupervisionSession(
        supervision_session_id="agsup_001",
        workspace_id="ws_001",
        run_id="agrun_001",
        requested_mode="ask_me",
        effective_mode="ask_me",
        status=status.value,
        command_sequence=0,
        # 决策边界修订号与 command_sequence 解耦：pause / resume 只前移后者，
        # 只有人工决策落库或取消运行关闭挂起边界时才前移它（F061）。
        decision_sequence=0,
        closed_at=NOW if terminal else None,
        created_at=NOW,
        updated_at=NOW,
    )


def _control_command(
    *,
    reason: str | None = "用户请求",
    idempotency_key: str = "control-001",
) -> RunControlCommand:
    return RunControlCommand(
        workspace_id="ws_001",
        actor_type="user",
        actor_id="user_001",
        run_id="agrun_001",
        idempotency_key=idempotency_key,
        reason=reason,
        request_id="request_002",
    )


def _submit_message_command(**overrides: object) -> SubmitAgentMessageCommand:
    values: dict[str, object] = {
        "workspace_id": "ws_001",
        "actor_type": "user",
        "actor_id": "user_001",
        "run_id": "agrun_001",
        "idempotency_key": "answer-001",
        "pending_input_id": "input_001",
        "pending_input_version": 1,
        "expected_checkpoint_version": 4,
        "answers": {"target_job": "后端开发工程师"},
        "request_id": "request_003",
    }
    values.update(overrides)
    return SubmitAgentMessageCommand(**values)  # type: ignore[arg-type]


def _input_request_message() -> AgentMessage:
    content = {
        "pending_input_id": "input_001",
        "pending_input_version": 1,
        "checkpoint_version": 4,
        "questions": [
            {
                "question_id": "target_job",
                "prompt": "目标岗位是什么？",
                "options": [],
            }
        ],
    }
    return AgentMessage(
        message_id="agmsg_request",
        workspace_id="ws_001",
        session_id="agsess_001",
        run_id="agrun_001",
        sequence=2,
        role=AgentMessageRole.ASSISTANT.value,
        message_type=AgentMessageType.INPUT_REQUEST.value,
        content_schema_version="artifex-agent-message/1.0",
        content=content,
        content_hash=agent_message_content_hash(
            schema_version="artifex-agent-message/1.0",
            content=content,
        ),
        actor_type=None,
        actor_id=None,
        pending_input_id="input_001",
        idempotency_key="run:agrun_001:input:input_001:request",
        created_at=NOW,
    )


def _capture_bundle(repository: MagicMock) -> tuple[object, object, object, object]:
    kwargs = repository.add_run_bundle.call_args.kwargs
    return (
        kwargs["run"],
        kwargs["supervision"],
        kwargs["message"],
        kwargs["first_event"],
    )


def test_f1a_readiness_fails_closed_after_idempotency_read_before_writes() -> None:
    repository = _repository()
    outbox = _outbox()
    service = _service(repository, outbox, readiness=F1A_RUNTIME_NOT_READY)

    with pytest.raises(
        AgentRunsUnavailableError,
        match="agent_worker,postgres_checkpointer,run_lease",
    ):
        asyncio.run(service.create_run(_run_command()))

    repository.get_idempotent_run.assert_awaited_once_with(
        workspace_id="ws_001",
        session_id="agsess_001",
        idempotency_key="create-001",
        actor_type="user",
        actor_id="user_001",
    )
    repository.get_session_for_owner.assert_not_awaited()
    repository.add_run_bundle.assert_not_called()
    outbox.enqueue_agent_run_wakeup.assert_not_called()


def test_readiness_requires_all_three_durable_runtime_components() -> None:
    for readiness in (
        AgentRuntimeReadiness(worker_ready=True, checkpointer_ready=True),
        AgentRuntimeReadiness(worker_ready=True, run_lease_ready=True),
        AgentRuntimeReadiness(checkpointer_ready=True, run_lease_ready=True),
    ):
        assert readiness.accepts_runs is False
    assert READY.accepts_runs is True


def test_runtime_readiness_can_only_publish_all_components_together() -> None:
    readiness = AgentRuntimeReadiness()

    readiness.mark_runtime_ready()
    assert readiness.accepts_runs is True

    readiness.mark_not_ready()
    assert readiness.accepts_runs is False
    assert readiness.missing_components == (
        "agent_worker",
        "postgres_checkpointer",
        "run_lease",
    )


def test_create_session_uses_server_owned_actor_and_never_commits() -> None:
    repository = _repository()
    result = asyncio.run(
        _service(repository, _outbox()).create_session(
            CreateAgentSessionCommand(
                workspace_id="ws_001",
                actor_type="user",
                actor_id="user_001",
                title="人岗匹配",
            )
        )
    )

    created = repository.add_session.call_args.args[0]
    assert created.workspace_id == "ws_001"
    assert created.owner_actor_type == "user"
    assert created.owner_actor_id == "user_001"
    assert result.session_id == created.session_id
    repository.flush.assert_awaited_once()


def test_session_configuration_is_persisted_and_applies_to_the_next_run() -> None:
    repository = _repository()
    outbox = _outbox()
    session = _session()
    repository.get_session_for_owner.return_value = session
    models = (
        AgentModelOption(
            id="deepseek-chat",
            label="DeepSeek Chat",
            supported_reasoning_efforts=(ReasoningEffort.LOW,),
        ),
        AgentModelOption(
            id="deepseek-reasoner",
            label="DeepSeek Reasoner",
            supported_reasoning_efforts=(
                ReasoningEffort.HIGH,
                ReasoningEffort.MAX,
            ),
        ),
    )
    service = _service(
        repository,
        outbox,
        default_model="deepseek-chat",
        available_models=models,
        default_reasoning_effort=ReasoningEffort.LOW,
    )

    updated = asyncio.run(
        service.update_session_configuration(
            UpdateAgentSessionConfigurationCommand(
                workspace_id="ws_001",
                actor_type="user",
                actor_id="user_001",
                session_id="agsess_001",
                expected_revision=0,
                updates={
                    "model": "deepseek-reasoner",
                    "reasoning_effort": "high",
                    "permission_mode": "ask_me",
                    "approval_policy": "always_ask",
                },
                request_id="request_config_001",
            )
        )
    )

    configuration_message = repository.add_message.call_args.args[0]
    assert configuration_message.run_id is None
    assert configuration_message.sequence == 1
    assert configuration_message.content_schema_version == (
        "artifex-agent-session-configuration/1.0"
    )
    assert updated.revision == 1
    assert updated.configuration.model == "deepseek-reasoner"
    assert updated.configuration.reasoning_effort is ReasoningEffort.HIGH

    repository.get_latest_session_configuration.return_value = configuration_message
    created = asyncio.run(
        service.create_run(
            _run_command(
                idempotency_key="create-after-config",
                reasoning_effort=None,
            )
        )
    )

    run, _, initial_message, event = _capture_bundle(repository)
    assert initial_message.sequence == 2
    assert initial_message.content["effective_model"] == "deepseek-reasoner"
    assert initial_message.content["approval_policy"] == "always_ask"
    assert run.requested_reasoning_effort is None
    assert run.effective_reasoning_effort == "high"
    assert created.effective_model == "deepseek-reasoner"
    assert created.approval_policy is ApprovalPolicy.ALWAYS_ASK
    assert event.payload["effective_model"] == "deepseek-reasoner"


def test_session_configuration_revision_conflict_and_same_target_retry() -> None:
    repository = _repository()
    outbox = _outbox()
    repository.get_session_for_owner.return_value = _session()
    models = (
        AgentModelOption(
            id="deepseek-chat",
            label="DeepSeek Chat",
            supported_reasoning_efforts=(ReasoningEffort.LOW,),
        ),
        AgentModelOption(
            id="deepseek-reasoner",
            label="DeepSeek Reasoner",
            supported_reasoning_efforts=(ReasoningEffort.HIGH,),
        ),
    )
    service = _service(
        repository,
        outbox,
        default_model="deepseek-chat",
        available_models=models,
        default_reasoning_effort=ReasoningEffort.LOW,
    )

    first = asyncio.run(
        service.update_session_configuration(
            UpdateAgentSessionConfigurationCommand(
                workspace_id="ws_001",
                actor_type="user",
                actor_id="user_001",
                session_id="agsess_001",
                expected_revision=0,
                updates={
                    "model": "deepseek-reasoner",
                    "reasoning_effort": "high",
                },
            )
        )
    )
    repository.get_latest_session_configuration.return_value = (
        repository.add_message.call_args.args[0]
    )

    retried = asyncio.run(
        service.update_session_configuration(
            UpdateAgentSessionConfigurationCommand(
                workspace_id="ws_001",
                actor_type="user",
                actor_id="user_001",
                session_id="agsess_001",
                expected_revision=0,
                updates={
                    "model": "deepseek-reasoner",
                    "reasoning_effort": "high",
                },
            )
        )
    )
    with pytest.raises(
        AgentSessionConfigurationRevisionConflictError,
        match="expected_revision=0, current_revision=1",
    ):
        asyncio.run(
            service.update_session_configuration(
                UpdateAgentSessionConfigurationCommand(
                    workspace_id="ws_001",
                    actor_type="user",
                    actor_id="user_001",
                    session_id="agsess_001",
                    expected_revision=0,
                    updates={
                        "model": "deepseek-chat",
                        "reasoning_effort": "low",
                    },
                )
            )
        )

    assert first.revision == retried.revision == 1
    assert repository.add_message.call_count == 1


def test_empty_model_effort_catalog_is_authoritative() -> None:
    repository = _repository()
    outbox = _outbox()
    repository.get_session_for_owner.return_value = _session()
    service = _service(
        repository,
        outbox,
        default_model="deepseek-chat",
        available_models=(
            AgentModelOption(
                id="deepseek-chat",
                label="DeepSeek Chat",
                supported_reasoning_efforts=(),
            ),
        ),
        supported_reasoning_efforts=(ReasoningEffort.HIGH,),
    )

    with pytest.raises(AgentRunConflictError, match="支持: none"):
        asyncio.run(
            service.create_run(_run_command(reasoning_effort=ReasoningEffort.HIGH))
        )

    repository.add_run_bundle.assert_not_awaited()


def test_persisted_configuration_and_run_snapshot_reject_wrong_model_types() -> None:
    repository = _repository()
    outbox = _outbox()
    session = _session()
    repository.get_session_for_owner.return_value = session
    invalid_configuration = {
        "revision": 1,
        "configuration": {
            "model": 42,
            "reasoning_effort": None,
            "permission_mode": "ask_me",
            "approval_policy": "always_ask",
        },
    }
    repository.get_latest_session_configuration.return_value = AgentMessage(
        message_id="agmsg_config_invalid",
        workspace_id="ws_001",
        session_id="agsess_001",
        run_id=None,
        sequence=1,
        role=AgentMessageRole.SYSTEM.value,
        message_type=AgentMessageType.SYSTEM_MESSAGE.value,
        content_schema_version="artifex-agent-session-configuration/1.0",
        content=invalid_configuration,
        content_hash=agent_message_content_hash(
            schema_version="artifex-agent-session-configuration/1.0",
            content=invalid_configuration,
        ),
        actor_type="user",
        actor_id="user_001",
        idempotency_key="config-invalid",
        created_at=NOW,
    )
    service = _service(repository, outbox)

    with pytest.raises(AgentControlIntegrityError, match="配置载荷无效"):
        asyncio.run(
            service.get_session_configuration(
                workspace_id="ws_001",
                actor_type="user",
                actor_id="user_001",
                session_id="agsess_001",
            )
        )

    run_content = {
        "text": "请分析候选人与岗位",
        "effective_model": 42,
        "approval_policy": "always_ask",
    }
    repository.get_run_for_owner.return_value = _run()
    repository.get_supervision_for_run.return_value = _supervision()
    repository.get_initial_run_message.return_value = AgentMessage(
        message_id="agmsg_run_invalid",
        workspace_id="ws_001",
        session_id="agsess_001",
        run_id="agrun_001",
        sequence=2,
        role=AgentMessageRole.USER.value,
        message_type=AgentMessageType.USER_MESSAGE.value,
        content_schema_version="artifex-agent-message/1.0",
        content=run_content,
        content_hash=agent_message_content_hash(
            schema_version="artifex-agent-message/1.0",
            content=run_content,
        ),
        actor_type="user",
        actor_id="user_001",
        idempotency_key="run:agrun_001:initial",
        created_at=NOW,
    )
    with pytest.raises(AgentControlIntegrityError, match="固化配置载荷无效"):
        asyncio.run(
            service.get_run(
                workspace_id="ws_001",
                actor_type="user",
                actor_id="user_001",
                run_id="agrun_001",
            )
        )


def test_same_session_rejects_interleaved_run_then_allows_terminal_continuation() -> (
    None
):
    repository = _repository()
    outbox = _outbox()
    session = _session()
    repository.get_session_for_owner.return_value = session
    created_runs: list[AgentRun] = []

    async def capture_bundle(**kwargs: object) -> None:
        created_runs.append(kwargs["run"])  # type: ignore[arg-type]

    async def current_nonterminal(**_: object) -> AgentRun | None:
        return next(
            (
                run
                for run in created_runs
                if run.status
                not in {
                    AgentRunStatus.COMPLETED.value,
                    AgentRunStatus.FAILED.value,
                    AgentRunStatus.MANUAL_REPAIR.value,
                    AgentRunStatus.CANCELLED.value,
                }
            ),
            None,
        )

    repository.add_run_bundle.side_effect = capture_bundle
    repository.get_nonterminal_run_for_session.side_effect = current_nonterminal
    service = _service(repository, outbox)

    first = asyncio.run(service.create_run(_run_command()))
    with pytest.raises(AgentRunConflictError, match="已有进行中的 Run"):
        asyncio.run(
            service.create_run(
                _run_command(
                    idempotency_key="create-002",
                    user_message="继续分析下一项",
                )
            )
        )

    created_runs[0].status = AgentRunStatus.COMPLETED.value
    second = asyncio.run(
        service.create_run(
            _run_command(
                idempotency_key="create-002",
                user_message="继续分析下一项",
            )
        )
    )

    first_message = repository.add_run_bundle.call_args_list[0].kwargs["message"]
    second_message = repository.add_run_bundle.call_args_list[1].kwargs["message"]
    assert first.run_id != second.run_id
    assert first.session_id == second.session_id == "agsess_001"
    assert (first_message.sequence, second_message.sequence) == (1, 2)
    assert second_message.content["text"] == "继续分析下一项"


def test_create_run_persists_one_atomic_bundle_and_wakeup() -> None:
    repository = _repository()
    outbox = _outbox()
    agent_session = _session()
    repository.get_session_for_owner.return_value = agent_session

    result = asyncio.run(_service(repository, outbox).create_run(_run_command()))

    run, supervision, message, event = _capture_bundle(repository)
    assert isinstance(run, AgentRun)
    assert run.status == AgentRunStatus.QUEUED.value
    assert run.next_attempt_at is not None
    assert run.workspace_id == message.workspace_id == event.workspace_id == "ws_001"
    assert run.session_id == message.session_id == event.session_id
    assert supervision.run_id == run.run_id == event.run_id
    assert message.content == {
        "text": "请分析候选人与岗位",
        "effective_model": "agent-planner",
        "approval_policy": "always_ask",
    }
    assert message.content_hash != ""
    assert event.sequence == run.event_sequence == 1
    assert event.previous_event_hash is None
    assert event.event_hash == run.last_event_hash
    assert len(run.request_digest) == 64
    assert result.run_id == run.run_id
    assert agent_session.message_sequence == 1
    outbox.enqueue_agent_run_wakeup.assert_called_once_with(run.run_id)
    repository.flush.assert_awaited_once()
    repository.get_session_for_owner.assert_awaited_once_with(
        workspace_id="ws_001",
        session_id="agsess_001",
        actor_type="user",
        actor_id="user_001",
        for_update=True,
    )


def test_create_run_uses_system_owned_default_budget() -> None:
    repository = _repository()
    outbox = _outbox()
    repository.get_session_for_owner.return_value = _session()

    asyncio.run(_service(repository, outbox).create_run(_run_command()))

    run, _, _, _ = _capture_bundle(repository)
    assert run.budget_limits == AgentBudget().model_dump(mode="json")


def test_create_run_persists_requested_and_effective_reasoning_effort() -> None:
    repository = _repository()
    outbox = _outbox()
    repository.get_session_for_owner.return_value = _session()
    service = _service(
        repository,
        outbox,
        default_reasoning_effort=ReasoningEffort.HIGH,
        supported_reasoning_efforts=(
            ReasoningEffort.OFF,
            ReasoningEffort.HIGH,
            ReasoningEffort.MAX,
        ),
    )

    result = asyncio.run(
        service.create_run(_run_command(reasoning_effort=ReasoningEffort.MAX))
    )

    run, _, _, event = _capture_bundle(repository)
    assert run.requested_reasoning_effort == "max"
    assert run.effective_reasoning_effort == "max"
    assert result.requested_reasoning_effort is ReasoningEffort.MAX
    assert result.effective_reasoning_effort is ReasoningEffort.MAX
    assert event.payload["requested_reasoning_effort"] == "max"
    assert event.payload["effective_reasoning_effort"] == "max"


def test_create_run_uses_profile_reasoning_default_without_changing_request_digest() -> (
    None
):
    repository = _repository()
    outbox = _outbox()
    repository.get_session_for_owner.return_value = _session()
    service = _service(
        repository,
        outbox,
        default_reasoning_effort=ReasoningEffort.HIGH,
        supported_reasoning_efforts=(ReasoningEffort.HIGH,),
    )

    asyncio.run(service.create_run(_run_command()))

    run, _, _, _ = _capture_bundle(repository)
    assert run.requested_reasoning_effort is None
    assert run.effective_reasoning_effort == "high"


def test_create_run_rejects_unsupported_reasoning_effort_before_writes() -> None:
    repository = _repository()
    outbox = _outbox()
    repository.get_session_for_owner.return_value = _session()
    service = _service(
        repository,
        outbox,
        supported_reasoning_efforts=(
            ReasoningEffort.OFF,
            ReasoningEffort.HIGH,
            ReasoningEffort.MAX,
        ),
    )

    with pytest.raises(AgentRunConflictError, match="不支持思考强度 low"):
        asyncio.run(
            service.create_run(_run_command(reasoning_effort=ReasoningEffort.LOW))
        )

    repository.add_run_bundle.assert_not_called()
    outbox.enqueue_agent_run_wakeup.assert_not_called()


def test_create_run_idempotent_replay_returns_existing_without_new_writes() -> None:
    repository = _repository()
    outbox = _outbox()
    repository.get_session_for_owner.return_value = _session()
    service = _service(repository, outbox)

    first = asyncio.run(service.create_run(_run_command()))
    run, supervision, _, _ = _capture_bundle(repository)
    repository.get_idempotent_run.return_value = run
    repository.get_supervision_for_run.return_value = supervision

    replay = asyncio.run(
        _service(repository, outbox, readiness=AgentRuntimeReadiness()).create_run(
            _run_command()
        )
    )

    assert replay.run_id == first.run_id
    assert repository.add_run_bundle.call_count == 1
    outbox.enqueue_agent_run_wakeup.assert_called_once()


def test_create_run_rejects_idempotency_key_rebound_to_different_payload() -> None:
    repository = _repository()
    outbox = _outbox()
    repository.get_session_for_owner.return_value = _session()
    service = _service(repository, outbox)
    asyncio.run(service.create_run(_run_command()))
    run, _, _, _ = _capture_bundle(repository)
    repository.get_idempotent_run.return_value = run

    with pytest.raises(AgentRunIdempotencyConflictError):
        asyncio.run(service.create_run(_run_command(user_message="不同请求")))

    assert repository.add_run_bundle.call_count == 1
    outbox.enqueue_agent_run_wakeup.assert_called_once()


def test_pause_queued_appends_hashed_event_without_plaintext_reason() -> None:
    repository = _repository()
    outbox = _outbox()
    run = _run()
    supervision = _supervision()
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision

    result = asyncio.run(_service(repository, outbox).pause(_control_command()))

    event = repository.add_event.call_args.args[0]
    assert run.status == AgentRunStatus.PAUSED.value
    assert run.next_attempt_at is None
    assert supervision.status == AgentSupervisionStatus.PAUSED.value
    assert result.revision == 2
    assert event.sequence == 2
    assert event.previous_event_hash == "b" * 64
    assert event.event_hash == run.last_event_hash
    assert "reason" not in event.payload
    assert event.payload["reason_digest"] != "用户请求"
    outbox.enqueue_agent_run_wakeup.assert_not_called()


def test_pause_waiting_input_fails_closed_without_mutating_pending_state() -> None:
    repository = _repository()
    run = _run(status=AgentRunStatus.WAITING_INPUT)
    supervision = _supervision(status=AgentSupervisionStatus.WAITING_INPUT)
    supervision.pending_input_id = "input_001"
    supervision.pending_input_version = 1
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision

    with pytest.raises(AgentRunConflictError, match="不会改写 waiting_input"):
        asyncio.run(_service(repository, _outbox()).pause(_control_command()))

    assert run.status == AgentRunStatus.WAITING_INPUT.value
    assert supervision.pending_input_id == "input_001"
    repository.add_event.assert_not_called()


def test_resume_paused_requeues_and_enqueues_wakeup() -> None:
    repository = _repository()
    outbox = _outbox()
    run = _run(status=AgentRunStatus.PAUSED)
    supervision = _supervision(status=AgentSupervisionStatus.PAUSED)
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision

    result = asyncio.run(_service(repository, outbox).resume(_control_command()))

    assert result.status is AgentRunStatus.QUEUED
    assert run.next_attempt_at is not None
    assert supervision.status == AgentSupervisionStatus.ACTIVE.value
    outbox.enqueue_agent_run_wakeup.assert_called_once_with(run.run_id)
    repository.flush.assert_awaited()


def test_pause_and_resume_do_not_move_the_decision_boundary() -> None:
    # F061：pause / resume 是运行控制，不是决策边界。它们只前移 command_sequence；
    # decision_sequence 不动，已批准但尚未执行的 Action 恢复后照常执行
    # （执行前的活体校验比对的是 decision_sequence）。
    repository = _repository()
    outbox = _outbox()
    run = _run()
    supervision = _supervision()
    supervision.decision_sequence = 4
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision
    service = _service(repository, outbox)

    asyncio.run(service.pause(_control_command(idempotency_key="control-pause")))
    assert supervision.command_sequence == 1
    assert supervision.decision_sequence == 4

    asyncio.run(service.resume(_control_command(idempotency_key="control-resume")))
    assert supervision.command_sequence == 2
    assert supervision.decision_sequence == 4


def test_cancel_closes_the_decision_boundary_so_approved_actions_expire() -> None:
    # F061 的另一半：取消运行必须让已批准但尚未执行的 Action 失效，
    # 所以 cancel 是唯一前移 decision_sequence 的运行控制命令。
    repository = _repository()
    outbox = _outbox()
    run = _run(status=AgentRunStatus.WAITING_DECISION)
    supervision = _supervision(status=AgentSupervisionStatus.WAITING_DECISION)
    supervision.pending_action_id = "action_001"
    supervision.pending_action_version = 1
    supervision.decision_sequence = 4
    repository.invalidate_waiting_actions_for_run.return_value = ("action_001",)
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision

    asyncio.run(_service(repository, outbox).cancel(_control_command()))

    assert supervision.command_sequence == 1
    assert supervision.decision_sequence == 5


def test_new_supervision_session_starts_both_sequences_at_zero() -> None:
    # 新建监督会话必须显式给出 decision_sequence，否则第一次 cancel 会撞上 NULL。
    repository = _repository()
    repository.get_session_for_owner.return_value = _session()

    asyncio.run(_service(repository, _outbox()).create_run(_run_command()))

    _, supervision, _, _ = _capture_bundle(repository)
    assert supervision.command_sequence == 0
    assert supervision.decision_sequence == 0


def test_control_idempotency_replays_before_runtime_readiness_check() -> None:
    repository = _repository()
    outbox = _outbox()
    run = _run(status=AgentRunStatus.PAUSED)
    supervision = _supervision(status=AgentSupervisionStatus.PAUSED)
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision

    first = asyncio.run(_service(repository, outbox).resume(_control_command()))
    receipt = repository.add_control_receipt.call_args.args[0]
    repository.get_control_receipt.return_value = receipt
    unavailable = AgentRuntimeReadiness()
    replay = asyncio.run(
        _service(repository, outbox, readiness=unavailable).resume(_control_command())
    )

    assert replay == first
    assert repository.add_event.call_count == 1
    assert repository.add_control_receipt.call_count == 1
    outbox.enqueue_agent_run_wakeup.assert_called_once_with(run.run_id)


def test_control_idempotency_rejects_key_rebound_to_different_payload() -> None:
    repository = _repository()
    run = _run()
    supervision = _supervision()
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision
    service = _service(repository, _outbox())

    asyncio.run(service.pause(_control_command(reason="第一次")))
    receipt = repository.add_control_receipt.call_args.args[0]
    repository.get_control_receipt.return_value = receipt

    with pytest.raises(AgentRunIdempotencyConflictError):
        asyncio.run(service.pause(_control_command(reason="第二次")))

    assert repository.add_event.call_count == 1
    assert repository.add_control_receipt.call_count == 1


def test_cancel_waiting_input_clears_pending_tuple_and_is_idempotent() -> None:
    repository = _repository()
    outbox = _outbox()
    run = _run(status=AgentRunStatus.WAITING_INPUT)
    supervision = _supervision(status=AgentSupervisionStatus.WAITING_INPUT)
    supervision.pending_input_id = "input_001"
    supervision.pending_input_version = 1
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision
    service = _service(repository, outbox)

    first = asyncio.run(service.cancel(_control_command()))
    receipt = repository.add_control_receipt.call_args.args[0]
    repository.get_control_receipt.return_value = receipt
    second = asyncio.run(service.cancel(_control_command()))

    assert first.status is AgentRunStatus.CANCELLED
    assert second.status is AgentRunStatus.CANCELLED
    assert supervision.pending_input_id is None
    assert supervision.pending_input_version is None
    assert run.next_attempt_at is None
    assert repository.add_event.call_count == 1
    assert repository.add_control_receipt.call_count == 1
    outbox.enqueue_agent_run_wakeup.assert_not_called()


def test_cancel_waiting_decision_invalidates_pending_action_atomically() -> None:
    repository = _repository()
    outbox = _outbox()
    run = _run(status=AgentRunStatus.WAITING_DECISION)
    supervision = _supervision(status=AgentSupervisionStatus.WAITING_DECISION)
    supervision.pending_action_id = "action_001"
    supervision.pending_action_version = 1
    repository.invalidate_waiting_actions_for_run.return_value = ("action_001",)
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision

    result = asyncio.run(_service(repository, outbox).cancel(_control_command()))

    assert result.status is AgentRunStatus.CANCELLED
    assert supervision.pending_action_id is None
    assert supervision.pending_action_version is None
    repository.invalidate_waiting_actions_for_run.assert_awaited_once_with(
        workspace_id="ws_001",
        run_id="agrun_001",
        now=result.updated_at,
    )
    event = repository.add_event.call_args.args[0]
    assert event.event_type == "run.cancelled"
    assert event.payload["invalidated_action_ids"] == ["action_001"]


def test_cancel_running_invalidates_action_before_worker_wakeup() -> None:
    repository = _repository()
    outbox = _outbox()
    run = _run(status=AgentRunStatus.RUNNING)
    supervision = _supervision()
    repository.invalidate_waiting_actions_for_run.return_value = ("action_001",)
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision

    result = asyncio.run(_service(repository, outbox).cancel(_control_command()))

    assert result.status is AgentRunStatus.CANCELLING
    repository.invalidate_waiting_actions_for_run.assert_awaited_once_with(
        workspace_id="ws_001",
        run_id="agrun_001",
        now=result.updated_at,
    )
    event = repository.add_event.call_args.args[0]
    assert event.event_type == "run.cancel_requested"
    assert event.payload["invalidated_action_ids"] == ["action_001"]
    outbox.enqueue_agent_run_wakeup.assert_called_once_with(run.run_id)


def test_event_hash_binds_previous_hash_payload_and_time() -> None:
    arguments = {
        "event_id": "agevt_001",
        "workspace_id": "ws_001",
        "run_id": "agrun_001",
        "session_id": "agsess_001",
        "supervision_session_id": "agsup_001",
        "sequence": 2,
        "schema_version": "artifex-agent-event/1.0",
        "event_type": "run.paused",
        "actor_type": "user",
        "actor_id": "user_001",
        "node": None,
        "request_id": "request_001",
        "payload": {"status": "paused"},
        "previous_event_hash": "a" * 64,
        "occurred_at": NOW,
    }

    baseline = agent_run_event_hash(**arguments)  # type: ignore[arg-type]
    tampered = dict(arguments)
    tampered["payload"] = {"status": "running"}

    assert len(baseline) == 64
    assert baseline != agent_run_event_hash(**tampered)  # type: ignore[arg-type]


def test_repository_owner_queries_bind_workspace_actor_type_and_row_lock() -> None:
    session = MagicMock()
    session.scalar = AsyncMock(return_value=None)
    repository = AgentControlRepository(session)

    asyncio.run(
        repository.get_run_for_owner(
            workspace_id="ws_001",
            run_id="agrun_001",
            actor_type="user",
            actor_id="user_001",
            for_update=True,
        )
    )

    statement = session.scalar.await_args.args[0]
    compiled = str(
        statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    assert "agent_runs.workspace_id = 'ws_001'" in compiled
    assert "agent_runs.created_by_actor_type = 'user'" in compiled
    assert "agent_runs.created_by_actor_id = 'user_001'" in compiled
    assert statement._for_update_arg is not None


def test_event_page_uses_owner_scope_and_stable_cursor() -> None:
    repository = _repository()
    run = _run()
    supervision = _supervision()
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision
    repository.list_events.return_value = tuple(
        AgentRunEvent(
            event_id=f"agevt_{sequence}",
            workspace_id="ws_001",
            run_id="agrun_001",
            session_id="agsess_001",
            supervision_session_id="agsup_001",
            sequence=sequence,
            schema_version="artifex-agent-event/1.0",
            event_type="run.test",
            actor_type="user",
            actor_id="user_001",
            payload={"sequence": sequence},
            previous_event_hash="a" * 64,
            event_hash=f"{sequence:064x}",
            occurred_at=NOW,
        )
        for sequence in (2, 3, 4)
    )

    page = asyncio.run(
        _service(repository, _outbox()).list_events(
            workspace_id="ws_001",
            actor_type="user",
            actor_id="user_001",
            run_id="agrun_001",
            after_sequence=1,
            limit=2,
        )
    )

    assert tuple(item.sequence for item in page.items) == (2, 3)
    assert page.next_after_sequence == 3
    assert page.has_more is True
    repository.list_events.assert_awaited_once_with(
        workspace_id="ws_001",
        run_id="agrun_001",
        after_sequence=1,
        limit=3,
    )


def test_message_page_is_owner_scoped_and_uses_stable_cursor() -> None:
    repository = _repository()
    repository.get_session_for_owner.return_value = _session()
    repository.list_messages.return_value = tuple(
        AgentMessage(
            message_id=f"agmsg_{sequence}",
            workspace_id="ws_001",
            session_id="agsess_001",
            run_id="agrun_001",
            sequence=sequence,
            role=AgentMessageRole.ASSISTANT.value,
            message_type=AgentMessageType.ASSISTANT_MESSAGE.value,
            content_schema_version="artifex-agent-message/1.0",
            content={"text": f"message {sequence}"},
            content_hash=f"{sequence:064x}",
            actor_type=None,
            actor_id=None,
            pending_input_id=None,
            idempotency_key=f"message-{sequence}",
            created_at=NOW,
        )
        for sequence in (2, 3, 4)
    )

    page = asyncio.run(
        _service(repository, _outbox()).list_messages(
            workspace_id="ws_001",
            actor_type="user",
            actor_id="user_001",
            session_id="agsess_001",
            after_sequence=1,
            limit=2,
        )
    )

    assert tuple(item.sequence for item in page.items) == (2, 3)
    assert page.next_after_sequence == 3
    assert page.has_more is True
    repository.list_messages.assert_awaited_once_with(
        workspace_id="ws_001",
        session_id="agsess_001",
        after_sequence=1,
        limit=3,
    )


def test_submit_message_atomically_requeues_exact_pending_checkpoint() -> None:
    repository = _repository()
    outbox = _outbox()
    run = _run(status=AgentRunStatus.WAITING_INPUT)
    run.checkpoint_head_namespace = "run:agrun_001:attempt:1"
    run.checkpoint_head_id = "checkpoint_004"
    run.checkpoint_head_attempt = 1
    run.checkpoint_head_version = 4
    supervision = _supervision(status=AgentSupervisionStatus.WAITING_INPUT)
    supervision.pending_input_id = "input_001"
    supervision.pending_input_version = 1
    session = _session()
    session.message_sequence = 2
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision
    repository.get_pending_input_request.return_value = _input_request_message()
    repository.get_session.return_value = session

    result = asyncio.run(
        _service(repository, outbox).submit_message(_submit_message_command())
    )

    message = repository.add_message.call_args.args[0]
    event = repository.add_event.call_args.args[0]
    assert result.status is AgentRunStatus.QUEUED
    assert result.pending_input_id is None
    assert result.checkpoint_version == 4
    assert run.next_attempt_at is not None
    assert supervision.status == AgentSupervisionStatus.ACTIVE.value
    assert supervision.pending_input_id is None
    assert message.message_type == AgentMessageType.INPUT_RESPONSE.value
    assert message.sequence == 3
    assert message.content == {
        "pending_input_id": "input_001",
        "pending_input_version": 1,
        "checkpoint_version": 4,
        "answers": {"target_job": "后端开发工程师"},
    }
    assert event.event_type == "run.input_received"
    assert "answers" not in event.payload
    assert event.payload["content_hash"] == message.content_hash
    assert run.last_event_hash == event.event_hash
    outbox.enqueue_agent_run_wakeup.assert_called_once_with("agrun_001")
    repository.flush.assert_awaited_once()


def test_submit_message_idempotent_replay_cannot_rebind_answer() -> None:
    repository = _repository()
    run = _run(status=AgentRunStatus.QUEUED)
    run.checkpoint_head_version = 4
    supervision = _supervision()
    session = _session()
    existing = AgentMessage(
        message_id="agmsg_response",
        workspace_id="ws_001",
        session_id="agsess_001",
        run_id="agrun_001",
        sequence=3,
        role=AgentMessageRole.USER.value,
        message_type=AgentMessageType.INPUT_RESPONSE.value,
        content_schema_version="artifex-agent-message/1.0",
        content={
            "pending_input_id": "input_001",
            "pending_input_version": 1,
            "checkpoint_version": 4,
            "answers": {"target_job": "后端开发工程师"},
        },
        content_hash="placeholder",
        actor_type="user",
        actor_id="user_001",
        pending_input_id="input_001",
        idempotency_key="answer-001",
        created_at=NOW,
    )
    command = _submit_message_command()
    existing.content_hash = agent_message_content_hash(
        schema_version="artifex-agent-message/1.0",
        content=existing.content,
    )
    lookup_order: list[str] = []

    async def lock_session(**_: object) -> AgentSession:
        lookup_order.append("session_lock")
        return session

    async def find_idempotent_message(**_: object) -> AgentMessage:
        lookup_order.append("idempotency_lookup")
        return existing

    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision
    repository.get_session.side_effect = lock_session
    repository.get_message_by_idempotency_key.side_effect = find_idempotent_message
    service = _service(repository, _outbox())

    replay = asyncio.run(service.submit_message(command))

    assert replay.status is AgentRunStatus.QUEUED
    assert lookup_order == ["session_lock", "idempotency_lookup"]
    repository.add_message.assert_not_called()
    repository.add_event.assert_not_called()

    replay_while_unavailable = asyncio.run(
        _service(
            repository,
            _outbox(),
            readiness=AgentRuntimeReadiness(),
        ).submit_message(command)
    )
    assert replay_while_unavailable.status is AgentRunStatus.QUEUED

    with pytest.raises(AgentRunIdempotencyConflictError):
        asyncio.run(
            service.submit_message(
                _submit_message_command(
                    answers={"target_job": "数据分析师"},
                )
            )
        )


def test_submit_message_rejects_stale_checkpoint_without_wakeup() -> None:
    repository = _repository()
    outbox = _outbox()
    run = _run(status=AgentRunStatus.WAITING_INPUT)
    run.checkpoint_head_version = 5
    supervision = _supervision(status=AgentSupervisionStatus.WAITING_INPUT)
    supervision.pending_input_id = "input_001"
    supervision.pending_input_version = 1
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision

    with pytest.raises(AgentRunConflictError, match="checkpoint 已变化"):
        asyncio.run(
            _service(repository, outbox).submit_message(_submit_message_command())
        )

    repository.add_message.assert_not_called()
    repository.add_event.assert_not_called()
    outbox.enqueue_agent_run_wakeup.assert_not_called()


def test_submit_message_rejects_answers_outside_current_question_set() -> None:
    repository = _repository()
    outbox = _outbox()
    run = _run(status=AgentRunStatus.WAITING_INPUT)
    run.checkpoint_head_version = 4
    supervision = _supervision(status=AgentSupervisionStatus.WAITING_INPUT)
    supervision.pending_input_id = "input_001"
    supervision.pending_input_version = 1
    repository.get_run_for_owner.return_value = run
    repository.get_supervision_for_run.return_value = supervision
    repository.get_pending_input_request.return_value = _input_request_message()

    with pytest.raises(AgentRunConflictError, match="问题集合完全一致"):
        asyncio.run(
            _service(repository, outbox).submit_message(
                _submit_message_command(
                    answers={"different_question": "后端开发工程师"},
                )
            )
        )

    repository.add_message.assert_not_called()
    repository.add_event.assert_not_called()
    outbox.enqueue_agent_run_wakeup.assert_not_called()
