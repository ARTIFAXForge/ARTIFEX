from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml
from fastapi import Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pydantic import ValidationError

from artifex.agent.action_service import (
    AgentActionConflictError,
    AgentActionIdempotencyConflictError,
    AgentActionNotFoundError,
    AgentActionPermissionError,
    AgentActionService,
)
from artifex.agent.contracts import (
    AgentBudget,
    ApprovalPolicy,
    BudgetState,
    DecisionOutcome,
    DecisionSource,
    SupervisionMode,
)
from artifex.agent.control import (
    AgentRunConflictError,
    AgentRunIdempotencyConflictError,
    AgentRunNotFoundError,
    AgentSessionConfigurationRevisionConflictError,
    AgentRunsUnavailableError,
    AgentSessionNotFoundError,
    RunControlService,
)
from artifex.agent.stream import AgentWorkspaceEventQueryService
from artifex.api.routers.agent import (
    cancel_agent_run,
    create_agent_run,
    create_agent_session,
    decide_agent_action,
    get_agent_action,
    get_agent_run,
    get_agent_configuration_capabilities,
    get_agent_session_configuration,
    list_agent_session_runs,
    list_agent_session_messages,
    list_agent_run_events,
    pause_agent_run,
    resume_agent_run,
    list_agent_workspace_events,
    submit_agent_run_message,
    update_agent_session_configuration,
)
from artifex.api.schemas.agent import (
    AgentConfigurationPatchRequest,
    AgentRunControlRequest,
    CreateAgentRunRequest,
    CreateAgentSessionRequest,
    HumanActionDecisionRequest,
    SubmitAgentMessageRequest,
    UpdateAgentSessionConfigurationRequest,
)
from artifex.core.reasoning import ReasoningEffort
from artifex.identity.permissions import WorkspaceRole
from artifex.identity.types import Principal, WorkspaceContext
from artifex.main import create_app
from artifex.storage.postgres.agent import AgentControlRepository


NOW = datetime(2026, 8, 13, 8, 0, tzinfo=UTC)


def _request() -> MagicMock:
    request = MagicMock(spec=Request)
    request.state.principal = Principal(
        auth_kind="session",
        actor_id="user_001",
        user_id="user_001",
    )
    request.state.workspace_context = WorkspaceContext(
        workspace_id="ws_default",
        organization_id="org_default",
        role=WorkspaceRole.OWNER,
        reviewer_can_run_agent=False,
    )
    return request


def _run(**overrides: object) -> SimpleNamespace:
    values: dict[str, object] = {
        "run_id": "agent_run_001",
        "session_id": "agent_session_001",
        "supervision_session_id": "supervision_001",
        "workspace_id": "ws_default",
        "created_by_actor_id": "user_001",
        "workflow_name": "person_job_matching",
        "workflow_version": "1",
        "purpose": "分析人岗匹配",
        "requested_mode": SupervisionMode.ASK_ME,
        "effective_mode": SupervisionMode.ASK_ME,
        "requested_reasoning_effort": None,
        "effective_reasoning_effort": None,
        "status": "queued",
        "revision": 1,
        "command_sequence": 0,
        "last_event_sequence": 1,
        "pending_input_id": None,
        "pending_input_version": None,
        "pending_action_id": None,
        "pending_action_version": None,
        "checkpoint_version": None,
        "budget_limits": AgentBudget(),
        "budget_usage": BudgetState(),
        "terminal_reason": None,
        "error_code": None,
        "created_at": NOW,
        "updated_at": NOW,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _run_payload() -> CreateAgentRunRequest:
    return CreateAgentRunRequest(
        workflow_name="person_job_matching",
        workflow_version="1",
        purpose="分析人岗匹配",
        mode="ask_me",
        reasoning_effort=ReasoningEffort.HIGH,
        user_message="请分析候选人与目标岗位",
    )


def test_create_run_request_rejects_user_budget_override() -> None:
    with pytest.raises(ValidationError):
        CreateAgentRunRequest.model_validate(
            {
                **_run_payload().model_dump(mode="json"),
                "budget": {"max_turns": 1},
            }
        )


def _message_payload() -> SubmitAgentMessageRequest:
    return SubmitAgentMessageRequest(
        pending_input_id="input_001",
        pending_input_version=1,
        expected_checkpoint_version=2,
        answers={"target_job": "软件工程师"},
    )


def _action(**overrides: object) -> SimpleNamespace:
    values: dict[str, object] = {
        "action_id": "agact_001",
        "run_id": "agent_run_001",
        "invocation_id": "aginv_001",
        "tool_name": "data_sources.create",
        "tool_version": "1",
        "action_version": 1,
        "action_digest": "a" * 64,
        "input_digest": "b" * 64,
        "risk_level": 2,
        "status": "waiting_decision",
        "summary": {"name": "示例招聘站", "source_type": "job_board"},
        "current_decision_id": None,
        "current_decision_source": None,
        "current_decision_outcome": None,
        "created_at": NOW,
        "updated_at": NOW,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.mark.parametrize(
    "answers",
    [
        {},
        {"target_job": "   "},
        {"bad question id": "软件工程师"},
        {f"question_{index}": "answer" for index in range(4)},
    ],
)
def test_submit_message_requires_bounded_non_empty_structured_answers(
    answers: dict[str, str],
) -> None:
    with pytest.raises(ValidationError):
        SubmitAgentMessageRequest(
            pending_input_id="input_001",
            pending_input_version=1,
            expected_checkpoint_version=2,
            answers=answers,
        )


@pytest.mark.parametrize(
    ("pending_input_version", "expected_checkpoint_version"),
    ((0, 2), (1, 0), (True, 2), (1, False)),
)
def test_submit_message_requires_positive_binding_versions(
    pending_input_version: int,
    expected_checkpoint_version: int,
) -> None:
    with pytest.raises(ValidationError):
        SubmitAgentMessageRequest(
            pending_input_id="input_001",
            pending_input_version=pending_input_version,
            expected_checkpoint_version=expected_checkpoint_version,
            answers={"target_job": "软件工程师"},
        )


def test_create_session_uses_server_owned_identity() -> None:
    service = MagicMock(spec=RunControlService)
    service.create_session = AsyncMock(
        return_value=SimpleNamespace(
            session_id="agent_session_001",
            workspace_id="ws_default",
            created_by_actor_id="user_001",
            title="人岗匹配",
            created_at=NOW,
            updated_at=NOW,
            pinned_at=None,
            archived_at=None,
        )
    )

    result = asyncio.run(
        create_agent_session(
            request=_request(),
            service=service,
            payload=CreateAgentSessionRequest(title="人岗匹配"),
        )
    )

    command = service.create_session.await_args.args[0]
    assert command.workspace_id == "ws_default"
    assert command.actor_id == "user_001"
    assert command.actor_type == "user"
    assert result["data"]["session_id"] == "agent_session_001"


def test_configuration_endpoints_expose_capabilities_and_patch_only_set_fields() -> (
    None
):
    service = MagicMock(spec=RunControlService)
    default_configuration = SimpleNamespace(
        model="deepseek-chat",
        reasoning_effort=ReasoningEffort.LOW,
        permission_mode=SupervisionMode.ASK_ME,
        approval_policy=ApprovalPolicy.ALWAYS_ASK,
    )
    available_models = (
        SimpleNamespace(
            id="deepseek-chat",
            label="DeepSeek Chat",
            supported_reasoning_efforts=(ReasoningEffort.LOW,),
        ),
        SimpleNamespace(
            id="deepseek-reasoner",
            label="DeepSeek Reasoner",
            supported_reasoning_efforts=(
                ReasoningEffort.HIGH,
                ReasoningEffort.MAX,
            ),
        ),
    )
    service.configuration_capabilities.return_value = SimpleNamespace(
        default_configuration=default_configuration,
        available_models=available_models,
        permission_modes=(SupervisionMode.ASK_ME,),
        approval_policies=(ApprovalPolicy.ALWAYS_ASK,),
    )
    updated_configuration = SimpleNamespace(
        model="deepseek-reasoner",
        reasoning_effort=ReasoningEffort.LOW,
        permission_mode=SupervisionMode.ASK_ME,
        approval_policy=ApprovalPolicy.ALWAYS_ASK,
    )
    service.update_session_configuration = AsyncMock(
        return_value=SimpleNamespace(
            session_id="agent_session_001",
            revision=2,
            configuration=updated_configuration,
            available_models=available_models,
            permission_modes=(SupervisionMode.ASK_ME,),
            approval_policies=(ApprovalPolicy.ALWAYS_ASK,),
            updated_at=NOW,
        )
    )

    capabilities = asyncio.run(
        get_agent_configuration_capabilities(
            request=_request(),
            service=service,
        )
    )
    updated = asyncio.run(
        update_agent_session_configuration(
            session_id="agent_session_001",
            payload=UpdateAgentSessionConfigurationRequest(
                expected_revision=1,
                configuration=AgentConfigurationPatchRequest(model="deepseek-reasoner"),
            ),
            request=_request(),
            service=service,
        )
    )

    assert capabilities["data"]["available_models"][1] == {
        "id": "deepseek-reasoner",
        "label": "DeepSeek Reasoner",
        "supported_reasoning_efforts": ["high", "max"],
    }
    command = service.update_session_configuration.await_args.args[0]
    assert command.workspace_id == "ws_default"
    assert command.expected_revision == 1
    assert command.updates == {"model": "deepseek-reasoner"}
    assert updated["data"]["revision"] == 2
    assert updated["data"]["configuration"]["model"] == "deepseek-reasoner"


@pytest.mark.parametrize("field", ("model", "permission_mode", "approval_policy"))
def test_configuration_patch_rejects_explicit_null_for_non_nullable_fields(
    field: str,
) -> None:
    with pytest.raises(ValidationError):
        AgentConfigurationPatchRequest.model_validate({field: None})

    cleared = AgentConfigurationPatchRequest(reasoning_effort=None)
    assert cleared.model_dump(mode="json", exclude_unset=True) == {
        "reasoning_effort": None
    }


def test_session_configuration_read_and_run_history_keep_trusted_scope() -> None:
    service = MagicMock(spec=RunControlService)
    configuration = SimpleNamespace(
        model="deepseek-chat",
        reasoning_effort=None,
        permission_mode=SupervisionMode.ASK_ME,
        approval_policy=ApprovalPolicy.ALWAYS_ASK,
    )
    model = SimpleNamespace(
        id="deepseek-chat",
        label="DeepSeek Chat",
        supported_reasoning_efforts=(),
    )
    service.get_session_configuration = AsyncMock(
        return_value=SimpleNamespace(
            session_id="agent_session_001",
            revision=0,
            configuration=configuration,
            available_models=(model,),
            permission_modes=(SupervisionMode.ASK_ME,),
            approval_policies=(ApprovalPolicy.ALWAYS_ASK,),
            updated_at=NOW,
        )
    )
    service.list_runs = AsyncMock(
        return_value=SimpleNamespace(
            items=(
                SimpleNamespace(
                    run_id="agent_run_001",
                    session_id="agent_session_001",
                    workflow_name="person_job_matching",
                    workflow_version="1",
                    purpose="首次分析",
                    status="completed",
                    last_event_sequence=4,
                    budget_usage=BudgetState(),
                    terminal_reason="completed",
                    error_code=None,
                    started_at=NOW,
                    finished_at=NOW,
                    created_at=NOW,
                    updated_at=NOW,
                ),
            ),
            after_sequence=0,
            next_after_sequence=1,
            has_more=False,
        )
    )

    read = asyncio.run(
        get_agent_session_configuration(
            session_id="agent_session_001",
            request=_request(),
            service=service,
        )
    )
    history = asyncio.run(
        list_agent_session_runs(
            session_id="agent_session_001",
            request=_request(),
            service=service,
            after_sequence=0,
            limit=100,
        )
    )

    assert read["data"]["configuration"]["model"] == "deepseek-chat"
    service.list_runs.assert_awaited_once_with(
        workspace_id="ws_default",
        actor_type="user",
        actor_id="user_001",
        session_id="agent_session_001",
        after_sequence=0,
        limit=100,
    )
    assert history["data"]["items"][0]["run_id"] == "agent_run_001"


def test_session_configuration_revision_conflict_has_stable_error_code() -> None:
    service = MagicMock(spec=RunControlService)
    service.update_session_configuration = AsyncMock(
        side_effect=AgentSessionConfigurationRevisionConflictError(
            expected_revision=1,
            current_revision=2,
        )
    )

    response = asyncio.run(
        update_agent_session_configuration(
            session_id="agent_session_001",
            payload=UpdateAgentSessionConfigurationRequest(
                expected_revision=1,
                configuration=AgentConfigurationPatchRequest(model="deepseek-chat"),
            ),
            request=_request(),
            service=service,
        )
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 409
    assert json.loads(response.body)["error"]["code"] == (
        "AGENT_CONFIGURATION_REVISION_CONFLICT"
    )


def test_create_run_passes_idempotency_and_trusted_identity() -> None:
    service = MagicMock(spec=RunControlService)
    service.create_run = AsyncMock(return_value=_run())

    result = asyncio.run(
        create_agent_run(
            session_id="agent_session_001",
            payload=_run_payload().model_copy(
                update={
                    "model": "deepseek-reasoner",
                    "approval_policy": ApprovalPolicy.ALWAYS_ASK,
                }
            ),
            request=_request(),
            service=service,
            idempotency_key="create-run-001",
        )
    )

    command = service.create_run.await_args.args[0]
    assert command.workspace_id == "ws_default"
    assert command.actor_id == "user_001"
    assert command.idempotency_key == "create-run-001"
    assert command.mode is SupervisionMode.ASK_ME
    assert command.model == "deepseek-reasoner"
    assert command.reasoning_effort is ReasoningEffort.HIGH
    assert command.approval_policy is ApprovalPolicy.ALWAYS_ASK
    assert result["data"]["requested_mode"] == "ask_me"


def test_agent_action_read_and_decision_use_server_owned_identity() -> None:
    service = MagicMock(spec=AgentActionService)
    service.get_action = AsyncMock(return_value=_action())
    service.decide = AsyncMock(
        return_value=_action(
            status="approved",
            current_decision_id="agdec_001",
            current_decision_source=DecisionSource.HUMAN,
            current_decision_outcome=DecisionOutcome.APPROVE,
        )
    )

    read = asyncio.run(
        get_agent_action(
            action_id="agact_001",
            request=_request(),
            service=service,
        )
    )
    decided = asyncio.run(
        decide_agent_action(
            action_id="agact_001",
            payload=HumanActionDecisionRequest(
                outcome=DecisionOutcome.APPROVE,
                expected_action_digest="a" * 64,
                expected_action_version=1,
                reason="确认创建",
            ),
            request=_request(),
            service=service,
            idempotency_key="decision-001",
        )
    )

    get_call = service.get_action.await_args.kwargs
    assert get_call == {
        "workspace_id": "ws_default",
        "actor_type": "user",
        "actor_id": "user_001",
        "action_id": "agact_001",
    }
    command = service.decide.await_args.args[0]
    assert command.workspace_id == "ws_default"
    assert command.actor_type == "user"
    assert command.actor_id == "user_001"
    assert command.action_id == "agact_001"
    assert command.outcome is DecisionOutcome.APPROVE
    assert command.expected_action_digest == "a" * 64
    assert command.expected_action_version == 1
    assert command.idempotency_key == "decision-001"
    assert read["data"]["status"] == "waiting_decision"
    assert decided["data"]["current_decision_source"] == "human"


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (AgentActionNotFoundError(), 404, "AGENT_ACTION_NOT_FOUND"),
        (
            AgentActionIdempotencyConflictError(),
            409,
            "AGENT_DECISION_IDEMPOTENCY_CONFLICT",
        ),
        (AgentActionConflictError("stale"), 409, "AGENT_ACTION_STATE_CONFLICT"),
        (
            AgentActionPermissionError("revoked"),
            403,
            "AGENT_ACTION_PERMISSION_DENIED",
        ),
        (AgentRunsUnavailableError(), 503, "AGENT_RUNS_UNAVAILABLE"),
    ],
)
def test_agent_action_decision_maps_domain_errors(
    error: Exception,
    status_code: int,
    code: str,
) -> None:
    service = MagicMock(spec=AgentActionService)
    service.decide = AsyncMock(side_effect=error)

    response = asyncio.run(
        decide_agent_action(
            action_id="agact_001",
            payload=HumanActionDecisionRequest(
                outcome=DecisionOutcome.DENY,
                expected_action_digest="a" * 64,
                expected_action_version=1,
            ),
            request=_request(),
            service=service,
            idempotency_key="decision-001",
        )
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == status_code
    assert json.loads(response.body)["error"]["code"] == code


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (AgentSessionNotFoundError(), 404, "AGENT_SESSION_NOT_FOUND"),
        (
            AgentRunIdempotencyConflictError(),
            409,
            "AGENT_RUN_IDEMPOTENCY_CONFLICT",
        ),
        (AgentRunsUnavailableError(), 503, "AGENT_RUNS_UNAVAILABLE"),
    ],
)
def test_create_run_maps_stable_errors(
    error: Exception,
    status_code: int,
    code: str,
) -> None:
    service = MagicMock(spec=RunControlService)
    service.create_run = AsyncMock(side_effect=error)

    result = asyncio.run(
        create_agent_run(
            session_id="agent_session_001",
            payload=_run_payload(),
            request=_request(),
            service=service,
            idempotency_key="create-run-001",
        )
    )

    assert isinstance(result, JSONResponse)
    assert result.status_code == status_code
    assert json.loads(result.body)["error"]["code"] == code


def test_get_run_hides_missing_or_invisible_run_as_not_found() -> None:
    service = MagicMock(spec=RunControlService)
    service.get_run = AsyncMock(side_effect=AgentRunNotFoundError())

    result = asyncio.run(get_agent_run("other_run", _request(), service))

    assert isinstance(result, JSONResponse)
    assert result.status_code == 404
    assert json.loads(result.body)["error"]["code"] == "AGENT_RUN_NOT_FOUND"
    service.get_run.assert_awaited_once_with(
        workspace_id="ws_default",
        actor_type="user",
        actor_id="user_001",
        run_id="other_run",
    )


def test_message_replay_preserves_session_cursor_and_structured_content() -> None:
    service = MagicMock(spec=RunControlService)
    service.list_messages = AsyncMock(
        return_value=SimpleNamespace(
            items=(
                SimpleNamespace(
                    message_id="agent_message_002",
                    session_id="agent_session_001",
                    run_id="agent_run_001",
                    sequence=2,
                    role="assistant",
                    message_type="input_request",
                    content_schema_version="artifex-agent-message/1.0",
                    content={
                        "questions": [
                            {
                                "question_id": "target_job",
                                "prompt": "目标岗位是什么？",
                            }
                        ]
                    },
                    pending_input_id="input_001",
                    created_at=NOW,
                ),
            ),
            next_after_sequence=2,
            has_more=False,
        )
    )

    result = asyncio.run(
        list_agent_session_messages(
            "agent_session_001",
            _request(),
            service,
            after_sequence=1,
            limit=100,
        )
    )

    service.list_messages.assert_awaited_once_with(
        session_id="agent_session_001",
        workspace_id="ws_default",
        actor_type="user",
        actor_id="user_001",
        after_sequence=1,
        limit=100,
    )
    assert result["data"]["items"][0] == {
        "message_id": "agent_message_002",
        "session_id": "agent_session_001",
        "run_id": "agent_run_001",
        "sequence": 2,
        "role": "assistant",
        "message_type": "input_request",
        "content_schema_version": "artifex-agent-message/1.0",
        "content": {
            "questions": [
                {
                    "question_id": "target_job",
                    "prompt": "目标岗位是什么？",
                }
            ]
        },
        "pending_input_id": "input_001",
        "created_at": "2026-08-13T08:00:00Z",
    }
    assert result["data"]["after_sequence"] == 1
    assert result["data"]["next_after_sequence"] == 2


def test_message_replay_hides_missing_or_invisible_session_as_not_found() -> None:
    service = MagicMock(spec=RunControlService)
    service.list_messages = AsyncMock(side_effect=AgentSessionNotFoundError())

    result = asyncio.run(
        list_agent_session_messages(
            "other_session",
            _request(),
            service,
            after_sequence=0,
            limit=100,
        )
    )

    assert isinstance(result, JSONResponse)
    assert result.status_code == 404
    assert json.loads(result.body)["error"]["code"] == "AGENT_SESSION_NOT_FOUND"


def test_submit_message_binds_answer_to_pending_input_and_checkpoint() -> None:
    service = MagicMock(spec=RunControlService)
    service.submit_message = AsyncMock(
        return_value=_run(
            status="queued",
            revision=4,
            command_sequence=1,
            last_event_sequence=3,
            checkpoint_version=2,
        )
    )

    result = asyncio.run(
        submit_agent_run_message(
            "agent_run_001",
            _message_payload(),
            _request(),
            service,
            "answer-input-001",
        )
    )

    command = service.submit_message.await_args.args[0]
    assert command.workspace_id == "ws_default"
    assert command.actor_type == "user"
    assert command.actor_id == "user_001"
    assert command.run_id == "agent_run_001"
    assert command.idempotency_key == "answer-input-001"
    assert command.pending_input_id == "input_001"
    assert command.pending_input_version == 1
    assert command.expected_checkpoint_version == 2
    assert command.answers == {"target_job": "软件工程师"}
    assert result["data"]["checkpoint_version"] == 2


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (AgentRunNotFoundError(), 404, "AGENT_RUN_NOT_FOUND"),
        (
            AgentRunIdempotencyConflictError(),
            409,
            "AGENT_MESSAGE_IDEMPOTENCY_CONFLICT",
        ),
        (
            AgentRunConflictError("挂起点版本不匹配"),
            409,
            "AGENT_INPUT_STATE_CONFLICT",
        ),
        (AgentRunsUnavailableError(), 503, "AGENT_RUNS_UNAVAILABLE"),
    ],
)
def test_submit_message_maps_stable_errors(
    error: Exception,
    status_code: int,
    code: str,
) -> None:
    service = MagicMock(spec=RunControlService)
    service.submit_message = AsyncMock(side_effect=error)

    result = asyncio.run(
        submit_agent_run_message(
            "agent_run_001",
            _message_payload(),
            _request(),
            service,
            "answer-input-001",
        )
    )

    assert isinstance(result, JSONResponse)
    assert result.status_code == status_code
    assert json.loads(result.body)["error"]["code"] == code


def test_event_replay_preserves_cursor_and_redacted_payload() -> None:
    service = MagicMock(spec=RunControlService)
    service.list_events = AsyncMock(
        return_value=SimpleNamespace(
            items=(
                SimpleNamespace(
                    event_id="agent_event_002",
                    run_id="agent_run_001",
                    sequence=2,
                    stream_sequence=1042,
                    event_type="run.paused",
                    payload={"status": "paused"},
                    created_at=NOW,
                ),
            ),
            next_after_sequence=2,
            has_more=False,
        )
    )

    result = asyncio.run(
        list_agent_run_events(
            "agent_run_001",
            _request(),
            service,
            after_sequence=1,
            limit=100,
        )
    )

    service.list_events.assert_awaited_once_with(
        workspace_id="ws_default",
        actor_type="user",
        actor_id="user_001",
        run_id="agent_run_001",
        after_sequence=1,
        limit=100,
    )

    assert result["data"] == {
        "items": [
            {
                "event_id": "agent_event_002",
                "run_id": "agent_run_001",
                "sequence": 2,
                "stream_sequence": 1042,
                "event_type": "run.paused",
                "payload": {"status": "paused"},
                "created_at": "2026-08-13T08:00:00Z",
            }
        ],
        "after_sequence": 1,
        "next_after_sequence": 2,
        "has_more": False,
    }


def test_workspace_event_replay_uses_stream_sequence_cursor() -> None:
    service = MagicMock(spec=AgentWorkspaceEventQueryService)
    service.list_events = AsyncMock(
        return_value=SimpleNamespace(
            items=(
                SimpleNamespace(
                    event_id="agent_event_002",
                    stream_sequence=1042,
                    session_id="agent_session_001",
                    run_id="agent_run_001",
                    run_sequence=2,
                    event_type="run.paused",
                    run=None,
                    message=None,
                    payload={"status": "paused", "revision": 2},
                    occurred_at=NOW,
                ),
            ),
            next_after_sequence=1042,
            has_more=False,
            head_sequence=1042,
        )
    )

    result = asyncio.run(
        list_agent_workspace_events(
            _request(),
            service,
            after_sequence=1041,
            limit=100,
        )
    )

    service.list_events.assert_awaited_once_with(
        workspace_id="ws_default",
        actor_type="user",
        actor_id="user_001",
        after_sequence=1041,
        limit=100,
    )
    assert result["data"]["items"][0]["stream_sequence"] == 1042
    assert result["data"]["items"][0]["run_sequence"] == 2
    assert result["data"]["head_sequence"] == 1042


@pytest.mark.parametrize(
    ("endpoint", "method_name", "status_value"),
    [
        (pause_agent_run, "pause", "paused"),
        (resume_agent_run, "resume", "queued"),
        (cancel_agent_run, "cancel", "cancelling"),
    ],
)
def test_control_commands_record_trusted_actor_and_reason(
    endpoint,
    method_name: str,
    status_value: str,
) -> None:
    service = MagicMock(spec=RunControlService)
    operation = AsyncMock(return_value=_run(status=status_value, command_sequence=1))
    setattr(service, method_name, operation)

    result = asyncio.run(
        endpoint(
            "agent_run_001",
            _request(),
            service,
            "control-001",
            AgentRunControlRequest(reason="用户请求"),
        )
    )

    command = operation.await_args.args[0]
    assert command.workspace_id == "ws_default"
    assert command.actor_id == "user_001"
    assert command.idempotency_key == "control-001"
    assert command.reason == "用户请求"
    assert result["data"]["status"] == status_value


def test_control_state_conflict_is_409() -> None:
    service = MagicMock(spec=RunControlService)
    service.resume = AsyncMock(side_effect=AgentRunConflictError("Run 已终止"))

    result = asyncio.run(
        resume_agent_run(
            "agent_run_001",
            _request(),
            service,
            "control-001",
            AgentRunControlRequest(),
        )
    )

    assert isinstance(result, JSONResponse)
    assert result.status_code == 409
    assert json.loads(result.body)["error"]["code"] == "AGENT_RUN_STATE_CONFLICT"


def test_control_idempotency_conflict_is_409() -> None:
    service = MagicMock(spec=RunControlService)
    service.pause = AsyncMock(side_effect=AgentRunIdempotencyConflictError())

    result = asyncio.run(
        pause_agent_run(
            "agent_run_001",
            _request(),
            service,
            "control-001",
            AgentRunControlRequest(),
        )
    )

    assert isinstance(result, JSONResponse)
    assert result.status_code == 409
    assert (
        json.loads(result.body)["error"]["code"] == "AGENT_CONTROL_IDEMPOTENCY_CONFLICT"
    )


def test_resume_maps_closed_run_admission_gate_to_503() -> None:
    service = MagicMock(spec=RunControlService)
    service.resume = AsyncMock(side_effect=AgentRunsUnavailableError())

    result = asyncio.run(
        resume_agent_run(
            "agent_run_001",
            _request(),
            service,
            "control-001",
            AgentRunControlRequest(),
        )
    )

    assert isinstance(result, JSONResponse)
    assert result.status_code == 503
    assert json.loads(result.body)["error"]["code"] == "AGENT_RUNS_UNAVAILABLE"


def test_agent_openapi_is_session_only_but_requires_workspace_header() -> None:
    schema = create_app().openapi()
    paths = schema["paths"]
    components = schema["components"]["schemas"]
    operations = (
        paths["/api/v1/agent/sessions"]["post"],
        paths["/api/v1/agent/sessions/{session_id}/messages"]["get"],
        paths["/api/v1/agent/events"]["get"],
        paths["/api/v1/agent/sessions/{session_id}/runs"]["post"],
        paths["/api/v1/agent/runs/{run_id}"]["get"],
        paths["/api/v1/agent/actions/{action_id}"]["get"],
        paths["/api/v1/agent/actions/{action_id}/decision"]["post"],
        paths["/api/v1/agent/runs/{run_id}/messages"]["post"],
        paths["/api/v1/agent/runs/{run_id}/events"]["get"],
        paths["/api/v1/agent/runs/{run_id}/pause"]["post"],
        paths["/api/v1/agent/runs/{run_id}/resume"]["post"],
        paths["/api/v1/agent/runs/{run_id}/cancel"]["post"],
    )

    assert all(
        operation["security"] == [{"SessionCookie": [], "WorkspaceHeader": []}]
        for operation in operations
    )
    workspace_events = paths["/api/v1/agent/events"]["get"]
    assert "当前登录主体" in workspace_events["description"]
    assert "next_after_sequence" in workspace_events["description"]
    assert paths["/api/v1/agent/sessions/{session_id}/runs"]["post"]["responses"][
        "202"
    ]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/AgentRunResponse"
    }
    assert paths["/api/v1/agent/runs/{run_id}/messages"]["post"]["responses"]["202"][
        "content"
    ]["application/json"]["schema"] == {"$ref": "#/components/schemas/AgentRunResponse"}
    answers_schema = components["SubmitAgentMessageRequest"]["properties"]["answers"]
    assert answers_schema["additionalProperties"] == {
        "type": "string",
        "minLength": 1,
        "maxLength": 20_000,
    }
    assert answers_schema["propertyNames"]["pattern"] == (
        r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$"
    )
    assert (
        paths["/api/v1/agent/runs/{run_id}/messages"]["post"]["responses"]["503"][
            "description"
        ]
        == "Agent 暂停接收新的输入回答；相同幂等请求仍可重放"
    )
    assert {"terminal_reason", "error_code"} <= set(
        components["AgentRunData"]["required"]
    )
    assert {"pending_action_id", "pending_action_version"} <= set(
        components["AgentRunData"]["required"]
    )
    decision = paths["/api/v1/agent/actions/{action_id}/decision"]["post"]
    assert "不直接在 HTTP 请求中执行 Tool" in decision["description"]
    assert decision["responses"]["503"]["description"] == (
        "Agent 暂停接收新的 Action Decision"
    )
    assert components["HumanActionDecisionRequest"]["properties"]["outcome"][
        "enum"
    ] == ["approve", "deny"]
    assert components["ReasoningEffort"]["enum"] == [
        "off",
        "minimal",
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    ]
    assert {
        "requested_reasoning_effort",
        "effective_reasoning_effort",
    } <= set(components["AgentRunData"]["required"])
    assert (
        components["AgentRunEventData"]["properties"]["stream_sequence"]["minimum"] == 1
    )
    for action in ("pause", "resume", "cancel"):
        parameters = paths[f"/api/v1/agent/runs/{{run_id}}/{action}"]["post"][
            "parameters"
        ]
        assert any(
            parameter.get("name") == "Idempotency-Key" for parameter in parameters
        )


def test_static_agent_contract_is_session_only_and_ask_me_only() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    schema = yaml.safe_load(
        (root / "contracts/api/openapi.yaml").read_text(encoding="utf-8")
    )
    operation = schema["paths"]["/agent/sessions/{session_id}/runs"]["post"]

    assert operation["security"] == [{"SessionCookie": [], "WorkspaceHeader": []}]
    assert all("ApiKeyBearer" not in item for item in operation["security"])
    assert schema["components"]["schemas"]["AgentSupervisionMode"]["enum"] == ["ask_me"]
    assert schema["components"]["schemas"]["AgentReasoningEffort"]["enum"] == [
        "off",
        "minimal",
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    ]
    assert operation["responses"]["202"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/AgentRunResponse"
    }
    configuration_update = schema["components"]["schemas"][
        "UpdateAgentSessionConfigurationRequest"
    ]
    assert configuration_update["required"] == [
        "expected_revision",
        "configuration",
    ]
    assert configuration_update["properties"]["expected_revision"]["minimum"] == 0

    submit = schema["paths"]["/agent/runs/{run_id}/messages"]["post"]
    assert submit["security"] == [{"SessionCookie": [], "WorkspaceHeader": []}]
    assert "不代表审批" in submit["description"]
    assert any(
        parameter.get("$ref", "").endswith("/IdempotencyKey")
        for parameter in submit["parameters"]
    )
    answers_schema = schema["components"]["schemas"]["SubmitAgentMessageRequest"][
        "properties"
    ]["answers"]
    assert answers_schema["propertyNames"]["pattern"] == (
        r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$"
    )
    assert answers_schema["additionalProperties"] == {
        "type": "string",
        "minLength": 1,
        "maxLength": 20_000,
    }
    decision = schema["paths"]["/agent/actions/{action_id}/decision"]["post"]
    assert decision["security"] == [{"SessionCookie": [], "WorkspaceHeader": []}]
    assert "不直接在 HTTP 请求中执行 Tool" in decision["description"]
    assert any(
        parameter.get("$ref", "").endswith("/IdempotencyKey")
        for parameter in decision["parameters"]
    )
    assert schema["components"]["schemas"]["HumanActionDecisionRequest"]["properties"][
        "outcome"
    ]["enum"] == ["approve", "deny"]


def test_static_and_runtime_agent_operation_boundaries_match() -> None:
    from pathlib import Path

    runtime_paths = create_app().openapi()["paths"]
    root = Path(__file__).resolve().parents[3]
    static_paths = yaml.safe_load(
        (root / "contracts/api/openapi.yaml").read_text(encoding="utf-8")
    )["paths"]
    operations = (
        ("/agent/configuration", "get"),
        ("/agent/preferences", "get"),
        ("/agent/preferences", "put"),
        ("/agent/notifications", "get"),
        ("/agent/notifications/{notification_id}/read", "patch"),
        ("/agent/notification-delivery-capabilities", "get"),
        ("/agent/push-subscription", "put"),
        ("/agent/push-subscription/disable", "post"),
        ("/agent/sessions", "post"),
        ("/agent/sessions/{session_id}/configuration", "get"),
        ("/agent/sessions/{session_id}/configuration", "patch"),
        ("/agent/sessions/{session_id}/messages", "get"),
        ("/agent/events", "get"),
        ("/agent/operations/observation", "get"),
        ("/agent/operations/rollout", "get"),
        ("/agent/sessions/{session_id}/runs", "post"),
        ("/agent/sessions/{session_id}/runs", "get"),
        ("/agent/runs/{run_id}", "get"),
        ("/agent/actions/{action_id}", "get"),
        ("/agent/actions/{action_id}/decision", "post"),
        ("/agent/runs/{run_id}/messages", "post"),
        ("/agent/runs/{run_id}/events", "get"),
        ("/agent/runs/{run_id}/pause", "post"),
        ("/agent/runs/{run_id}/resume", "post"),
        ("/agent/runs/{run_id}/cancel", "post"),
    )

    for path, method in operations:
        runtime = runtime_paths[f"/api/v1{path}"][method]
        static = static_paths[path][method]
        assert runtime["operationId"] == static["operationId"]
        assert runtime["security"] == static["security"]
        assert set(runtime["responses"]) == set(static["responses"])

    runtime_websocket = runtime_paths["/api/v1/agent/events"]["x-websocket"]
    static_websocket = static_paths["/agent/events"]["x-websocket"]
    assert runtime_websocket["operationId"] == static_websocket["operationId"]
    assert runtime_websocket["direction"] == "server-to-client"
    assert runtime_websocket["clientMessages"] is False
    assert runtime_websocket["security"] == [{"SessionCookie": []}]
    assert "周期复核" in runtime_websocket["description"]
    assert "4401" in runtime_websocket["description"]
    assert "周期复核" in static_websocket["description"]
    assert (
        runtime_websocket["messages"]["oneOf"] == static_websocket["messages"]["oneOf"]
    )

    runtime_submit = runtime_paths["/api/v1/agent/runs/{run_id}/messages"]["post"]
    static_submit = static_paths["/agent/runs/{run_id}/messages"]["post"]
    assert (
        runtime_submit["responses"]["409"]["description"]
        == static_submit["responses"]["409"]["description"]
    )
    assert (
        runtime_submit["responses"]["503"]["description"]
        == static_submit["responses"]["503"]["description"]
    )


def test_agent_routes_authenticate_before_request_validation() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/api/v1/agent/sessions/agent_session_001/runs",
        json={"mode": "review_for_me"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "HTTP_401"


def test_local_dev_agent_route_reaches_validation_without_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ARTIFEX_ENV", "development")
    monkeypatch.setenv("ARTIFEX_AUTH_MODE", "dev_auto_login")
    monkeypatch.setenv("ARTIFEX_AUTH_DEV_WORKSPACE_ID", "ws_default")
    monkeypatch.setenv("ARTIFEX_AUTH_DEV_ORGANIZATION_ID", "org_default")
    client = TestClient(create_app(), client=("127.0.0.1", 50000))

    response = client.post(
        "/api/v1/agent/sessions/agent_session_001/runs",
        headers={"X-Workspace-ID": "ws_default"},
        json={"mode": "review_for_me"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_f1a_runtime_route_rejects_valid_run_before_database_io(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        AgentControlRepository,
        "get_idempotent_run",
        AsyncMock(return_value=None),
    )
    monkeypatch.setenv("ARTIFEX_ENV", "development")
    monkeypatch.setenv("ARTIFEX_AUTH_MODE", "dev_auto_login")
    monkeypatch.setenv("ARTIFEX_AUTH_DEV_WORKSPACE_ID", "ws_default")
    monkeypatch.setenv("ARTIFEX_AUTH_DEV_ORGANIZATION_ID", "org_default")
    client = TestClient(create_app(), client=("127.0.0.1", 50000))

    response = client.post(
        "/api/v1/agent/sessions/agsess_missing/runs",
        headers={
            "X-Workspace-ID": "ws_default",
            "Idempotency-Key": "create-run-001",
        },
        json=_run_payload().model_dump(mode="json"),
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "AGENT_RUNS_UNAVAILABLE"
