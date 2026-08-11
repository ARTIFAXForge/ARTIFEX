from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.auth_methods import (
    AUTH_METHOD_INFO,
    SSO_AUTH_METHODS,
    AuthMethod,
    AuthMethodDisabledError,
    AuthMethodPolicy,
)
from artifex.core.settings import Settings
from artifex.identity.auth import AuthService, IssuedSession
from artifex.identity.auth_audit import AuthAuditService, AuthRequestContext
from artifex.identity.security import (
    PasswordHasher,
    hash_secret,
    new_identifier,
    new_secret,
)
from artifex.identity.sso_errors import (
    CannotRemoveLastLoginMethodError,
    ExpiredSSOStateError,
    InvalidSSOStateError,
    SSOAuthorizationFailedError,
    SSOError,
    SSOIdentityAlreadyBoundError,
    SSOIdentityConflictError,
    SSOProviderAlreadyBoundError,
    SSOStateAlreadyUsedError,
    UnsupportedSSOProviderError,
)
from artifex.identity.sso_providers import (
    NormalizedExternalIdentity,
    SSOProviderRegistry,
)
from artifex.models.identity import AuthIdentity, SSOOAuthState, User
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.identity import IdentityRepository
from artifex.storage.postgres.sso import SSOStateRepository


SSOOperation = Literal["login", "bind"]
SSOStateRepositoryFactory = Callable[[AsyncSession], SSOStateRepository]


@dataclass(frozen=True, slots=True)
class SSOStateContext:
    provider: AuthMethod
    operation: SSOOperation
    user_id: str | None
    redirect_target: str | None


@dataclass(frozen=True, slots=True)
class CreatedSSOState:
    raw_state: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class SSOAuthorization:
    provider: AuthMethod
    operation: SSOOperation
    authorization_url: str
    expires_at: datetime
    browser_state: str


@dataclass(frozen=True, slots=True)
class SSOCallbackResult:
    provider: AuthMethod
    operation: SSOOperation
    user_id: str
    identity_id: str
    issued_session: IssuedSession | None
    account_created: bool
    identity_created: bool
    redirect_target: str | None


@dataclass(frozen=True, slots=True)
class SSOIdentityStatus:
    provider: AuthMethod
    display_name: str
    enabled: bool
    bound: bool
    masked_identity_name: str | None
    bound_at: datetime | None


@dataclass(frozen=True, slots=True)
class SSOUnbindResult:
    provider: AuthMethod
    removed: bool


class SSOStateService:
    """Persist state in short transactions before any third-party HTTP wait."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        settings: Settings,
        *,
        repository_factory: SSOStateRepositoryFactory = SSOStateRepository,
    ) -> None:
        self._session_factory = session_factory
        self._ttl = timedelta(seconds=settings.sso_state_ttl_seconds)
        self._repository_factory = repository_factory

    async def create(
        self,
        *,
        provider: AuthMethod,
        operation: SSOOperation,
        user_id: str | None,
        redirect_target: str | None,
    ) -> CreatedSSOState:
        if operation not in {"login", "bind"}:
            raise InvalidSSOStateError("SSO state 操作类型不合法")
        if (operation == "login" and user_id is not None) or (
            operation == "bind" and user_id is None
        ):
            raise InvalidSSOStateError("SSO state 操作上下文不合法")
        now = datetime.now(UTC)
        raw_state = new_secret(32)
        state = SSOOAuthState(
            state_id=new_identifier("sso_state"),
            state_hash=hash_secret(raw_state),
            provider=provider.value,
            operation=operation,
            user_id=user_id,
            redirect_target=redirect_target,
            expires_at=now + self._ttl,
        )
        async with self._session_factory() as session:
            async with session.begin():
                self._repository_factory(session).add(state)
        return CreatedSSOState(raw_state=raw_state, expires_at=state.expires_at)

    async def consume(
        self,
        *,
        raw_state: str,
        provider: AuthMethod,
        authorization_code: str | None,
    ) -> SSOStateContext:
        now = datetime.now(UTC)
        try:
            async with self._session_factory() as session:
                async with session.begin():
                    repository = self._repository_factory(session)
                    state = await repository.get_by_hash(
                        hash_secret(raw_state),
                        for_update=True,
                    )
                    if state is None or state.provider != provider.value:
                        raise InvalidSSOStateError("OAuth state 无效")
                    if state.expires_at <= now:
                        raise ExpiredSSOStateError("OAuth state 已过期")
                    if state.consumed_at is not None:
                        raise SSOStateAlreadyUsedError("OAuth state 已被使用")
                    if state.operation == "login" and state.user_id is not None:
                        raise InvalidSSOStateError("登录 state 上下文不合法")
                    if state.operation == "bind" and state.user_id is None:
                        raise InvalidSSOStateError("绑定 state 上下文不合法")
                    state.consumed_at = now
                    if authorization_code is not None:
                        state.authorization_code_hash = hash_secret(authorization_code)
                    await repository.flush()
                    return SSOStateContext(
                        provider=provider,
                        operation=state.operation,
                        user_id=state.user_id,
                        redirect_target=state.redirect_target,
                    )
        except IntegrityError as error:
            raise SSOStateAlreadyUsedError("OAuth 授权码已被使用") from error


class SSOService:
    def __init__(
        self,
        repository: IdentityRepository,
        state_service: SSOStateService,
        provider_registry: SSOProviderRegistry,
        method_policy: AuthMethodPolicy,
        auth_service: AuthService,
        password_hasher: PasswordHasher,
        settings: Settings,
        audit_service: AuthAuditService | None = None,
    ) -> None:
        self._repository = repository
        self._state_service = state_service
        self._provider_registry = provider_registry
        self._method_policy = method_policy
        self._auth_service = auth_service
        self._password_hasher = password_hasher
        self._settings = settings
        self._audit_service = audit_service

    async def start_authorization(
        self,
        *,
        provider: AuthMethod,
        operation: SSOOperation,
        user_id: str | None,
        context: AuthRequestContext | None = None,
    ) -> SSOAuthorization:
        try:
            self._method_policy.require_enabled(provider)
        except AuthMethodDisabledError:
            await self._audit(
                action="auth.method.disabled",
                result="rejected",
                provider=provider,
                user_id=user_id,
                error_code="AUTH_METHOD_DISABLED",
                context=context,
            )
            raise
        adapter = self._provider_registry.get(provider)
        redirect_target = (
            self._settings.sso_login_success_redirect_uri
            if operation == "login"
            else self._settings.sso_bind_success_redirect_uri
        )
        state = await self._state_service.create(
            provider=provider,
            operation=operation,
            user_id=user_id,
            redirect_target=redirect_target,
        )
        return SSOAuthorization(
            provider=provider,
            operation=operation,
            authorization_url=adapter.build_authorization_url(state=state.raw_state),
            expires_at=state.expires_at,
            browser_state=state.raw_state,
        )

    async def complete_callback(
        self,
        *,
        provider: AuthMethod,
        raw_state: str,
        authorization_code: str | None,
        authorization_error: str | None,
        context: AuthRequestContext | None = None,
    ) -> SSOCallbackResult:
        try:
            self._method_policy.require_enabled(provider)
        except AuthMethodDisabledError:
            await self._audit(
                action="auth.method.disabled",
                result="rejected",
                provider=provider,
                error_code="AUTH_METHOD_DISABLED",
                context=context,
            )
            raise
        try:
            state = await self._state_service.consume(
                raw_state=raw_state,
                provider=provider,
                authorization_code=authorization_code,
            )
        except SSOError as error:
            await self._audit(
                action="auth.sso.state.failure",
                result="failure",
                provider=provider,
                error_code=error.code,
                context=context,
            )
            raise
        if state.operation not in {"login", "bind"}:
            error = InvalidSSOStateError("OAuth state 操作类型不合法")
            await self._audit(
                action="auth.sso.state.failure",
                result="failure",
                provider=provider,
                error_code=error.code,
                context=context,
            )
            raise error
        action = f"auth.sso.{state.operation}"
        if authorization_error is not None or not authorization_code:
            await self._audit(
                action=f"{action}.failure",
                result="failure",
                provider=provider,
                user_id=state.user_id,
                error_code="SSO_AUTHORIZATION_FAILED",
                context=context,
            )
            raise SSOAuthorizationFailedError("第三方授权未完成")

        adapter = self._provider_registry.get(provider)
        try:
            token = await adapter.exchange_code(authorization_code)
            user_info = await adapter.fetch_user_info(token)
            normalized = adapter.normalize_identity(token, user_info)
            if (
                normalized.provider is not provider
                or normalized.provider_app_id != adapter.provider_app_id
            ):
                raise SSOAuthorizationFailedError("第三方身份作用域不匹配")
            if state.operation == "login":
                result = await self._login(normalized, state.redirect_target)
            else:
                if state.user_id is None:
                    raise InvalidSSOStateError("绑定 state 缺少本地用户")
                result = await self._bind(
                    normalized,
                    user_id=state.user_id,
                    redirect_target=state.redirect_target,
                )
        except SSOError as error:
            await self._audit(
                action=f"{action}.failure",
                result="failure",
                provider=provider,
                user_id=state.user_id,
                error_code=error.code,
                context=context,
            )
            raise

        if result.account_created:
            await self._audit(
                action="auth.sso.account_created",
                result="success",
                provider=provider,
                user_id=result.user_id,
                context=context,
            )
        await self._audit(
            action=f"{action}.success",
            result="success",
            provider=provider,
            user_id=result.user_id,
            context=context,
        )
        return result

    async def list_identities(self, user_id: str) -> tuple[SSOIdentityStatus, ...]:
        identities = {
            item.provider: item
            for item in await self._repository.list_external_identities(user_id)
        }
        return tuple(
            SSOIdentityStatus(
                provider=provider,
                display_name=AUTH_METHOD_INFO[provider].display_name.removesuffix(
                    "登录"
                ),
                enabled=self._method_policy.is_enabled(provider),
                bound=provider.value in identities,
                masked_identity_name=(
                    _mask_name(identities[provider.value].display_name)
                    if provider.value in identities
                    else None
                ),
                bound_at=(
                    identities[provider.value].created_at
                    if provider.value in identities
                    else None
                ),
            )
            for provider in SSO_AUTH_METHODS
        )

    async def unbind(
        self,
        *,
        user_id: str,
        provider: AuthMethod,
        context: AuthRequestContext | None = None,
    ) -> SSOUnbindResult:
        identity = await self._repository.get_external_identity_for_user_provider(
            user_id=user_id,
            provider=provider.value,
            for_update=False,
        )
        if identity is None:
            user = await self._repository.get_user(user_id, for_update=True)
            if user is None or user.status != "active":
                raise SSOAuthorizationFailedError("当前账号不可用")
            await self._audit(
                action="auth.sso.unbind.success",
                result="success",
                provider=provider,
                user_id=user_id,
                context=context,
            )
            return SSOUnbindResult(provider=provider, removed=False)
        await self._repository.lock_external_identity(
            provider=identity.provider,
            provider_app_id=identity.provider_app_id or "",
            provider_user_id=identity.provider_user_id or "",
        )
        await self._repository.lock_user_provider(
            user_id=user_id,
            provider=provider.value,
        )
        identity = await self._repository.get_external_identity_for_user_provider(
            user_id=user_id,
            provider=provider.value,
            for_update=True,
        )
        user = await self._repository.get_user(user_id, for_update=True)
        if user is None or user.status != "active":
            raise SSOAuthorizationFailedError("当前账号不可用")
        if identity is None or identity.user_id != user_id:
            await self._audit(
                action="auth.sso.unbind.success",
                result="success",
                provider=provider,
                user_id=user_id,
                context=context,
            )
            return SSOUnbindResult(provider=provider, removed=False)
        if not await self._has_other_usable_method(
            user,
            excluded_identity_id=identity.identity_id,
        ):
            await self._audit(
                action="auth.sso.unbind.rejected",
                result="rejected",
                provider=provider,
                user_id=user_id,
                error_code="CANNOT_REMOVE_LAST_LOGIN_METHOD",
                context=context,
            )
            raise CannotRemoveLastLoginMethodError(
                "不能解绑最后一种当前启用且实际可用的登录方式"
            )
        await self._repository.delete(identity)
        await self._repository.flush()
        await self._audit(
            action="auth.sso.unbind.success",
            result="success",
            provider=provider,
            user_id=user_id,
            context=context,
        )
        return SSOUnbindResult(provider=provider, removed=True)

    async def _login(
        self,
        normalized: NormalizedExternalIdentity,
        redirect_target: str | None,
    ) -> SSOCallbackResult:
        await self._repository.lock_external_identity(
            provider=normalized.provider.value,
            provider_app_id=normalized.provider_app_id,
            provider_user_id=normalized.provider_user_id,
        )
        identity = await self._repository.get_external_identity(
            provider=normalized.provider.value,
            provider_app_id=normalized.provider_app_id,
            provider_user_id=normalized.provider_user_id,
            for_update=False,
        )
        account_created = False
        if identity is None:
            user_id = new_identifier("usr")
            user = User(
                user_id=user_id,
                email=_placeholder_email(user_id),
                email_normalized=_placeholder_email(user_id),
                display_name=_safe_display_name(normalized.display_name),
                created_via=normalized.provider.value,
            )
            identity = _new_identity(user_id, normalized)
            try:
                # These mapped models do not expose ORM relationships, so
                # flush the parent row before its foreign-key dependent identity.
                self._repository.add(user)
                await self._repository.flush()
                self._repository.add(identity)
                await self._repository.flush()
            except IntegrityError as error:
                await self._repository.rollback()
                raise SSOIdentityConflictError("第三方身份并发创建冲突") from error
            account_created = True
        else:
            await self._repository.lock_user_provider(
                user_id=identity.user_id,
                provider=normalized.provider.value,
            )
            identity = await self._repository.get_external_identity(
                provider=normalized.provider.value,
                provider_app_id=normalized.provider_app_id,
                provider_user_id=normalized.provider_user_id,
                for_update=True,
            )
            if identity is None:
                raise SSOIdentityConflictError("第三方身份在并发登录期间发生变化")
            user = await self._repository.get_user(
                identity.user_id,
                for_update=True,
            )
            if user is None or user.status != "active":
                raise SSOAuthorizationFailedError("绑定的 ARTIFEX 账号不可用")
            _update_identity(identity, normalized)
        now = datetime.now(UTC)
        identity.last_login_at = now
        issued = self._auth_service.issue_session_for_user(user, now=now)
        return SSOCallbackResult(
            provider=normalized.provider,
            operation="login",
            user_id=user.user_id,
            identity_id=identity.identity_id,
            issued_session=issued,
            account_created=account_created,
            identity_created=account_created,
            redirect_target=redirect_target,
        )

    async def _bind(
        self,
        normalized: NormalizedExternalIdentity,
        *,
        user_id: str,
        redirect_target: str | None,
    ) -> SSOCallbackResult:
        await self._repository.lock_external_identity(
            provider=normalized.provider.value,
            provider_app_id=normalized.provider_app_id,
            provider_user_id=normalized.provider_user_id,
        )
        await self._repository.lock_user_provider(
            user_id=user_id,
            provider=normalized.provider.value,
        )
        identity = await self._repository.get_external_identity(
            provider=normalized.provider.value,
            provider_app_id=normalized.provider_app_id,
            provider_user_id=normalized.provider_user_id,
            for_update=True,
        )
        user = await self._repository.get_user(user_id, for_update=True)
        if user is None or user.status != "active":
            raise SSOAuthorizationFailedError("绑定目标账号不可用")
        if identity is not None:
            if identity.user_id != user_id:
                raise SSOIdentityAlreadyBoundError(
                    "该第三方身份已绑定其他 ARTIFEX 账号"
                )
            _update_identity(identity, normalized)
            return SSOCallbackResult(
                provider=normalized.provider,
                operation="bind",
                user_id=user_id,
                identity_id=identity.identity_id,
                issued_session=None,
                account_created=False,
                identity_created=False,
                redirect_target=redirect_target,
            )
        existing_provider = (
            await self._repository.get_external_identity_for_user_provider(
                user_id=user_id,
                provider=normalized.provider.value,
                for_update=True,
            )
        )
        if existing_provider is not None:
            raise SSOProviderAlreadyBoundError("当前账号已绑定该 provider 的其他身份")
        identity = _new_identity(user_id, normalized)
        self._repository.add(identity)
        try:
            await self._repository.flush()
        except IntegrityError as error:
            await self._repository.rollback()
            raise SSOIdentityConflictError("第三方身份并发绑定冲突") from error
        return SSOCallbackResult(
            provider=normalized.provider,
            operation="bind",
            user_id=user_id,
            identity_id=identity.identity_id,
            issued_session=None,
            account_created=False,
            identity_created=True,
            redirect_target=redirect_target,
        )

    async def _has_other_usable_method(
        self,
        user: User,
        *,
        excluded_identity_id: str,
    ) -> bool:
        if user.status != "active":
            return False
        if self._method_policy.is_enabled(AuthMethod.PASSWORD):
            local = await self._repository.get_local_login_by_user_id(
                user.user_id,
                for_update=True,
            )
            if local is not None and _local_password_is_usable(
                local.credential,
                self._password_hasher,
            ):
                return True
        for identity in await self._repository.list_external_identities(user.user_id):
            if identity.identity_id == excluded_identity_id:
                continue
            try:
                method = AuthMethod(identity.provider)
            except ValueError:
                continue
            if not self._method_policy.is_enabled(method):
                continue
            try:
                adapter = self._provider_registry.get(method)
            except UnsupportedSSOProviderError:
                continue
            if identity.provider_app_id == adapter.provider_app_id:
                return True
        return False

    async def _audit(
        self,
        *,
        action: str,
        result: str,
        provider: AuthMethod,
        user_id: str | None = None,
        error_code: str | None = None,
        context: AuthRequestContext | None = None,
    ) -> None:
        if self._audit_service is None:
            return
        await self._audit_service.record(
            action=action,
            result=result,
            auth_method=provider.value,
            user_id=user_id,
            provider=provider.value,
            error_code=error_code,
            context=context,
        )


def parse_sso_provider(value: str) -> AuthMethod:
    try:
        provider = AuthMethod(value.strip().lower())
    except ValueError as error:
        raise UnsupportedSSOProviderError(f"不支持的 SSO provider: {value}") from error
    if provider not in SSO_AUTH_METHODS:
        raise UnsupportedSSOProviderError(f"不支持的 SSO provider: {value}")
    return provider


def _new_identity(
    user_id: str,
    normalized: NormalizedExternalIdentity,
) -> AuthIdentity:
    return AuthIdentity(
        identity_id=new_identifier("idn"),
        user_id=user_id,
        provider=normalized.provider.value,
        subject=normalized.provider_user_id,
        provider_app_id=normalized.provider_app_id,
        provider_user_id=normalized.provider_user_id,
        provider_union_id=normalized.provider_union_id,
        tenant_id=normalized.tenant_id,
        email_at_link=normalized.email,
        email_verified=normalized.email_verified,
        phone=normalized.phone,
        phone_verified=normalized.phone_verified,
        display_name=normalized.display_name,
        avatar_url=normalized.avatar_url,
        raw_profile=normalized.raw_profile,
    )


def _update_identity(
    identity: AuthIdentity,
    normalized: NormalizedExternalIdentity,
) -> None:
    identity.provider_union_id = normalized.provider_union_id
    identity.tenant_id = normalized.tenant_id
    identity.email_at_link = normalized.email
    identity.email_verified = normalized.email_verified
    identity.phone = normalized.phone
    identity.phone_verified = normalized.phone_verified
    identity.display_name = normalized.display_name
    identity.avatar_url = normalized.avatar_url
    identity.raw_profile = normalized.raw_profile


def _placeholder_email(user_id: str) -> str:
    return f"sso-{user_id.removeprefix('usr_')}@users.invalid"


def _safe_display_name(value: str | None) -> str:
    value = (value or "").strip()
    return value[:200] or "SSO 用户"


def _mask_name(value: str | None) -> str | None:
    value = (value or "").strip()
    if not value:
        return None
    if len(value) == 1:
        return "***"
    return f"{value[0]}***"


def _local_password_is_usable(
    credential: object,
    password_hasher: PasswordHasher,
) -> bool:
    password_hash = getattr(credential, "password_hash", "")
    if not isinstance(password_hash, str) or not password_hasher.is_usable_hash(
        password_hash
    ):
        return False
    if not bool(getattr(credential, "bootstrap", False)):
        return True
    expires_at = getattr(credential, "bootstrap_expires_at", None)
    consumed_at = getattr(credential, "bootstrap_consumed_at", None)
    return (
        consumed_at is None
        and isinstance(expires_at, datetime)
        and expires_at > datetime.now(UTC)
    )


__all__ = [
    "CreatedSSOState",
    "SSOAuthorization",
    "SSOCallbackResult",
    "SSOIdentityStatus",
    "SSOOperation",
    "SSOService",
    "SSOStateContext",
    "SSOStateService",
    "SSOUnbindResult",
    "parse_sso_provider",
]
