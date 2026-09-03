from __future__ import annotations

from typing import Annotated

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile, status

from artifex.api.access import AccessControlledRoute, require_access
from artifex.api.auth_http import (
    auth_method_disabled_exception,
    request_context,
    session_data,
    set_session_cookie,
)
from artifex.api.responses import api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.auth import (
    BootstrapCompleteRequest,
    AuthMethodsResponse,
    CurrentUserResponse,
    InvitationAcceptRequest,
    InviteLinkJoinRequest,
    InviteLinkPreviewRequest,
    InviteLinkPreviewResponse,
    LoginRequest,
    SessionResponse,
    UserAvatarResponse,
)
from artifex.core.auth_methods import (
    AuthMethodDisabledError,
    AuthMethodPolicy,
)
from artifex.core.settings import Settings
from artifex.identity.auth import (
    AccountConflictError,
    AuthService,
    BootstrapCompletionError,
    InvalidCredentialsError,
    InvitationError,
    LoginRateLimitExceededError,
    LoginRateLimiter,
    public_user_email,
)
from artifex.identity.security import InvalidEmailError
from artifex.identity.avatar import AvatarValidationError, normalize_avatar
from artifex.identity.types import Principal
from artifex.identity.workspaces import WorkspaceService
from artifex.storage.postgres.identity import IdentityRepository


router = APIRouter(
    prefix="/auth",
    tags=["authentication"],
    route_class=AccessControlledRoute,
)


def _user_avatar_url(updated_at: object) -> str:
    timestamp = getattr(updated_at, "timestamp", None)
    if not callable(timestamp):
        raise TypeError("头像更新时间无效")
    version = int(timestamp() * 1_000_000)
    return f"/api/v1/auth/me/avatar?v={version}"


@router.get(
    "/methods",
    operation_id="listAuthMethods",
    response_model=AuthMethodsResponse,
)
async def list_auth_methods(
    policy: FromDishka[AuthMethodPolicy],
) -> dict[str, object]:
    return api_success(
        {
            "methods": [
                {
                    "id": item.method.value,
                    "type": item.method_type,
                    "display_name": item.display_name,
                }
                for item in policy.get_enabled_method_info()
            ]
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
        status.HTTP_403_FORBIDDEN: {
            "description": "密码登录方式未启用",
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
    context = request_context(request)
    try:
        await service.require_password_login_enabled(context=context)
    except AuthMethodDisabledError as error:
        raise auth_method_disabled_exception(error) from error
    try:
        await rate_limiter.reserve(email=str(payload.email), client_ip=client_ip)
    except LoginRateLimitExceededError as error:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(error),
            headers={"Retry-After": str(error.retry_after_seconds)},
        ) from error
    try:
        issued = await service.login(
            str(payload.email),
            payload.password,
            context=context,
        )
    except AuthMethodDisabledError as error:
        raise auth_method_disabled_exception(error) from error
    except InvalidCredentialsError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
        ) from error
    await rate_limiter.clear_account(str(payload.email))
    set_session_cookie(response, issued, settings)
    return api_success(session_data(issued))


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
    response.delete_cookie(
        settings.auth_csrf_cookie_name,
        path="/",
        secure=settings.auth_cookie_secure,
        httponly=False,
        samesite="lax",
    )
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get(
    "/me",
    operation_id="getCurrentUser",
    response_model=CurrentUserResponse,
)
@require_access(bootstrap_allowed=True, allow_development=True)
async def get_current_user(
    request: Request,
    repository: FromDishka[IdentityRepository],
    workspace_service: FromDishka[WorkspaceService],
    settings: FromDishka[Settings],
) -> dict[str, object]:
    """Return a real session user or the constrained local development identity."""

    principal: Principal = request.state.principal
    if principal.auth_kind == "development":
        return api_success(
            {
                "auth_kind": "development",
                "user_id": principal.actor_id,
                "email": None,
                "display_name": "本地开发者",
                "avatar_url": None,
                "bootstrap_restricted": False,
                "workspaces": [
                    {
                        "organization_id": settings.auth_dev_organization_id,
                        "organization_name": settings.auth_dev_organization_id,
                        "workspace_id": settings.auth_dev_workspace_id,
                        "workspace_name": settings.auth_dev_workspace_id,
                        "role": "owner",
                        "reviewer_can_run_agent": False,
                    }
                ],
            }
        )

    user = await repository.get_user(principal.user_id or "")
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号不存在")
    avatar_updated_at = await repository.get_user_avatar_updated_at(user.user_id)
    workspaces = await workspace_service.list_for_user(user.user_id)
    return api_success(
        {
            "auth_kind": "session",
            "user_id": user.user_id,
            "email": public_user_email(user),
            "display_name": user.display_name,
            "avatar_url": (
                _user_avatar_url(avatar_updated_at)
                if avatar_updated_at is not None
                else None
            ),
            "bootstrap_restricted": principal.bootstrap_restricted,
            "workspaces": [
                {
                    "organization_id": item.organization.organization_id,
                    "organization_name": item.organization.name,
                    "workspace_id": item.workspace.workspace_id,
                    "workspace_name": item.workspace.name,
                    "role": item.role,
                    "reviewer_can_run_agent": (
                        item.workspace.reviewer_can_run_agent
                    ),
                }
                for item in workspaces
            ],
        }
    )


@router.get(
    "/me/avatar",
    operation_id="getCurrentUserAvatar",
    response_class=Response,
    response_model=None,
    responses={
        status.HTTP_200_OK: {
            "description": "当前账号头像",
            "content": {
                "image/png": {},
                "image/jpeg": {},
                "image/webp": {},
            },
        },
        status.HTTP_304_NOT_MODIFIED: {"description": "头像内容未变化"},
        status.HTTP_404_NOT_FOUND: {
            "description": "当前账号尚未设置头像",
            "model": ErrorResponse,
        },
    },
)
@require_access(bootstrap_allowed=True)
async def get_current_user_avatar(
    request: Request,
    repository: FromDishka[IdentityRepository],
) -> Response:
    principal: Principal = request.state.principal
    avatar = await repository.get_user_avatar(principal.user_id or "")
    if avatar is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="尚未设置头像")

    etag = f'"{avatar.checksum_sha256}"'
    headers = {
        "Cache-Control": "private, max-age=31536000, immutable",
        "Content-Disposition": "inline",
        "ETag": etag,
        "X-Content-Type-Options": "nosniff",
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    return Response(
        content=avatar.content,
        media_type=avatar.content_type,
        headers=headers,
    )


@router.put(
    "/me/avatar",
    operation_id="uploadCurrentUserAvatar",
    response_model=UserAvatarResponse,
    responses={
        status.HTTP_413_CONTENT_TOO_LARGE: {
            "description": "头像超过 1 MB",
            "model": ErrorResponse,
        },
        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE: {
            "description": "头像类型不受支持或与内容不匹配",
            "model": ErrorResponse,
        },
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "description": "头像内容无法读取",
            "model": ErrorResponse,
        },
    },
)
@require_access(bootstrap_allowed=True)
async def upload_current_user_avatar(
    request: Request,
    file: Annotated[UploadFile, File(description="PNG、JPEG 或 WebP，最大 1 MB")],
    repository: FromDishka[IdentityRepository],
) -> dict[str, object]:
    content = await file.read(1024 * 1024 + 1)
    await file.close()
    try:
        normalized = normalize_avatar(content, file.content_type)
    except AvatarValidationError as error:
        error_status = {
            "file_too_large": status.HTTP_413_CONTENT_TOO_LARGE,
            "unsupported_type": status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        }.get(error.code, status.HTTP_422_UNPROCESSABLE_CONTENT)
        raise HTTPException(status_code=error_status, detail=str(error)) from error

    principal: Principal = request.state.principal
    user = await repository.get_user(principal.user_id or "")
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号不存在")
    avatar = await repository.upsert_user_avatar(
        user_id=user.user_id,
        content_type=normalized.content_type,
        content=normalized.content,
        checksum_sha256=normalized.checksum_sha256,
    )
    return api_success(
        {
            "avatar_url": _user_avatar_url(avatar.updated_at),
            "content_type": avatar.content_type,
            "size_bytes": avatar.size_bytes,
            "updated_at": avatar.updated_at,
        }
    )


@router.delete(
    "/me/avatar",
    operation_id="deleteCurrentUserAvatar",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
)
@require_access(bootstrap_allowed=True)
async def delete_current_user_avatar(
    request: Request,
    repository: FromDishka[IdentityRepository],
) -> Response:
    principal: Principal = request.state.principal
    await repository.delete_user_avatar(principal.user_id or "")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/bootstrap/complete",
    operation_id="completeOwnerBootstrap",
    response_model=SessionResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "description": "首次登录会话或初始化数据无效",
            "model": ErrorResponse,
        },
        status.HTTP_409_CONFLICT: {
            "description": "邮箱已存在或 owner 已完成初始化",
            "model": ErrorResponse,
        },
    },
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
    except AuthMethodDisabledError as error:
        raise auth_method_disabled_exception(error) from error
    set_session_cookie(response, issued, settings)
    return api_success(session_data(issued))


@router.post(
    "/invitations/accept",
    operation_id="acceptWorkspaceInvitation",
    response_model=SessionResponse,
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": "已有账号密码错误"},
        status.HTTP_403_FORBIDDEN: {
            "description": "密码登录方式未启用",
            "model": ErrorResponse,
        },
        status.HTTP_410_GONE: {"description": "邀请无效或已过期"},
        status.HTTP_429_TOO_MANY_REQUESTS: {
            "description": "尝试次数过多，需等待后重试",
            "headers": {
                "Retry-After": {
                    "description": "允许再次尝试前需等待的秒数",
                    "schema": {"type": "integer", "minimum": 1},
                }
            },
        },
    },
)
async def accept_workspace_invitation(
    payload: InvitationAcceptRequest,
    request: Request,
    response: Response,
    service: FromDishka[AuthService],
    rate_limiter: FromDishka[LoginRateLimiter],
    settings: FromDishka[Settings],
) -> dict[str, object]:
    # 接受邀请同样会校验既有账号口令（401 = 账号存在但密码错），必须和 /auth/login
    # 走同一套账号 + IP 限流，否则它就是一个不限速的口令预言机。邀请令牌本身是桶键。
    client_ip = request.client.host if request.client is not None else "unknown"
    subject = f"invitation:{payload.token}"
    try:
        await rate_limiter.reserve_subject(subject=subject, client_ip=client_ip)
    except LoginRateLimitExceededError as error:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(error),
            headers={"Retry-After": str(error.retry_after_seconds)},
        ) from error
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
    except AuthMethodDisabledError as error:
        raise auth_method_disabled_exception(error) from error
    await rate_limiter.clear_subject(subject)
    set_session_cookie(response, issued, settings)
    return api_success(session_data(issued))


@router.post(
    "/invite-links/preview",
    operation_id="previewWorkspaceInviteLink",
    response_model=InviteLinkPreviewResponse,
    responses={status.HTTP_410_GONE: {"description": "邀请码无效或已失效"}},
)
async def preview_workspace_invite_link(
    payload: InviteLinkPreviewRequest,
    service: FromDishka[AuthService],
) -> dict[str, object]:
    try:
        preview = await service.preview_invite_link(code=payload.code)
    except InvitationError as error:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail=str(error),
        ) from error
    return api_success(
        {
            "workspace_name": preview.workspace_name,
            "role": preview.role,
            "expires_at": preview.expires_at,
        }
    )


@router.post(
    "/invite-links/join",
    operation_id="joinWorkspaceViaInviteLink",
    response_model=SessionResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "description": "邮箱格式不合法",
            "model": ErrorResponse,
        },
        status.HTTP_401_UNAUTHORIZED: {"description": "已有账号密码错误"},
        status.HTTP_403_FORBIDDEN: {
            "description": "密码登录方式未启用",
            "model": ErrorResponse,
        },
        status.HTTP_410_GONE: {"description": "邀请码无效或已失效"},
        status.HTTP_429_TOO_MANY_REQUESTS: {
            "description": "尝试次数过多，需等待后重试",
            "headers": {
                "Retry-After": {
                    "description": "允许再次尝试前需等待的秒数",
                    "schema": {"type": "integer", "minimum": 1},
                }
            },
        },
    },
)
async def join_workspace_via_invite_link(
    payload: InviteLinkJoinRequest,
    request: Request,
    response: Response,
    service: FromDishka[AuthService],
    rate_limiter: FromDishka[LoginRateLimiter],
    settings: FromDishka[Settings],
) -> dict[str, object]:
    # 持有一条群发邀请码的人可以对任意邮箱试口令；与 /auth/login 共用账号 + IP 限流。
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
        issued = await service.join_via_invite_link(
            code=payload.code,
            email=str(payload.email),
            password=payload.password,
            display_name=payload.display_name,
        )
    except InvalidEmailError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        ) from error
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
    except AuthMethodDisabledError as error:
        raise auth_method_disabled_exception(error) from error
    await rate_limiter.clear_account(str(payload.email))
    set_session_cookie(response, issued, settings)
    return api_success(session_data(issued))


__all__ = ["router"]
