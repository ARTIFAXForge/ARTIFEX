from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from artifex.core.auth_error_codes import AuthErrorCode


class AuthMethod(str, Enum):
    PASSWORD = "password"
    FEISHU = "feishu"
    DINGTALK = "dingtalk"
    WECHAT = "wechat"


SSO_AUTH_METHODS = (
    AuthMethod.FEISHU,
    AuthMethod.DINGTALK,
    AuthMethod.WECHAT,
)


@dataclass(frozen=True, slots=True)
class AuthMethodInfo:
    method: AuthMethod
    method_type: str
    display_name: str


AUTH_METHOD_INFO = {
    AuthMethod.PASSWORD: AuthMethodInfo(
        AuthMethod.PASSWORD,
        "local",
        "密码登录",
    ),
    AuthMethod.FEISHU: AuthMethodInfo(
        AuthMethod.FEISHU,
        "sso",
        "飞书登录",
    ),
    AuthMethod.DINGTALK: AuthMethodInfo(
        AuthMethod.DINGTALK,
        "sso",
        "钉钉登录",
    ),
    AuthMethod.WECHAT: AuthMethodInfo(
        AuthMethod.WECHAT,
        "sso",
        "微信登录",
    ),
}


class AuthMethodDisabledError(ValueError):
    code = AuthErrorCode.AUTH_METHOD_DISABLED.value

    def __init__(self, method: AuthMethod) -> None:
        super().__init__(f"登录方式 {method.value} 当前未启用")
        self.method = method


def parse_auth_methods(raw_value: str) -> tuple[AuthMethod, ...]:
    values = [item.strip().lower() for item in raw_value.split(",")]
    values = [item for item in values if item]
    if not values:
        raise ValueError(
            f"{AuthErrorCode.NO_AUTH_METHOD_ENABLED.value}: 至少需要启用一种登录方式"
        )

    methods: list[AuthMethod] = []
    for value in values:
        try:
            method = AuthMethod(value)
        except ValueError as error:
            raise ValueError(
                f"{AuthErrorCode.UNKNOWN_AUTH_METHOD.value}: 未知登录方式 {value}"
            ) from error
        if method not in methods:
            methods.append(method)
    return tuple(methods)


class AuthMethodPolicy:
    def __init__(self, enabled_methods: tuple[AuthMethod, ...]) -> None:
        if not enabled_methods:
            raise ValueError(
                f"{AuthErrorCode.NO_AUTH_METHOD_ENABLED.value}: 至少需要启用一种登录方式"
            )
        self._enabled_methods = enabled_methods
        self._enabled_set = frozenset(enabled_methods)

    def is_enabled(self, method: AuthMethod) -> bool:
        return method in self._enabled_set

    def require_enabled(self, method: AuthMethod) -> None:
        if not self.is_enabled(method):
            raise AuthMethodDisabledError(method)

    def get_enabled_methods(self) -> list[AuthMethod]:
        return list(self._enabled_methods)

    def get_enabled_method_info(self) -> list[AuthMethodInfo]:
        return [AUTH_METHOD_INFO[method] for method in self._enabled_methods]


__all__ = [
    "AUTH_METHOD_INFO",
    "SSO_AUTH_METHODS",
    "AuthMethod",
    "AuthMethodDisabledError",
    "AuthMethodInfo",
    "AuthMethodPolicy",
    "parse_auth_methods",
]
