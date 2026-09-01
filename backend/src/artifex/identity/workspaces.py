from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
from typing import Literal

from artifex.core.settings import Settings
from artifex.identity.permissions import (
    OrganizationPermission,
    OrganizationRole,
    WorkspaceRole,
    organization_role_has_permission,
)
from artifex.identity.security import (
    hash_secret,
    new_identifier,
    new_secret,
    new_slug,
    normalize_email,
)
from artifex.models.identity import (
    API_KEY_ROLES,
    INVITE_LINK_ROLES,
    Organization,
    OrganizationAuditLog,
    OrganizationCreationIdempotency,
    OrganizationMembership,
    Workspace,
    WorkspaceApiKey,
    WorkspaceCreationIdempotency,
    WorkspaceInvitation,
    WorkspaceInviteLink,
    WorkspaceMembership,
)
from artifex.models.base import DEFAULT_ORGANIZATION_ID, DEFAULT_WORKSPACE_ID
from artifex.storage.postgres.audit import AuditLogRepository
from artifex.storage.postgres.fields import OccupationFieldRepository
from artifex.storage.postgres.identity import (
    IdentityRepository,
    OrganizationWorkspaceRow,
    WorkspaceMemberRow,
)


InvitationStatus = Literal["pending", "accepted", "revoked", "expired"]
InviteLinkStatus = Literal["active", "exhausted", "revoked", "expired"]


def invitation_status(
    invitation: WorkspaceInvitation,
    *,
    now: datetime,
) -> InvitationStatus:
    """把三个可空时间戳压成一个状态词。

    这是拉新看板唯一的口径：前端的转化统计按它分桶，接受流程按同样的条件放行，
    两边不能各算各的。
    """
    if invitation.accepted_at is not None:
        return "accepted"
    if invitation.revoked_at is not None:
        return "revoked"
    if invitation.expires_at <= now:
        return "expired"
    return "pending"


def invite_link_status(
    invite_link: WorkspaceInviteLink,
    *,
    now: datetime,
) -> InviteLinkStatus:
    if invite_link.revoked_at is not None:
        return "revoked"
    if invite_link.expires_at is not None and invite_link.expires_at <= now:
        return "expired"
    if invite_link.max_uses is not None and invite_link.used_count >= (
        invite_link.max_uses
    ):
        return "exhausted"
    return "active"


class WorkspaceNotFoundError(LookupError):
    pass


class OrganizationNotFoundError(LookupError):
    pass


class OrganizationPermissionDeniedError(PermissionError):
    pass


class OrganizationConflictError(ValueError):
    pass


class OrganizationIdempotencyConflictError(OrganizationConflictError):
    pass


class OrganizationRequestValidationError(ValueError):
    pass


class WorkspacePermissionDeniedError(PermissionError):
    pass


class MembershipNotFoundError(LookupError):
    pass


class WorkspaceConflictError(ValueError):
    pass


class WorkspaceIdempotencyConflictError(WorkspaceConflictError):
    pass


class WorkspaceRequestValidationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class CreatedOrganization:
    organization: Organization
    workspace: Workspace | None
    replayed: bool
    role: OrganizationRole


@dataclass(frozen=True, slots=True)
class CreatedWorkspace:
    workspace: Workspace
    replayed: bool
    role: WorkspaceRole


@dataclass(frozen=True, slots=True)
class OrganizationWorkspaceAccess:
    workspace: Workspace
    role: WorkspaceRole


@dataclass(frozen=True, slots=True)
class UserOrganizationAccess:
    organization: Organization
    role: OrganizationRole
    can_create_workspace: bool
    workspaces: tuple[OrganizationWorkspaceAccess, ...]


@dataclass(frozen=True, slots=True)
class IssuedInvitation:
    invitation: WorkspaceInvitation
    token: str


@dataclass(frozen=True, slots=True)
class IssuedInviteLink:
    invite_link: WorkspaceInviteLink
    code: str


@dataclass(frozen=True, slots=True)
class BatchInviteOutcome:
    """批量邀请里单个邮箱的结果。

    群发一旦有人失败就整批回滚，管理员只能靠肉眼二分找出是哪一个；所以这里逐条
    记账：成功的照常拿到令牌，失败的带着原因回去，两者在同一次响应里。
    """

    email: str
    invitation: WorkspaceInvitation | None
    token: str | None
    reason: str | None

    @property
    def issued(self) -> bool:
        return self.invitation is not None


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
        audit_repository: AuditLogRepository | None = None,
    ) -> None:
        self._repository = repository
        self._field_repository = field_repository
        self._settings = settings
        self._audit_repository = audit_repository

    async def list_for_user(
        self,
        user_id: str,
    ) -> tuple[OrganizationWorkspaceRow, ...]:
        return await self._repository.list_user_workspaces(user_id)

    async def list_organizations_for_user(
        self,
        user_id: str,
    ) -> tuple[UserOrganizationAccess, ...]:
        organizations = await self._repository.list_user_organizations(user_id)
        workspace_rows = await self._repository.list_user_workspaces(user_id)
        workspaces_by_organization: dict[str, list[OrganizationWorkspaceAccess]] = {}
        for row in workspace_rows:
            workspaces_by_organization.setdefault(
                row.organization.organization_id, []
            ).append(
                OrganizationWorkspaceAccess(
                    workspace=row.workspace,
                    role=WorkspaceRole(row.role),
                )
            )

        result: list[UserOrganizationAccess] = []
        for access in organizations:
            role = OrganizationRole(access.membership.role)
            result.append(
                UserOrganizationAccess(
                    organization=access.organization,
                    role=role,
                    can_create_workspace=organization_role_has_permission(
                        role,
                        OrganizationPermission.WORKSPACE_CREATE,
                    ),
                    workspaces=tuple(
                        workspaces_by_organization.get(
                            access.organization.organization_id,
                            (),
                        )
                    ),
                )
            )
        return tuple(result)

    async def create_organization(
        self,
        *,
        user_id: str,
        organization_name: str,
        workspace_name: str | None = None,
        idempotency_key: str | None = None,
        request_id: str | None = None,
    ) -> CreatedOrganization:
        organization_name = self._required_name(organization_name)
        normalized_workspace_name = (
            self._required_name(workspace_name) if workspace_name is not None else None
        )
        normalized_idempotency_key = self._optional_idempotency_key(idempotency_key)
        request_digest = self._organization_creation_digest(
            organization_name,
            normalized_workspace_name,
        )

        if normalized_idempotency_key is not None:
            await self._repository.lock_organization_creation(
                user_id,
                normalized_idempotency_key,
            )
            existing = (
                await self._repository.get_organization_creation_idempotency(
                    user_id,
                    normalized_idempotency_key,
                )
            )
            if existing is not None:
                if existing.request_digest != request_digest:
                    raise OrganizationIdempotencyConflictError(
                        "同一 Idempotency-Key 已用于不同的组织创建请求"
                    )
                organization = await self._repository.get_organization(
                    existing.organization_id,
                    include_deleted=True,
                )
                if organization is None or organization.deleted_at is not None:
                    raise OrganizationIdempotencyConflictError(
                        "该幂等请求创建的 Organization 已被删除"
                    )
                membership = await self._repository.get_organization_membership(
                    organization.organization_id,
                    user_id,
                )
                if membership is None:
                    raise OrganizationPermissionDeniedError(
                        organization.organization_id
                    )
                return CreatedOrganization(
                    organization=organization,
                    # The receipt deliberately identifies the Organization only.
                    # API callers load the current Workspace collection separately,
                    # so a renamed/deleted legacy first Workspace cannot break replay.
                    workspace=None,
                    replayed=True,
                    role=OrganizationRole(membership.role),
                )

        organization = Organization(
            organization_id=new_identifier("org"),
            name=organization_name,
            slug=new_slug("org"),
            created_by_user_id=user_id,
        )
        workspace = (
            Workspace(
                workspace_id=new_identifier("ws"),
                organization_id=organization.organization_id,
                name=normalized_workspace_name,
                slug=new_slug("workspace"),
            )
            if normalized_workspace_name is not None
            else None
        )
        instances: list[object] = [
            organization,
            OrganizationMembership(
                organization_id=organization.organization_id,
                user_id=user_id,
                role=OrganizationRole.OWNER.value,
            ),
        ]
        if workspace is not None:
            instances.extend(
                [
                    workspace,
                    WorkspaceMembership(
                        workspace_id=workspace.workspace_id,
                        user_id=user_id,
                        role=WorkspaceRole.OWNER.value,
                    ),
                ]
            )
        self._repository.add(*instances)
        await self._repository.flush()

        if workspace is not None:
            cloned_fields = await self._field_repository.clone_published_catalog(
                source_workspace_id=DEFAULT_WORKSPACE_ID,
                target_workspace_id=workspace.workspace_id,
            )
            if cloned_fields == 0:
                raise WorkspaceConflictError(
                    "默认 Workspace 尚未初始化已发布岗位领域目录"
                )

        if normalized_idempotency_key is not None:
            self._repository.add(
                OrganizationCreationIdempotency(
                    idempotency_id=new_identifier("oci"),
                    created_by_user_id=user_id,
                    idempotency_key=normalized_idempotency_key,
                    request_digest=request_digest,
                    organization_id=organization.organization_id,
                )
            )
        self._record_organization_audit(
            organization_id=organization.organization_id,
            actor_id=user_id,
            action="organization.created",
            before_data=None,
            after_data=self._organization_snapshot(organization),
            request_id=request_id,
        )
        if workspace is not None:
            self._record_organization_audit(
                organization_id=organization.organization_id,
                actor_id=user_id,
                action="workspace.created",
                before_data=None,
                after_data=self._workspace_snapshot(workspace),
                request_id=request_id,
            )
            if self._audit_repository is not None:
                self._repository.set_workspace_scope(workspace.workspace_id)
                self._audit_repository.record_workspace_created(
                    workspace_id=workspace.workspace_id,
                    organization_id=organization.organization_id,
                    name=workspace.name,
                    actor_id=user_id,
                    request_id=request_id,
                )
        await self._repository.flush()
        return CreatedOrganization(
            organization=organization,
            workspace=workspace,
            replayed=False,
            role=OrganizationRole.OWNER,
        )

    async def get_organization_for_user(
        self,
        organization_id: str,
        user_id: str,
    ) -> UserOrganizationAccess:
        organization = await self._repository.get_organization(organization_id)
        if organization is None:
            raise OrganizationNotFoundError(organization_id)
        membership = await self._repository.get_organization_membership(
            organization_id,
            user_id,
        )
        if membership is None:
            raise OrganizationNotFoundError(organization_id)
        role = OrganizationRole(membership.role)
        rows = await self._repository.list_organization_workspaces_for_user(
            organization_id,
            user_id,
        )
        return UserOrganizationAccess(
            organization=organization,
            role=role,
            can_create_workspace=organization_role_has_permission(
                role,
                OrganizationPermission.WORKSPACE_CREATE,
            ),
            workspaces=tuple(
                OrganizationWorkspaceAccess(
                    workspace=row.workspace,
                    role=WorkspaceRole(row.role),
                )
                for row in rows
            ),
        )

    async def update_organization(
        self,
        organization_id: str,
        user_id: str,
        *,
        name: str,
        request_id: str | None = None,
    ) -> UserOrganizationAccess:
        organization, membership = await self._locked_organization_access(
            organization_id,
            user_id,
        )
        role = OrganizationRole(membership.role)
        if not organization_role_has_permission(
            role,
            OrganizationPermission.ORGANIZATION_CONFIGURE,
        ):
            raise OrganizationPermissionDeniedError(organization_id)
        before_data = self._organization_snapshot(organization)
        organization.name = self._required_name(name)
        self._record_organization_audit(
            organization_id=organization_id,
            actor_id=user_id,
            action="organization.updated",
            before_data=before_data,
            after_data=self._organization_snapshot(organization),
            request_id=request_id,
        )
        await self._repository.flush()
        rows = await self._repository.list_organization_workspaces_for_user(
            organization_id,
            user_id,
        )
        return UserOrganizationAccess(
            organization=organization,
            role=role,
            can_create_workspace=organization_role_has_permission(
                role,
                OrganizationPermission.WORKSPACE_CREATE,
            ),
            workspaces=tuple(
                OrganizationWorkspaceAccess(row.workspace, WorkspaceRole(row.role))
                for row in rows
            ),
        )

    async def delete_organization(
        self,
        organization_id: str,
        user_id: str,
        *,
        confirmation_name: str,
        request_id: str | None = None,
    ) -> None:
        organization, membership = await self._locked_organization_access(
            organization_id,
            user_id,
        )
        role = OrganizationRole(membership.role)
        if not organization_role_has_permission(
            role,
            OrganizationPermission.ORGANIZATION_DELETE,
        ):
            raise OrganizationPermissionDeniedError(organization_id)
        if organization_id == DEFAULT_ORGANIZATION_ID:
            raise OrganizationConflictError("默认 Organization 不能删除")
        if confirmation_name.strip() != organization.name:
            raise OrganizationConflictError("确认名称与 Organization 名称不一致")
        active_workspaces = (
            await self._repository.count_active_organization_workspaces(
                organization_id
            )
        )
        if active_workspaces:
            raise OrganizationConflictError(
                "请先删除 Organization 下的所有有效 Workspace"
            )
        before_data = self._organization_snapshot(organization)
        organization.deleted_at = datetime.now(UTC)
        self._record_organization_audit(
            organization_id=organization_id,
            actor_id=user_id,
            action="organization.deleted",
            before_data=before_data,
            after_data=self._organization_snapshot(organization),
            request_id=request_id,
        )
        await self._repository.flush()

    async def create_workspace(
        self,
        *,
        organization_id: str,
        user_id: str,
        name: str,
        idempotency_key: str,
        request_id: str | None = None,
    ) -> CreatedWorkspace:
        workspace_name = self._required_name(name)
        normalized_idempotency_key = idempotency_key.strip()
        if not normalized_idempotency_key:
            raise WorkspaceRequestValidationError("Idempotency-Key 不能为空")
        if len(normalized_idempotency_key) > 200:
            raise WorkspaceRequestValidationError("Idempotency-Key 不能超过 200 个字符")

        organization = await self._repository.get_organization(
            organization_id,
            for_update=True,
        )
        if organization is None:
            raise OrganizationNotFoundError(organization_id)
        membership = await self._repository.get_organization_membership(
            organization_id,
            user_id,
            for_update=True,
        )
        if membership is None:
            # Do not let authenticated users distinguish a missing Organization
            # from one that exists in another tenant.
            raise OrganizationNotFoundError(organization_id)
        organization_role = OrganizationRole(membership.role)
        if not organization_role_has_permission(
            organization_role,
            OrganizationPermission.WORKSPACE_CREATE,
        ):
            raise OrganizationPermissionDeniedError(organization_id)

        request_digest = self._workspace_creation_digest(workspace_name)
        await self._repository.lock_workspace_creation(
            organization_id,
            user_id,
            normalized_idempotency_key,
        )
        existing = await self._repository.get_workspace_creation_idempotency(
            organization_id,
            user_id,
            normalized_idempotency_key,
        )
        if existing is not None:
            if existing.request_digest != request_digest:
                raise WorkspaceIdempotencyConflictError(
                    "同一 Idempotency-Key 已用于不同的创建请求"
                )
            workspace = await self._repository.get_workspace(
                existing.workspace_id,
                include_deleted=True,
            )
            if workspace is None or workspace.deleted_at is not None:
                raise WorkspaceIdempotencyConflictError(
                    "该幂等请求创建的 Workspace 已被删除"
                )
            current_membership = await self._repository.get_membership(
                workspace.workspace_id,
                user_id,
                for_update=True,
            )
            if current_membership is None:
                # The receipt remains durable after membership changes, but it
                # must not become a side channel for Workspace metadata.
                raise WorkspacePermissionDeniedError(workspace.workspace_id)
            return CreatedWorkspace(
                workspace=workspace,
                replayed=True,
                role=WorkspaceRole(current_membership.role),
            )

        workspace = Workspace(
            workspace_id=new_identifier("ws"),
            organization_id=organization.organization_id,
            name=workspace_name,
            slug=new_slug("workspace"),
        )
        self._repository.add(
            workspace,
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
            raise WorkspaceConflictError("默认 Workspace 尚未初始化已发布岗位领域目录")
        self._repository.add(
            WorkspaceCreationIdempotency(
                idempotency_id=new_identifier("wci"),
                organization_id=organization.organization_id,
                created_by_user_id=user_id,
                idempotency_key=normalized_idempotency_key,
                request_digest=request_digest,
                workspace_id=workspace.workspace_id,
            )
        )
        self._record_organization_audit(
            organization_id=organization.organization_id,
            actor_id=user_id,
            action="workspace.created",
            before_data=None,
            after_data=self._workspace_snapshot(workspace),
            request_id=request_id,
        )
        if self._audit_repository is not None:
            self._repository.set_workspace_scope(workspace.workspace_id)
            self._audit_repository.record_workspace_created(
                workspace_id=workspace.workspace_id,
                organization_id=organization.organization_id,
                name=workspace.name,
                actor_id=user_id,
                request_id=request_id,
            )
        await self._repository.flush()
        return CreatedWorkspace(
            workspace=workspace,
            replayed=False,
            role=WorkspaceRole.OWNER,
        )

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

    async def delete_workspace(
        self,
        workspace_id: str,
        *,
        user_id: str,
        request_id: str | None = None,
    ) -> None:
        if workspace_id == DEFAULT_WORKSPACE_ID:
            raise WorkspaceConflictError("默认 Workspace 不能删除")
        candidate = await self._repository.get_workspace(workspace_id)
        if candidate is None:
            raise WorkspaceNotFoundError(workspace_id)
        organization = await self._repository.get_organization(
            candidate.organization_id,
            for_update=True,
        )
        if organization is None:
            raise OrganizationNotFoundError(candidate.organization_id)
        workspace = await self._repository.get_workspace(
            workspace_id,
            for_update=True,
        )
        if workspace is None:
            raise WorkspaceNotFoundError(workspace_id)
        membership = await self._repository.get_membership(
            workspace_id,
            user_id,
            for_update=True,
        )
        if membership is None or membership.role != WorkspaceRole.OWNER.value:
            raise WorkspacePermissionDeniedError(workspace_id)
        deleted_at = datetime.now(UTC)
        workspace.deleted_at = deleted_at
        self._record_organization_audit(
            organization_id=workspace.organization_id,
            actor_id=user_id,
            action="workspace.deleted",
            before_data={**self._workspace_snapshot(workspace), "deleted_at": None},
            after_data=self._workspace_snapshot(workspace),
            request_id=request_id,
        )
        if self._audit_repository is not None:
            self._repository.set_workspace_scope(workspace.workspace_id)
            self._audit_repository.record_workspace_deleted(
                workspace_id=workspace.workspace_id,
                organization_id=workspace.organization_id,
                name=workspace.name,
                actor_id=user_id,
                deleted_at=deleted_at,
                request_id=request_id,
            )
        await self._repository.flush()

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
        await self._require_not_a_member(workspace_id, email_normalized)
        return await self._issue_invitation(
            workspace_id,
            email_normalized=email_normalized,
            role=role.value,
            invited_by_user_id=invited_by_user_id,
        )

    async def invite_members(
        self,
        workspace_id: str,
        *,
        emails: Sequence[str],
        role: WorkspaceRole,
        invited_by_user_id: str,
    ) -> tuple[BatchInviteOutcome, ...]:
        if role is WorkspaceRole.OWNER:
            raise WorkspaceConflictError("邀请角色不能是 owner")

        outcomes: list[BatchInviteOutcome] = []
        seen: set[str] = set()
        for email in emails:
            email_normalized = normalize_email(email)
            if email_normalized in seen:
                # 同一批里重复的邮箱不能各发一次：邮箱唯一约束会让后一次覆盖前一次，
                # 前一个令牌当场作废，而管理员手里却握着两条链接。
                outcomes.append(
                    BatchInviteOutcome(
                        email=email_normalized,
                        invitation=None,
                        token=None,
                        reason="本次名单中重复出现",
                    )
                )
                continue
            seen.add(email_normalized)
            try:
                await self._require_not_a_member(workspace_id, email_normalized)
            except WorkspaceConflictError as error:
                outcomes.append(
                    BatchInviteOutcome(
                        email=email_normalized,
                        invitation=None,
                        token=None,
                        reason=str(error),
                    )
                )
                continue
            issued = await self._issue_invitation(
                workspace_id,
                email_normalized=email_normalized,
                role=role.value,
                invited_by_user_id=invited_by_user_id,
            )
            outcomes.append(
                BatchInviteOutcome(
                    email=email_normalized,
                    invitation=issued.invitation,
                    token=issued.token,
                    reason=None,
                )
            )
        return tuple(outcomes)

    async def list_invitations(
        self,
        workspace_id: str,
    ) -> tuple[WorkspaceInvitation, ...]:
        return await self._repository.list_invitations(workspace_id)

    async def resend_invitation(
        self,
        workspace_id: str,
        invitation_id: str,
        *,
        invited_by_user_id: str,
    ) -> IssuedInvitation:
        invitation = await self._repository.get_invitation(
            workspace_id,
            invitation_id,
            for_update=True,
        )
        if invitation is None:
            raise WorkspaceNotFoundError(invitation_id)
        if invitation.accepted_at is not None:
            raise WorkspaceConflictError("邀请已被接受，无法重发")
        now = datetime.now(UTC)
        raw_token = new_secret(32)
        invitation.token_hash = hash_secret(raw_token)
        invitation.invited_by_user_id = invited_by_user_id
        invitation.expires_at = now + timedelta(
            seconds=self._settings.auth_invitation_ttl_seconds
        )
        # 重发同时也是撤销的撤销：链接重新发出去了，就不该再被当作已作废。
        invitation.revoked_at = None
        invitation.send_count += 1
        invitation.last_sent_at = now
        await self._repository.flush()
        return IssuedInvitation(invitation, raw_token)

    async def revoke_invitation(self, workspace_id: str, invitation_id: str) -> None:
        invitation = await self._repository.get_invitation(
            workspace_id,
            invitation_id,
            for_update=True,
        )
        if invitation is None:
            raise WorkspaceNotFoundError(invitation_id)
        if invitation.accepted_at is not None:
            raise WorkspaceConflictError("邀请已被接受，请改为移除成员")
        if invitation.revoked_at is None:
            invitation.revoked_at = datetime.now(UTC)

    async def create_invite_link(
        self,
        workspace_id: str,
        *,
        label: str,
        role: WorkspaceRole,
        max_uses: int | None,
        expires_at: datetime | None,
        created_by_user_id: str,
    ) -> IssuedInviteLink:
        raw_code = f"il_{new_secret(32)}"
        invite_link = WorkspaceInviteLink(
            invite_link_id=new_identifier("ilk"),
            workspace_id=workspace_id,
            label=self._required_name(label),
            code_hash=hash_secret(raw_code),
            code_prefix=raw_code[:16],
            role=self._required_invite_link_role(role),
            max_uses=self._required_max_uses(max_uses),
            expires_at=self._required_future_expiry(expires_at, subject="邀请码"),
            created_by_user_id=created_by_user_id,
        )
        self._repository.add(invite_link)
        await self._repository.flush()
        return IssuedInviteLink(invite_link, raw_code)

    async def list_invite_links(
        self,
        workspace_id: str,
    ) -> tuple[WorkspaceInviteLink, ...]:
        return await self._repository.list_invite_links(workspace_id)

    async def rotate_invite_link(
        self,
        workspace_id: str,
        invite_link_id: str,
    ) -> IssuedInviteLink:
        invite_link = await self._repository.get_invite_link(
            workspace_id,
            invite_link_id,
            for_update=True,
        )
        if invite_link is None:
            raise WorkspaceNotFoundError(invite_link_id)
        if invite_link.revoked_at is not None:
            # 吊销是终态：让它可以被轮换出来，等于给「已经作废」留了一个后门，
            # 审计上再也说不清某个时刻这条链接到底能不能用。
            raise WorkspaceConflictError("邀请码已吊销，请新建一条")
        raw_code = f"il_{new_secret(32)}"
        invite_link.code_hash = hash_secret(raw_code)
        invite_link.code_prefix = raw_code[:16]
        await self._repository.flush()
        return IssuedInviteLink(invite_link, raw_code)

    async def revoke_invite_link(
        self,
        workspace_id: str,
        invite_link_id: str,
    ) -> None:
        invite_link = await self._repository.get_invite_link(
            workspace_id,
            invite_link_id,
            for_update=True,
        )
        if invite_link is None:
            raise WorkspaceNotFoundError(invite_link_id)
        if invite_link.revoked_at is None:
            invite_link.revoked_at = datetime.now(UTC)

    async def _require_not_a_member(
        self,
        workspace_id: str,
        email_normalized: str,
    ) -> None:
        user = await self._repository.get_user_by_email(email_normalized)
        if user is None:
            return
        membership = await self._repository.get_membership(
            workspace_id,
            user.user_id,
        )
        if membership is not None:
            raise WorkspaceConflictError("该用户已经是 Workspace 成员")

    async def _issue_invitation(
        self,
        workspace_id: str,
        *,
        email_normalized: str,
        role: str,
        invited_by_user_id: str,
    ) -> IssuedInvitation:
        now = datetime.now(UTC)
        raw_token = new_secret(32)
        invitation = await self._repository.upsert_invitation(
            invitation_id=new_identifier("inv"),
            workspace_id=workspace_id,
            email_normalized=email_normalized,
            role=role,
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
        expires_at = self._required_future_expiry(expires_at, subject="API Key")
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

    async def _locked_organization_access(
        self,
        organization_id: str,
        user_id: str,
    ) -> tuple[Organization, OrganizationMembership]:
        organization = await self._repository.get_organization(
            organization_id,
            for_update=True,
        )
        if organization is None:
            raise OrganizationNotFoundError(organization_id)
        membership = await self._repository.get_organization_membership(
            organization_id,
            user_id,
            for_update=True,
        )
        if membership is None:
            # Organization IDs are not a tenant discovery mechanism.
            raise OrganizationNotFoundError(organization_id)
        return organization, membership

    def _record_organization_audit(
        self,
        *,
        organization_id: str,
        actor_id: str,
        action: str,
        before_data: dict[str, object] | None,
        after_data: dict[str, object] | None,
        request_id: str | None,
    ) -> None:
        self._repository.add(
            OrganizationAuditLog(
                audit_id=new_identifier("oaud"),
                organization_id=organization_id,
                actor_id=actor_id,
                action=action,
                before_data=before_data,
                after_data=after_data,
                request_id=request_id,
            )
        )

    @staticmethod
    def _organization_snapshot(organization: Organization) -> dict[str, object]:
        return {
            "organization_id": organization.organization_id,
            "name": organization.name,
            "slug": organization.slug,
            "deleted_at": (
                organization.deleted_at.isoformat()
                if organization.deleted_at is not None
                else None
            ),
        }

    @staticmethod
    def _workspace_snapshot(workspace: Workspace) -> dict[str, object]:
        return {
            "workspace_id": workspace.workspace_id,
            "organization_id": workspace.organization_id,
            "name": workspace.name,
            "slug": workspace.slug,
            "deleted_at": (
                workspace.deleted_at.isoformat()
                if workspace.deleted_at is not None
                else None
            ),
        }

    @staticmethod
    def _optional_idempotency_key(value: str | None) -> str | None:
        if value is None:
            return None
        result = value.strip()
        if not result:
            raise OrganizationRequestValidationError("Idempotency-Key 不能为空")
        if len(result) > 200:
            raise OrganizationRequestValidationError(
                "Idempotency-Key 不能超过 200 个字符"
            )
        return result

    @staticmethod
    def _required_name(value: str) -> str:
        result = value.strip()
        if not result:
            raise WorkspaceConflictError("名称不能为空")
        if len(result) > 200:
            raise WorkspaceConflictError("名称不能超过 200 个字符")
        return result

    @staticmethod
    def _organization_creation_digest(
        organization_name: str,
        workspace_name: str | None,
    ) -> str:
        payload = json.dumps(
            {
                "organization_name": organization_name,
                "workspace_name": workspace_name,
            },
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        return sha256(payload.encode("utf-8")).hexdigest()

    @staticmethod
    def _workspace_creation_digest(name: str) -> str:
        payload = json.dumps(
            {"name": name},
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        return sha256(payload.encode("utf-8")).hexdigest()

    @staticmethod
    def _required_invite_link_role(role: WorkspaceRole) -> str:
        if role.value not in INVITE_LINK_ROLES:
            raise WorkspaceConflictError("邀请码不能使用 owner 或 admin 角色")
        return role.value

    @staticmethod
    def _required_max_uses(value: int | None) -> int | None:
        if value is not None and value <= 0:
            raise WorkspaceConflictError("邀请码可用次数必须大于 0")
        return value

    @staticmethod
    def _required_future_expiry(
        value: datetime | None,
        *,
        subject: str,
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value <= datetime.now(UTC):
            raise WorkspaceConflictError(f"{subject} 过期时间必须包含时区且晚于当前时间")
        return value


__all__ = [
    "BatchInviteOutcome",
    "CreatedOrganization",
    "CreatedWorkspace",
    "InvitationStatus",
    "InviteLinkStatus",
    "IssuedApiKey",
    "IssuedInvitation",
    "IssuedInviteLink",
    "MembershipNotFoundError",
    "OrganizationConflictError",
    "OrganizationIdempotencyConflictError",
    "OrganizationNotFoundError",
    "OrganizationPermissionDeniedError",
    "OrganizationRequestValidationError",
    "OrganizationWorkspaceAccess",
    "UserOrganizationAccess",
    "WorkspaceConflictError",
    "WorkspaceIdempotencyConflictError",
    "WorkspaceNotFoundError",
    "WorkspacePermissionDeniedError",
    "WorkspaceRequestValidationError",
    "WorkspaceService",
    "invitation_status",
    "invite_link_status",
]
