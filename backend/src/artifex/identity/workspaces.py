from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from artifex.core.settings import Settings
from artifex.identity.permissions import WorkspaceRole
from artifex.identity.security import (
    hash_secret,
    new_identifier,
    new_secret,
    new_slug,
    normalize_email,
)
from artifex.models.identity import (
    API_KEY_ROLES,
    Organization,
    OrganizationMembership,
    Workspace,
    WorkspaceApiKey,
    WorkspaceInvitation,
    WorkspaceMembership,
)
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.storage.postgres.fields import OccupationFieldRepository
from artifex.storage.postgres.identity import (
    IdentityRepository,
    OrganizationWorkspaceRow,
    WorkspaceMemberRow,
)


class WorkspaceNotFoundError(LookupError):
    pass


class MembershipNotFoundError(LookupError):
    pass


class WorkspaceConflictError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class CreatedOrganization:
    organization: Organization
    workspace: Workspace


@dataclass(frozen=True, slots=True)
class IssuedInvitation:
    invitation: WorkspaceInvitation
    token: str


@dataclass(frozen=True, slots=True)
class IssuedApiKey:
    api_key: WorkspaceApiKey
    token: str


class WorkspaceService:
    def __init__(
        self,
        repository: IdentityRepository,
        field_repository: OccupationFieldRepository,
        settings: Settings,
    ) -> None:
        self._repository = repository
        self._field_repository = field_repository
        self._settings = settings

    async def list_for_user(
        self,
        user_id: str,
    ) -> tuple[OrganizationWorkspaceRow, ...]:
        return await self._repository.list_user_workspaces(user_id)

    async def create_organization(
        self,
        *,
        user_id: str,
        organization_name: str,
        workspace_name: str,
    ) -> CreatedOrganization:
        organization_name = self._required_name(organization_name)
        workspace_name = self._required_name(workspace_name)
        organization = Organization(
            organization_id=new_identifier("org"),
            name=organization_name,
            slug=new_slug("org"),
            created_by_user_id=user_id,
        )
        workspace = Workspace(
            workspace_id=new_identifier("ws"),
            organization_id=organization.organization_id,
            name=workspace_name,
            slug=new_slug("workspace"),
        )
        self._repository.add(
            organization,
            workspace,
            OrganizationMembership(
                organization_id=organization.organization_id,
                user_id=user_id,
            ),
            WorkspaceMembership(
                workspace_id=workspace.workspace_id,
                user_id=user_id,
                role=WorkspaceRole.OWNER.value,
            ),
        )
        await self._repository.flush()
        cloned_fields = await self._field_repository.clone_published_catalog(
            source_workspace_id=DEFAULT_WORKSPACE_ID,
            target_workspace_id=workspace.workspace_id,
        )
        if cloned_fields == 0:
            raise WorkspaceConflictError(
                "默认 Workspace 尚未初始化已发布岗位领域目录"
            )
        return CreatedOrganization(organization, workspace)

    async def get_workspace(self, workspace_id: str) -> Workspace:
        workspace = await self._repository.get_workspace(workspace_id)
        if workspace is None:
            raise WorkspaceNotFoundError(workspace_id)
        return workspace

    async def update_workspace(
        self,
        workspace_id: str,
        *,
        name: str | None,
        reviewer_can_run_agent: bool | None,
    ) -> Workspace:
        workspace = await self._repository.get_workspace(
            workspace_id,
            for_update=True,
        )
        if workspace is None:
            raise WorkspaceNotFoundError(workspace_id)
        if name is not None:
            workspace.name = self._required_name(name)
        if reviewer_can_run_agent is not None:
            workspace.reviewer_can_run_agent = reviewer_can_run_agent
        return workspace

    async def delete_workspace(self, workspace_id: str) -> None:
        if workspace_id == DEFAULT_WORKSPACE_ID:
            raise WorkspaceConflictError("默认 Workspace 不能删除")
        workspace = await self._repository.get_workspace(
            workspace_id,
            for_update=True,
        )
        if workspace is None:
            raise WorkspaceNotFoundError(workspace_id)
        workspace.deleted_at = datetime.now(UTC)

    async def list_members(
        self,
        workspace_id: str,
    ) -> tuple[WorkspaceMemberRow, ...]:
        return await self._repository.list_workspace_members(workspace_id)

    async def change_member_role(
        self,
        workspace_id: str,
        user_id: str,
        role: WorkspaceRole,
    ) -> WorkspaceMembership:
        if role is WorkspaceRole.OWNER:
            raise WorkspaceConflictError("owner 只能通过所有权转让设置")
        membership = await self._repository.get_membership(
            workspace_id,
            user_id,
            for_update=True,
        )
        if membership is None:
            raise MembershipNotFoundError(user_id)
        if membership.role == WorkspaceRole.OWNER.value:
            raise WorkspaceConflictError("不能直接修改 owner 角色")
        membership.role = role.value
        return membership

    async def remove_member(self, workspace_id: str, user_id: str) -> None:
        membership = await self._repository.get_membership(
            workspace_id,
            user_id,
            for_update=True,
        )
        if membership is None:
            raise MembershipNotFoundError(user_id)
        if membership.role == WorkspaceRole.OWNER.value:
            raise WorkspaceConflictError("不能移除 owner，请先转让 Workspace")
        await self._repository.delete(membership)

    async def transfer_ownership(
        self,
        workspace_id: str,
        *,
        current_owner_user_id: str,
        target_user_id: str,
    ) -> None:
        if current_owner_user_id == target_user_id:
            raise WorkspaceConflictError("目标成员已经是 owner")
        current = await self._repository.get_membership(
            workspace_id,
            current_owner_user_id,
            for_update=True,
        )
        target = await self._repository.get_membership(
            workspace_id,
            target_user_id,
            for_update=True,
        )
        if current is None or current.role != WorkspaceRole.OWNER.value:
            raise WorkspaceConflictError("当前账号不是 Workspace owner")
        if target is None:
            raise MembershipNotFoundError(target_user_id)
        target_user = await self._repository.get_user(
            target_user_id,
            for_update=True,
        )
        if target_user is None:
            raise MembershipNotFoundError(target_user_id)
        if target_user.status != "active":
            raise WorkspaceConflictError("目标成员账号已禁用")
        current.role = WorkspaceRole.ADMIN.value
        await self._repository.flush()
        target.role = WorkspaceRole.OWNER.value

    async def invite_member(
        self,
        workspace_id: str,
        *,
        email: str,
        role: WorkspaceRole,
        invited_by_user_id: str,
    ) -> IssuedInvitation:
        if role is WorkspaceRole.OWNER:
            raise WorkspaceConflictError("邀请角色不能是 owner")
        email_normalized = normalize_email(email)
        user = await self._repository.get_user_by_email(email_normalized)
        if user is not None:
            membership = await self._repository.get_membership(
                workspace_id,
                user.user_id,
            )
            if membership is not None:
                raise WorkspaceConflictError("该用户已经是 Workspace 成员")
        now = datetime.now(UTC)
        raw_token = new_secret(32)
        invitation = await self._repository.upsert_invitation(
            invitation_id=new_identifier("inv"),
            workspace_id=workspace_id,
            email_normalized=email_normalized,
            role=role.value,
            token_hash=hash_secret(raw_token),
            invited_by_user_id=invited_by_user_id,
            expires_at=now
            + timedelta(seconds=self._settings.auth_invitation_ttl_seconds),
        )
        return IssuedInvitation(invitation, raw_token)

    async def create_api_key(
        self,
        workspace_id: str,
        *,
        name: str,
        role: WorkspaceRole,
        created_by_user_id: str,
        expires_at: datetime | None,
    ) -> IssuedApiKey:
        if role.value not in API_KEY_ROLES:
            raise WorkspaceConflictError("API Key 不能使用 owner 或 admin 角色")
        if expires_at is not None:
            if expires_at.tzinfo is None or expires_at <= datetime.now(UTC):
                raise WorkspaceConflictError(
                    "API Key 过期时间必须包含时区且晚于当前时间"
                )
        raw_token = f"ak_{new_secret(32)}"
        api_key = WorkspaceApiKey(
            api_key_id=new_identifier("key"),
            workspace_id=workspace_id,
            name=self._required_name(name),
            token_prefix=raw_token[:16],
            token_hash=hash_secret(raw_token),
            role=role.value,
            created_by_user_id=created_by_user_id,
            expires_at=expires_at,
        )
        self._repository.add(api_key)
        await self._repository.flush()
        return IssuedApiKey(api_key, raw_token)

    async def list_api_keys(
        self,
        workspace_id: str,
    ) -> tuple[WorkspaceApiKey, ...]:
        return await self._repository.list_api_keys(workspace_id)

    async def revoke_api_key(self, workspace_id: str, api_key_id: str) -> None:
        api_key = await self._repository.get_api_key(
            workspace_id,
            api_key_id,
            for_update=True,
        )
        if api_key is None:
            raise WorkspaceNotFoundError(api_key_id)
        if api_key.revoked_at is None:
            api_key.revoked_at = datetime.now(UTC)

    @staticmethod
    def _required_name(value: str) -> str:
        result = value.strip()
        if not result:
            raise WorkspaceConflictError("名称不能为空")
        return result


__all__ = [
    "CreatedOrganization",
    "IssuedApiKey",
    "IssuedInvitation",
    "MembershipNotFoundError",
    "WorkspaceConflictError",
    "WorkspaceNotFoundError",
    "WorkspaceService",
]
