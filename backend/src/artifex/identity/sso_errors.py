from __future__ import annotations

from artifex.core.auth_error_codes import AuthErrorCode


class SSOError(RuntimeError):
    code = AuthErrorCode.SSO_AUTHORIZATION_FAILED.value


class UnsupportedSSOProviderError(SSOError):
    code = AuthErrorCode.UNSUPPORTED_SSO_PROVIDER.value


class InvalidSSOStateError(SSOError):
    code = AuthErrorCode.INVALID_SSO_STATE.value


class ExpiredSSOStateError(SSOError):
    code = AuthErrorCode.EXPIRED_SSO_STATE.value


class SSOStateAlreadyUsedError(SSOError):
    code = AuthErrorCode.SSO_STATE_ALREADY_USED.value


class SSOAuthorizationFailedError(SSOError):
    code = AuthErrorCode.SSO_AUTHORIZATION_FAILED.value


class SSOTokenExchangeError(SSOError):
    code = AuthErrorCode.SSO_TOKEN_EXCHANGE_FAILED.value


class SSOUserInfoError(SSOError):
    code = AuthErrorCode.SSO_USERINFO_FAILED.value


class SSOIdentityAlreadyBoundError(SSOError):
    code = AuthErrorCode.SSO_IDENTITY_ALREADY_BOUND.value


class SSOProviderAlreadyBoundError(SSOError):
    code = AuthErrorCode.SSO_PROVIDER_ALREADY_BOUND.value


class SSOIdentityConflictError(SSOError):
    code = AuthErrorCode.SSO_IDENTITY_CONFLICT.value


class SSOIdentityNotBoundError(SSOError):
    code = AuthErrorCode.SSO_IDENTITY_NOT_BOUND.value


class CannotRemoveLastLoginMethodError(SSOError):
    code = AuthErrorCode.CANNOT_REMOVE_LAST_LOGIN_METHOD.value


__all__ = [
    "CannotRemoveLastLoginMethodError",
    "ExpiredSSOStateError",
    "InvalidSSOStateError",
    "SSOAuthorizationFailedError",
    "SSOError",
    "SSOIdentityAlreadyBoundError",
    "SSOIdentityConflictError",
    "SSOIdentityNotBoundError",
    "SSOProviderAlreadyBoundError",
    "SSOStateAlreadyUsedError",
    "SSOTokenExchangeError",
    "SSOUserInfoError",
    "UnsupportedSSOProviderError",
]
