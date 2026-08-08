from __future__ import annotations

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, HTTPException, Request, Response, status

from artifex.api.access import AccessControlledRoute, require_access
from artifex.api.responses import api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.auth import (
    BootstrapCompleteRequest,
    CurrentUserResponse,
    InvitationAcceptRequest,
    LoginRequest,
    ProviderResponse,
    SessionResponse,
)
from artifex.core.settings import Settings
from artifex.identity.auth import (
    AccountConflictError,
    AuthService,
    BootstrapCompletionError,
    InvalidCredentialsError,
    InvitationError,
    IssuedSession,
    LoginRateLimitExceededError,
    LoginRateLimiter,
)
from artifex.identity.providers import IdentityProviderRegistry
from artifex.identity.types import Principal
from artifex.identity.workspaces import WorkspaceService
from artifex.storage.postgres.identity import IdentityRepository


router = APIRouter(
    prefix="/auth",
    tags=["authentication"],
    route_class=AccessControlledRoute,
)


@router.get(
    "/providers",
    operation_id="listIdentityProviders",
    response_model=ProviderResponse,
)
async def list_identity_providers(
    registry: FromDishka[IdentityProviderRegistry],
) -> dict[str, object]:
    return api_success(
        {
            "providers": ["local", *registry.names()],
            "sso_extension_supported": True,
        }
    )


@router.post(
    "/login",
    operation_id="login",
    response_model=SessionResponse,
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "description": "邮箱或密码错误",
            "model": ErrorResponse,
        },
        status.HTTP_429_TOO_MANY_REQUESTS: {
            "description": "登录尝试过于频繁",
            "model": ErrorResponse,
            "headers": {
                "Retry-After": {
                    "description": "允许再次尝试前需等待的秒数",
                    "schema": {"type": "integer", "minimum": 1},
                }
            },
        },
    },
)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    service: FromDishka[AuthService],
    rate_limiter: FromDishka[LoginRateLimiter],
    settings: FromDishka[Settings],
) -> dict[str, object]:
    client_ip = request.client.host if request.client is not None else "unknown"
    try:
        await rate_limiter.reserve(email=str(payload.email), client_ip=client_ip)
    except LoginRateLimitExceededError as error:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(error),
            headers={"Retry-After": str(error.retry_after_seconds)},
        ) from error
    try:
        issued = await service.login(str(payload.email), payload.password)
    except InvalidCredentialsError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
        ) from error
    await rate_limiter.clear_account(str(payload.email))
    _set_session_cookie(response, issued, settings)
    return api_success(_session_data(issued))


@router.post(
    "/logout",
    operation_id="logout",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
@require_access(bootstrap_allowed=True)
async def logout(
    request: Request,
    response: Response,
    service: FromDishka[AuthService],
    settings: FromDishka[Settings],
) -> Response:
    principal: Principal = request.state.principal
    await service.logout(principal.session_id or "")
    response.delete_cookie(
        settings.auth_session_cookie_name,
        path="/api/v1",
        secure=settings.auth_cookie_secure,
        httponly=True,
        samesite="lax",
    )
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get(
    "/me",
    operation_id="getCurrentUser",
    response_model=CurrentUserResponse,
)
@require_access(bootstrap_allowed=True)
async def get_current_user(
    request: Request,
    repository: FromDishka[IdentityRepository],
    workspace_service: FromDishka[WorkspaceService],
) -> dict[str, object]:
    principal: Principal = request.state.principal
    user = await repository.get_user(principal.user_id or "")
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号不存在")
    workspaces = await workspace_service.list_for_user(user.user_id)
    return api_success(
        {
            "user_id": user.user_id,
            "email": user.email,
            "display_name": user.display_name,
            "bootstrap_restricted": principal.bootstrap_restricted,
            "workspaces": [
                {
                    "organization_id": item.organization.organization_id,
                    "organization_name": item.organization.name,
                    "workspace_id": item.workspace.workspace_id,
                    "workspace_name": item.workspace.name,
                    "role": item.role,
                }
                for item in workspaces
            ],
        }
    )


@router.post(
    "/bootstrap/complete",
    operation_id="completeOwnerBootstrap",
    response_model=SessionResponse,
    responses={status.HTTP_409_CONFLICT: {"description": "邮箱已存在"}},
)
@require_access(bootstrap_allowed=True)
async def complete_owner_bootstrap(
    payload: BootstrapCompleteRequest,
    request: Request,
    response: Response,
    service: FromDishka[AuthService],
    settings: FromDishka[Settings],
) -> dict[str, object]:
    principal: Principal = request.state.principal
    if not principal.bootstrap_restricted:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="owner 账号已经完成初始化",
        )
    try:
        issued = await service.complete_bootstrap(
            session_id=principal.session_id or "",
            email=str(payload.email),
            password=payload.password,
            display_name=payload.display_name,
            organization_name=payload.organization_name,
            workspace_name=payload.workspace_name,
        )
    except AccountConflictError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    except BootstrapCompletionError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        ) from error
    _set_session_cookie(response, issued, settings)
    return api_success(_session_data(issued))


@router.post(
    "/invitations/accept",
    operation_id="acceptWorkspaceInvitation",
    response_model=SessionResponse,
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": "已有账号密码错误"},
        status.HTTP_410_GONE: {"description": "邀请无效或已过期"},
    },
)
async def accept_workspace_invitation(
    payload: InvitationAcceptRequest,
    response: Response,
    service: FromDishka[AuthService],
    settings: FromDishka[Settings],
) -> dict[str, object]:
    try:
        issued = await service.accept_invitation(
            token=payload.token,
            password=payload.password,
            display_name=payload.display_name,
        )
    except InvalidCredentialsError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
        ) from error
    except InvitationError as error:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail=str(error),
        ) from error
    _set_session_cookie(response, issued, settings)
    return api_success(_session_data(issued))


def _set_session_cookie(
    response: Response,
    issued: IssuedSession,
    settings: Settings,
) -> None:
    response.set_cookie(
        key=settings.auth_session_cookie_name,
        value=issued.session_token,
        expires=issued.expires_at,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/api/v1",
    )


def _session_data(issued: IssuedSession) -> dict[str, object]:
    return {
        "user_id": issued.user_id,
        "email": issued.email,
        "display_name": issued.display_name,
        "csrf_token": issued.csrf_token,
        "expires_at": issued.expires_at,
        "requires_bootstrap_completion": issued.bootstrap_restricted,
    }


__all__ = ["router"]
