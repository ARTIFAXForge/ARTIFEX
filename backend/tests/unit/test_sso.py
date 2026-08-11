from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import json
from urllib.parse import parse_qs, urlsplit
from unittest.mock import AsyncMock, MagicMock

import httpx2
import pytest
from fastapi import Response
from sqlalchemy.exc import IntegrityError
from starlette.requests import Request

from artifex.api.errors import ApiException
from artifex.api.routers.sso import authorize_sso_login, complete_sso_callback
from artifex.core.auth_methods import (
    AuthMethod,
    AuthMethodDisabledError,
    AuthMethodPolicy,
)
from artifex.identity.auth_audit import AuthAuditService
from artifex.identity.auth import AuthService, InvalidCredentialsError, IssuedSession
from artifex.identity.security import PasswordHasher, hash_secret
from artifex.identity.sso import (
    SSOAuthorization,
    SSOCallbackResult,
    SSOService,
    SSOStateContext,
    SSOStateService,
)
from artifex.identity.sso_errors import (
    CannotRemoveLastLoginMethodError,
    ExpiredSSOStateError,
    InvalidSSOStateError,
    SSOAuthorizationFailedError,
    SSOIdentityAlreadyBoundError,
    SSOIdentityConflictError,
    SSOProviderAlreadyBoundError,
    SSOStateAlreadyUsedError,
    SSOTokenExchangeError,
    SSOUserInfoError,
)
from artifex.identity.sso_providers import (
    DingTalkSSOProvider,
    FeishuSSOProvider,
    NormalizedExternalIdentity,
    OAuthToken,
    ProviderUserInfo,
    SSOProviderRegistry,
    WeChatSSOProvider,
)
from artifex.models.identity import (
    AuthIdentity,
    LocalPasswordCredential,
    SSOOAuthState,
    User,
)
from artifex.storage.postgres.identity import IdentityRepository, LocalLoginRecord
from artifex.storage.postgres.sso import SSOStateRepository
from artifex.core.settings import Settings


def test_auth_method_policy_preserves_configured_order() -> None:
    policy = AuthMethodPolicy(
        (AuthMethod.WECHAT, AuthMethod.PASSWORD, AuthMethod.FEISHU)
    )

    assert policy.is_enabled(AuthMethod.WECHAT)
    assert not policy.is_enabled(AuthMethod.DINGTALK)
    assert policy.get_enabled_methods() == [
        AuthMethod.WECHAT,
        AuthMethod.PASSWORD,
        AuthMethod.FEISHU,
    ]
    assert [item.display_name for item in policy.get_enabled_method_info()] == [
        "微信登录",
        "密码登录",
        "飞书登录",
    ]
    with pytest.raises(AuthMethodDisabledError) as error:
        policy.require_enabled(AuthMethod.DINGTALK)
    assert error.value.code == "AUTH_METHOD_DISABLED"


def test_feishu_provider_uses_current_oauth_endpoints_and_normalizes_open_id() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/oauth/token"):
            body = json.loads(request.content)
            assert body == {
                "grant_type": "authorization_code",
                "client_id": "cli_test",
                "client_secret": "feishu-secret",
                "code": "feishu-code",
                "redirect_uri": "https://api.example.com/feishu/callback",
            }
            return httpx2.Response(
                200,
                json={"code": 0, "access_token": "feishu-token"},
                request=request,
            )
        assert request.headers["authorization"] == "Bearer feishu-token"
        return httpx2.Response(
            200,
            json={
                "code": 0,
                "msg": "success",
                "data": {
                    "open_id": "ou_app_scoped",
                    "union_id": "on_union",
                    "tenant_key": "tenant_1",
                    "email": "same@example.com",
                    "name": "飞书用户",
                    "avatar_url": "https://images.example.com/avatar.png",
                },
            },
            request=request,
        )

    async def run() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler)
        ) as client:
            provider = FeishuSSOProvider(
                client,
                app_id="cli_test",
                app_secret="feishu-secret",
                redirect_uri="https://api.example.com/feishu/callback",
            )
            authorization = urlsplit(
                provider.build_authorization_url(state="state-value")
            )
            assert authorization.netloc == "accounts.feishu.cn"
            assert parse_qs(authorization.query)["state"] == ["state-value"]
            token = await provider.exchange_code("feishu-code")
            identity = provider.normalize_identity(
                token,
                await provider.fetch_user_info(token),
            )
            assert identity.provider is AuthMethod.FEISHU
            assert identity.provider_app_id == "cli_test"
            assert identity.provider_user_id == "ou_app_scoped"
            assert identity.provider_union_id == "on_union"
            assert identity.tenant_id == "tenant_1"
            assert identity.email_verified is False

    asyncio.run(run())


def test_dingtalk_provider_uses_open_id_and_corp_scope() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/userAccessToken"):
            body = json.loads(request.content)
            assert body["clientId"] == "ding-key"
            assert body["grantType"] == "authorization_code"
            return httpx2.Response(
                200,
                json={"accessToken": "ding-token", "corpId": "corp_1"},
                request=request,
            )
        assert request.headers["x-acs-dingtalk-access-token"] == "ding-token"
        return httpx2.Response(
            200,
            json={
                "openId": "ding_open_id",
                "unionId": "ding_union_id",
                "nick": "钉钉用户",
                "avatarUrl": "https://images.example.com/ding.png",
            },
            request=request,
        )

    async def run() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler)
        ) as client:
            provider = DingTalkSSOProvider(
                client,
                app_key="ding-key",
                app_secret="ding-secret",
                redirect_uri="https://api.example.com/dingtalk/callback",
            )
            query = parse_qs(
                urlsplit(provider.build_authorization_url(state="ding-state")).query
            )
            assert query["scope"] == ["openid corpid"]
            token = await provider.exchange_code("ding-code")
            identity = provider.normalize_identity(
                token,
                await provider.fetch_user_info(token),
            )
            assert identity.provider_user_id == "ding_open_id"
            assert identity.provider_union_id == "ding_union_id"
            assert identity.tenant_id == "corp_1"

    asyncio.run(run())


def test_wechat_provider_is_website_qr_login_and_keeps_app_scope() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/oauth2/access_token"):
            assert request.url.params["appid"] == "wx-app"
            assert request.url.params["secret"] == "wechat-secret"
            return httpx2.Response(
                200,
                json={
                    "access_token": "wechat-token",
                    "openid": "wx_open_id",
                    "unionid": "wx_union_id",
                },
                request=request,
            )
        assert request.url.params["openid"] == "wx_open_id"
        return httpx2.Response(
            200,
            json={
                "openid": "wx_open_id",
                "unionid": "wx_union_id",
                "nickname": "微信用户",
                "headimgurl": "https://images.example.com/wechat.png",
            },
            request=request,
        )

    async def run() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler)
        ) as client:
            provider = WeChatSSOProvider(
                client,
                app_id="wx-app",
                app_secret="wechat-secret",
                redirect_uri="https://api.example.com/wechat/callback",
            )
            authorization_url = provider.build_authorization_url(state="wx-state")
            assert authorization_url.startswith(
                "https://open.weixin.qq.com/connect/qrconnect?"
            )
            assert authorization_url.endswith("#wechat_redirect")
            query = parse_qs(urlsplit(authorization_url).query)
            assert query["scope"] == ["snsapi_login"]
            token = await provider.exchange_code("wechat-code")
            identity = provider.normalize_identity(
                token,
                await provider.fetch_user_info(token),
            )
            assert identity.provider is AuthMethod.WECHAT
            assert identity.provider_app_id == "wx-app"
            assert identity.provider_user_id == "wx_open_id"
            assert identity.provider_union_id == "wx_union_id"
            assert identity.email is None

    asyncio.run(run())


def test_provider_failures_do_not_expose_remote_payloads() -> None:
    def token_failure(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            400,
            json={"client_secret": "must-not-leak", "error": "invalid_code"},
            request=request,
        )

    async def run_token_failure() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(token_failure)
        ) as client:
            provider = WeChatSSOProvider(
                client,
                app_id="wx-app",
                app_secret="wechat-secret",
                redirect_uri="https://api.example.com/wechat/callback",
            )
            with pytest.raises(SSOTokenExchangeError) as error:
                await provider.exchange_code("secret-code")
            assert "must-not-leak" not in str(error.value)
            assert "secret-code" not in str(error.value)

    asyncio.run(run_token_failure())

    def bad_user_info(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"nickname": "missing id"}, request=request)

    async def run_user_info_failure() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(bad_user_info)
        ) as client:
            provider = DingTalkSSOProvider(
                client,
                app_key="ding-key",
                app_secret="ding-secret",
                redirect_uri="https://api.example.com/dingtalk/callback",
            )
            with pytest.raises(SSOUserInfoError):
                await provider.fetch_user_info(
                    type("Token", (), {"access_token": "token"})()
                )

    asyncio.run(run_user_info_failure())


@pytest.mark.parametrize(
    "provider",
    [AuthMethod.FEISHU, AuthMethod.DINGTALK, AuthMethod.WECHAT],
)
def test_first_sso_login_creates_local_user_without_email_merging(
    provider: AuthMethod,
) -> None:
    normalized = _normalized(provider, email="same-as-existing@example.com")
    repository = _identity_repository()
    repository.get_external_identity.return_value = None
    persistence_order: list[str] = []

    def record_add(instance: object) -> None:
        persistence_order.append(f"add:{type(instance).__name__}")

    async def record_flush() -> None:
        persistence_order.append("flush")

    repository.add.side_effect = record_add
    repository.flush.side_effect = record_flush
    adapter = _StubProvider(normalized)
    service = _sso_service(
        repository,
        adapter,
        state=SSOStateContext(provider, "login", None, None),
    )

    result = asyncio.run(
        service.complete_callback(
            provider=provider,
            raw_state="state",
            authorization_code="code",
            authorization_error=None,
        )
    )

    assert result.account_created is True
    assert result.identity_created is True
    created_user = repository.add.call_args_list[0].args[0]
    created_identity = repository.add.call_args_list[1].args[0]
    assert isinstance(created_user, User)
    assert created_user.created_via == provider.value
    assert created_user.email.endswith("@users.invalid")
    assert created_user.email != normalized.email
    assert isinstance(created_identity, AuthIdentity)
    assert created_identity.provider_app_id == f"{provider.value}-app"
    assert created_identity.provider_user_id == f"{provider.value}-user"
    assert persistence_order == ["add:User", "flush", "add:AuthIdentity", "flush"]
    repository.rollback.assert_not_awaited()
    repository.get_user_by_email.assert_not_called()


def test_bound_sso_identity_logs_back_into_original_account() -> None:
    normalized = _normalized(AuthMethod.FEISHU)
    repository = _identity_repository()
    identity = _external_identity("usr_original", normalized)
    repository.get_external_identity.return_value = identity
    user = _user("usr_original")
    repository.get_user.return_value = user
    adapter = _StubProvider(normalized)
    service = _sso_service(
        repository,
        adapter,
        state=SSOStateContext(AuthMethod.FEISHU, "login", None, None),
    )

    result = asyncio.run(
        service.complete_callback(
            provider=AuthMethod.FEISHU,
            raw_state="state",
            authorization_code="code",
            authorization_error=None,
        )
    )

    assert result.user_id == "usr_original"
    assert result.account_created is False
    repository.add.assert_not_called()


@pytest.mark.parametrize(
    "provider",
    [AuthMethod.FEISHU, AuthMethod.DINGTALK, AuthMethod.WECHAT],
)
def test_authenticated_user_can_bind_each_supported_provider(
    provider: AuthMethod,
) -> None:
    normalized = _normalized(provider)
    repository = _identity_repository()
    repository.get_user.return_value = _user("usr_1")
    repository.get_external_identity.return_value = None
    repository.get_external_identity_for_user_provider.return_value = None
    service = _sso_service(
        repository,
        _StubProvider(normalized),
        state=SSOStateContext(provider, "bind", "usr_1", None),
    )

    result = asyncio.run(
        service.complete_callback(
            provider=provider,
            raw_state="state",
            authorization_code="code",
            authorization_error=None,
        )
    )

    assert result.operation == "bind"
    assert result.user_id == "usr_1"
    assert result.identity_created is True
    bound = repository.add.call_args.args[0]
    assert isinstance(bound, AuthIdentity)
    assert bound.provider == provider.value
    assert bound.user_id == "usr_1"


def test_binding_is_idempotent_but_cannot_take_another_users_identity() -> None:
    normalized = _normalized(AuthMethod.WECHAT)
    adapter = _StubProvider(normalized)
    repository = _identity_repository()
    repository.get_user.return_value = _user("usr_1")
    repository.get_external_identity.return_value = _external_identity(
        "usr_1", normalized
    )
    service = _sso_service(
        repository,
        adapter,
        state=SSOStateContext(AuthMethod.WECHAT, "bind", "usr_1", None),
    )

    result = asyncio.run(
        service.complete_callback(
            provider=AuthMethod.WECHAT,
            raw_state="state",
            authorization_code="code",
            authorization_error=None,
        )
    )

    assert result.identity_created is False
    repository.add.assert_not_called()

    repository.get_external_identity.return_value = _external_identity(
        "usr_other", normalized
    )
    with pytest.raises(SSOIdentityAlreadyBoundError):
        asyncio.run(
            service.complete_callback(
                provider=AuthMethod.WECHAT,
                raw_state="another-state",
                authorization_code="another-code",
                authorization_error=None,
            )
        )


def test_user_cannot_bind_second_identity_for_same_provider() -> None:
    normalized = _normalized(AuthMethod.DINGTALK)
    repository = _identity_repository()
    repository.get_user.return_value = _user("usr_1")
    repository.get_external_identity.return_value = None
    repository.get_external_identity_for_user_provider.return_value = (
        _external_identity("usr_1", normalized, provider_user_id="other-user")
    )
    service = _sso_service(
        repository,
        _StubProvider(normalized),
        state=SSOStateContext(AuthMethod.DINGTALK, "bind", "usr_1", None),
    )

    with pytest.raises(SSOProviderAlreadyBoundError):
        asyncio.run(
            service.complete_callback(
                provider=AuthMethod.DINGTALK,
                raw_state="state",
                authorization_code="code",
                authorization_error=None,
            )
        )


@pytest.mark.parametrize("operation", ["login", "bind", "unbind"])
def test_sso_mutations_use_consistent_advisory_lock_order(operation: str) -> None:
    normalized = _normalized(AuthMethod.FEISHU)
    target = _external_identity("usr_1", normalized)
    repository = _identity_repository()
    repository.get_user.return_value = _user("usr_1")
    lock_order: list[str] = []

    async def lock_external(**_kwargs: str) -> None:
        lock_order.append("external")

    async def lock_user_provider(**_kwargs: str) -> None:
        lock_order.append("user_provider")

    repository.lock_external_identity.side_effect = lock_external
    repository.lock_user_provider.side_effect = lock_user_provider
    state_operation = "bind" if operation == "bind" else "login"
    state_user_id = "usr_1" if operation == "bind" else None
    enabled = (AuthMethod.FEISHU,)

    if operation == "login":
        repository.get_external_identity.return_value = target
    elif operation == "bind":
        repository.get_external_identity.return_value = None
        repository.get_external_identity_for_user_provider.return_value = None
    else:
        repository.get_external_identity_for_user_provider.return_value = target
        local_identity = AuthIdentity(
            identity_id="idn_local",
            user_id="usr_1",
            provider="local",
            subject="user@example.com",
        )
        repository.get_local_login_by_user_id.return_value = LocalLoginRecord(
            repository.get_user.return_value,
            local_identity,
            LocalPasswordCredential(
                identity_id=local_identity.identity_id,
                password_hash=PasswordHasher().hash("a-secure-password"),
            ),
        )
        enabled = (AuthMethod.FEISHU, AuthMethod.PASSWORD)

    service = _sso_service(
        repository,
        _StubProvider(normalized),
        state=SSOStateContext(
            AuthMethod.FEISHU,
            state_operation,
            state_user_id,
            None,
        ),
        enabled=enabled,
    )

    if operation == "unbind":
        asyncio.run(service.unbind(user_id="usr_1", provider=AuthMethod.FEISHU))
    else:
        asyncio.run(
            service.complete_callback(
                provider=AuthMethod.FEISHU,
                raw_state="state",
                authorization_code="code",
                authorization_error=None,
            )
        )

    assert lock_order == ["external", "user_provider"]


def test_unbind_uses_enabled_and_actually_usable_password() -> None:
    normalized = _normalized(AuthMethod.WECHAT)
    target = _external_identity("usr_1", normalized)
    repository = _identity_repository()
    user = _user("usr_1")
    repository.get_user.return_value = user
    repository.get_external_identity_for_user_provider.return_value = target
    local_identity = AuthIdentity(
        identity_id="idn_local",
        user_id=user.user_id,
        provider="local",
        subject=user.email,
    )
    credential = LocalPasswordCredential(
        identity_id=local_identity.identity_id,
        password_hash=PasswordHasher().hash("a-secure-password"),
    )
    repository.get_local_login_by_user_id.return_value = LocalLoginRecord(
        user,
        local_identity,
        credential,
    )
    service = _sso_service(
        repository,
        _StubProvider(normalized),
        state=SSOStateContext(AuthMethod.WECHAT, "login", None, None),
        enabled=(AuthMethod.PASSWORD,),
    )

    result = asyncio.run(service.unbind(user_id="usr_1", provider=AuthMethod.WECHAT))

    assert result.removed is True
    repository.delete.assert_awaited_once_with(target)


def test_user_cannot_unbind_another_users_identity() -> None:
    normalized = _normalized(AuthMethod.FEISHU)
    repository = _identity_repository()
    repository.get_user.return_value = _user("usr_current")
    repository.get_external_identity_for_user_provider.return_value = (
        _external_identity("usr_other", normalized)
    )
    service = _sso_service(
        repository,
        _StubProvider(normalized),
        state=SSOStateContext(AuthMethod.FEISHU, "login", None, None),
        enabled=(AuthMethod.PASSWORD,),
    )

    result = asyncio.run(
        service.unbind(user_id="usr_current", provider=AuthMethod.FEISHU)
    )

    assert result.removed is False
    repository.delete.assert_not_awaited()


def test_disabled_or_malformed_methods_do_not_count_when_unbinding_last_method() -> (
    None
):
    normalized = _normalized(AuthMethod.WECHAT)
    target = _external_identity("usr_1", normalized)
    repository = _identity_repository()
    user = _user("usr_1")
    repository.get_user.return_value = user
    repository.get_external_identity_for_user_provider.return_value = target
    local_identity = AuthIdentity(
        identity_id="idn_local",
        user_id=user.user_id,
        provider="local",
        subject=user.email,
    )
    repository.get_local_login_by_user_id.return_value = LocalLoginRecord(
        user,
        local_identity,
        LocalPasswordCredential(
            identity_id=local_identity.identity_id,
            password_hash=PasswordHasher().hash("valid-but-disabled-password"),
        ),
    )
    disabled_feishu = _external_identity(
        "usr_1",
        _normalized(AuthMethod.FEISHU),
    )
    repository.list_external_identities.return_value = (target, disabled_feishu)
    audit = MagicMock(spec=AuthAuditService)
    audit.record = AsyncMock()
    service = _sso_service(
        repository,
        _StubProvider(normalized),
        state=SSOStateContext(AuthMethod.WECHAT, "login", None, None),
        enabled=(AuthMethod.WECHAT,),
        audit_service=audit,
    )

    with pytest.raises(CannotRemoveLastLoginMethodError):
        asyncio.run(service.unbind(user_id="usr_1", provider=AuthMethod.WECHAT))
    repository.delete.assert_not_awaited()
    repository.get_local_login_by_user_id.assert_not_awaited()
    assert audit.record.await_args.kwargs["action"] == "auth.sso.unbind.rejected"
    assert (
        audit.record.await_args.kwargs["error_code"]
        == "CANNOT_REMOVE_LAST_LOGIN_METHOD"
    )


def test_disabled_provider_cannot_start_login_or_binding() -> None:
    normalized = _normalized(AuthMethod.FEISHU)
    repository = _identity_repository()
    state_service = MagicMock(spec=SSOStateService)
    audit = MagicMock(spec=AuthAuditService)
    audit.record = AsyncMock()
    service = _sso_service(
        repository,
        _StubProvider(normalized),
        state=SSOStateContext(AuthMethod.FEISHU, "login", None, None),
        enabled=(AuthMethod.PASSWORD,),
        state_service=state_service,
        audit_service=audit,
    )

    with pytest.raises(AuthMethodDisabledError):
        asyncio.run(
            service.start_authorization(
                provider=AuthMethod.FEISHU,
                operation="login",
                user_id=None,
            )
        )
    with pytest.raises(AuthMethodDisabledError):
        asyncio.run(
            service.start_authorization(
                provider=AuthMethod.FEISHU,
                operation="bind",
                user_id="usr_1",
            )
        )
    with pytest.raises(AuthMethodDisabledError):
        asyncio.run(
            service.complete_callback(
                provider=AuthMethod.FEISHU,
                raw_state="state",
                authorization_code="code",
                authorization_error=None,
            )
        )
    state_service.create.assert_not_called()
    state_service.consume.assert_not_awaited()
    assert audit.record.await_count == 3
    assert all(
        call.kwargs["error_code"] == "AUTH_METHOD_DISABLED"
        for call in audit.record.await_args_list
    )


def test_provider_denial_consumes_state_and_returns_standard_error() -> None:
    normalized = _normalized(AuthMethod.FEISHU)
    adapter = _StubProvider(normalized)
    service = _sso_service(
        _identity_repository(),
        adapter,
        state=SSOStateContext(AuthMethod.FEISHU, "login", None, None),
    )
    adapter.exchange_code = AsyncMock()  # type: ignore[method-assign]

    with pytest.raises(SSOAuthorizationFailedError) as error:
        asyncio.run(
            service.complete_callback(
                provider=AuthMethod.FEISHU,
                raw_state="state",
                authorization_code=None,
                authorization_error="access_denied",
            )
        )

    assert error.value.code == "SSO_AUTHORIZATION_FAILED"
    adapter.exchange_code.assert_not_awaited()  # type: ignore[attr-defined]


def test_disabled_password_login_fails_before_account_lookup() -> None:
    repository = _identity_repository()
    repository.get_local_login = AsyncMock()
    service = AuthService(
        repository,
        PasswordHasher(),
        Settings.model_construct(auth_enabled_methods="wechat"),
        AuthMethodPolicy((AuthMethod.WECHAT,)),
    )

    with pytest.raises(AuthMethodDisabledError) as error:
        asyncio.run(service.login("user@example.com", "password"))

    assert error.value.code == "AUTH_METHOD_DISABLED"
    repository.get_local_login.assert_not_awaited()


def test_sso_placeholder_email_is_not_exposed_as_a_real_email() -> None:
    repository = _identity_repository()
    service = AuthService(
        repository,
        PasswordHasher(),
        Settings.model_construct(
            auth_session_ttl_seconds=3600,
            auth_bootstrap_session_ttl_seconds=900,
        ),
        AuthMethodPolicy((AuthMethod.WECHAT,)),
    )

    issued = service.issue_session_for_user(_user("usr_sso"))

    assert issued.email is None


def test_disabled_provider_binding_remains_queryable_but_not_usable() -> None:
    normalized = _normalized(AuthMethod.WECHAT)
    identity = _external_identity("usr_1", normalized)
    repository = _identity_repository()
    repository.list_external_identities.return_value = (identity,)
    service = _sso_service(
        repository,
        _StubProvider(normalized),
        state=SSOStateContext(AuthMethod.WECHAT, "login", None, None),
        enabled=(AuthMethod.PASSWORD,),
    )

    rows = asyncio.run(service.list_identities("usr_1"))

    wechat = next(row for row in rows if row.provider is AuthMethod.WECHAT)
    assert wechat.enabled is False
    assert wechat.bound is True
    assert wechat.masked_identity_name == "w***"


def test_database_binding_conflict_is_translated_to_business_error() -> None:
    normalized = _normalized(AuthMethod.FEISHU)
    repository = _identity_repository()
    repository.get_user.return_value = _user("usr_1")
    repository.get_external_identity.return_value = None
    repository.get_external_identity_for_user_provider.return_value = None
    repository.flush.side_effect = IntegrityError(
        "INSERT",
        {},
        RuntimeError("unique constraint"),
    )
    audit = MagicMock(spec=AuthAuditService)
    audit.record = AsyncMock()
    service = _sso_service(
        repository,
        _StubProvider(normalized),
        state=SSOStateContext(AuthMethod.FEISHU, "bind", "usr_1", None),
        audit_service=audit,
    )

    with pytest.raises(SSOIdentityConflictError) as error:
        asyncio.run(
            service.complete_callback(
                provider=AuthMethod.FEISHU,
                raw_state="state",
                authorization_code="code",
                authorization_error=None,
            )
        )

    assert error.value.code == "SSO_IDENTITY_CONFLICT"
    repository.rollback.assert_awaited_once_with()
    assert audit.record.await_args.kwargs["action"] == "auth.sso.bind.failure"
    assert audit.record.await_args.kwargs["error_code"] == "SSO_IDENTITY_CONFLICT"


def test_first_sso_login_rolls_back_failed_identity_flush() -> None:
    normalized = _normalized(AuthMethod.FEISHU)
    repository = _identity_repository()
    repository.get_external_identity.return_value = None
    repository.flush.side_effect = [
        None,
        IntegrityError("INSERT", {}, RuntimeError("identity constraint")),
    ]
    service = _sso_service(
        repository,
        _StubProvider(normalized),
        state=SSOStateContext(AuthMethod.FEISHU, "login", None, None),
    )

    with pytest.raises(SSOIdentityConflictError):
        asyncio.run(
            service.complete_callback(
                provider=AuthMethod.FEISHU,
                raw_state="state",
                authorization_code="code",
                authorization_error=None,
            )
        )

    assert repository.add.call_count == 2
    assert isinstance(repository.add.call_args_list[0].args[0], User)
    assert isinstance(repository.add.call_args_list[1].args[0], AuthIdentity)
    repository.rollback.assert_awaited_once_with()


def test_concurrent_binding_of_one_identity_has_exactly_one_winner() -> None:
    async def run() -> tuple[object, object]:
        normalized = _normalized(AuthMethod.WECHAT)
        store = _ConcurrentIdentityStore()
        first = _concurrent_binding_service(store, normalized, "usr_1")
        second = _concurrent_binding_service(store, normalized, "usr_2")
        results = await asyncio.gather(
            first.complete_callback(
                provider=AuthMethod.WECHAT,
                raw_state="state-1",
                authorization_code="code-1",
                authorization_error=None,
            ),
            second.complete_callback(
                provider=AuthMethod.WECHAT,
                raw_state="state-2",
                authorization_code="code-2",
                authorization_error=None,
            ),
            return_exceptions=True,
        )
        return results[0], results[1]

    results = asyncio.run(run())

    assert sum(isinstance(item, SSOCallbackResult) for item in results) == 1
    assert sum(isinstance(item, SSOIdentityConflictError) for item in results) == 1


def test_sso_callback_redirect_sets_session_and_readable_csrf_cookie() -> None:
    service = MagicMock(spec=SSOService)
    issued = _issued_session()
    service.complete_callback = AsyncMock(
        return_value=SSOCallbackResult(
            provider=AuthMethod.WECHAT,
            operation="login",
            user_id="usr_1",
            identity_id="idn_1",
            issued_session=issued,
            account_created=True,
            identity_created=True,
            redirect_target="https://app.example.com/login?from=sso",
        )
    )

    result = asyncio.run(
        complete_sso_callback(
            "wechat",
            _request(),
            Response(),
            service,
            _callback_settings(),
            state="state",
            code="authorization-code",
            auth_code=None,
            error=None,
        )
    )

    assert isinstance(result, Response)
    assert result.status_code == 303
    assert result.headers["location"] == (
        "https://app.example.com/login?from=sso&sso_result=success&"
        "operation=login&provider=wechat"
    )
    cookies = result.headers.getlist("set-cookie")
    assert any(
        "artifex_session=session-token" in cookie and "HttpOnly" in cookie
        for cookie in cookies
    )
    assert any(
        "artifex_csrf=csrf-token" in cookie and "HttpOnly" not in cookie
        for cookie in cookies
    )
    assert any(
        "artifex_sso_wechat_state=" in cookie and "Max-Age=0" in cookie
        for cookie in cookies
    )
    assert "authorization-code" not in result.headers["location"]


def test_sso_authorize_binds_state_to_an_httponly_browser_cookie() -> None:
    service = MagicMock(spec=SSOService)
    service.start_authorization = AsyncMock(
        return_value=SSOAuthorization(
            provider=AuthMethod.WECHAT,
            operation="login",
            authorization_url="https://login.example.com?state=browser-state",
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
            browser_state="browser-state",
        )
    )
    response = Response()

    body = asyncio.run(
        authorize_sso_login(
            "wechat",
            _request(),
            response,
            service,
            _callback_settings(),
        )
    )

    cookie = response.headers["set-cookie"]
    assert "artifex_sso_wechat_state=browser-state" in cookie
    assert "HttpOnly" in cookie
    assert "Path=/api/v1/auth/sso/wechat/callback" in cookie
    assert set(body["data"]) == {
        "provider",
        "operation",
        "authorization_url",
        "expires_at",
    }


def test_sso_callback_error_redirect_contains_only_business_code() -> None:
    service = MagicMock(spec=SSOService)
    service.complete_callback = AsyncMock(side_effect=InvalidSSOStateError("bad state"))
    settings = _callback_settings().model_copy(
        update={"sso_error_redirect_uri": "https://app.example.com/auth/error"}
    )

    result = asyncio.run(
        complete_sso_callback(
            "feishu",
            _request(state="secret-state"),
            Response(),
            service,
            settings,
            state="secret-state",
            code="secret-code",
            auth_code=None,
            error=None,
        )
    )

    assert isinstance(result, Response)
    assert result.status_code == 303
    assert result.headers["location"].endswith(
        "?sso_result=error&error=INVALID_SSO_STATE"
    )
    assert "secret-state" not in result.headers["location"]
    assert "secret-code" not in result.headers["location"]


def test_sso_callback_without_error_redirect_preserves_business_code() -> None:
    service = MagicMock(spec=SSOService)
    service.complete_callback = AsyncMock(side_effect=InvalidSSOStateError("bad state"))

    with pytest.raises(ApiException) as error:
        asyncio.run(
            complete_sso_callback(
                "feishu",
                _request(),
                Response(),
                service,
                _callback_settings(),
                state="state",
                code="code",
                auth_code=None,
                error=None,
            )
        )

    assert error.value.code == "INVALID_SSO_STATE"
    assert error.value.status_code == 400


def test_sso_callback_rejects_state_from_another_browser_before_consuming_it() -> None:
    service = MagicMock(spec=SSOService)
    service.complete_callback = AsyncMock()

    with pytest.raises(ApiException) as error:
        asyncio.run(
            complete_sso_callback(
                "wechat",
                _request(state="different-browser-state"),
                Response(),
                service,
                _callback_settings(),
                state="callback-state",
                code="code",
                auth_code=None,
                error=None,
            )
        )

    assert error.value.code == "INVALID_SSO_STATE"
    service.complete_callback.assert_not_awaited()


def test_sso_account_creation_and_login_are_audited_without_tokens() -> None:
    normalized = _normalized(AuthMethod.DINGTALK)
    repository = _identity_repository()
    repository.get_external_identity.return_value = None
    audit = MagicMock(spec=AuthAuditService)
    audit.record = AsyncMock()
    service = _sso_service(
        repository,
        _StubProvider(normalized),
        state=SSOStateContext(AuthMethod.DINGTALK, "login", None, None),
        audit_service=audit,
    )

    asyncio.run(
        service.complete_callback(
            provider=AuthMethod.DINGTALK,
            raw_state="state",
            authorization_code="code",
            authorization_error=None,
        )
    )

    actions = [call.kwargs["action"] for call in audit.record.await_args_list]
    assert actions == ["auth.sso.account_created", "auth.sso.login.success"]
    assert all("token" not in call.kwargs for call in audit.record.await_args_list)


def test_password_login_success_and_failure_are_audited_without_passwords() -> None:
    repository = _identity_repository()
    repository.get_local_login = AsyncMock()
    hasher = PasswordHasher()
    user = _user("usr_local")
    identity = AuthIdentity(
        identity_id="idn_local",
        user_id=user.user_id,
        provider="local",
        subject=user.email,
    )
    credential = LocalPasswordCredential(
        identity_id=identity.identity_id,
        password_hash=hasher.hash("correct-password"),
    )
    repository.get_local_login.return_value = LocalLoginRecord(
        user,
        identity,
        credential,
    )
    audit = MagicMock(spec=AuthAuditService)
    audit.record = AsyncMock()
    service = AuthService(
        repository,
        hasher,
        Settings.model_construct(
            auth_session_ttl_seconds=3600,
            auth_bootstrap_session_ttl_seconds=900,
        ),
        AuthMethodPolicy((AuthMethod.PASSWORD,)),
        audit,
    )

    asyncio.run(service.login(user.email, "correct-password"))
    assert audit.record.await_args.kwargs["action"] == "auth.password.login.success"

    repository.get_local_login.return_value = None
    with pytest.raises(InvalidCredentialsError, match="邮箱或密码错误"):
        asyncio.run(service.login(user.email, "wrong-password"))
    assert audit.record.await_args.kwargs["action"] == "auth.password.login.failure"
    assert all("password" not in call.kwargs for call in audit.record.await_args_list)


@pytest.mark.parametrize(
    ("state_change", "error_type"),
    [
        (
            {"expires_at": datetime.now(UTC) - timedelta(seconds=1)},
            ExpiredSSOStateError,
        ),
        ({"consumed_at": datetime.now(UTC)}, SSOStateAlreadyUsedError),
        ({"provider": "dingtalk"}, InvalidSSOStateError),
        ({"operation": "bind", "user_id": None}, InvalidSSOStateError),
    ],
)
def test_sso_state_rejects_expired_used_mismatched_and_invalid_contexts(
    state_change: dict[str, object],
    error_type: type[Exception],
) -> None:
    state = SSOOAuthState(
        state_id="sso_state_1",
        state_hash=hash_secret("raw-state"),
        provider="feishu",
        operation="login",
        user_id=None,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    for name, value in state_change.items():
        setattr(state, name, value)
    repository = MagicMock(spec=SSOStateRepository)
    repository.get_by_hash = AsyncMock(return_value=state)
    repository.flush = AsyncMock()
    service = SSOStateService(
        _session_factory(),
        Settings.model_construct(sso_state_ttl_seconds=600),
        repository_factory=lambda _session: repository,
    )

    with pytest.raises(error_type):
        asyncio.run(
            service.consume(
                raw_state="raw-state",
                provider=AuthMethod.FEISHU,
                authorization_code="code",
            )
        )


def test_sso_state_is_one_time_and_stores_only_hashes() -> None:
    repository = MagicMock(spec=SSOStateRepository)
    repository.add = MagicMock()
    service = SSOStateService(
        _session_factory(),
        Settings.model_construct(sso_state_ttl_seconds=600),
        repository_factory=lambda _session: repository,
    )

    created = asyncio.run(
        service.create(
            provider=AuthMethod.WECHAT,
            operation="bind",
            user_id="usr_1",
            redirect_target="https://app.example.com/settings",
        )
    )

    stored = repository.add.call_args.args[0]
    assert stored.state_hash == hash_secret(created.raw_state)
    assert created.raw_state not in vars(stored).values()
    assert stored.user_id == "usr_1"
    assert stored.operation == "bind"


def test_missing_state_and_replayed_authorization_code_are_rejected() -> None:
    missing_repository = MagicMock(spec=SSOStateRepository)
    missing_repository.get_by_hash = AsyncMock(return_value=None)
    missing_service = SSOStateService(
        _session_factory(),
        Settings.model_construct(sso_state_ttl_seconds=600),
        repository_factory=lambda _session: missing_repository,
    )
    with pytest.raises(InvalidSSOStateError):
        asyncio.run(
            missing_service.consume(
                raw_state="missing",
                provider=AuthMethod.WECHAT,
                authorization_code="code",
            )
        )

    state = SSOOAuthState(
        state_id="sso_state_2",
        state_hash=hash_secret("raw-state"),
        provider="wechat",
        operation="login",
        user_id=None,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    replay_repository = MagicMock(spec=SSOStateRepository)
    replay_repository.get_by_hash = AsyncMock(return_value=state)
    replay_repository.flush = AsyncMock(
        side_effect=IntegrityError(
            "UPDATE",
            {},
            RuntimeError("authorization code unique constraint"),
        )
    )
    replay_service = SSOStateService(
        _session_factory(),
        Settings.model_construct(sso_state_ttl_seconds=600),
        repository_factory=lambda _session: replay_repository,
    )
    with pytest.raises(SSOStateAlreadyUsedError):
        asyncio.run(
            replay_service.consume(
                raw_state="raw-state",
                provider=AuthMethod.WECHAT,
                authorization_code="replayed-code",
            )
        )


@dataclass
class _StubProvider:
    identity: NormalizedExternalIdentity

    @property
    def provider(self) -> AuthMethod:
        return self.identity.provider

    @property
    def provider_app_id(self) -> str:
        return self.identity.provider_app_id

    def build_authorization_url(self, *, state: str) -> str:
        return f"https://login.example.com?state={state}"

    async def exchange_code(self, code: str) -> OAuthToken:
        return OAuthToken(access_token="short-lived-token")

    async def fetch_user_info(self, token: OAuthToken) -> ProviderUserInfo:
        return ProviderUserInfo({"provider_user_id": self.identity.provider_user_id})

    def normalize_identity(
        self,
        token: OAuthToken,
        user_info: ProviderUserInfo,
    ) -> NormalizedExternalIdentity:
        return self.identity


def _normalized(
    provider: AuthMethod,
    *,
    email: str | None = None,
) -> NormalizedExternalIdentity:
    return NormalizedExternalIdentity(
        provider=provider,
        provider_app_id=f"{provider.value}-app",
        provider_user_id=f"{provider.value}-user",
        provider_union_id=f"{provider.value}-union",
        tenant_id=f"{provider.value}-tenant",
        email=email,
        display_name=f"{provider.value} user",
    )


def _external_identity(
    user_id: str,
    normalized: NormalizedExternalIdentity,
    *,
    provider_user_id: str | None = None,
) -> AuthIdentity:
    return AuthIdentity(
        identity_id=f"idn_{user_id}_{provider_user_id or 'default'}",
        user_id=user_id,
        provider=normalized.provider.value,
        subject=provider_user_id or normalized.provider_user_id,
        provider_app_id=normalized.provider_app_id,
        provider_user_id=provider_user_id or normalized.provider_user_id,
        display_name=normalized.display_name,
        created_at=datetime.now(UTC),
    )


def _user(user_id: str) -> User:
    return User(
        user_id=user_id,
        email=f"{user_id}@users.invalid",
        email_normalized=f"{user_id}@users.invalid",
        display_name=user_id,
        status="active",
    )


def _identity_repository() -> MagicMock:
    repository = MagicMock(spec=IdentityRepository)
    for method in (
        "lock_external_identity",
        "lock_user_provider",
        "get_external_identity",
        "get_external_identity_for_user_provider",
        "get_user",
        "get_local_login_by_user_id",
        "list_external_identities",
        "flush",
        "rollback",
        "delete",
    ):
        setattr(repository, method, AsyncMock())
    repository.list_external_identities.return_value = ()
    return repository


def _sso_service(
    repository: MagicMock,
    adapter: _StubProvider,
    *,
    state: SSOStateContext,
    enabled: tuple[AuthMethod, ...] | None = None,
    state_service: MagicMock | None = None,
    audit_service: MagicMock | None = None,
) -> SSOService:
    state_service = state_service or MagicMock(spec=SSOStateService)
    state_service.consume = AsyncMock(return_value=state)
    auth_service = MagicMock(spec=AuthService)
    auth_service.issue_session_for_user.return_value = IssuedSession(
        session_token="session-token",
        csrf_token="csrf-token",
        session_id="ses_1",
        user_id="usr_1",
        email=None,
        display_name="SSO User",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        bootstrap_restricted=False,
    )
    return SSOService(
        repository,
        state_service,
        SSOProviderRegistry((adapter,)),
        AuthMethodPolicy(enabled or (adapter.provider,)),
        auth_service,
        PasswordHasher(),
        Settings.model_construct(
            auth_session_ttl_seconds=3600,
            auth_bootstrap_session_ttl_seconds=900,
            sso_login_success_redirect_uri=None,
            sso_bind_success_redirect_uri=None,
        ),
        audit_service,
    )


@dataclass
class _ConcurrentIdentityStore:
    checked: int = 0
    identity: AuthIdentity | None = None

    def __post_init__(self) -> None:
        self.checked_event = asyncio.Event()
        self.flush_lock = asyncio.Lock()


class _ConcurrentBindingRepository:
    def __init__(self, store: _ConcurrentIdentityStore, user_id: str) -> None:
        self._store = store
        self._user = _user(user_id)
        self._pending: AuthIdentity | None = None

    async def get_user(self, user_id: str, *, for_update: bool = False) -> User:
        return self._user

    async def lock_external_identity(self, **_kwargs: str) -> None:
        return None

    async def lock_user_provider(self, **_kwargs: str) -> None:
        return None

    async def get_external_identity(self, **_kwargs: object) -> AuthIdentity | None:
        self._store.checked += 1
        if self._store.checked == 2:
            self._store.checked_event.set()
        await self._store.checked_event.wait()
        return None

    async def get_external_identity_for_user_provider(
        self,
        **_kwargs: object,
    ) -> None:
        return None

    def add(self, identity: AuthIdentity) -> None:
        self._pending = identity

    async def flush(self) -> None:
        async with self._store.flush_lock:
            if self._store.identity is not None:
                raise IntegrityError(
                    "INSERT",
                    {},
                    RuntimeError("unique constraint"),
                )
            self._store.identity = self._pending

    async def rollback(self) -> None:
        self._pending = None


def _concurrent_binding_service(
    store: _ConcurrentIdentityStore,
    normalized: NormalizedExternalIdentity,
    user_id: str,
) -> SSOService:
    state_service = MagicMock(spec=SSOStateService)
    state_service.consume = AsyncMock(
        return_value=SSOStateContext(
            normalized.provider,
            "bind",
            user_id,
            None,
        )
    )
    return SSOService(
        _ConcurrentBindingRepository(store, user_id),  # type: ignore[arg-type]
        state_service,
        SSOProviderRegistry((_StubProvider(normalized),)),
        AuthMethodPolicy((normalized.provider,)),
        MagicMock(spec=AuthService),
        PasswordHasher(),
        Settings.model_construct(
            sso_login_success_redirect_uri=None,
            sso_bind_success_redirect_uri=None,
        ),
    )


def _issued_session() -> IssuedSession:
    return IssuedSession(
        session_token="session-token",
        csrf_token="csrf-token",
        session_id="ses_1",
        user_id="usr_1",
        email=None,
        display_name="SSO User",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        bootstrap_restricted=False,
    )


def _callback_settings() -> Settings:
    return Settings.model_construct(
        auth_session_cookie_name="artifex_session",
        auth_csrf_cookie_name="artifex_csrf",
        auth_cookie_secure=False,
        sso_error_redirect_uri=None,
    )


def _request(*, state: str = "state") -> Request:
    state_cookies = "; ".join(
        f"artifex_sso_{provider.value}_state={state}"
        for provider in (
            AuthMethod.FEISHU,
            AuthMethod.DINGTALK,
            AuthMethod.WECHAT,
        )
    )
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/auth/sso/wechat/callback",
            "root_path": "",
            "scheme": "https",
            "query_string": b"",
            "headers": [
                (b"user-agent", b"test-agent"),
                (b"cookie", state_cookies.encode("ascii")),
            ],
            "client": ("127.0.0.1", 12345),
            "server": ("api.example.com", 443),
            "http_version": "1.1",
        }
    )
    request.state.request_id = "req_test"
    return request


def _session_factory() -> MagicMock:
    session = MagicMock()
    transaction = MagicMock()
    transaction.__aenter__ = AsyncMock(return_value=None)
    transaction.__aexit__ = AsyncMock(return_value=None)
    session.begin.return_value = transaction
    session_context = MagicMock()
    session_context.__aenter__ = AsyncMock(return_value=session)
    session_context.__aexit__ = AsyncMock(return_value=None)
    return MagicMock(return_value=session_context)
