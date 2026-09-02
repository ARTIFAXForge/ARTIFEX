from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.identity import (
    AuthIdentity,
    AuthLoginThrottle,
    AuthSession,
    LocalPasswordCredential,
    Organization,
    OrganizationCreationIdempotency,
    OrganizationMembership,
    User,
    UserAvatar,
    Workspace,
    WorkspaceApiKey,
    WorkspaceCreationIdempotency,
    WorkspaceInvitation,
    WorkspaceInviteLink,
    WorkspaceMembership,
)
from artifex.storage.postgres.post_commit import (
    add_post_commit_callback,
    PostCommitCallback,
)


@dataclass(frozen=True, slots=True)
class LocalLoginRecord:
    user: User
    identity: AuthIdentity
    credential: LocalPasswordCredential


@dataclass(frozen=True, slots=True)
class SessionRecord:
    session: AuthSession
    user: User


@dataclass(frozen=True, slots=True)
class WorkspaceAccessRecord:
    workspace: Workspace
    membership: WorkspaceMembership


@dataclass(frozen=True, slots=True)
class OrganizationAccessRecord:
    organization: Organization
    membership: OrganizationMembership


@dataclass(frozen=True, slots=True)
class ApiKeyRecord:
    api_key: WorkspaceApiKey
    workspace: Workspace


@dataclass(frozen=True, slots=True)
class OrganizationWorkspaceRow:
    organization: Organization
    workspace: Workspace
    role: str


@dataclass(frozen=True, slots=True)
class WorkspaceMemberRow:
    membership: WorkspaceMembership
    user: User


class IdentityRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, *instances: object) -> None:
        self._session.add_all(instances)

    async def flush(self) -> None:
        await self._session.flush()

    async def rollback(self) -> None:
        await self._session.rollback()

    async def delete(self, instance: object) -> None:
        await self._session.delete(instance)

    def add_after_commit(self, callback: PostCommitCallback) -> None:
        add_post_commit_callback(self._session, callback)

    async def get_user(self, user_id: str, *, for_update: bool = False) -> User | None:
        statement = select(User).where(User.user_id == user_id)
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_user_by_email(
        self,
        email_normalized: str,
        *,
        for_update: bool = False,
    ) -> User | None:
        statement = select(User).where(User.email_normalized == email_normalized)
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_user_avatar(
        self,
        user_id: str,
        *,
        for_update: bool = False,
    ) -> UserAvatar | None:
        statement = select(UserAvatar).where(UserAvatar.user_id == user_id)
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_user_avatar_updated_at(self, user_id: str) -> datetime | None:
        return await self._session.scalar(
            select(UserAvatar.updated_at).where(UserAvatar.user_id == user_id)
        )

    async def upsert_user_avatar(
        self,
        *,
        user_id: str,
        content_type: str,
        content: bytes,
        checksum_sha256: str,
    ) -> UserAvatar:
        statement = (
            insert(UserAvatar)
            .values(
                user_id=user_id,
                content_type=content_type,
                content=content,
                size_bytes=len(content),
                checksum_sha256=checksum_sha256,
            )
            .on_conflict_do_update(
                index_elements=[UserAvatar.user_id],
                set_={
                    "content_type": content_type,
                    "content": content,
                    "size_bytes": len(content),
                    "checksum_sha256": checksum_sha256,
                    "updated_at": func.now(),
                },
            )
            .returning(UserAvatar)
        )
        avatar = await self._session.scalar(statement)
        if avatar is None:  # pragma: no cover - PostgreSQL RETURNING is authoritative.
            raise RuntimeError("头像保存后未返回记录")
        return avatar

    async def delete_user_avatar(self, user_id: str) -> bool:
        result = await self._session.execute(
            delete(UserAvatar).where(UserAvatar.user_id == user_id)
        )
        return bool(result.rowcount)

    async def lock_email_identity(self, email_normalized: str) -> None:
        await self._session.execute(
            text(
                "SELECT pg_advisory_xact_lock(hashtextextended(:email_normalized, 0))"
            ),
            {"email_normalized": email_normalized},
        )

    async def lock_external_identity(
        self,
        *,
        provider: str,
        provider_app_id: str,
        provider_user_id: str,
    ) -> None:
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:identity_key, 0))"),
            {"identity_key": (f"sso:{provider}:{provider_app_id}:{provider_user_id}")},
        )

    async def lock_user_provider(self, *, user_id: str, provider: str) -> None:
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:binding_key, 0))"),
            {"binding_key": f"sso-binding:{user_id}:{provider}"},
        )

    async def lock_workspace_creation(
        self,
        organization_id: str,
        user_id: str,
        idempotency_key: str,
    ) -> None:
        await self._session.execute(
            text(
                "SELECT pg_advisory_xact_lock("
                "hashtextextended(:workspace_creation_key, 0))"
            ),
            {
                "workspace_creation_key": (
                    f"workspace-create:{organization_id}:{user_id}:{idempotency_key}"
                )
            },
        )

    async def lock_organization_creation(
        self,
        user_id: str,
        idempotency_key: str,
    ) -> None:
        await self._session.execute(
            text(
                "SELECT pg_advisory_xact_lock("
                "hashtextextended(:organization_creation_key, 0))"
            ),
            {
                "organization_creation_key": (
                    f"organization-create:{user_id}:{idempotency_key}"
                )
            },
        )

    async def get_external_identity(
        self,
        *,
        provider: str,
        provider_app_id: str,
        provider_user_id: str,
        for_update: bool = False,
    ) -> AuthIdentity | None:
        statement = select(AuthIdentity).where(
            AuthIdentity.provider == provider,
            AuthIdentity.provider_app_id == provider_app_id,
            AuthIdentity.provider_user_id == provider_user_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_external_identity_for_user_provider(
        self,
        *,
        user_id: str,
        provider: str,
        for_update: bool = False,
    ) -> AuthIdentity | None:
        statement = select(AuthIdentity).where(
            AuthIdentity.user_id == user_id,
            AuthIdentity.provider == provider,
            AuthIdentity.provider != "local",
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def list_external_identities(
        self,
        user_id: str,
    ) -> tuple[AuthIdentity, ...]:
        rows = await self._session.scalars(
            select(AuthIdentity)
            .where(
                AuthIdentity.user_id == user_id,
                AuthIdentity.provider != "local",
            )
            .order_by(AuthIdentity.provider)
        )
        return tuple(rows)

    async def get_local_login(
        self,
        email_normalized: str,
        *,
        for_update: bool = False,
    ) -> LocalLoginRecord | None:
        statement = (
            select(User, AuthIdentity, LocalPasswordCredential)
            .join(AuthIdentity, AuthIdentity.user_id == User.user_id)
            .join(
                LocalPasswordCredential,
                LocalPasswordCredential.identity_id == AuthIdentity.identity_id,
            )
            .where(
                User.email_normalized == email_normalized,
                AuthIdentity.provider == "local",
            )
        )
        if for_update:
            statement = statement.with_for_update()
        row = (await self._session.execute(statement)).one_or_none()
        if row is None:
            return None
        return LocalLoginRecord(row[0], row[1], row[2])

    async def get_local_login_by_user_id(
        self,
        user_id: str,
        *,
        for_update: bool = False,
    ) -> LocalLoginRecord | None:
        statement = (
            select(User, AuthIdentity, LocalPasswordCredential)
            .join(AuthIdentity, AuthIdentity.user_id == User.user_id)
            .join(
                LocalPasswordCredential,
                LocalPasswordCredential.identity_id == AuthIdentity.identity_id,
            )
            .where(User.user_id == user_id, AuthIdentity.provider == "local")
        )
        if for_update:
            statement = statement.with_for_update()
        row = (await self._session.execute(statement)).one_or_none()
        if row is None:
            return None
        return LocalLoginRecord(row[0], row[1], row[2])

    async def get_session_by_token_hash(
        self,
        token_hash: str,
        *,
        for_update: bool = False,
    ) -> SessionRecord | None:
        statement = (
            select(AuthSession, User)
            .join(User, User.user_id == AuthSession.user_id)
            .where(AuthSession.token_hash == token_hash)
        )
        if for_update:
            statement = statement.with_for_update()
        row = (await self._session.execute(statement)).one_or_none()
        if row is None:
            return None
        return SessionRecord(row[0], row[1])

    async def get_session(
        self,
        session_id: str,
        *,
        for_update: bool = False,
    ) -> AuthSession | None:
        statement = select(AuthSession).where(AuthSession.session_id == session_id)
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_workspace_access(
        self,
        workspace_id: str,
        user_id: str,
    ) -> WorkspaceAccessRecord | None:
        statement = (
            select(Workspace, WorkspaceMembership)
            .join(
                Organization,
                Organization.organization_id == Workspace.organization_id,
            )
            .join(
                WorkspaceMembership,
                WorkspaceMembership.workspace_id == Workspace.workspace_id,
            )
            .where(
                Workspace.workspace_id == workspace_id,
                Workspace.deleted_at.is_(None),
                Organization.deleted_at.is_(None),
                WorkspaceMembership.user_id == user_id,
            )
        )
        row = (await self._session.execute(statement)).one_or_none()
        if row is None:
            return None
        return WorkspaceAccessRecord(row[0], row[1])

    async def get_workspace(
        self,
        workspace_id: str,
        *,
        for_update: bool = False,
        include_deleted: bool = False,
    ) -> Workspace | None:
        statement = (
            select(Workspace)
            .join(
                Organization,
                Organization.organization_id == Workspace.organization_id,
            )
            .where(
                Workspace.workspace_id == workspace_id,
                Organization.deleted_at.is_(None),
            )
        )
        if not include_deleted:
            statement = statement.where(Workspace.deleted_at.is_(None))
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_organization(
        self,
        organization_id: str,
        *,
        for_update: bool = False,
        include_deleted: bool = False,
    ) -> Organization | None:
        statement = select(Organization).where(
            Organization.organization_id == organization_id
        )
        if not include_deleted:
            statement = statement.where(Organization.deleted_at.is_(None))
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    def set_workspace_scope(self, workspace_id: str) -> None:
        from artifex.storage.postgres.workspace_scope import set_workspace_scope

        set_workspace_scope(self._session, workspace_id)

    async def get_membership(
        self,
        workspace_id: str,
        user_id: str,
        *,
        for_update: bool = False,
    ) -> WorkspaceMembership | None:
        statement = select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == user_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_workspace_owner(
        self,
        workspace_id: str,
        *,
        for_update: bool = False,
    ) -> WorkspaceMembership | None:
        statement = select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.role == "owner",
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_organization_membership(
        self,
        organization_id: str,
        user_id: str,
        *,
        for_update: bool = False,
    ) -> OrganizationMembership | None:
        statement = select(OrganizationMembership).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == user_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_workspace_creation_idempotency(
        self,
        organization_id: str,
        user_id: str,
        idempotency_key: str,
    ) -> WorkspaceCreationIdempotency | None:
        return await self._session.scalar(
            select(WorkspaceCreationIdempotency).where(
                WorkspaceCreationIdempotency.organization_id == organization_id,
                WorkspaceCreationIdempotency.created_by_user_id == user_id,
                WorkspaceCreationIdempotency.idempotency_key == idempotency_key,
            )
        )

    async def get_organization_creation_idempotency(
        self,
        user_id: str,
        idempotency_key: str,
    ) -> OrganizationCreationIdempotency | None:
        return await self._session.scalar(
            select(OrganizationCreationIdempotency).where(
                OrganizationCreationIdempotency.created_by_user_id == user_id,
                OrganizationCreationIdempotency.idempotency_key == idempotency_key,
            )
        )

    async def list_user_organizations(
        self,
        user_id: str,
    ) -> tuple[OrganizationAccessRecord, ...]:
        statement = (
            select(Organization, OrganizationMembership)
            .join(
                OrganizationMembership,
                OrganizationMembership.organization_id == Organization.organization_id,
            )
            .where(
                OrganizationMembership.user_id == user_id,
                Organization.deleted_at.is_(None),
            )
            .order_by(Organization.name, Organization.organization_id)
        )
        rows = (await self._session.execute(statement)).all()
        return tuple(OrganizationAccessRecord(*row) for row in rows)

    async def list_organization_workspaces(
        self,
        organization_id: str,
    ) -> tuple[Workspace, ...]:
        rows = await self._session.scalars(
            select(Workspace)
            .where(
                Workspace.organization_id == organization_id,
                Workspace.deleted_at.is_(None),
            )
            .order_by(Workspace.name, Workspace.workspace_id)
        )
        return tuple(rows)

    async def list_organization_workspaces_for_user(
        self,
        organization_id: str,
        user_id: str,
    ) -> tuple[OrganizationWorkspaceRow, ...]:
        statement = (
            select(Organization, Workspace, WorkspaceMembership.role)
            .join(Workspace, Workspace.organization_id == Organization.organization_id)
            .join(
                WorkspaceMembership,
                WorkspaceMembership.workspace_id == Workspace.workspace_id,
            )
            .where(
                Organization.organization_id == organization_id,
                Organization.deleted_at.is_(None),
                Workspace.deleted_at.is_(None),
                WorkspaceMembership.user_id == user_id,
            )
            .order_by(Workspace.name, Workspace.workspace_id)
        )
        rows = (await self._session.execute(statement)).all()
        return tuple(OrganizationWorkspaceRow(*row) for row in rows)

    async def count_active_organization_workspaces(
        self,
        organization_id: str,
    ) -> int:
        count = await self._session.scalar(
            select(func.count())
            .select_from(Workspace)
            .where(
                Workspace.organization_id == organization_id,
                Workspace.deleted_at.is_(None),
            )
        )
        return int(count or 0)

    async def get_api_key_by_token_hash(
        self,
        token_hash: str,
    ) -> ApiKeyRecord | None:
        statement = (
            select(WorkspaceApiKey, Workspace)
            .join(Workspace, Workspace.workspace_id == WorkspaceApiKey.workspace_id)
            .join(
                Organization,
                Organization.organization_id == Workspace.organization_id,
            )
            .where(
                WorkspaceApiKey.token_hash == token_hash,
                Workspace.deleted_at.is_(None),
                Organization.deleted_at.is_(None),
            )
        )
        row = (await self._session.execute(statement)).one_or_none()
        if row is None:
            return None
        return ApiKeyRecord(row[0], row[1])

    async def list_user_workspaces(
        self,
        user_id: str,
    ) -> tuple[OrganizationWorkspaceRow, ...]:
        statement = (
            select(Organization, Workspace, WorkspaceMembership.role)
            .join(Workspace, Workspace.organization_id == Organization.organization_id)
            .join(
                WorkspaceMembership,
                WorkspaceMembership.workspace_id == Workspace.workspace_id,
            )
            .where(
                WorkspaceMembership.user_id == user_id,
                Workspace.deleted_at.is_(None),
                Organization.deleted_at.is_(None),
            )
            .order_by(Organization.name, Workspace.name)
        )
        rows = (await self._session.execute(statement)).all()
        return tuple(OrganizationWorkspaceRow(*row) for row in rows)

    async def list_workspace_members(
        self,
        workspace_id: str,
    ) -> tuple[WorkspaceMemberRow, ...]:
        statement = (
            select(WorkspaceMembership, User)
            .join(User, User.user_id == WorkspaceMembership.user_id)
            .where(WorkspaceMembership.workspace_id == workspace_id)
            .order_by(User.email_normalized)
        )
        rows = (await self._session.execute(statement)).all()
        return tuple(WorkspaceMemberRow(*row) for row in rows)

    async def get_invitation_by_token_hash(
        self,
        token_hash: str,
        *,
        for_update: bool = False,
    ) -> WorkspaceInvitation | None:
        statement = select(WorkspaceInvitation).where(
            WorkspaceInvitation.token_hash == token_hash
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def list_invitations(
        self,
        workspace_id: str,
    ) -> tuple[WorkspaceInvitation, ...]:
        result = await self._session.scalars(
            select(WorkspaceInvitation)
            .where(WorkspaceInvitation.workspace_id == workspace_id)
            .order_by(WorkspaceInvitation.created_at.desc())
        )
        return tuple(result)

    async def get_invitation(
        self,
        workspace_id: str,
        invitation_id: str,
        *,
        for_update: bool = False,
    ) -> WorkspaceInvitation | None:
        statement = select(WorkspaceInvitation).where(
            WorkspaceInvitation.workspace_id == workspace_id,
            WorkspaceInvitation.invitation_id == invitation_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def list_invite_links(
        self,
        workspace_id: str,
    ) -> tuple[WorkspaceInviteLink, ...]:
        result = await self._session.scalars(
            select(WorkspaceInviteLink)
            .where(WorkspaceInviteLink.workspace_id == workspace_id)
            .order_by(WorkspaceInviteLink.created_at.desc())
        )
        return tuple(result)

    async def get_invite_link(
        self,
        workspace_id: str,
        invite_link_id: str,
        *,
        for_update: bool = False,
    ) -> WorkspaceInviteLink | None:
        statement = select(WorkspaceInviteLink).where(
            WorkspaceInviteLink.workspace_id == workspace_id,
            WorkspaceInviteLink.invite_link_id == invite_link_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_invite_link_by_code_hash(
        self,
        code_hash: str,
        *,
        for_update: bool = False,
    ) -> WorkspaceInviteLink | None:
        statement = select(WorkspaceInviteLink).where(
            WorkspaceInviteLink.code_hash == code_hash
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def list_api_keys(
        self,
        workspace_id: str,
    ) -> tuple[WorkspaceApiKey, ...]:
        result = await self._session.scalars(
            select(WorkspaceApiKey)
            .where(WorkspaceApiKey.workspace_id == workspace_id)
            .order_by(WorkspaceApiKey.created_at.desc())
        )
        return tuple(result)

    async def get_api_key(
        self,
        workspace_id: str,
        api_key_id: str,
        *,
        for_update: bool = False,
    ) -> WorkspaceApiKey | None:
        statement = select(WorkspaceApiKey).where(
            WorkspaceApiKey.workspace_id == workspace_id,
            WorkspaceApiKey.api_key_id == api_key_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def upsert_invitation(
        self,
        *,
        invitation_id: str,
        workspace_id: str,
        email_normalized: str,
        role: str,
        token_hash: str,
        invited_by_user_id: str,
        expires_at: datetime,
    ) -> WorkspaceInvitation:
        statement = (
            insert(WorkspaceInvitation)
            .values(
                invitation_id=invitation_id,
                workspace_id=workspace_id,
                email_normalized=email_normalized,
                role=role,
                token_hash=token_hash,
                invited_by_user_id=invited_by_user_id,
                expires_at=expires_at,
                accepted_at=None,
                revoked_at=None,
                send_count=1,
                last_sent_at=func.now(),
            )
            .on_conflict_do_update(
                constraint="uq_workspace_invitations_workspace_email",
                set_={
                    "role": role,
                    "token_hash": token_hash,
                    "invited_by_user_id": invited_by_user_id,
                    "expires_at": expires_at,
                    "accepted_at": None,
                    # 重新邀请等于撤销的反面：旧的撤销状态必须清掉，否则新令牌一签出来
                    # 就是「已撤销」，接受时被挡在门外。
                    "revoked_at": None,
                    "send_count": WorkspaceInvitation.send_count + 1,
                    "last_sent_at": func.now(),
                    "created_at": func.now(),
                },
            )
            .returning(WorkspaceInvitation)
        )
        invitation = await self._session.scalar(statement)
        if invitation is None:
            raise RuntimeError("Workspace invitation upsert did not return a row")
        return invitation


class LoginThrottleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def reserve_attempt(
        self,
        *,
        account_key: str,
        ip_key: str,
        account_limit: int,
        ip_limit: int,
        now: datetime,
        window: timedelta,
        lockout: timedelta,
    ) -> datetime | None:
        limits = {
            account_key: account_limit,
            ip_key: ip_limit,
        }
        await self._session.execute(
            insert(AuthLoginThrottle)
            .values(
                [
                    {
                        "throttle_key": key,
                        "attempt_count": 0,
                        "window_started_at": now,
                    }
                    for key in sorted(limits)
                ]
            )
            .on_conflict_do_nothing(index_elements=[AuthLoginThrottle.throttle_key])
        )
        rows = tuple(
            await self._session.scalars(
                select(AuthLoginThrottle)
                .where(AuthLoginThrottle.throttle_key.in_(limits))
                .order_by(AuthLoginThrottle.throttle_key)
                .with_for_update()
            )
        )
        if len(rows) != len(limits):
            raise RuntimeError("登录限流状态初始化失败")

        active_blocks: list[datetime] = []
        for row in rows:
            if row.blocked_until is not None and row.blocked_until > now:
                active_blocks.append(row.blocked_until)
                continue
            if row.blocked_until is not None or row.window_started_at + window <= now:
                row.attempt_count = 0
                row.window_started_at = now
                row.blocked_until = None
                row.updated_at = now
        if active_blocks:
            return max(active_blocks)

        blocked_until: datetime | None = None
        for row in rows:
            row.attempt_count += 1
            row.updated_at = now
            if row.attempt_count > limits[row.throttle_key]:
                row.blocked_until = now + lockout
                blocked_until = max(
                    blocked_until or row.blocked_until,
                    row.blocked_until,
                )
        return blocked_until

    async def clear_account(self, account_key: str) -> None:
        await self._session.execute(
            delete(AuthLoginThrottle).where(
                AuthLoginThrottle.throttle_key == account_key
            )
        )


__all__ = [
    "ApiKeyRecord",
    "IdentityRepository",
    "LoginThrottleRepository",
    "LocalLoginRecord",
    "OrganizationAccessRecord",
    "OrganizationWorkspaceRow",
    "SessionRecord",
    "WorkspaceAccessRecord",
    "WorkspaceMemberRow",
]
