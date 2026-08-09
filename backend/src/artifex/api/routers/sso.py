from __future__ import annotations

import hmac
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import RedirectResponse

from artifex.api.access import AccessControlledRoute, require_access
from artifex.api.auth_http import (
    auth_method_disabled_exception,
    clear_sso_state_cookie,
    request_context,
    session_data,
    set_session_cookie,
    set_sso_state_cookie,
    sso_state_cookie_name,
    sso_exception,
)
from artifex.api.errors import ApiException
from artifex.api.responses import api_success
from artifex.api.schemas.auth import (
    SSOAuthorizationResponse,
    SSOCallbackResponse,
    SSOIdentitiesResponse,
    SSOUnbindResponse,
)
from artifex.api.schemas.data_source import ErrorResponse
from artifex.core.auth_methods import AuthMethodDisabledError
from artifex.core.settings import Settings
from artifex.identity.sso import SSOAuthorization, SSOService, parse_sso_provider
from artifex.identity.sso_errors import SSOError
from artifex.identity.types import Principal


router = APIRouter(
    tags=["sso"],
    route_class=AccessControlledRoute,
)

_SSO_ERROR_RESPONSES = {
    status.HTTP_400_BAD_REQUEST: {
        "description": "provider、OAuth state 或回调参数无效",
        "model": ErrorResponse,
    },
    status.HTTP_403_FORBIDDEN: {
        "description": "登录方式未启用",
        "model": ErrorResponse,
    },
    status.HTTP_409_CONFLICT: {
        "description": "state 已使用或身份绑定冲突",
        "model": ErrorResponse,
    },
    status.HTTP_410_GONE: {
        "description": "OAuth state 已过期",
        "model": ErrorResponse,
    },
    status.HTTP_502_BAD_GATEWAY: {
        "description": "第三方令牌或用户信息接口失败",
        "model": ErrorResponse,
    },
}


@router.get(
    "/auth/sso/{provider}/authorize",
    operation_id="authorizeSSOLogin",
    response_model=SSOAuthorizationResponse,
    responses=_SSO_ERROR_RESPONSES,
)
async def authorize_sso_login(
    provider: str,
    request: Request,
    response: Response,
    service: FromDishka[SSOService],
    settings: FromDishka[Settings],
) -> dict[str, object]:
    try:
        provider_method = parse_sso_provider(provider)
        result = await service.start_authorization(
            provider=provider_method,
            operation="login",
            user_id=None,
            context=request_context(request),
        )
    except AuthMethodDisabledError as error:
        raise auth_method_disabled_exception(error) from error
    except SSOError as error:
        raise sso_exception(error) from error
    set_sso_state_cookie(
        response,
        provider=provider_method,
        raw_state=result.browser_state,
        expires_at=result.expires_at,
        settings=settings,
    )
    return api_success(_authorization_data(result))


@router.get(
    "/auth/sso/{provider}/callback",
    operation_id="completeSSOCallback",
    response_model=SSOCallbackResponse,
    responses={
        **_SSO_ERROR_RESPONSES,
        status.HTTP_303_SEE_OTHER: {
            "description": "重定向到服务端配置的成功或错误目标",
        },
        status.HTTP_401_UNAUTHORIZED: {
            "description": "第三方授权未完成或账号不可用",
            "model": ErrorResponse,
        },
    },
)
async def complete_sso_callback(
    provider: str,
    request: Request,
    response: Response,
    service: FromDishka[SSOService],
    settings: FromDishka[Settings],
    state: str = Query(min_length=1, max_length=1000),
    code: str | None = Query(default=None, min_length=1, max_length=4000),
    auth_code: str | None = Query(
        default=None,
        alias="authCode",
        min_length=1,
        max_length=4000,
    ),
    error: str | None = Query(default=None, max_length=500),
) -> dict[str, object] | Response:
    try:
        provider_method = parse_sso_provider(provider)
    except SSOError as sso_error:
        exception = sso_exception(sso_error)
        if settings.sso_error_redirect_uri is None:
            raise exception from sso_error
        return _error_redirect(settings.sso_error_redirect_uri, exception.code)

    browser_state = request.cookies.get(sso_state_cookie_name(provider_method))
    if browser_state is None or not hmac.compare_digest(browser_state, state):
        exception = ApiException(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_SSO_STATE",
            message="OAuth state 与发起授权的浏览器不匹配",
        )
        return _error_response_or_raise(settings, exception)
    if code and auth_code and code != auth_code:
        exception = ApiException(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_SSO_STATE",
            message="OAuth 回调包含冲突的授权码参数",
        )
        return _error_response_or_raise(settings, exception)
    try:
        result = await service.complete_callback(
            provider=provider_method,
            raw_state=state,
            authorization_code=code or auth_code,
            authorization_error=error,
            context=request_context(request),
        )
    except AuthMethodDisabledError as disabled_error:
        exception = auth_method_disabled_exception(disabled_error)
        if settings.sso_error_redirect_uri is None:
            raise exception from disabled_error
        return _error_redirect(settings.sso_error_redirect_uri, exception.code)
    except SSOError as sso_error:
        exception = sso_exception(sso_error)
        if settings.sso_error_redirect_uri is None:
            raise exception from sso_error
        return _error_redirect(settings.sso_error_redirect_uri, exception.code)

    issued = result.issued_session
    if result.redirect_target is not None:
        redirect = RedirectResponse(
            _append_query(
                result.redirect_target,
                {
                    "sso_result": "success",
                    "operation": result.operation,
                    "provider": result.provider.value,
                },
            ),
            status_code=status.HTTP_303_SEE_OTHER,
        )
        if issued is not None:
            set_session_cookie(redirect, issued, settings)
        clear_sso_state_cookie(
            redirect,
            provider=provider_method,
            settings=settings,
        )
        return redirect
    if issued is not None:
        set_session_cookie(response, issued, settings)
    clear_sso_state_cookie(
        response,
        provider=provider_method,
        settings=settings,
    )
    return api_success(
        {
            "provider": result.provider.value,
            "operation": result.operation,
            "account_created": result.account_created,
            "identity_created": result.identity_created,
            "redirect_target": result.redirect_target,
            "session": session_data(issued) if issued is not None else None,
        }
    )


@router.post(
    "/users/me/sso-identities/{provider}/authorize",
    operation_id="authorizeSSOBinding",
    response_model=SSOAuthorizationResponse,
    responses=_SSO_ERROR_RESPONSES,
)
@require_access()
async def authorize_sso_binding(
    provider: str,
    request: Request,
    response: Response,
    service: FromDishka[SSOService],
    settings: FromDishka[Settings],
) -> dict[str, object]:
    principal: Principal = request.state.principal
    try:
        provider_method = parse_sso_provider(provider)
        result = await service.start_authorization(
            provider=provider_method,
            operation="bind",
            user_id=principal.user_id or "",
            context=request_context(request),
        )
    except AuthMethodDisabledError as error:
        raise auth_method_disabled_exception(error) from error
    except SSOError as error:
        raise sso_exception(error) from error
    set_sso_state_cookie(
        response,
        provider=provider_method,
        raw_state=result.browser_state,
        expires_at=result.expires_at,
        settings=settings,
    )
    return api_success(_authorization_data(result))


@router.get(
    "/users/me/sso-identities",
    operation_id="listMySSOIdentities",
    response_model=SSOIdentitiesResponse,
)
@require_access()
async def list_my_sso_identities(
    request: Request,
    service: FromDishka[SSOService],
) -> dict[str, object]:
    principal: Principal = request.state.principal
    rows = await service.list_identities(user_id=principal.user_id or "")
    return api_success(
        {
            "identities": [
                {
                    "provider": row.provider.value,
                    "display_name": row.display_name,
                    "enabled": row.enabled,
                    "bound": row.bound,
                    "identity": (
                        {
                            "display_name": row.masked_identity_name,
                            "bound_at": row.bound_at,
                        }
                        if row.bound and row.bound_at is not None
                        else None
                    ),
                }
                for row in rows
            ]
        }
    )


@router.delete(
    "/users/me/sso-identities/{provider}",
    operation_id="unbindMySSOIdentity",
    response_model=SSOUnbindResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "description": "provider 不受支持",
            "model": ErrorResponse,
        },
        status.HTTP_409_CONFLICT: {
            "description": "不能解绑最后一种可用登录方式",
            "model": ErrorResponse,
        },
    },
)
@require_access()
async def unbind_my_sso_identity(
    provider: str,
    request: Request,
    service: FromDishka[SSOService],
) -> dict[str, object]:
    principal: Principal = request.state.principal
    try:
        result = await service.unbind(
            user_id=principal.user_id or "",
            provider=parse_sso_provider(provider),
            context=request_context(request),
        )
    except SSOError as error:
        raise sso_exception(error) from error
    return api_success(
        {
            "provider": result.provider.value,
            "removed": result.removed,
        }
    )


def _authorization_data(result: SSOAuthorization) -> dict[str, object]:
    return {
        "provider": result.provider.value,
        "operation": result.operation,
        "authorization_url": result.authorization_url,
        "expires_at": result.expires_at,
    }


def _error_response_or_raise(
    settings: Settings,
    exception: ApiException,
) -> Response:
    if settings.sso_error_redirect_uri is None:
        raise exception
    return _error_redirect(settings.sso_error_redirect_uri, exception.code)


def _error_redirect(target: str, code: str) -> RedirectResponse:
    return RedirectResponse(
        _append_query(target, {"sso_result": "error", "error": code}),
        status_code=status.HTTP_303_SEE_OTHER,
    )


def _append_query(target: str, values: dict[str, str]) -> str:
    parsed = urlsplit(target)
    query = [*parse_qsl(parsed.query, keep_blank_values=True), *values.items()]
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), ""))


__all__ = ["router"]
