from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Annotated, Any, Awaitable, Callable
from uuid import uuid4

from dishka.integrations.fastapi import FromDishka, inject
from fastapi import (
    APIRouter,
    Body,
    Header,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.responses import JSONResponse
from loguru import logger

from artifex.agent.control import (
    AgentRunConflictError,
    AgentRunIdempotencyConflictError,
    AgentRunNotFoundError,
    AgentRunsUnavailableError,
    AgentRuntimeReadiness,
    AgentSessionCursorError,
    AgentSessionConfigurationRevisionConflictError,
    AgentSessionNotFoundError,
    AgentSessionStateConflictError,
    CreateAgentRunCommand,
    CreateAgentSessionCommand,
    RunControlCommand,
    RunControlService,
    SubmitAgentMessageCommand,
    UpdateAgentSessionConfigurationCommand,
)
from artifex.agent.action_service import (
    AgentActionConflictError,
    AgentActionIdempotencyConflictError,
    AgentActionNotFoundError,
    AgentActionPermissionError,
    AgentActionService,
    HumanActionDecisionCommand,
)
from artifex.agent.operations import AgentOperationQueryService
from artifex.agent.preferences import (
    AgentWorkbenchPreferenceRevisionConflictError,
    AgentWorkbenchPreferenceService,
    AgentWorkbenchPreferencesResult,
    UpdateAgentWorkbenchPreferencesCommand,
    UpsertAgentPushSubscriptionCommand,
)
from artifex.agent.stream import (
    AgentWorkspaceEventQueryService,
    AgentWorkspaceEventReader,
    cursor_requires_resync,
)
from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.agent import (
    AgentActionData,
    AgentActionResponse,
    AgentConfigurationCapabilitiesData,
    AgentConfigurationCapabilitiesResponse,
    AgentMessageData,
    AgentMessagePageData,
    AgentMessagePageResponse,
    AgentConnectionReadyFrame,
    AgentEventFrame,
    AgentHeartbeatFrame,
    AgentObservationSummaryData,
    AgentObservationSummaryResponse,
    AgentNotificationData,
    AgentNotificationDeliveryCapabilitiesData,
    AgentNotificationDeliveryCapabilitiesResponse,
    AgentNotificationPageData,
    AgentNotificationPageResponse,
    AgentNotificationResponse,
    AgentNotificationPreferencesData,
    AgentPushSubscriptionData,
    AgentPushSubscriptionRequest,
    AgentPushSubscriptionResponse,
    AgentContextPreferencesData,
    AgentRolloutStateData,
    AgentRolloutStateResponse,
    AgentResyncRequiredFrame,
    AgentRunArtifactData,
    AgentRunArtifactListData,
    AgentRunArtifactListResponse,
    AgentRunControlRequest,
    AgentRunData,
    AgentRunEventData,
    AgentRunEventPageData,
    AgentRunEventPageResponse,
    AgentRunPageData,
    AgentRunPageResponse,
    AgentRunResponse,
    AgentRunSummaryData,
    AgentRuntimeReadinessData,
    AgentRuntimeReadinessResponse,
    AgentSessionData,
    AgentSessionConfigurationData,
    AgentSessionConfigurationResponse,
    AgentSessionPageData,
    AgentSessionPageResponse,
    AgentSessionResponse,
    AgentSessionSummaryData,
    AgentWorkspaceEventData,
    AgentWorkspaceEventPageData,
    AgentWorkspaceEventPageResponse,
    AgentWorkbenchPreferencesData,
    AgentWorkbenchPreferencesResponse,
    CreateAgentRunRequest,
    CreateAgentSessionRequest,
    DisableAgentPushSubscriptionRequest,
    HumanActionDecisionRequest,
    SubmitAgentMessageRequest,
    UpdateAgentSessionConfigurationRequest,
    UpdateAgentWorkbenchPreferencesRequest,
)
from artifex.api.schemas.data_source import ErrorResponse
from artifex.core.middleware import request_id_var
from artifex.core.settings import Settings
from artifex.identity.permissions import Permission
from artifex.identity.access import AccessRequirement, WebSocketAuthorizer
from artifex.identity.types import Principal, WorkspaceContext


router = APIRouter(
    prefix="/agent",
    tags=["agent"],
    route_class=AccessControlledRoute,
)
_STREAM_SCHEMA_VERSION = "artifex-agent-stream/1.0"
_STREAM_HEARTBEAT_INTERVAL_MS = 30_000
_STREAM_POLL_INTERVAL_SECONDS = 0.5
_STREAM_MAX_POLL_INTERVAL_SECONDS = 5.0
_STREAM_AUTHORIZATION_INTERVAL_SECONDS = 30.0
_STREAM_PAGE_SIZE = 200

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
action_unavailable_response = {
    "model": ErrorResponse,
    "description": "Agent 暂停接收新的 Action Decision",
}
input_conflict_response = {
    "model": ErrorResponse,
    "description": "幂等键载荷冲突，或挂起输入、问题集合、Checkpoint 已变化",
}
input_unavailable_response = {
    "model": ErrorResponse,
    "description": "Agent 暂停接收新的输入回答；相同幂等请求仍可重放",
}


@router.get(
    "/configuration",
    operation_id="getAgentConfigurationCapabilities",
    summary="查询 Agent 默认配置与安全可选项",
    response_model=AgentConfigurationCapabilitiesResponse,
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def get_agent_configuration_capabilities(
    request: Request,
    service: FromDishka[RunControlService],
) -> dict[str, object]:
    _request_identity(request)
    result = service.configuration_capabilities()
    data = AgentConfigurationCapabilitiesData.model_validate(
        result,
        from_attributes=True,
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/preferences",
    operation_id="getAgentWorkbenchPreferences",
    summary="查询当前用户在工作区内的 Agent 默认设置",
    response_model=AgentWorkbenchPreferencesResponse,
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def get_agent_workbench_preferences(
    request: Request,
    service: FromDishka[AgentWorkbenchPreferenceService],
) -> Any:
    principal, workspace = _request_identity(request)
    result = await service.get(
        workspace_id=workspace.workspace_id,
        actor_type=principal.audit_actor_type,
        actor_id=principal.actor_id,
    )
    data = _workbench_preferences_data(result)
    return api_success(data.model_dump(mode="json"))


@router.put(
    "/preferences",
    operation_id="updateAgentWorkbenchPreferences",
    summary="更新当前用户在工作区内的 Agent 默认设置",
    response_model=AgentWorkbenchPreferencesResponse,
    responses={status.HTTP_409_CONFLICT: conflict_response},
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def update_agent_workbench_preferences(
    payload: UpdateAgentWorkbenchPreferencesRequest,
    request: Request,
    service: FromDishka[AgentWorkbenchPreferenceService],
) -> Any:
    principal, workspace = _request_identity(request)
    try:
        result = await service.update(
            UpdateAgentWorkbenchPreferencesCommand(
                workspace_id=workspace.workspace_id,
                actor_type=principal.audit_actor_type,
                actor_id=principal.actor_id,
                expected_revision=payload.expected_revision,
                notifications=payload.notifications.model_dump(mode="json"),
                history_enabled=payload.context.history_enabled,
                history_retention_days=payload.context.history_retention_days,
            )
        )
    except AgentWorkbenchPreferenceRevisionConflictError as error:
        return _error(
            status.HTTP_409_CONFLICT,
            "AGENT_PREFERENCES_REVISION_CONFLICT",
            str(error),
        )
    data = _workbench_preferences_data(result)
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/notifications",
    operation_id="listAgentNotifications",
    summary="查询当前用户的跨设备 Agent 通知",
    response_model=AgentNotificationPageResponse,
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def list_agent_notifications(
    request: Request,
    service: FromDishka[AgentWorkbenchPreferenceService],
    unread_only: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=100),
) -> Any:
    principal, workspace = _request_identity(request)
    result = await service.list_notifications(
        workspace_id=workspace.workspace_id,
        actor_type=principal.audit_actor_type,
        actor_id=principal.actor_id,
        unread_only=unread_only,
        limit=limit,
    )
    data = AgentNotificationPageData(
        items=[
            AgentNotificationData.model_validate(item, from_attributes=True)
            for item in result.items
        ],
        unread_count=result.unread_count,
    )
    return api_success(data.model_dump(mode="json"))


@router.patch(
    "/notifications/{notification_id}/read",
    operation_id="markAgentNotificationRead",
    summary="将一条 Agent 通知标记为已读",
    response_model=AgentNotificationResponse,
    responses={status.HTTP_404_NOT_FOUND: not_found_response},
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def mark_agent_notification_read(
    notification_id: str,
    request: Request,
    service: FromDishka[AgentWorkbenchPreferenceService],
) -> Any:
    principal, workspace = _request_identity(request)
    result = await service.mark_notification_read(
        workspace_id=workspace.workspace_id,
        actor_type=principal.audit_actor_type,
        actor_id=principal.actor_id,
        notification_id=notification_id,
    )
    if result is None:
        return _error(
            status.HTTP_404_NOT_FOUND,
            "AGENT_NOTIFICATION_NOT_FOUND",
            "Agent 通知不存在",
        )
    data = AgentNotificationData.model_validate(result, from_attributes=True)
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/notification-delivery-capabilities",
    operation_id="getAgentNotificationDeliveryCapabilities",
    summary="查询 Agent 离线通知投递能力",
    response_model=AgentNotificationDeliveryCapabilitiesResponse,
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def get_agent_notification_delivery_capabilities(
    request: Request,
    settings: FromDishka[Settings],
) -> Any:
    _request_identity(request)
    web_push_enabled = bool(
        settings.agent_notification_delivery_enabled
        and settings.agent_notification_webpush_gateway_url
        and settings.agent_notification_webpush_public_key
    )
    email_enabled = bool(
        settings.agent_notification_delivery_enabled
        and settings.agent_notification_smtp_host
        and settings.agent_notification_smtp_from
    )
    data = AgentNotificationDeliveryCapabilitiesData(
        web_push_enabled=web_push_enabled,
        web_push_public_key=(
            settings.agent_notification_webpush_public_key
            if web_push_enabled
            else None
        ),
        email_enabled=email_enabled,
    )
    return api_success(data.model_dump(mode="json"))


@router.put(
    "/push-subscription",
    operation_id="upsertAgentPushSubscription",
    summary="保存当前浏览器的 Agent Web Push 订阅",
    response_model=AgentPushSubscriptionResponse,
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def upsert_agent_push_subscription(
    payload: AgentPushSubscriptionRequest,
    request: Request,
    service: FromDishka[AgentWorkbenchPreferenceService],
) -> Any:
    principal, workspace = _request_identity(request)
    subscription_id = await service.upsert_push_subscription(
        UpsertAgentPushSubscriptionCommand(
            workspace_id=workspace.workspace_id,
            actor_type=principal.audit_actor_type,
            actor_id=principal.actor_id,
            endpoint=payload.endpoint,
            p256dh=payload.keys.p256dh,
            auth=payload.keys.auth,
            user_agent=request.headers.get("user-agent"),
        )
    )
    data = AgentPushSubscriptionData(subscription_id=subscription_id, active=True)
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/push-subscription/disable",
    operation_id="disableAgentPushSubscription",
    summary="停用当前浏览器的 Agent Web Push 订阅",
    response_model=AgentPushSubscriptionResponse,
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def disable_agent_push_subscription(
    payload: DisableAgentPushSubscriptionRequest,
    request: Request,
    service: FromDishka[AgentWorkbenchPreferenceService],
) -> Any:
    principal, workspace = _request_identity(request)
    await service.disable_push_subscription(
        workspace_id=workspace.workspace_id,
        actor_type=principal.audit_actor_type,
        actor_id=principal.actor_id,
        endpoint=payload.endpoint,
    )
    data = AgentPushSubscriptionData(subscription_id=None, active=False)
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/sessions",
    operation_id="createAgentSession",
    status_code=status.HTTP_201_CREATED,
    response_model=AgentSessionResponse,
    responses={
        **validation_error_response,
        status.HTTP_409_CONFLICT: conflict_response,
    },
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
    try:
        result = await service.create_session(
            CreateAgentSessionCommand(
                workspace_id=workspace.workspace_id,
                actor_type=principal.audit_actor_type,
                actor_id=principal.actor_id,
                title=payload.title,
                configuration=(
                    payload.configuration.model_dump(
                        mode="json",
                        exclude_unset=True,
                    )
                    if payload.configuration is not None
                    else None
                ),
                request_id=request_id_var.get() or None,
            )
        )
    except AgentRunConflictError as error:
        return _error(
            status.HTTP_409_CONFLICT,
            "AGENT_CONFIGURATION_CONFLICT",
            str(error) or "Agent 配置不受支持",
        )
    data = AgentSessionData.model_validate(result, from_attributes=True)
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/sessions",
    operation_id="listAgentSessions",
    summary="按更新时间倒序分页本人 Agent 会话",
    description=(
        "仅返回当前登录主体在本 Workspace 创建的会话，用于任务轨道的历史恢复。"
        "每条会话附带 Run 计数与最新一条 Run 的摘要，避免客户端为画一行而逐个"
        "拉取 Run。cursor 是不透明键集游标，只能原样回传。该接口不用于周期轮询，"
        "实时状态仍由 Workspace 事件流下发。"
    ),
    response_model=AgentSessionPageResponse,
    responses=validation_error_response,
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def list_agent_sessions(
    request: Request,
    service: FromDishka[RunControlService],
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: int = Query(default=30, ge=1, le=100),
    archived: bool = False,
) -> Any:
    principal, workspace = _request_identity(request)
    try:
        result = await service.list_sessions(
            workspace_id=workspace.workspace_id,
            actor_type=principal.audit_actor_type,
            actor_id=principal.actor_id,
            cursor=cursor,
            limit=limit,
            archived=archived,
        )
    except AgentSessionCursorError:
        return _error(
            status.HTTP_400_BAD_REQUEST,
            "AGENT_SESSION_CURSOR_INVALID",
            "Agent 会话游标不合法，请从第一页重新开始",
        )

    data = AgentSessionPageData(
        items=[
            AgentSessionSummaryData.model_validate(item, from_attributes=True)
            for item in result.items
        ],
        next_cursor=result.next_cursor,
        has_more=result.has_more,
    )
    return api_success(data.model_dump(mode="json"))


def _agent_session_response(result: object) -> dict[str, object]:
    data = AgentSessionData.model_validate(result, from_attributes=True)
    return api_success(data.model_dump(mode="json"))


async def _set_agent_session_pin_state(
    *,
    session_id: str,
    request: Request,
    service: RunControlService,
    pinned: bool,
) -> Any:
    principal, workspace = _request_identity(request)
    try:
        result = await service.set_session_pinned(
            workspace_id=workspace.workspace_id,
            actor_type=principal.audit_actor_type,
            actor_id=principal.actor_id,
            session_id=session_id,
            pinned=pinned,
        )
    except AgentSessionNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND,
            "AGENT_SESSION_NOT_FOUND",
            "Agent 会话不存在",
        )
    except AgentSessionStateConflictError as error:
        return _error(
            status.HTTP_409_CONFLICT,
            "AGENT_SESSION_STATE_CONFLICT",
            str(error),
        )
    return _agent_session_response(result)


@router.post(
    "/sessions/{session_id}/pin",
    operation_id="pinAgentSession",
    response_model=AgentSessionResponse,
    responses={
        status.HTTP_404_NOT_FOUND: not_found_response,
        status.HTTP_409_CONFLICT: conflict_response,
    },
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def pin_agent_session(
    session_id: str,
    request: Request,
    service: FromDishka[RunControlService],
) -> Any:
    return await _set_agent_session_pin_state(
        session_id=session_id,
        request=request,
        service=service,
        pinned=True,
    )


@router.post(
    "/sessions/{session_id}/unpin",
    operation_id="unpinAgentSession",
    response_model=AgentSessionResponse,
    responses={status.HTTP_404_NOT_FOUND: not_found_response},
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def unpin_agent_session(
    session_id: str,
    request: Request,
    service: FromDishka[RunControlService],
) -> Any:
    return await _set_agent_session_pin_state(
        session_id=session_id,
        request=request,
        service=service,
        pinned=False,
    )


async def _set_agent_session_archive_state(
    *,
    session_id: str,
    request: Request,
    service: RunControlService,
    archived: bool,
) -> Any:
    principal, workspace = _request_identity(request)
    try:
        result = await service.set_session_archived(
            workspace_id=workspace.workspace_id,
            actor_type=principal.audit_actor_type,
            actor_id=principal.actor_id,
            session_id=session_id,
            archived=archived,
        )
    except AgentSessionNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND,
            "AGENT_SESSION_NOT_FOUND",
            "Agent 会话不存在",
        )
    except AgentSessionStateConflictError as error:
        return _error(
            status.HTTP_409_CONFLICT,
            "AGENT_SESSION_STATE_CONFLICT",
            str(error),
        )
    return _agent_session_response(result)


@router.post(
    "/sessions/{session_id}/archive",
    operation_id="archiveAgentSession",
    response_model=AgentSessionResponse,
    responses={
        status.HTTP_404_NOT_FOUND: not_found_response,
        status.HTTP_409_CONFLICT: conflict_response,
    },
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def archive_agent_session(
    session_id: str,
    request: Request,
    service: FromDishka[RunControlService],
) -> Any:
    return await _set_agent_session_archive_state(
        session_id=session_id,
        request=request,
        service=service,
        archived=True,
    )


@router.post(
    "/sessions/{session_id}/unarchive",
    operation_id="unarchiveAgentSession",
    response_model=AgentSessionResponse,
    responses={status.HTTP_404_NOT_FOUND: not_found_response},
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def unarchive_agent_session(
    session_id: str,
    request: Request,
    service: FromDishka[RunControlService],
) -> Any:
    return await _set_agent_session_archive_state(
        session_id=session_id,
        request=request,
        service=service,
        archived=False,
    )


@router.get(
    "/sessions/{session_id}/configuration",
    operation_id="getAgentSessionConfiguration",
    response_model=AgentSessionConfigurationResponse,
    responses={status.HTTP_404_NOT_FOUND: not_found_response},
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def get_agent_session_configuration(
    session_id: str,
    request: Request,
    service: FromDishka[RunControlService],
) -> Any:
    principal, workspace = _request_identity(request)
    try:
        result = await service.get_session_configuration(
            workspace_id=workspace.workspace_id,
            actor_type=principal.audit_actor_type,
            actor_id=principal.actor_id,
            session_id=session_id,
        )
    except AgentSessionNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND,
            "AGENT_SESSION_NOT_FOUND",
            "Agent 会话不存在",
        )
    data = AgentSessionConfigurationData.model_validate(
        result,
        from_attributes=True,
    )
    return api_success(data.model_dump(mode="json"))


@router.patch(
    "/sessions/{session_id}/configuration",
    operation_id="updateAgentSessionConfiguration",
    response_model=AgentSessionConfigurationResponse,
    responses={
        status.HTTP_404_NOT_FOUND: not_found_response,
        status.HTTP_409_CONFLICT: conflict_response,
    },
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def update_agent_session_configuration(
    session_id: str,
    payload: UpdateAgentSessionConfigurationRequest,
    request: Request,
    service: FromDishka[RunControlService],
) -> Any:
    principal, workspace = _request_identity(request)
    try:
        result = await service.update_session_configuration(
            UpdateAgentSessionConfigurationCommand(
                workspace_id=workspace.workspace_id,
                actor_type=principal.audit_actor_type,
                actor_id=principal.actor_id,
                session_id=session_id,
                expected_revision=payload.expected_revision,
                updates=payload.configuration.model_dump(
                    mode="json",
                    exclude_unset=True,
                ),
                request_id=request_id_var.get() or None,
            )
        )
    except AgentSessionNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND,
            "AGENT_SESSION_NOT_FOUND",
            "Agent 会话不存在",
        )
    except AgentSessionConfigurationRevisionConflictError as error:
        return _error(
            status.HTTP_409_CONFLICT,
            "AGENT_CONFIGURATION_REVISION_CONFLICT",
            str(error),
        )
    except AgentRunConflictError as error:
        return _error(
            status.HTTP_409_CONFLICT,
            "AGENT_CONFIGURATION_CONFLICT",
            str(error) or "Agent 配置不受支持",
        )
    data = AgentSessionConfigurationData.model_validate(
        result,
        from_attributes=True,
    )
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


@router.get(
    "/events",
    operation_id="listAgentWorkspaceEvents",
    summary="按 Workspace 全局序号重放本人 Agent 事件",
    description=(
        "仅返回当前登录主体创建的 Run 事件。stream_sequence 仍是 Workspace "
        "全局游标，因此仅跳过其他主体事件的页面也会推进 next_after_sequence，"
        "调用方必须按返回游标继续恢复。该接口不用于周期轮询。"
    ),
    response_model=AgentWorkspaceEventPageResponse,
    responses=validation_error_response,
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def list_agent_workspace_events(
    request: Request,
    service: FromDishka[AgentWorkspaceEventQueryService],
    after_sequence: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
) -> dict[str, object]:
    principal, workspace = _request_identity(request)
    result = await service.list_events(
        workspace_id=workspace.workspace_id,
        actor_type=principal.audit_actor_type,
        actor_id=principal.actor_id,
        after_sequence=after_sequence,
        limit=limit,
    )
    data = AgentWorkspaceEventPageData(
        items=[
            AgentWorkspaceEventData.model_validate(item, from_attributes=True)
            for item in result.items
        ],
        after_sequence=after_sequence,
        next_after_sequence=result.next_after_sequence,
        has_more=result.has_more,
        head_sequence=result.head_sequence,
    )
    return api_success(data.model_dump(mode="json"))


@router.websocket("/events", name="streamAgentWorkspaceEvents")
@inject
async def stream_agent_workspace_events(
    websocket: WebSocket,
    authorizer: FromDishka[WebSocketAuthorizer],
    reader: FromDishka[AgentWorkspaceEventReader],
    workspace_id: Annotated[str, Query(min_length=1, max_length=200)],
    after_sequence: Annotated[int, Query(ge=0)] = 0,
) -> None:
    requirement = AccessRequirement(
        permissions=frozenset({Permission.AGENT_RUN}),
        allow_api_key=False,
        allow_development=True,
    )
    try:
        principal, _ = await authorizer.authorize(
            websocket,
            requirement,
            workspace_id=workspace_id,
        )
    except HTTPException as error:
        await websocket.close(
            code=_websocket_auth_close_code(error.status_code),
            reason=str(error.detail)[:123],
        )
        return

    async def reauthorize() -> None:
        current, _ = await authorizer.authorize(
            websocket,
            requirement,
            workspace_id=workspace_id,
        )
        if (
            current.audit_actor_type != principal.audit_actor_type
            or current.actor_id != principal.actor_id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="WebSocket 身份已变化",
            )

    await _serve_agent_event_downlink(
        websocket,
        reader=reader,
        workspace_id=workspace_id,
        actor_type=principal.audit_actor_type,
        actor_id=principal.actor_id,
        after_sequence=after_sequence,
        reauthorize=reauthorize,
    )


@router.get(
    "/sessions/{session_id}/runs",
    operation_id="listAgentSessionRuns",
    summary="按会话顺序以零基 offset 分页 Run",
    description=(
        "after_sequence 为兼容命名，实际是从 0 开始的行 offset，不是事件、"
        "消息或 Run 的持久 sequence。"
    ),
    response_model=AgentRunPageResponse,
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
async def list_agent_session_runs(
    session_id: str,
    request: Request,
    service: FromDishka[RunControlService],
    after_sequence: int = Query(
        default=0,
        ge=0,
        description="零基行 offset；不是 Agent 事件或消息 sequence",
    ),
    limit: int = Query(default=100, ge=1, le=200),
) -> Any:
    principal, workspace = _request_identity(request)
    try:
        result = await service.list_runs(
            workspace_id=workspace.workspace_id,
            actor_type=principal.audit_actor_type,
            actor_id=principal.actor_id,
            session_id=session_id,
            after_sequence=after_sequence,
            limit=limit,
        )
    except AgentSessionNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND,
            "AGENT_SESSION_NOT_FOUND",
            "Agent 会话不存在",
        )
    data = AgentRunPageData(
        items=[
            AgentRunSummaryData.model_validate(item, from_attributes=True)
            for item in result.items
        ],
        after_sequence=result.after_sequence,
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
                model=payload.model,
                reasoning_effort=payload.reasoning_effort,
                approval_policy=payload.approval_policy,
                user_message=payload.user_message,
                request_id=request_id_var.get() or None,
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


@router.get(
    "/actions/{action_id}",
    operation_id="getAgentAction",
    summary="查询本人 Agent Action",
    description=(
        "返回待审批 Tool 调用的脱敏摘要、精确版本和摘要绑定；不暴露原始内部载荷。"
    ),
    response_model=AgentActionResponse,
    responses={status.HTTP_404_NOT_FOUND: not_found_response},
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def get_agent_action(
    action_id: str,
    request: Request,
    service: FromDishka[AgentActionService],
) -> Any:
    principal, workspace = _request_identity(request)
    try:
        result = await service.get_action(
            workspace_id=workspace.workspace_id,
            actor_type=principal.audit_actor_type,
            actor_id=principal.actor_id,
            action_id=action_id,
        )
    except AgentActionNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND,
            "AGENT_ACTION_NOT_FOUND",
            "Agent Action 不存在",
        )
    data = AgentActionData.model_validate(result, from_attributes=True)
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/operations/observation",
    operation_id="getAgentObservationSummary",
    summary="查询 Agent 观测摘要",
    description=(
        "聚合本机离线观测平面（runtime/agent-observations 下的 usage 记录），"
        "返回 p50/p95/p99 延迟、cost_per_accepted_rmb、success_rate 等关键指标。"
        "目录无记录时返回全零空摘要。"
    ),
    response_model=AgentObservationSummaryResponse,
    responses=validation_error_response,
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def get_agent_observation_summary(
    request: Request,
    service: FromDishka[AgentOperationQueryService],
) -> Any:
    principal, workspace = _request_identity(request)
    summary = await service.observation_summary()
    data = AgentObservationSummaryData.model_validate(summary)
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/operations/readiness",
    operation_id="getAgentRuntimeReadiness",
    summary="查询 Agent 运行时是否接受新的 Run",
    description=(
        "返回本进程运行时生命周期持有的就绪证明：worker、Postgres Checkpointer "
        "与 Run 租约三项活体探测是否都已通过。worker 中途退出会把 accepts_runs "
        "翻回 false，工作台据此禁用指令输入区并说明缺哪一项，而不是等用户提交后"
        "才返回 503。就绪位只由运行时置位，配置项与请求数据不作为就绪证据。"
    ),
    response_model=AgentRuntimeReadinessResponse,
    responses=validation_error_response,
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def get_agent_runtime_readiness(
    request: Request,
    readiness: FromDishka[AgentRuntimeReadiness],
) -> Any:
    _request_identity(request)
    data = AgentRuntimeReadinessData(
        accepts_runs=readiness.accepts_runs,
        missing_components=list(readiness.missing_components),
        checked_at=readiness.checked_at,
        backend_version=readiness.backend_version,
        node=readiness.node,
        components=[
            {
                "component": component.component,
                "ready": component.ready,
                "checked_at": component.checked_at,
                "version": component.version,
                "reason_code": component.reason_code,
                "detail": component.detail,
            }
            for component in readiness.components
        ],
    )
    return api_success(data.model_dump(mode="json"))


@router.get(
    "/operations/rollout",
    operation_id="getAgentRolloutState",
    summary="查询当前 Workspace 的 Agent 放量状态",
    description=(
        "读取本机离线发布平面（runtime/agent-rollout/state.jsonl）中当前请求者"
        "所属 workspace 的放量阶段；无记录时返回默认 shadow 阶段。"
    ),
    response_model=AgentRolloutStateResponse,
    responses=validation_error_response,
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def get_agent_rollout_state(
    request: Request,
    service: FromDishka[AgentOperationQueryService],
) -> Any:
    principal, workspace = _request_identity(request)
    state = await service.rollout_state(workspace.workspace_id)
    data = AgentRolloutStateData.model_validate(state)
    return api_success(data.model_dump(mode="json"))


@router.post(
    "/actions/{action_id}/decision",
    operation_id="decideAgentAction",
    summary="审批本人 Agent Action",
    description=(
        "提交正式 Human Decision。请求必须绑定当前 Action 版本和 SHA-256 摘要；"
        "服务端重新校验本人身份、agent.run、Tool 业务权限和持久化契约后，"
        "在同一事务写入 Decision、RunEvent 与 Run 调度状态。审批成功不直接在 HTTP 请求中执行 Tool。"
    ),
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AgentActionResponse,
    responses={
        **validation_error_response,
        status.HTTP_404_NOT_FOUND: not_found_response,
        status.HTTP_409_CONFLICT: conflict_response,
        status.HTTP_503_SERVICE_UNAVAILABLE: action_unavailable_response,
    },
)
@require_workspace(
    Permission.AGENT_RUN,
    allow_api_key=False,
    allow_development=True,
)
async def decide_agent_action(
    action_id: str,
    payload: HumanActionDecisionRequest,
    request: Request,
    service: FromDishka[AgentActionService],
    idempotency_key: Annotated[
        str,
        Header(
            alias="Idempotency-Key",
            min_length=1,
            max_length=200,
            pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$",
        ),
    ],
) -> Any:
    principal, workspace = _request_identity(request)
    try:
        result = await service.decide(
            HumanActionDecisionCommand(
                workspace_id=workspace.workspace_id,
                actor_type=principal.audit_actor_type,
                actor_id=principal.actor_id,
                action_id=action_id,
                outcome=payload.outcome,
                expected_action_digest=payload.expected_action_digest,
                expected_action_version=payload.expected_action_version,
                idempotency_key=idempotency_key,
                reason=payload.reason,
                request_id=request_id_var.get() or None,
            )
        )
    except AgentActionNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND,
            "AGENT_ACTION_NOT_FOUND",
            "Agent Action 不存在",
        )
    except AgentActionIdempotencyConflictError:
        return _error(
            status.HTTP_409_CONFLICT,
            "AGENT_DECISION_IDEMPOTENCY_CONFLICT",
            "幂等键已用于不同的 Action Decision",
        )
    except AgentActionConflictError as error:
        return _error(
            status.HTTP_409_CONFLICT,
            "AGENT_ACTION_STATE_CONFLICT",
            str(error) or "Action 当前状态不允许审批",
        )
    except AgentActionPermissionError as error:
        return _error(
            status.HTTP_403_FORBIDDEN,
            "AGENT_ACTION_PERMISSION_DENIED",
            str(error) or "当前主体无权审批该 Action",
        )
    except AgentRunsUnavailableError:
        return _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "AGENT_RUNS_UNAVAILABLE",
            "Agent 当前暂停接收 Action Decision",
        )
    data = AgentActionData.model_validate(result, from_attributes=True)
    return api_success(data.model_dump(mode="json"))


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
    "/runs/{run_id}/artifacts",
    operation_id="listAgentRunArtifacts",
    summary="查询本人 Agent Run 已产出的工件引用",
    description=(
        "事件流的 summary 会剥离实体标识，因此本接口从已审批 Tool 的持久化"
        "Receipt 投影出可打开的工件引用（岗位图谱、匹配报告、新兴岗位分析等），"
        "供工件面板换绑。仅投影经评审登记的 Tool 与白名单字段，不下发原始 Tool "
        "输出。只读 Run 没有 Receipt，返回空列表。"
    ),
    response_model=AgentRunArtifactListResponse,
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
async def list_agent_run_artifacts(
    run_id: str,
    request: Request,
    service: FromDishka[AgentActionService],
    limit: int = Query(default=50, ge=1, le=200),
) -> Any:
    principal, workspace = _request_identity(request)
    try:
        artifacts = await service.list_run_artifacts(
            workspace_id=workspace.workspace_id,
            actor_type=principal.audit_actor_type,
            actor_id=principal.actor_id,
            run_id=run_id,
            limit=limit,
        )
    except AgentRunNotFoundError:
        return _error(
            status.HTTP_404_NOT_FOUND, "AGENT_RUN_NOT_FOUND", "Agent Run 不存在"
        )

    data = AgentRunArtifactListData(
        items=[
            AgentRunArtifactData.model_validate(artifact, from_attributes=True)
            for artifact in artifacts
        ]
    )
    return api_success(data.model_dump(mode="json"))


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
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=1, max_length=200),
    ],
    payload: Annotated[AgentRunControlRequest, Body()] = AgentRunControlRequest(),
) -> Any:
    return await _control_run(
        service.pause,
        run_id,
        request,
        payload,
        idempotency_key,
    )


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
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=1, max_length=200),
    ],
    payload: Annotated[AgentRunControlRequest, Body()] = AgentRunControlRequest(),
) -> Any:
    return await _control_run(
        service.resume,
        run_id,
        request,
        payload,
        idempotency_key,
    )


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
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=1, max_length=200),
    ],
    payload: Annotated[AgentRunControlRequest, Body()] = AgentRunControlRequest(),
) -> Any:
    return await _control_run(
        service.cancel,
        run_id,
        request,
        payload,
        idempotency_key,
    )


async def _control_run(
    operation: Callable[[RunControlCommand], Awaitable[object]],
    run_id: str,
    request: Request,
    payload: AgentRunControlRequest,
    idempotency_key: str,
) -> Any:
    principal, workspace = _request_identity(request)
    try:
        result = await operation(
            RunControlCommand(
                workspace_id=workspace.workspace_id,
                actor_type=principal.audit_actor_type,
                actor_id=principal.actor_id,
                run_id=run_id,
                idempotency_key=idempotency_key,
                reason=payload.reason,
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
            "AGENT_CONTROL_IDEMPOTENCY_CONFLICT",
            "幂等键已用于不同的 Run 控制请求",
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


async def _serve_agent_event_downlink(
    websocket: WebSocket,
    *,
    reader: AgentWorkspaceEventReader,
    workspace_id: str,
    actor_type: str,
    actor_id: str,
    after_sequence: int,
    reauthorize: Callable[[], Awaitable[None]] | None = None,
    authorization_interval_seconds: float = _STREAM_AUTHORIZATION_INTERVAL_SECONDS,
    poll_interval_seconds: float = _STREAM_POLL_INTERVAL_SECONDS,
    maximum_poll_interval_seconds: float = _STREAM_MAX_POLL_INTERVAL_SECONDS,
) -> None:
    cursor = after_sequence
    try:
        await websocket.accept()
        bounds = await reader.bounds(workspace_id=workspace_id)
        if cursor_requires_resync(
            after_sequence=after_sequence,
            bounds=bounds,
        ):
            frame = AgentResyncRequiredFrame(
                type="connection.resync_required",
                schema_version=_STREAM_SCHEMA_VERSION,
                reason="cursor_gap",
                requested_after_sequence=after_sequence,
                available_from_sequence=bounds.available_from_sequence,
                head_sequence=bounds.head_sequence,
            )
            await websocket.send_json(frame.model_dump(mode="json"))
            await websocket.close(code=1008, reason="cursor resync required")
            return

        ready = AgentConnectionReadyFrame(
            type="connection.ready",
            schema_version=_STREAM_SCHEMA_VERSION,
            connection_id=f"agconn_{uuid4().hex}",
            generation=1,
            workspace_id=workspace_id,
            head_sequence=bounds.head_sequence,
            heartbeat_interval_ms=_STREAM_HEARTBEAT_INTERVAL_MS,
        )
        await websocket.send_json(ready.model_dump(mode="json"))

        loop = asyncio.get_running_loop()
        known_head_sequence = bounds.head_sequence
        next_heartbeat_at = loop.time() + (_STREAM_HEARTBEAT_INTERVAL_MS / 1_000)
        next_authorization_at = loop.time() + authorization_interval_seconds
        current_poll_interval = poll_interval_seconds
        while True:
            now = loop.time()
            if reauthorize is not None and now >= next_authorization_at:
                await reauthorize()
                next_authorization_at = now + authorization_interval_seconds

            previous_cursor = cursor
            page = await reader.list_events(
                workspace_id=workspace_id,
                actor_type=actor_type,
                actor_id=actor_id,
                after_sequence=cursor,
                limit=_STREAM_PAGE_SIZE,
            )
            for event in page.items:
                event_data = AgentWorkspaceEventData.model_validate(
                    event,
                    from_attributes=True,
                )
                frame = AgentEventFrame(
                    type="agent.event",
                    schema_version=_STREAM_SCHEMA_VERSION,
                    event=event_data,
                )
                await websocket.send_json(frame.model_dump(mode="json"))
            cursor = page.next_after_sequence
            known_head_sequence = max(
                known_head_sequence,
                page.head_sequence,
                cursor,
            )
            if page.has_more:
                current_poll_interval = poll_interval_seconds
                continue

            now = loop.time()
            if now >= next_heartbeat_at:
                heartbeat = AgentHeartbeatFrame(
                    type="connection.heartbeat",
                    schema_version=_STREAM_SCHEMA_VERSION,
                    head_sequence=known_head_sequence,
                    sent_at=datetime.now(UTC),
                )
                await websocket.send_json(heartbeat.model_dump(mode="json"))
                next_heartbeat_at = now + (_STREAM_HEARTBEAT_INTERVAL_MS / 1_000)

            message = await _receive_websocket_message(
                websocket,
                timeout=current_poll_interval,
            )
            if message is None:
                if page.items or cursor > previous_cursor:
                    current_poll_interval = poll_interval_seconds
                else:
                    current_poll_interval = min(
                        maximum_poll_interval_seconds,
                        current_poll_interval * 2,
                    )
                continue
            if message.get("type") == "websocket.disconnect":
                return
            await websocket.close(code=1008, reason="downlink only")
            return
    except WebSocketDisconnect:
        return
    except HTTPException as error:
        try:
            await websocket.close(
                code=_websocket_auth_close_code(error.status_code),
                reason=str(error.detail)[:123],
            )
        except RuntimeError:
            pass
    except Exception as error:
        logger.opt(exception=error).error(
            "Agent event downlink failed: workspace_id={} actor_type={} "
            "actor_id={} after_sequence={}",
            workspace_id,
            actor_type,
            actor_id,
            cursor,
        )
        try:
            await websocket.close(code=1011, reason="event stream unavailable")
        except RuntimeError:
            pass


async def _receive_websocket_message(
    websocket: WebSocket,
    *,
    timeout: float,
) -> dict[str, Any] | None:
    try:
        return await asyncio.wait_for(websocket.receive(), timeout=timeout)
    except TimeoutError:
        return None


def _websocket_auth_close_code(status_code: int) -> int:
    if status_code == status.HTTP_401_UNAUTHORIZED:
        return 4401
    if status_code == status.HTTP_403_FORBIDDEN:
        return 4403
    return 4400


def _request_identity(request: Request) -> tuple[Principal, WorkspaceContext]:
    principal: Principal = request.state.principal
    workspace: WorkspaceContext = request.state.workspace_context
    return principal, workspace


def _workbench_preferences_data(
    result: AgentWorkbenchPreferencesResult,
) -> AgentWorkbenchPreferencesData:
    return AgentWorkbenchPreferencesData(
        revision=result.revision,
        notifications=AgentNotificationPreferencesData(**result.notifications),
        context=AgentContextPreferencesData(
            history_enabled=result.history_enabled,
            history_retention_days=result.history_retention_days,
        ),
        updated_at=result.updated_at,
    )


def _run_response(result: object) -> dict[str, object]:
    data = AgentRunData.model_validate(result, from_attributes=True)
    return api_success(data.model_dump(mode="json"))


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=api_error(code, message))


__all__ = ["router"]
