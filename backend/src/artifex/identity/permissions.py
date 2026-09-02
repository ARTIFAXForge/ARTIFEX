from __future__ import annotations

from enum import StrEnum


class OrganizationRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"


class OrganizationPermission(StrEnum):
    ORGANIZATION_READ = "organization.read"
    ORGANIZATION_CONFIGURE = "organization.configure"
    ORGANIZATION_DELETE = "organization.delete"
    MEMBER_MANAGE = "member.manage"
    WORKSPACE_CREATE = "workspace.create"


class WorkspaceRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    DATA_MANAGER = "data_manager"
    REVIEWER = "reviewer"
    ANALYST = "analyst"
    VIEWER = "viewer"


class AssignableWorkspaceRole(StrEnum):
    ADMIN = "admin"
    DATA_MANAGER = "data_manager"
    REVIEWER = "reviewer"
    ANALYST = "analyst"
    VIEWER = "viewer"


class ApiKeyRole(StrEnum):
    DATA_MANAGER = "data_manager"
    REVIEWER = "reviewer"
    ANALYST = "analyst"
    VIEWER = "viewer"


class InviteLinkRole(StrEnum):
    """一码多用的加入链接能授予的角色。

    取值当前与 ApiKeyRole 相同，但两者收窄的理由不同——API Key 是机器凭据，
    邀请码是群发凭据——复用同一个名字会让契约读者以为改一个就该改另一个。
    """

    DATA_MANAGER = "data_manager"
    REVIEWER = "reviewer"
    ANALYST = "analyst"
    VIEWER = "viewer"


class Permission(StrEnum):
    WORKSPACE_READ = "workspace.read"
    WORKSPACE_CONFIGURE = "workspace.configure"
    WORKSPACE_DELETE = "workspace.delete"
    WORKSPACE_TRANSFER = "workspace.transfer"
    MEMBER_MANAGE = "member.manage"
    DATA_READ = "data.read"
    DATA_MANAGE = "data.manage"
    CATALOG_READ = "catalog.read"
    CATALOG_EDIT = "catalog.edit"
    CATALOG_REVIEW = "catalog.review"
    KNOWLEDGE_REBUILD = "knowledge.rebuild"
    ANALYSIS_RUN = "analysis.run"
    AGENT_RUN = "agent.run"
    AGENT_CONFIGURE = "agent.configure"
    AUDIT_READ = "audit.read"
    API_KEY_MANAGE = "api_key.manage"


_ALL_ORGANIZATION_ROLES = frozenset(OrganizationRole)
_ORGANIZATION_OWNER_ADMIN = frozenset({OrganizationRole.OWNER, OrganizationRole.ADMIN})

ORGANIZATION_PERMISSION_ROLES: dict[
    OrganizationPermission, frozenset[OrganizationRole]
] = {
    OrganizationPermission.ORGANIZATION_READ: _ALL_ORGANIZATION_ROLES,
    OrganizationPermission.ORGANIZATION_CONFIGURE: _ORGANIZATION_OWNER_ADMIN,
    OrganizationPermission.ORGANIZATION_DELETE: frozenset({OrganizationRole.OWNER}),
    OrganizationPermission.MEMBER_MANAGE: _ORGANIZATION_OWNER_ADMIN,
    OrganizationPermission.WORKSPACE_CREATE: _ORGANIZATION_OWNER_ADMIN,
}

_ALL_ROLES = frozenset(WorkspaceRole)
_OWNER_ADMIN = frozenset({WorkspaceRole.OWNER, WorkspaceRole.ADMIN})
_DATA_EDITORS = frozenset(
    {WorkspaceRole.OWNER, WorkspaceRole.ADMIN, WorkspaceRole.DATA_MANAGER}
)

PERMISSION_ROLES: dict[Permission, frozenset[WorkspaceRole]] = {
    Permission.WORKSPACE_READ: _ALL_ROLES,
    Permission.WORKSPACE_CONFIGURE: _OWNER_ADMIN,
    Permission.WORKSPACE_DELETE: frozenset({WorkspaceRole.OWNER}),
    Permission.WORKSPACE_TRANSFER: frozenset({WorkspaceRole.OWNER}),
    Permission.MEMBER_MANAGE: _OWNER_ADMIN,
    Permission.DATA_READ: _ALL_ROLES,
    Permission.DATA_MANAGE: _DATA_EDITORS,
    Permission.CATALOG_READ: _ALL_ROLES,
    Permission.CATALOG_EDIT: _DATA_EDITORS,
    Permission.CATALOG_REVIEW: frozenset(
        {WorkspaceRole.OWNER, WorkspaceRole.ADMIN, WorkspaceRole.REVIEWER}
    ),
    Permission.KNOWLEDGE_REBUILD: _DATA_EDITORS,
    Permission.ANALYSIS_RUN: frozenset(
        {
            WorkspaceRole.OWNER,
            WorkspaceRole.ADMIN,
            WorkspaceRole.DATA_MANAGER,
            WorkspaceRole.REVIEWER,
            WorkspaceRole.ANALYST,
        }
    ),
    Permission.AGENT_RUN: frozenset(
        {
            WorkspaceRole.OWNER,
            WorkspaceRole.ADMIN,
            WorkspaceRole.DATA_MANAGER,
            WorkspaceRole.ANALYST,
        }
    ),
    Permission.AGENT_CONFIGURE: _OWNER_ADMIN,
    Permission.AUDIT_READ: _OWNER_ADMIN,
    Permission.API_KEY_MANAGE: _OWNER_ADMIN,
}


def organization_role_has_permission(
    role: OrganizationRole,
    permission: OrganizationPermission,
) -> bool:
    return role in ORGANIZATION_PERMISSION_ROLES[permission]


def role_has_permission(
    role: WorkspaceRole,
    permission: Permission,
    *,
    reviewer_can_run_agent: bool = False,
) -> bool:
    if (
        permission is Permission.AGENT_RUN
        and role is WorkspaceRole.REVIEWER
        and reviewer_can_run_agent
    ):
        return True
    return role in PERMISSION_ROLES[permission]


__all__ = [
    "ORGANIZATION_PERMISSION_ROLES",
    "PERMISSION_ROLES",
    "ApiKeyRole",
    "AssignableWorkspaceRole",
    "InviteLinkRole",
    "OrganizationPermission",
    "OrganizationRole",
    "Permission",
    "WorkspaceRole",
    "organization_role_has_permission",
    "role_has_permission",
]
