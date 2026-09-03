from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import ceil

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.auth_methods import (
    AuthMethod,
    AuthMethodDisabledError,
    AuthMethodPolicy,
    parse_auth_methods,
)
from artifex.core.settings import Settings
from artifex.identity.auth_audit import AuthAuditService, AuthRequestContext
from artifex.identity.security import (
    InvalidEmailError,
    PasswordHasher,
    hash_secret,
    new_identifier,
    new_secret,
    new_slug,
    normalize_email,
)
from artifex.models.identity import (
    AuthIdentity,
    AuthSession,
    LocalPasswordCredential,
    OrganizationMembership,
    User,
    Workspace,
    WorkspaceInviteLink,
    WorkspaceMembership,
)
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.identity import (
    IdentityRepository,
    LoginThrottleRepository,
)


class InvalidCredentialsError(ValueError):
    pass


class AccountConflictError(ValueError):
    pass


class BootstrapCompletionError(ValueError):
    pass


class InvitationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class InviteLinkPreview:
    workspace_name: str
    role: str
    expires_at: datetime | None


class LoginRateLimitExceededError(RuntimeError):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("登录尝试过于频繁，请稍后重试")
        self.retry_after_seconds = retry_after_seconds


LoginThrottleRepositoryFactory = Callable[
    [AsyncSession], LoginThrottleRepository
]


class LoginRateLimiter:
    """Reserve login capacity in PostgreSQL so all app instances share limits."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        settings: Settings,
        *,
        repository_factory: LoginThrottleRepositoryFactory = (
            LoginThrottleRepository
        ),
    ) -> None:
        self._session_factory = session_factory
        self._account_limit = settings.auth_login_account_attempt_limit
        self._ip_limit = settings.auth_login_ip_attempt_limit
        self._window = timedelta(seconds=settings.auth_login_window_seconds)
        self._lockout = timedelta(seconds=settings.auth_login_lockout_seconds)
        self._repository_factory = repository_factory

    async def reserve(self, *, email: str, client_ip: str) -> None:
        await self._reserve(self._account_key(email), client_ip)

    async def reserve_subject(self, *, subject: str, client_ip: str) -> None:
        """给没有邮箱可作桶键的入口（如邀请令牌）保留同一套账号/IP 配额。"""

        await self._reserve(self._subject_key(subject), client_ip)

    async def _reserve(self, account_key: str, client_ip: str) -> None:
        ip_key = hash_secret(f"ip:{client_ip.strip().lower() or 'unknown'}")
        now = datetime.now(UTC)
        async with self._session_factory() as session:
            async with session.begin():
                blocked_until = await self._repository_factory(
                    session
                ).reserve_attempt(
                    account_key=account_key,
                    ip_key=ip_key,
                    account_limit=self._account_limit,
                    ip_limit=self._ip_limit,
                    now=now,
                    window=self._window,
                    lockout=self._lockout,
                )
        if blocked_until is not None:
            raise LoginRateLimitExceededError(
                max(1, ceil((blocked_until - now).total_seconds()))
            )

    async def clear_account(self, email: str) -> None:
        await self._clear(self._account_key(email))

    async def clear_subject(self, subject: str) -> None:
        await self._clear(self._subject_key(subject))

    async def _clear(self, account_key: str) -> None:
        async with self._session_factory() as session:
            async with session.begin():
                await self._repository_factory(session).clear_account(account_key)

    @staticmethod
    def _subject_key(subject: str) -> str:
        return hash_secret(f"subject:{subject.strip()}")

    @staticmethod
    def _account_key(email: str) -> str:
        try:
            normalized = normalize_email(email)
        except InvalidEmailError:
            normalized = "invalid@example.invalid"
        return hash_secret(f"account:{normalized}")


@dataclass(frozen=True, slots=True)
class IssuedSession:
    session_token: str
    csrf_token: str
    session_id: str
    user_id: str
    email: str | None
    display_name: str
    expires_at: datetime
    bootstrap_restricted: bool


class AuthService:
    def __init__(
        self,
        repository: IdentityRepository,
        password_hasher: PasswordHasher,
        settings: Settings,
        method_policy: AuthMethodPolicy | None = None,
        audit_service: AuthAuditService | None = None,
    ) -> None:
        self._repository = repository
        self._password_hasher = password_hasher
        self._settings = settings
        self._dummy_password_hash = password_hasher.dummy_hash
        self._method_policy = method_policy or AuthMethodPolicy(
            parse_auth_methods(getattr(settings, "auth_enabled_methods", "password"))
        )
        self._audit_service = audit_service

    async def login(
        self,
        email: str,
        password: str,
        *,
        context: AuthRequestContext | None = None,
    ) -> IssuedSession:
        await self.require_password_login_enabled(context=context)

        try:
            email_normalized = normalize_email(email)
        except InvalidEmailError:
            email_normalized = "invalid@example.invalid"
        record = await self._repository.get_local_login(
            email_normalized,
            for_update=True,
        )
        password_hash = (
            record.credential.password_hash
            if record is not None
            else self._dummy_password_hash
        )
        password_valid = self._password_hasher.verify(password, password_hash)
        now = datetime.now(UTC)
        if record is None or not password_valid or record.user.status != "active":
            await self._audit_login(
                result="failure",
                user_id=record.user.user_id if record is not None else None,
                error_code="INVALID_CREDENTIALS",
                context=context,
            )
            raise InvalidCredentialsError("邮箱或密码错误")

        credential = record.credential
        if credential.bootstrap:
            if (
                credential.bootstrap_consumed_at is not None
                or credential.bootstrap_expires_at is None
                or credential.bootstrap_expires_at <= now
            ):
                await self._audit_login(
                    result="failure",
                    user_id=record.user.user_id,
                    error_code="INVALID_CREDENTIALS",
                    context=context,
                )
                raise InvalidCredentialsError("初始 owner 凭证已失效")
            credential.bootstrap_consumed_at = now

        record.identity.last_login_at = now
        issued = self._issue_session(
            record.user,
            bootstrap_restricted=credential.bootstrap,
            now=now,
        )
        await self._audit_login(
            result="success",
            user_id=record.user.user_id,
            context=context,
        )
        return issued

    async def require_password_login_enabled(
        self,
        *,
        context: AuthRequestContext | None = None,
    ) -> None:
        try:
            self._method_policy.require_enabled(AuthMethod.PASSWORD)
        except AuthMethodDisabledError:
            await self._audit_login(
                result="rejected",
                error_code="AUTH_METHOD_DISABLED",
                context=context,
            )
            raise

    async def logout(self, session_id: str) -> None:
        session = await self._repository.get_session(session_id, for_update=True)
        if session is not None and session.revoked_at is None:
            session.revoked_at = datetime.now(UTC)

    async def complete_bootstrap(
        self,
        *,
        session_id: str,
        email: str,
        password: str,
        display_name: str,
        organization_name: str,
        workspace_name: str,
    ) -> IssuedSession:
        self._method_policy.require_enabled(AuthMethod.PASSWORD)
        now = datetime.now(UTC)
        session = await self._repository.get_session(session_id, for_update=True)
        if (
            session is None
            or session.revoked_at is not None
            or session.expires_at <= now
            or not session.bootstrap_restricted
        ):
            raise BootstrapCompletionError("首次登录会话无效或已过期")

        record = await self._repository.get_local_login_by_user_id(
            session.user_id,
            for_update=True,
        )
        if record is None or not record.credential.bootstrap:
            raise BootstrapCompletionError("当前账号不是待初始化 owner")

        email_normalized = normalize_email(email)
        await self._repository.lock_email_identity(email_normalized)
        existing = await self._repository.get_user_by_email(
            email_normalized,
            for_update=True,
        )
        if existing is not None and existing.user_id != record.user.user_id:
            raise AccountConflictError("该邮箱已被使用")

        display_name = display_name.strip()
        organization_name = organization_name.strip()
        workspace_name = workspace_name.strip()
        if not display_name or not organization_name or not workspace_name:
            raise BootstrapCompletionError("名称不能为空")

        record.user.email = email_normalized
        record.user.email_normalized = email_normalized
        record.user.display_name = display_name
        record.identity.subject = email_normalized
        record.identity.email_at_link = email_normalized
        record.credential.password_hash = self._password_hasher.hash(password)
        record.credential.bootstrap = False
        record.credential.bootstrap_expires_at = None
        record.credential.password_changed_at = now

        workspaces = await self._repository.list_user_workspaces(record.user.user_id)
        owner_workspace = next(
            (item for item in workspaces if item.role == "owner"),
            None,
        )
        if owner_workspace is None:
            raise BootstrapCompletionError("初始 owner Workspace 不存在")
        owner_workspace.organization.name = organization_name
        owner_workspace.organization.slug = new_slug("org")
        owner_workspace.workspace.name = workspace_name
        owner_workspace.workspace.slug = new_slug("workspace")

        session.revoked_at = now
        issued = self._issue_session(
            record.user,
            bootstrap_restricted=False,
            now=now,
        )

        def remove_bootstrap_credentials() -> None:
            with suppress(OSError):
                self._settings.auth_bootstrap_credentials_path.unlink(
                    missing_ok=True
                )

        self._repository.add_after_commit(remove_bootstrap_credentials)
        return issued

    async def accept_invitation(
        self,
        *,
        token: str,
        password: str,
        display_name: str,
    ) -> IssuedSession:
        self._method_policy.require_enabled(AuthMethod.PASSWORD)
        now = datetime.now(UTC)
        invitation = await self._repository.get_invitation_by_token_hash(
            hash_secret(token),
            for_update=True,
        )
        if (
            invitation is None
            or invitation.accepted_at is not None
            or invitation.revoked_at is not None
            or invitation.expires_at <= now
        ):
            raise InvitationError("邀请无效或已过期")
        workspace = await self._repository.get_workspace(invitation.workspace_id)
        if workspace is None:
            raise InvitationError("邀请所属 Workspace 不存在")

        user = await self._resolve_local_user(
            email_normalized=invitation.email_normalized,
            password=password,
            display_name=display_name,
            now=now,
        )
        await self._grant_membership(
            workspace=workspace,
            user=user,
            role=invitation.role,
        )
        invitation.accepted_at = now
        return self._issue_session(user, bootstrap_restricted=False, now=now)

    async def preview_invite_link(self, *, code: str) -> InviteLinkPreview:
        """在注册表单之前告诉来人他要加入的是哪个工作区、拿到什么角色。

        不校验密码，也不消耗名额；无效码一律走同一个 InvitationError，
        避免把「码错了」和「码对但名额满了」的区别泄漏给爆破者。
        """
        invite_link = self._require_usable_invite_link(
            await self._repository.get_invite_link_by_code_hash(hash_secret(code)),
            now=datetime.now(UTC),
        )
        workspace = await self._repository.get_workspace(invite_link.workspace_id)
        if workspace is None:
            raise InvitationError("邀请所属 Workspace 不存在")
        return InviteLinkPreview(
            workspace_name=workspace.name,
            role=invite_link.role,
            expires_at=invite_link.expires_at,
        )

    async def join_via_invite_link(
        self,
        *,
        code: str,
        email: str,
        password: str,
        display_name: str,
    ) -> IssuedSession:
        self._method_policy.require_enabled(AuthMethod.PASSWORD)
        now = datetime.now(UTC)
        # 行锁必须在名额判断之前拿到：两个人同时点最后一个名额时，没有锁的话
        # 两边都会读到 used_count = max_uses - 1，然后各加一次。
        invite_link = self._require_usable_invite_link(
            await self._repository.get_invite_link_by_code_hash(
                hash_secret(code),
                for_update=True,
            ),
            now=now,
        )
        workspace = await self._repository.get_workspace(invite_link.workspace_id)
        if workspace is None:
            raise InvitationError("邀请所属 Workspace 不存在")

        # EmailStr 默认放行国际化地址，而 normalize_email 关掉了 SMTPUTF8，
        # 两者会在这类地址上分歧；让 InvalidEmailError 原样上浮，由路由回 400，
        # 而不是套进 InvitationError 里变成一句「邀请码失效」的假话。
        email_normalized = normalize_email(email)

        user = await self._resolve_local_user(
            email_normalized=email_normalized,
            password=password,
            display_name=display_name,
            now=now,
        )
        granted = await self._grant_membership(
            workspace=workspace,
            user=user,
            role=invite_link.role,
        )
        if granted:
            # 已经是成员的人再点一次链接只是登录，不该吃掉别人的名额。
            invite_link.used_count += 1
            invite_link.last_used_at = now
        return self._issue_session(user, bootstrap_restricted=False, now=now)

    @staticmethod
    def _require_usable_invite_link(
        invite_link: WorkspaceInviteLink | None,
        *,
        now: datetime,
    ) -> WorkspaceInviteLink:
        if (
            invite_link is None
            or invite_link.revoked_at is not None
            or (invite_link.expires_at is not None and invite_link.expires_at <= now)
            or (
                invite_link.max_uses is not None
                and invite_link.used_count >= invite_link.max_uses
            )
        ):
            raise InvitationError("邀请码无效或已失效")
        return invite_link

    async def _resolve_local_user(
        self,
        *,
        email_normalized: str,
        password: str,
        display_name: str,
        now: datetime,
    ) -> User:
        """按邮箱找到或建出本地密码账号。

        新人用这次填的密码开户；老账号必须验对密码才算数——否则任何拿到邀请的人
        都能凭一个已存在的邮箱把自己塞进工作区。
        """
        await self._repository.lock_email_identity(email_normalized)
        user = await self._repository.get_user_by_email(
            email_normalized,
            for_update=True,
        )
        if user is not None:
            record = await self._repository.get_local_login_by_user_id(
                user.user_id,
                for_update=True,
            )
            if (
                record is None
                or record.credential.bootstrap
                or not self._password_hasher.verify(
                    password, record.credential.password_hash
                )
                or user.status != "active"
            ):
                raise InvalidCredentialsError("已有账号密码错误")
            record.identity.last_login_at = now
            return user

        user_id = new_identifier("usr")
        identity_id = new_identifier("idn")
        user = User(
            user_id=user_id,
            email=email_normalized,
            email_normalized=email_normalized,
            display_name=display_name.strip() or email_normalized,
        )
        identity = AuthIdentity(
            identity_id=identity_id,
            user_id=user_id,
            provider="local",
            subject=email_normalized,
            email_at_link=email_normalized,
            last_login_at=now,
        )
        credential = LocalPasswordCredential(
            identity_id=identity_id,
            password_hash=self._password_hasher.hash(password),
            password_changed_at=now,
        )
        # These models intentionally use foreign-key identifiers without ORM
        # relationships. Persist each dependency level before the membership
        # lookups below trigger autoflush, otherwise PostgreSQL may insert the
        # identity before its parent user.
        self._repository.add(user)
        await self._repository.flush()
        self._repository.add(identity)
        await self._repository.flush()
        self._repository.add(credential)
        await self._repository.flush()
        return user

    async def _grant_membership(
        self,
        *,
        workspace: Workspace,
        user: User,
        role: str,
    ) -> bool:
        """把用户挂进工作区及其组织，返回是否真的新建了工作区成员关系。"""
        membership = await self._repository.get_membership(
            workspace.workspace_id,
            user.user_id,
            for_update=True,
        )
        granted = membership is None
        if granted:
            self._repository.add(
                WorkspaceMembership(
                    workspace_id=workspace.workspace_id,
                    user_id=user.user_id,
                    role=role,
                )
            )
        organization_membership = await self._repository.get_organization_membership(
            workspace.organization_id,
            user.user_id,
        )
        if organization_membership is None:
            self._repository.add(
                OrganizationMembership(
                    organization_id=workspace.organization_id,
                    user_id=user.user_id,
                    role="member",
                )
            )
        return granted

    def _issue_session(
        self,
        user: User,
        *,
        bootstrap_restricted: bool,
        now: datetime,
    ) -> IssuedSession:
        raw_token = new_secret(32)
        csrf_token = new_secret(32)
        ttl_seconds = (
            self._settings.auth_bootstrap_session_ttl_seconds
            if bootstrap_restricted
            else self._settings.auth_session_ttl_seconds
        )
        expires_at = now + timedelta(seconds=ttl_seconds)
        session = AuthSession(
            session_id=new_identifier("ses"),
            user_id=user.user_id,
            token_hash=hash_secret(raw_token),
            csrf_token_hash=hash_secret(csrf_token),
            bootstrap_restricted=bootstrap_restricted,
            expires_at=expires_at,
            last_seen_at=now,
        )
        self._repository.add(session)
        return IssuedSession(
            session_token=raw_token,
            csrf_token=csrf_token,
            session_id=session.session_id,
            user_id=user.user_id,
            email=public_user_email(user),
            display_name=user.display_name,
            expires_at=expires_at,
            bootstrap_restricted=bootstrap_restricted,
        )

    def issue_session_for_user(
        self,
        user: User,
        *,
        now: datetime | None = None,
    ) -> IssuedSession:
        if user.status != "active":
            raise InvalidCredentialsError("账号不可用")
        return self._issue_session(
            user,
            bootstrap_restricted=False,
            now=now or datetime.now(UTC),
        )

    async def _audit_login(
        self,
        *,
        result: str,
        user_id: str | None = None,
        error_code: str | None = None,
        context: AuthRequestContext | None = None,
    ) -> None:
        if self._audit_service is None:
            return
        await self._audit_service.record(
            action=f"auth.password.login.{result}",
            result=result,
            auth_method=AuthMethod.PASSWORD.value,
            user_id=user_id,
            error_code=error_code,
            context=context,
        )


def public_user_email(user: User) -> str | None:
    """Do not expose an internal SSO uniqueness placeholder as a real email."""
    if user.email.endswith("@users.invalid"):
        return None
    return user.email


__all__ = [
    "AccountConflictError",
    "AuthService",
    "BootstrapCompletionError",
    "InvalidCredentialsError",
    "InvitationError",
    "InviteLinkPreview",
    "IssuedSession",
    "LoginRateLimitExceededError",
    "LoginRateLimiter",
    "public_user_email",
]
