from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import quote, urlencode

import httpx2
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from artifex.core.auth_methods import AuthMethod, SSO_AUTH_METHODS
from artifex.identity.sso_errors import (
    SSOTokenExchangeError,
    SSOUserInfoError,
    UnsupportedSSOProviderError,
)


@dataclass(frozen=True, slots=True)
class OAuthToken:
    access_token: str
    provider_user_id: str | None = None
    provider_union_id: str | None = None
    tenant_id: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderUserInfo:
    profile: dict[str, Any]


@dataclass(frozen=True, slots=True)
class NormalizedExternalIdentity:
    provider: AuthMethod
    provider_app_id: str
    provider_user_id: str
    provider_union_id: str | None = None
    tenant_id: str | None = None
    email: str | None = None
    email_verified: bool | None = None
    phone: str | None = None
    phone_verified: bool | None = None
    display_name: str | None = None
    avatar_url: str | None = None
    raw_profile: dict[str, Any] | None = None


class SSOProvider(Protocol):
    provider: AuthMethod

    @property
    def provider_app_id(self) -> str: ...

    def build_authorization_url(self, *, state: str) -> str: ...

    async def exchange_code(self, code: str) -> OAuthToken: ...

    async def fetch_user_info(self, token: OAuthToken) -> ProviderUserInfo: ...

    def normalize_identity(
        self,
        token: OAuthToken,
        user_info: ProviderUserInfo,
    ) -> NormalizedExternalIdentity: ...


class SSOProviderRegistry:
    def __init__(self, providers: tuple[SSOProvider, ...]) -> None:
        self._providers = {provider.provider: provider for provider in providers}

    def get(self, provider: AuthMethod) -> SSOProvider:
        if provider not in SSO_AUTH_METHODS:
            raise UnsupportedSSOProviderError(
                f"不支持的 SSO provider: {provider.value}"
            )
        try:
            return self._providers[provider]
        except KeyError as error:
            raise UnsupportedSSOProviderError(
                f"SSO provider {provider.value} 未配置"
            ) from error

    def names(self) -> tuple[AuthMethod, ...]:
        return tuple(method for method in SSO_AUTH_METHODS if method in self._providers)


class _ExternalResponseModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _FeishuTokenResponse(_ExternalResponseModel):
    code: int
    access_token: str | None = Field(default=None, min_length=1, max_length=8192)


class _FeishuUser(_ExternalResponseModel):
    open_id: str = Field(min_length=1, max_length=500)
    union_id: str | None = Field(default=None, max_length=500)
    tenant_key: str | None = Field(default=None, max_length=500)
    email: str | None = Field(default=None, max_length=320)
    mobile: str | None = Field(default=None, max_length=100)
    name: str | None = Field(default=None, max_length=200)
    avatar_url: str | None = Field(default=None, max_length=4096)


class _FeishuUserResponse(_ExternalResponseModel):
    code: int
    msg: str | None = None
    data: _FeishuUser | None = None


class FeishuSSOProvider:
    provider = AuthMethod.FEISHU
    _AUTHORIZATION_URL = "https://accounts.feishu.cn/open-apis/authen/v1/authorize"
    _TOKEN_URL = "https://open.feishu.cn/open-apis/authen/v2/oauth/token"
    _USER_INFO_URL = "https://open.feishu.cn/open-apis/authen/v1/user_info"

    def __init__(
        self,
        client: httpx2.AsyncClient,
        *,
        app_id: str,
        app_secret: str,
        redirect_uri: str,
    ) -> None:
        self._client = client
        self._app_id = app_id
        self._app_secret = app_secret
        self._redirect_uri = redirect_uri

    @property
    def provider_app_id(self) -> str:
        return self._app_id

    def build_authorization_url(self, *, state: str) -> str:
        return _authorization_url(
            self._AUTHORIZATION_URL,
            {
                "client_id": self._app_id,
                "response_type": "code",
                "redirect_uri": self._redirect_uri,
                "state": state,
            },
        )

    async def exchange_code(self, code: str) -> OAuthToken:
        payload = await _request_json(
            self._client,
            "POST",
            self._TOKEN_URL,
            error_type=SSOTokenExchangeError,
            json={
                "grant_type": "authorization_code",
                "client_id": self._app_id,
                "client_secret": self._app_secret,
                "code": code,
                "redirect_uri": self._redirect_uri,
            },
        )
        try:
            response = _FeishuTokenResponse.model_validate(payload)
        except ValidationError as error:
            raise SSOTokenExchangeError("飞书令牌响应格式不合法") from error
        if response.code != 0 or not response.access_token:
            raise SSOTokenExchangeError("飞书授权码交换失败")
        return OAuthToken(access_token=response.access_token)

    async def fetch_user_info(self, token: OAuthToken) -> ProviderUserInfo:
        payload = await _request_json(
            self._client,
            "GET",
            self._USER_INFO_URL,
            error_type=SSOUserInfoError,
            headers={"Authorization": f"Bearer {token.access_token}"},
        )
        try:
            response = _FeishuUserResponse.model_validate(payload)
        except ValidationError as error:
            raise SSOUserInfoError("飞书用户信息响应格式不合法") from error
        if response.code != 0 or response.data is None:
            raise SSOUserInfoError("飞书用户信息获取失败")
        return ProviderUserInfo(response.data.model_dump(exclude_none=True))

    def normalize_identity(
        self,
        token: OAuthToken,
        user_info: ProviderUserInfo,
    ) -> NormalizedExternalIdentity:
        try:
            profile = _FeishuUser.model_validate(user_info.profile)
        except ValidationError as error:
            raise SSOUserInfoError("飞书用户身份缺少稳定 open_id") from error
        return NormalizedExternalIdentity(
            provider=self.provider,
            provider_app_id=self._app_id,
            provider_user_id=profile.open_id,
            provider_union_id=profile.union_id,
            tenant_id=profile.tenant_key,
            email=profile.email,
            email_verified=False if profile.email else None,
            phone=profile.mobile,
            phone_verified=False if profile.mobile else None,
            display_name=profile.name,
            avatar_url=profile.avatar_url,
            raw_profile=user_info.profile,
        )


class _DingTalkTokenResponse(_ExternalResponseModel):
    accessToken: str = Field(min_length=1, max_length=8192)
    corpId: str | None = Field(default=None, max_length=500)


class _DingTalkUser(_ExternalResponseModel):
    openId: str = Field(min_length=1, max_length=500)
    unionId: str | None = Field(default=None, max_length=500)
    nick: str | None = Field(default=None, max_length=200)
    avatarUrl: str | None = Field(default=None, max_length=4096)
    email: str | None = Field(default=None, max_length=320)
    mobile: str | None = Field(default=None, max_length=100)


class DingTalkSSOProvider:
    provider = AuthMethod.DINGTALK
    _AUTHORIZATION_URL = "https://login.dingtalk.com/oauth2/auth"
    _TOKEN_URL = "https://api.dingtalk.com/v1.0/oauth2/userAccessToken"
    _USER_INFO_URL = "https://api.dingtalk.com/v1.0/contact/users/me"

    def __init__(
        self,
        client: httpx2.AsyncClient,
        *,
        app_key: str,
        app_secret: str,
        redirect_uri: str,
    ) -> None:
        self._client = client
        self._app_key = app_key
        self._app_secret = app_secret
        self._redirect_uri = redirect_uri

    @property
    def provider_app_id(self) -> str:
        return self._app_key

    def build_authorization_url(self, *, state: str) -> str:
        return _authorization_url(
            self._AUTHORIZATION_URL,
            {
                "client_id": self._app_key,
                "redirect_uri": self._redirect_uri,
                "state": state,
                "response_type": "code",
                "prompt": "consent",
                "scope": "openid corpid",
            },
        )

    async def exchange_code(self, code: str) -> OAuthToken:
        payload = await _request_json(
            self._client,
            "POST",
            self._TOKEN_URL,
            error_type=SSOTokenExchangeError,
            json={
                "clientId": self._app_key,
                "clientSecret": self._app_secret,
                "code": code,
                "grantType": "authorization_code",
            },
        )
        try:
            response = _DingTalkTokenResponse.model_validate(payload)
        except ValidationError as error:
            raise SSOTokenExchangeError("钉钉令牌响应格式不合法") from error
        return OAuthToken(
            access_token=response.accessToken,
            tenant_id=response.corpId,
        )

    async def fetch_user_info(self, token: OAuthToken) -> ProviderUserInfo:
        payload = await _request_json(
            self._client,
            "GET",
            self._USER_INFO_URL,
            error_type=SSOUserInfoError,
            headers={"x-acs-dingtalk-access-token": token.access_token},
        )
        try:
            profile = _DingTalkUser.model_validate(payload)
        except ValidationError as error:
            raise SSOUserInfoError("钉钉用户信息响应格式不合法") from error
        return ProviderUserInfo(profile.model_dump(exclude_none=True))

    def normalize_identity(
        self,
        token: OAuthToken,
        user_info: ProviderUserInfo,
    ) -> NormalizedExternalIdentity:
        try:
            profile = _DingTalkUser.model_validate(user_info.profile)
        except ValidationError as error:
            raise SSOUserInfoError("钉钉用户身份缺少稳定 openId") from error
        return NormalizedExternalIdentity(
            provider=self.provider,
            provider_app_id=self._app_key,
            provider_user_id=profile.openId,
            provider_union_id=profile.unionId,
            tenant_id=token.tenant_id,
            email=profile.email,
            email_verified=False if profile.email else None,
            phone=profile.mobile,
            phone_verified=False if profile.mobile else None,
            display_name=profile.nick,
            avatar_url=profile.avatarUrl,
            raw_profile=user_info.profile,
        )


class _WeChatTokenResponse(_ExternalResponseModel):
    access_token: str | None = Field(default=None, min_length=1, max_length=8192)
    openid: str | None = Field(default=None, min_length=1, max_length=500)
    unionid: str | None = Field(default=None, max_length=500)
    errcode: int | None = None


class _WeChatUser(_ExternalResponseModel):
    openid: str = Field(min_length=1, max_length=500)
    unionid: str | None = Field(default=None, max_length=500)
    nickname: str | None = Field(default=None, max_length=200)
    headimgurl: str | None = Field(default=None, max_length=4096)


class WeChatSSOProvider:
    provider = AuthMethod.WECHAT
    _AUTHORIZATION_URL = "https://open.weixin.qq.com/connect/qrconnect"
    _TOKEN_URL = "https://api.weixin.qq.com/sns/oauth2/access_token"
    _USER_INFO_URL = "https://api.weixin.qq.com/sns/userinfo"

    def __init__(
        self,
        client: httpx2.AsyncClient,
        *,
        app_id: str,
        app_secret: str,
        redirect_uri: str,
    ) -> None:
        self._client = client
        self._app_id = app_id
        self._app_secret = app_secret
        self._redirect_uri = redirect_uri

    @property
    def provider_app_id(self) -> str:
        return self._app_id

    def build_authorization_url(self, *, state: str) -> str:
        return (
            _authorization_url(
                self._AUTHORIZATION_URL,
                {
                    "appid": self._app_id,
                    "redirect_uri": self._redirect_uri,
                    "response_type": "code",
                    "scope": "snsapi_login",
                    "state": state,
                },
            )
            + "#wechat_redirect"
        )

    async def exchange_code(self, code: str) -> OAuthToken:
        payload = await _request_json(
            self._client,
            "GET",
            self._TOKEN_URL,
            error_type=SSOTokenExchangeError,
            params={
                "appid": self._app_id,
                "secret": self._app_secret,
                "code": code,
                "grant_type": "authorization_code",
            },
        )
        try:
            response = _WeChatTokenResponse.model_validate(payload)
        except ValidationError as error:
            raise SSOTokenExchangeError("微信令牌响应格式不合法") from error
        if (
            response.errcode is not None
            or not response.access_token
            or not response.openid
        ):
            raise SSOTokenExchangeError("微信授权码交换失败")
        return OAuthToken(
            access_token=response.access_token,
            provider_user_id=response.openid,
            provider_union_id=response.unionid,
        )

    async def fetch_user_info(self, token: OAuthToken) -> ProviderUserInfo:
        payload = await _request_json(
            self._client,
            "GET",
            self._USER_INFO_URL,
            error_type=SSOUserInfoError,
            params={
                "access_token": token.access_token,
                "openid": token.provider_user_id,
                "lang": "zh_CN",
            },
        )
        if "errcode" in payload:
            raise SSOUserInfoError("微信用户信息获取失败")
        try:
            profile = _WeChatUser.model_validate(payload)
        except ValidationError as error:
            raise SSOUserInfoError("微信用户信息响应格式不合法") from error
        if profile.openid != token.provider_user_id:
            raise SSOUserInfoError("微信用户信息与授权令牌不匹配")
        return ProviderUserInfo(profile.model_dump(exclude_none=True))

    def normalize_identity(
        self,
        token: OAuthToken,
        user_info: ProviderUserInfo,
    ) -> NormalizedExternalIdentity:
        try:
            profile = _WeChatUser.model_validate(user_info.profile)
        except ValidationError as error:
            raise SSOUserInfoError("微信用户身份缺少稳定 openid") from error
        return NormalizedExternalIdentity(
            provider=self.provider,
            provider_app_id=self._app_id,
            provider_user_id=profile.openid,
            provider_union_id=profile.unionid or token.provider_union_id,
            display_name=profile.nickname,
            avatar_url=profile.headimgurl,
            raw_profile=user_info.profile,
        )


def _authorization_url(base_url: str, params: dict[str, str]) -> str:
    return f"{base_url}?{urlencode(params, quote_via=quote)}"


async def _request_json(
    client: httpx2.AsyncClient,
    method: str,
    url: str,
    *,
    error_type: type[SSOTokenExchangeError] | type[SSOUserInfoError],
    **kwargs: Any,
) -> dict[str, Any]:
    try:
        response = await client.request(method, url, **kwargs)
        response.raise_for_status()
        if len(response.content) > 1024 * 1024:
            raise ValueError("provider response too large")
        payload = response.json()
    except (httpx2.HTTPError, ValueError) as error:
        raise error_type("第三方身份服务请求失败") from error
    if not isinstance(payload, dict):
        raise error_type("第三方身份服务响应格式不合法")
    return payload


__all__ = [
    "DingTalkSSOProvider",
    "FeishuSSOProvider",
    "NormalizedExternalIdentity",
    "OAuthToken",
    "ProviderUserInfo",
    "SSOProvider",
    "SSOProviderRegistry",
    "WeChatSSOProvider",
]
