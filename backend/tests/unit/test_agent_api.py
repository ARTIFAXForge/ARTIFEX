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

from artifex.agent.contracts import AgentBudget, BudgetState, SupervisionMode
from artifex.agent.control import (
    AgentRunConflictError,
    AgentRunIdempotencyConflictError,
    AgentRunNotFoundError,
    AgentRunsUnavailableError,
    AgentSessionNotFoundError,
    RunControlService,
)
from artifex.api.routers.agent import (
    cancel_agent_run,
    create_agent_run,
    create_agent_session,
    get_agent_run,
    list_agent_run_events,
    pause_agent_run,
    resume_agent_run,
)
from artifex.api.schemas.agent import (
    AgentRunControlRequest,
    CreateAgentRunRequest,
    CreateAgentSessionRequest,
)
from artifex.identity.permissions import WorkspaceRole
from artifex.identity.types import Principal, WorkspaceContext
from artifex.main import create_app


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
        "status": "queued",
        "revision": 1,
        "command_sequence": 0,
        "last_event_sequence": 1,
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
        user_message="请分析候选人与目标岗位",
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


def test_create_run_passes_idempotency_and_trusted_identity() -> None:
    service = MagicMock(spec=RunControlService)
    service.create_run = AsyncMock(return_value=_run())

    result = asyncio.run(
        create_agent_run(
            session_id="agent_session_001",
            payload=_run_payload(),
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
    assert result["data"]["requested_mode"] == "ask_me"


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


def test_event_replay_preserves_cursor_and_redacted_payload() -> None:
    service = MagicMock(spec=RunControlService)
    service.list_events = AsyncMock(
        return_value=SimpleNamespace(
            items=(
                SimpleNamespace(
                    event_id="agent_event_002",
                    run_id="agent_run_001",
                    sequence=2,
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
                "event_type": "run.paused",
                "payload": {"status": "paused"},
                "created_at": "2026-08-13T08:00:00Z",
            }
        ],
        "after_sequence": 1,
        "next_after_sequence": 2,
        "has_more": False,
    }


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
            AgentRunControlRequest(reason="用户请求"),
        )
    )

    command = operation.await_args.args[0]
    assert command.workspace_id == "ws_default"
    assert command.actor_id == "user_001"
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
            AgentRunControlRequest(),
        )
    )

    assert isinstance(result, JSONResponse)
    assert result.status_code == 409
    assert json.loads(result.body)["error"]["code"] == "AGENT_RUN_STATE_CONFLICT"


def test_resume_maps_closed_run_admission_gate_to_503() -> None:
    service = MagicMock(spec=RunControlService)
    service.resume = AsyncMock(side_effect=AgentRunsUnavailableError())

    result = asyncio.run(
        resume_agent_run(
            "agent_run_001",
            _request(),
            service,
            AgentRunControlRequest(),
        )
    )

    assert isinstance(result, JSONResponse)
    assert result.status_code == 503
    assert json.loads(result.body)["error"]["code"] == "AGENT_RUNS_UNAVAILABLE"


def test_agent_openapi_is_session_only_but_requires_workspace_header() -> None:
    schema = create_app().openapi()
    paths = schema["paths"]
    operations = (
        paths["/api/v1/agent/sessions"]["post"],
        paths["/api/v1/agent/sessions/{session_id}/runs"]["post"],
        paths["/api/v1/agent/runs/{run_id}"]["get"],
        paths["/api/v1/agent/runs/{run_id}/events"]["get"],
        paths["/api/v1/agent/runs/{run_id}/pause"]["post"],
        paths["/api/v1/agent/runs/{run_id}/resume"]["post"],
        paths["/api/v1/agent/runs/{run_id}/cancel"]["post"],
    )

    assert all(
        operation["security"] == [{"SessionCookie": [], "WorkspaceHeader": []}]
        for operation in operations
    )
    assert paths["/api/v1/agent/sessions/{session_id}/runs"]["post"]["responses"][
        "202"
    ]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/AgentRunResponse"
    }


def test_static_agent_contract_is_session_only_and_ask_me_only() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    schema = yaml.safe_load(
        (root / "contracts/api/openapi.yaml").read_text(encoding="utf-8")
    )
    operation = schema["paths"]["/agent/sessions/{session_id}/runs"]["post"]

    assert operation["security"] == [
        {"SessionCookie": [], "WorkspaceHeader": []}
    ]
    assert all("ApiKeyBearer" not in item for item in operation["security"])
    assert schema["components"]["schemas"]["AgentSupervisionMode"]["enum"] == [
        "ask_me"
    ]
    assert operation["responses"]["202"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/AgentRunResponse"}


def test_static_and_runtime_agent_operation_boundaries_match() -> None:
    from pathlib import Path

    runtime_paths = create_app().openapi()["paths"]
    root = Path(__file__).resolve().parents[3]
    static_paths = yaml.safe_load(
        (root / "contracts/api/openapi.yaml").read_text(encoding="utf-8")
    )["paths"]
    operations = (
        ("/agent/sessions", "post"),
        ("/agent/sessions/{session_id}/runs", "post"),
        ("/agent/runs/{run_id}", "get"),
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
