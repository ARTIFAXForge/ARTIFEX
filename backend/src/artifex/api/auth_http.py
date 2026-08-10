from __future__ import annotations

from datetime import datetime

from fastapi import Request, Response, status

from artifex.api.errors import ApiException
from artifex.core.auth_methods import AuthMethod, AuthMethodDisabledError
from artifex.core.settings import Settings
from artifex.identity.auth import IssuedSession
from artifex.identity.auth_audit import AuthRequestContext
from artifex.identity.sso_errors import SSOError


_SSO_ERROR_STATUS = {
    "UNSUPPORTED_SSO_PROVIDER": status.HTTP_400_BAD_REQUEST,
    "INVALID_SSO_STATE": status.HTTP_400_BAD_REQUEST,
    "EXPIRED_SSO_STATE": status.HTTP_410_GONE,
    "SSO_STATE_ALREADY_USED": status.HTTP_409_CONFLICT,
    "SSO_AUTHORIZATION_FAILED": status.HTTP_401_UNAUTHORIZED,
    "SSO_TOKEN_EXCHANGE_FAILED": status.HTTP_502_BAD_GATEWAY,
    "SSO_USERINFO_FAILED": status.HTTP_502_BAD_GATEWAY,
    "SSO_IDENTITY_ALREADY_BOUND": status.HTTP_409_CONFLICT,
    "SSO_PROVIDER_ALREADY_BOUND": status.HTTP_409_CONFLICT,
    "SSO_IDENTITY_CONFLICT": status.HTTP_409_CONFLICT,
    "SSO_IDENTITY_NOT_BOUND": status.HTTP_404_NOT_FOUND,
    "CANNOT_REMOVE_LAST_LOGIN_METHOD": status.HTTP_409_CONFLICT,
}


def request_context(request: Request) -> AuthRequestContext:
    return AuthRequestContext(
        request_id=getattr(request.state, "request_id", None),
        client_ip=(request.client.host if request.client is not None else None),
        user_agent=request.headers.get("User-Agent"),
    )


def set_session_cookie(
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
    response.set_cookie(
        key=settings.auth_csrf_cookie_name,
        value=issued.csrf_token,
        expires=issued.expires_at,
        httponly=False,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/",
    )


def set_sso_state_cookie(
    response: Response,
    *,
    provider: AuthMethod,
    raw_state: str,
    expires_at: datetime,
    settings: Settings,
) -> None:
    response.set_cookie(
        key=sso_state_cookie_name(provider),
        value=raw_state,
        expires=expires_at,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path=sso_callback_path(provider),
    )


def clear_sso_state_cookie(
    response: Response,
    *,
    provider: AuthMethod,
    settings: Settings,
) -> None:
    response.delete_cookie(
        sso_state_cookie_name(provider),
        path=sso_callback_path(provider),
        secure=settings.auth_cookie_secure,
        httponly=True,
        samesite="lax",
    )


def sso_state_cookie_name(provider: AuthMethod) -> str:
    return f"artifex_sso_{provider.value}_state"


def sso_callback_path(provider: AuthMethod) -> str:
    return f"/api/v1/auth/sso/{provider.value}/callback"


def session_data(issued: IssuedSession) -> dict[str, object]:
    return {
        "user_id": issued.user_id,
        "email": issued.email,
        "display_name": issued.display_name,
        "csrf_token": issued.csrf_token,
        "expires_at": issued.expires_at,
        "requires_bootstrap_completion": issued.bootstrap_restricted,
    }


def auth_method_disabled_exception(
    error: AuthMethodDisabledError,
) -> ApiException:
    return ApiException(
        status_code=status.HTTP_403_FORBIDDEN,
        code=error.code,
        message=str(error),
    )


def sso_exception(error: SSOError) -> ApiException:
    return ApiException(
        status_code=_SSO_ERROR_STATUS.get(
            error.code,
            status.HTTP_400_BAD_REQUEST,
        ),
        code=error.code,
        message=str(error),
    )


__all__ = [
    "auth_method_disabled_exception",
    "clear_sso_state_cookie",
    "request_context",
    "session_data",
    "set_session_cookie",
    "set_sso_state_cookie",
    "sso_state_cookie_name",
    "sso_exception",
]
