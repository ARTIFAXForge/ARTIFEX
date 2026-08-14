from __future__ import annotations

from typing import Annotated, Any, Awaitable, Callable

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Body, Header, Query, Request, status
from fastapi.responses import JSONResponse

from artifex.agent.control import (
    AgentRunConflictError,
    AgentRunIdempotencyConflictError,
    AgentRunNotFoundError,
    AgentRunsUnavailableError,
    AgentSessionNotFoundError,
    CreateAgentRunCommand,
    CreateAgentSessionCommand,
    RunControlCommand,
    RunControlService,
    SubmitAgentMessageCommand,
)
from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.agent import (
    AgentMessageData,
    AgentMessagePageData,
    AgentMessagePageResponse,
    AgentRunControlRequest,
    AgentRunData,
    AgentRunEventData,
    AgentRunEventPageData,
    AgentRunEventPageResponse,
    AgentRunResponse,
    AgentSessionData,
    AgentSessionResponse,
    CreateAgentRunRequest,
    CreateAgentSessionRequest,
    SubmitAgentMessageRequest,
)
from artifex.api.schemas.data_source import ErrorResponse
from artifex.core.middleware import request_id_var
from artifex.identity.permissions import Permission
from artifex.identity.types import Principal, WorkspaceContext


router = APIRouter(
    prefix="/agent",
    tags=["agent"],
    route_class=AccessControlledRoute,
)

validation_error_response = {
    status.HTTP_400_BAD_REQUEST: {
        "model": ErrorResponse,
        "description": "请求参数不合法",
    }
}
not_found_response = {
    "model": ErrorResponse,
    "description": "Agent Session 或 Run 不存在",
}
conflict_response = {
    "model": ErrorResponse,
    "description": "幂等键冲突或 Run 当前状态不允许该操作",
}
unavailable_response = {
    "model": ErrorResponse,
    "description": "Agent 暂停接收新的 Run",
}
input_conflict_response = {
    "model": ErrorResponse,
    "description": "幂等键载荷冲突，或挂起输入、问题集合、Checkpoint 已变化",
}
input_unavailable_response = {
    "model": ErrorResponse,
    "description": "Agent 暂停接收新的输入回答；相同幂等请求仍可重放",
}


@router.post(
    "/sessions",
    operation_id="createAgentSession",
    status_code=status.HTTP_201_CREATED,
    response_model=AgentSessionResponse,
    responses=validation_error_response,
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def create_agent_session(
    request: Request,
    service: FromDishka[RunControlService],
    payload: Annotated[CreateAgentSessionRequest, Body()] = CreateAgentSessionRequest(),
) -> dict[str, object]:
    principal, workspace = _request_identity(request)
    result = await service.create_session(
        CreateAgentSessionCommand(
            workspace_id=workspace.workspace_id,
            actor_type=principal.audit_actor_type,
            actor_id=principal.actor_id,
            title=payload.title,
        )
    )
    data = AgentSessionData.model_validate(result, from_attributes=True)
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/sessions/{session_id}/messages",
    operation_id="listAgentSessionMessages",
    response_model=AgentMessagePageResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: not_found_response,
    },
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def list_agent_session_messages(
    session_id: str,
    request: Request,
    service: FromDishka[RunControlService],
    after_sequence: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
) -> Any:
    principal, workspace = _request_identity(request)
    try:
        result = await service.list_messages(
            session_id=session_id,
            workspace_id=workspace.workspace_id,
            actor_type=principal.audit_actor_type,
            actor_id=principal.actor_id,
            after_sequence=after_sequence,
            limit=limit,
        )
    except AgentSessionNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND,
            "AGENT_SESSION_NOT_FOUND",
            "Agent 会话不存在",
        )

    data = AgentMessagePageData(
        items=[
            AgentMessageData.model_validate(item, from_attributes=True)
            for item in result.items
        ],
        after_sequence=after_sequence,
        next_after_sequence=result.next_after_sequence,
        has_more=result.has_more,
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/sessions/{session_id}/runs",
    operation_id="createAgentRun",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AgentRunResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: not_found_response,
        status.HTTP_409_CONFLICT: conflict_response,
        status.HTTP_503_SERVICE_UNAVAILABLE: unavailable_response,
    },
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def create_agent_run(
    session_id: str,
    payload: CreateAgentRunRequest,
    request: Request,
    service: FromDishka[RunControlService],
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=1, max_length=200),
    ],
) -> Any:
    principal, workspace = _request_identity(request)
    try:
        result = await service.create_run(
            CreateAgentRunCommand(
                workspace_id=workspace.workspace_id,
                actor_type=principal.audit_actor_type,
                actor_id=principal.actor_id,
                session_id=session_id,
                idempotency_key=idempotency_key,
                workflow_name=payload.workflow_name,
                workflow_version=payload.workflow_version,
                purpose=payload.purpose,
                mode=payload.mode,
                user_message=payload.user_message,
                request_id=request_id_var.get() or None,
                budget=payload.budget,
            )
        )
    except AgentSessionNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND, "AGENT_SESSION_NOT_FOUND", "Agent 会话不存在"
        )
    except AgentRunIdempotencyConflictError:
        return _error(
            status.HTTP_409_CONFLICT,
            "AGENT_RUN_IDEMPOTENCY_CONFLICT",
            "幂等键已用于不同的 Run 请求",
        )
    except AgentRunConflictError as error:
        return _error(
            status.HTTP_409_CONFLICT,
            "AGENT_RUN_STATE_CONFLICT",
            str(error) or "Agent Run 请求与当前协议冲突",
        )
    except AgentRunsUnavailableError:
        return _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "AGENT_RUNS_UNAVAILABLE",
            "Agent 当前暂停接收新的 Run",
        )

    return _run_response(result)


@router.get(
    "/runs/{run_id}",
    operation_id="getAgentRun",
    response_model=AgentRunResponse,
    responses={status.HTTP_404_NOT_FOUND: not_found_response},
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def get_agent_run(
    run_id: str,
    request: Request,
    service: FromDishka[RunControlService],
) -> Any:
    principal, workspace = _request_identity(request)
    try:
        result = await service.get_run(
            workspace_id=workspace.workspace_id,
            actor_type=principal.audit_actor_type,
            actor_id=principal.actor_id,
            run_id=run_id,
        )
    except AgentRunNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND, "AGENT_RUN_NOT_FOUND", "Agent Run 不存在"
        )
    return _run_response(result)


@router.post(
    "/runs/{run_id}/messages",
    operation_id="submitAgentRunMessage",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AgentRunResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: not_found_response,
        status.HTTP_409_CONFLICT: input_conflict_response,
        status.HTTP_503_SERVICE_UNAVAILABLE: input_unavailable_response,
    },
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def submit_agent_run_message(
    run_id: str,
    payload: SubmitAgentMessageRequest,
    request: Request,
    service: FromDishka[RunControlService],
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=1, max_length=200),
    ],
) -> Any:
    principal, workspace = _request_identity(request)
    try:
        result = await service.submit_message(
            SubmitAgentMessageCommand(
                workspace_id=workspace.workspace_id,
                actor_type=principal.audit_actor_type,
                actor_id=principal.actor_id,
                run_id=run_id,
                idempotency_key=idempotency_key,
                pending_input_id=payload.pending_input_id,
                pending_input_version=payload.pending_input_version,
                expected_checkpoint_version=payload.expected_checkpoint_version,
                answers=dict(payload.answers),
                request_id=request_id_var.get() or None,
            )
        )
    except AgentRunNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND, "AGENT_RUN_NOT_FOUND", "Agent Run 不存在"
        )
    except AgentRunIdempotencyConflictError:
        return _error(
            status.HTTP_409_CONFLICT,
            "AGENT_MESSAGE_IDEMPOTENCY_CONFLICT",
            "幂等键已用于不同的输入回答",
        )
    except AgentRunConflictError as error:
        return _error(
            status.HTTP_409_CONFLICT,
            "AGENT_INPUT_STATE_CONFLICT",
            str(error) or "输入回答与 Agent Run 当前挂起点不匹配",
        )
    except AgentRunsUnavailableError:
        return _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "AGENT_RUNS_UNAVAILABLE",
            "Agent 当前暂停接收输入回答",
        )
    return _run_response(result)


@router.get(
    "/runs/{run_id}/events",
    operation_id="listAgentRunEvents",
    response_model=AgentRunEventPageResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: not_found_response,
    },
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def list_agent_run_events(
    run_id: str,
    request: Request,
    service: FromDishka[RunControlService],
    after_sequence: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
) -> Any:
    principal, workspace = _request_identity(request)
    try:
        result = await service.list_events(
            workspace_id=workspace.workspace_id,
            actor_type=principal.audit_actor_type,
            actor_id=principal.actor_id,
            run_id=run_id,
            after_sequence=after_sequence,
            limit=limit,
        )
    except AgentRunNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND, "AGENT_RUN_NOT_FOUND", "Agent Run 不存在"
        )

    data = AgentRunEventPageData(
        items=[
            AgentRunEventData.model_validate(item, from_attributes=True)
            for item in result.items
        ],
        after_sequence=after_sequence,
        next_after_sequence=result.next_after_sequence,
        has_more=result.has_more,
    )
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/runs/{run_id}/pause",
    operation_id="pauseAgentRun",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AgentRunResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: not_found_response,
        status.HTTP_409_CONFLICT: conflict_response,
    },
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def pause_agent_run(
    run_id: str,
    request: Request,
    service: FromDishka[RunControlService],
    payload: Annotated[AgentRunControlRequest, Body()] = AgentRunControlRequest(),
) -> Any:
    return await _control_run(service.pause, run_id, request, payload)


@router.post(
    "/runs/{run_id}/resume",
    operation_id="resumeAgentRun",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AgentRunResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: not_found_response,
        status.HTTP_409_CONFLICT: conflict_response,
        status.HTTP_503_SERVICE_UNAVAILABLE: unavailable_response,
    },
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def resume_agent_run(
    run_id: str,
    request: Request,
    service: FromDishka[RunControlService],
    payload: Annotated[AgentRunControlRequest, Body()] = AgentRunControlRequest(),
) -> Any:
    return await _control_run(service.resume, run_id, request, payload)


@router.post(
    "/runs/{run_id}/cancel",
    operation_id="cancelAgentRun",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AgentRunResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: not_found_response,
        status.HTTP_409_CONFLICT: conflict_response,
    },
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def cancel_agent_run(
    run_id: str,
    request: Request,
    service: FromDishka[RunControlService],
    payload: Annotated[AgentRunControlRequest, Body()] = AgentRunControlRequest(),
) -> Any:
    return await _control_run(service.cancel, run_id, request, payload)


async def _control_run(
    operation: Callable[[RunControlCommand], Awaitable[object]],
    run_id: str,
    request: Request,
    payload: AgentRunControlRequest,
) -> Any:
    principal, workspace = _request_identity(request)
    try:
        result = await operation(
            RunControlCommand(
                workspace_id=workspace.workspace_id,
                actor_type=principal.audit_actor_type,
                actor_id=principal.actor_id,
                run_id=run_id,
                reason=payload.reason,
                request_id=request_id_var.get() or None,
            )
        )
    except AgentRunNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND, "AGENT_RUN_NOT_FOUND", "Agent Run 不存在"
        )
    except AgentRunConflictError as error:
        return _error(
            status.HTTP_409_CONFLICT,
            "AGENT_RUN_STATE_CONFLICT",
            str(error) or "Agent Run 当前状态不允许该操作",
        )
    except AgentRunsUnavailableError:
        return _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "AGENT_RUNS_UNAVAILABLE",
            "Agent 当前暂停接收或恢复 Run",
        )
    return _run_response(result)


def _request_identity(request: Request) -> tuple[Principal, WorkspaceContext]:
    principal: Principal = request.state.principal
    workspace: WorkspaceContext = request.state.workspace_context
    return principal, workspace


def _run_response(result: object) -> dict[str, object]:
    data = AgentRunData.model_validate(result, from_attributes=True)
    return api_success(data.model_dump(mode="json"))


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=api_error(code, message))


__all__ = ["router"]
