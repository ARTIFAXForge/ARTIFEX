from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from dishka.integrations.fastapi import DishkaRoute
from fastapi import Request

from artifex.api.schemas.data_source import ErrorResponse
from artifex.identity.access import (
    AccessRequirement,
    RequestAuthorizer,
    WorkspaceSource,
)
from artifex.identity.permissions import Permission


_ACCESS_REQUIREMENT_ATTRIBUTE = "__artifex_access_requirement__"
Endpoint = TypeVar("Endpoint", bound=Callable[..., Any])


def require_access(
    *permissions: Permission,
    workspace_source: WorkspaceSource | None = None,
    bootstrap_allowed: bool = False,
    any_permission: bool = False,
    allow_api_key: bool = False,
    allow_development: bool = False,
) -> Callable[[Endpoint], Endpoint]:
    requirement = AccessRequirement(
        permissions=frozenset(permissions),
        workspace_source=workspace_source,
        bootstrap_allowed=bootstrap_allowed,
        any_permission=any_permission,
        allow_api_key=allow_api_key,
        allow_development=allow_development,
    )

    def decorator(endpoint: Endpoint) -> Endpoint:
        setattr(endpoint, _ACCESS_REQUIREMENT_ATTRIBUTE, requirement)
        return endpoint

    return decorator


def require_workspace(
    *permissions: Permission,
    path: bool = False,
    any_permission: bool = False,
    allow_api_key: bool = True,
    allow_development: bool = False,
) -> Callable[[Endpoint], Endpoint]:
    return require_access(
        *permissions,
        workspace_source=WorkspaceSource.PATH if path else WorkspaceSource.HEADER,
        any_permission=any_permission,
        allow_api_key=allow_api_key,
        allow_development=allow_development,
    )


class AccessControlledRoute(DishkaRoute):
    def __init__(
        self,
        path: str,
        endpoint: Callable[..., Any],
        **kwargs: Any,
    ) -> None:
        self._access_requirement: AccessRequirement | None = getattr(
            endpoint,
            _ACCESS_REQUIREMENT_ATTRIBUTE,
            None,
        )
        if self._access_requirement is not None:
            responses = dict(kwargs.get("responses") or {})
            responses.setdefault(
                401,
                {
                    "description": "未登录或凭证已失效",
                    "model": ErrorResponse,
                },
            )
            responses.setdefault(
                403,
                {
                    "description": "当前角色无权执行该操作",
                    "model": ErrorResponse,
                },
            )
            kwargs["responses"] = responses
            openapi_extra = dict(kwargs.get("openapi_extra") or {})
            if not self._access_requirement.allow_api_key:
                session_security: dict[str, list[object]] = {"SessionCookie": []}
                if (
                    self._access_requirement.workspace_source
                    is WorkspaceSource.HEADER
                ):
                    session_security["WorkspaceHeader"] = []
                openapi_extra["security"] = [session_security]
            elif self._access_requirement.workspace_source is WorkspaceSource.PATH:
                openapi_extra["security"] = [
                    {"SessionCookie": []},
                    {"ApiKeyBearer": []},
                ]
            else:
                openapi_extra["security"] = [
                    {"SessionCookie": [], "WorkspaceHeader": []},
                    {"ApiKeyBearer": [], "WorkspaceHeader": []},
                ]
            kwargs["openapi_extra"] = openapi_extra
        super().__init__(path, endpoint, **kwargs)

    def get_route_handler(self) -> Callable[[Request], Any]:
        original = super().get_route_handler()
        requirement = self._access_requirement
        if requirement is None:
            return original

        async def secured(request: Request) -> Any:
            authorizer = await request.state.dishka_container.get(RequestAuthorizer)
            await authorizer.authorize(request, requirement)
            return await original(request)

        return secured


__all__ = [
    "AccessControlledRoute",
    "require_access",
    "require_workspace",
]
