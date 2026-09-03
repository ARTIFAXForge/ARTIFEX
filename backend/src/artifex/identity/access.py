from __future__ import annotations

from collections.abc import Mapping

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
import hmac
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, WebSocket, status

from artifex.core.settings import Settings
from artifex.identity.permissions import (
    Permission,
    WorkspaceRole,
    role_has_permission,
)
from artifex.identity.security import hash_secret
from artifex.identity.types import Principal, WorkspaceContext
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.identity import IdentityRepository


_LOOPBACK_CLIENTS = frozenset({"127.0.0.1", "::1"})
# 任一代理头存在，就说明请求经过了反向代理（nginx / uvicorn --proxy-headers），此时
# request.client 已被 X-Forwarded-For 改写：uvicorn 信任整个 172.16/12 网段时，链上全部
# 可信会退回最左侧、由调用方自填的地址，一行 `X-Forwarded-For: 127.0.0.1` 就能冒充本机。
# 开发自动登录只认没有经过任何代理的直连回环请求。
_PROXY_HEADERS = ("x-forwarded-for", "x-real-ip", "forwarded")


def _is_direct_loopback(
    client: tuple[str, int] | None,
    headers: Mapping[str, str],
) -> bool:
    if client is None or client[0] not in _LOOPBACK_CLIENTS:
        return False
    return not any(headers.get(name) for name in _PROXY_HEADERS)


class WorkspaceSource(StrEnum):
    HEADER = "header"
    PATH = "path"


@dataclass(frozen=True, slots=True)
class AccessRequirement:
    permissions: frozenset[Permission] = frozenset()
    workspace_source: WorkspaceSource | None = None
    bootstrap_allowed: bool = False
    any_permission: bool = False
    allow_api_key: bool = False
    allow_development: bool = False


class RequestAuthorizer:
    def __init__(
        self,
        repository: IdentityRepository,
        settings: Settings,
    ) -> None:
        self._repository = repository
        self._settings = settings
        self._dev_auto_login_enabled = settings.auth_mode == "dev_auto_login"

    async def authorize(
        self,
        request: Request,
        requirement: AccessRequirement,
    ) -> tuple[Principal, WorkspaceContext | None]:
        if self._dev_auto_login_enabled:
            development_access = self._development_access(request, requirement)
            if development_access is not None:
                principal, workspace_context = development_access
                self._check_permissions(workspace_context, requirement)
                self._repository.set_workspace_scope(workspace_context.workspace_id)
                request.state.principal = principal
                request.state.workspace_context = workspace_context
                return principal, workspace_context

        principal, api_key_workspace = await self._authenticate(request)

        if principal.auth_kind == "api_key" and not requirement.allow_api_key:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="API Key 不能访问账号管理接口",
            )

        if principal.bootstrap_restricted and not requirement.bootstrap_allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="首次登录必须先完成 owner 账号初始化",
            )

        workspace_context: WorkspaceContext | None = None
        if requirement.workspace_source is not None:
            workspace_id = self._workspace_id(request, requirement.workspace_source)
            workspace_context = await self._authorize_workspace(
                principal,
                workspace_id,
                api_key_workspace=api_key_workspace,
            )
            self._check_permissions(workspace_context, requirement)
            self._repository.set_workspace_scope(workspace_id)

        request.state.principal = principal
        request.state.workspace_context = workspace_context
        return principal, workspace_context

    async def authorize_websocket(
        self,
        websocket: WebSocket,
        requirement: AccessRequirement,
        *,
        workspace_id: str,
    ) -> tuple[Principal, WorkspaceContext]:
        """Authorize a browser downlink using only its existing Session Cookie."""

        _validate_websocket_origin(websocket)
        if websocket.headers.get("Authorization"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="WebSocket 不允许使用 API Key",
            )

        if self._dev_auto_login_enabled:
            development_access = self._development_websocket_access(
                websocket,
                requirement,
                workspace_id=workspace_id,
            )
            if development_access is not None:
                principal, workspace_context = development_access
                self._check_permissions(workspace_context, requirement)
                self._repository.set_workspace_scope(workspace_id)
                websocket.state.principal = principal
                websocket.state.workspace_context = workspace_context
                return principal, workspace_context

        cookie_token = websocket.cookies.get(
            self._settings.auth_session_cookie_name
        )
        if not cookie_token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="WebSocket 需要登录会话",
            )
        principal = await self._authenticate_session(
            websocket,
            cookie_token,
            require_csrf=False,
        )
        if principal.bootstrap_restricted and not requirement.bootstrap_allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="首次登录必须先完成 owner 账号初始化",
            )
        workspace_context = await self._authorize_workspace(
            principal,
            workspace_id,
            api_key_workspace=None,
        )
        self._check_permissions(workspace_context, requirement)
        self._repository.set_workspace_scope(workspace_id)
        websocket.state.principal = principal
        websocket.state.workspace_context = workspace_context
        return principal, workspace_context

    def _development_access(
        self,
        request: Request,
        requirement: AccessRequirement,
    ) -> tuple[Principal, WorkspaceContext] | None:
        development_allowed = requirement.allow_development or (
            requirement.workspace_source is not None and requirement.allow_api_key
        )
        if (
            not development_allowed
            or request.headers.get("Authorization")
            or request.cookies.get(self._settings.auth_session_cookie_name)
        ):
            return None

        if not _is_direct_loopback(request.client, request.headers):
            return None

        if requirement.workspace_source is WorkspaceSource.PATH:
            requested_workspace_id = request.path_params.get("workspace_id")
        elif requirement.workspace_source is WorkspaceSource.HEADER:
            requested_workspace_id = request.headers.get("X-Workspace-ID")
        else:
            requested_workspace_id = None
        workspace_id = str(
            requested_workspace_id or self._settings.auth_dev_workspace_id
        )
        if workspace_id != self._settings.auth_dev_workspace_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="开发自动登录仅允许访问配置的 Workspace",
            )

        return (
            Principal(
                auth_kind="development",
                actor_id="dev:local",
            ),
            WorkspaceContext(
                workspace_id=workspace_id,
                organization_id=self._settings.auth_dev_organization_id,
                role=WorkspaceRole.OWNER,
                reviewer_can_run_agent=False,
            ),
        )

    def _development_websocket_access(
        self,
        websocket: WebSocket,
        requirement: AccessRequirement,
        *,
        workspace_id: str,
    ) -> tuple[Principal, WorkspaceContext] | None:
        if (
            not requirement.allow_development
            or websocket.cookies.get(self._settings.auth_session_cookie_name)
        ):
            return None
        if not _is_direct_loopback(websocket.client, websocket.headers):
            return None
        if workspace_id != self._settings.auth_dev_workspace_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="开发自动登录仅允许访问配置的 Workspace",
            )
        return (
            Principal(auth_kind="development", actor_id="dev:local"),
            WorkspaceContext(
                workspace_id=workspace_id,
                organization_id=self._settings.auth_dev_organization_id,
                role=WorkspaceRole.OWNER,
                reviewer_can_run_agent=False,
            ),
        )

    async def _authenticate(
        self,
        request: Request,
    ) -> tuple[Principal, str | None]:
        cookie_token = request.cookies.get(self._settings.auth_session_cookie_name)
        authorization = request.headers.get("Authorization")
        bearer_token = self._bearer_token(authorization)

        if cookie_token and bearer_token:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="请求不能同时携带会话 Cookie 和 API Key",
            )
        if bearer_token:
            return await self._authenticate_api_key(bearer_token)
        if cookie_token:
            return (
                await self._authenticate_session(
                    request,
                    cookie_token,
                    require_csrf=request.method
                    not in {"GET", "HEAD", "OPTIONS", "TRACE"},
                ),
                None,
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="需要登录",
            headers={"WWW-Authenticate": "Bearer"},
        )

    async def _authenticate_session(
        self,
        request: Request | WebSocket,
        raw_token: str,
        *,
        require_csrf: bool,
    ) -> Principal:
        record = await self._repository.get_session_by_token_hash(
            hash_secret(raw_token)
        )
        now = datetime.now(UTC)
        if (
            record is None
            or record.session.revoked_at is not None
            or record.session.expires_at <= now
            or record.user.status != "active"
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="登录会话无效或已过期",
                headers={"WWW-Authenticate": "Bearer"},
            )

        if require_csrf:
            csrf_token = request.headers.get("X-CSRF-Token", "")
            if not csrf_token or not hmac.compare_digest(
                hash_secret(csrf_token),
                record.session.csrf_token_hash,
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="CSRF 令牌无效",
                )

        record.session.last_seen_at = now
        return Principal(
            auth_kind="session",
            actor_id=record.user.user_id,
            user_id=record.user.user_id,
            session_id=record.session.session_id,
            bootstrap_restricted=record.session.bootstrap_restricted,
        )

    async def _authenticate_api_key(
        self,
        raw_token: str,
    ) -> tuple[Principal, str]:
        record = await self._repository.get_api_key_by_token_hash(
            hash_secret(raw_token)
        )
        now = datetime.now(UTC)
        if (
            record is None
            or record.api_key.revoked_at is not None
            or (
                record.api_key.expires_at is not None
                and record.api_key.expires_at <= now
            )
            or record.workspace.deleted_at is not None
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="API Key 无效或已过期",
                headers={"WWW-Authenticate": "Bearer"},
            )
        record.api_key.last_used_at = now
        return (
            Principal(
                auth_kind="api_key",
                actor_id=f"api_key:{record.api_key.api_key_id}",
                api_key_id=record.api_key.api_key_id,
            ),
            record.api_key.workspace_id,
        )

    async def _authorize_workspace(
        self,
        principal: Principal,
        workspace_id: str,
        *,
        api_key_workspace: str | None,
    ) -> WorkspaceContext:
        if principal.auth_kind == "api_key":
            if api_key_workspace != workspace_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="API Key 不属于当前 Workspace",
                )
            record = await self._repository.get_api_key(
                workspace_id,
                principal.api_key_id or "",
            )
            workspace = await self._repository.get_workspace(workspace_id)
            if record is None or workspace is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="无权访问当前 Workspace",
                )
            return WorkspaceContext(
                workspace_id=workspace.workspace_id,
                organization_id=workspace.organization_id,
                role=WorkspaceRole(record.role),
                reviewer_can_run_agent=workspace.reviewer_can_run_agent,
            )

        access = await self._repository.get_workspace_access(
            workspace_id,
            principal.user_id or "",
        )
        if access is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="无权访问当前 Workspace",
            )
        return WorkspaceContext(
            workspace_id=access.workspace.workspace_id,
            organization_id=access.workspace.organization_id,
            role=WorkspaceRole(access.membership.role),
            reviewer_can_run_agent=access.workspace.reviewer_can_run_agent,
        )

    @staticmethod
    def _check_permissions(
        workspace: WorkspaceContext,
        requirement: AccessRequirement,
    ) -> None:
        if not requirement.permissions:
            return
        results = (
            role_has_permission(
                workspace.role,
                permission,
                reviewer_can_run_agent=workspace.reviewer_can_run_agent,
            )
            for permission in requirement.permissions
        )
        allowed = any(results) if requirement.any_permission else all(results)
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="当前角色没有执行此操作的权限",
            )

    @staticmethod
    def _workspace_id(request: Request, source: WorkspaceSource) -> str:
        if source is WorkspaceSource.PATH:
            value = request.path_params.get("workspace_id")
        else:
            value = request.headers.get("X-Workspace-ID")
        if not value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="缺少 Workspace 标识",
            )
        return str(value)

    @staticmethod
    def _bearer_token(value: str | None) -> str | None:
        if value is None:
            return None
        scheme, separator, token = value.partition(" ")
        if separator and scheme.lower() == "bearer" and token:
            return token
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization 头格式不合法",
            headers={"WWW-Authenticate": "Bearer"},
        )


class WebSocketAuthorizer:
    """Authorize a socket in a short transaction before accepting it."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings

    async def authorize(
        self,
        websocket: WebSocket,
        requirement: AccessRequirement,
        *,
        workspace_id: str,
    ) -> tuple[Principal, WorkspaceContext]:
        async with self._session_factory() as session:
            repository = IdentityRepository(session)
            authorizer = RequestAuthorizer(repository, self._settings)
            try:
                result = await authorizer.authorize_websocket(
                    websocket,
                    requirement,
                    workspace_id=workspace_id,
                )
                await session.commit()
                return result
            except BaseException:
                await session.rollback()
                raise


def _validate_websocket_origin(websocket: WebSocket) -> None:
    origin = websocket.headers.get("Origin")
    host = websocket.headers.get("Host")
    if not origin or not host:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="WebSocket Origin 无效",
        )
    transport_scheme = str(websocket.scope.get("scheme", "ws")).lower()
    expected_origin_scheme = (
        "https" if transport_scheme in {"wss", "https"} else "http"
    )
    parsed_origin = urlsplit(origin)
    if (
        parsed_origin.scheme.lower() != expected_origin_scheme
        or not parsed_origin.hostname
        or parsed_origin.username is not None
        or parsed_origin.password is not None
        or parsed_origin.path not in {"", "/"}
        or parsed_origin.query
        or parsed_origin.fragment
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="WebSocket Origin 无效",
        )
    try:
        origin_port = parsed_origin.port or (
            443 if expected_origin_scheme == "https" else 80
        )
        parsed_host = urlsplit(f"{expected_origin_scheme}://{host}")
        host_port = parsed_host.port or (
            443 if expected_origin_scheme == "https" else 80
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="WebSocket Origin 无效",
        ) from error
    if (
        not parsed_host.hostname
        or parsed_origin.hostname.lower() != parsed_host.hostname.lower()
        or origin_port != host_port
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="WebSocket Origin 与 Host 不匹配",
        )


__all__ = [
    "AccessRequirement",
    "Principal",
    "RequestAuthorizer",
    "WebSocketAuthorizer",
    "WorkspaceContext",
    "WorkspaceSource",
]
