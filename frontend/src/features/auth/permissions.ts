import type { WorkspaceRole } from './api.ts'

/**
 * Mirrors `backend/src/artifex/identity/permissions.py`.
 *
 * The server is the only authority: every route is guarded by
 * `@require_workspace(Permission.X)` and re-checks the principal. This table
 * exists so the interface can converge before a request is sent, instead of
 * offering controls that are guaranteed to answer 403.
 *
 * `GET /auth/me` currently returns the role plus the workspace-level
 * `reviewer_can_run_agent` exception, so the matrix has to be duplicated here.
 * Once the server sends an explicit permission list the lookup below should
 * read it instead, and this table can be deleted.
 */
export type Permission =
  | 'workspace.read'
  | 'workspace.configure'
  | 'workspace.delete'
  | 'workspace.transfer'
  | 'member.manage'
  | 'data.read'
  | 'data.manage'
  | 'catalog.read'
  | 'catalog.edit'
  | 'catalog.review'
  | 'knowledge.rebuild'
  | 'analysis.run'
  | 'agent.run'
  | 'agent.configure'
  | 'audit.read'
  | 'api_key.manage'

export const workspaceRoles: readonly WorkspaceRole[] = [
  'owner',
  'admin',
  'data_manager',
  'reviewer',
  'analyst',
  'viewer',
]

const allRoles = workspaceRoles
const ownerAdmin: readonly WorkspaceRole[] = ['owner', 'admin']
const dataEditors: readonly WorkspaceRole[] = ['owner', 'admin', 'data_manager']

export const permissionRoles: Record<Permission, readonly WorkspaceRole[]> = {
  'workspace.read': allRoles,
  'workspace.configure': ownerAdmin,
  'workspace.delete': ['owner'],
  'workspace.transfer': ['owner'],
  'member.manage': ownerAdmin,
  'data.read': allRoles,
  'data.manage': dataEditors,
  'catalog.read': allRoles,
  'catalog.edit': dataEditors,
  'catalog.review': ['owner', 'admin', 'reviewer'],
  'knowledge.rebuild': dataEditors,
  'analysis.run': ['owner', 'admin', 'data_manager', 'reviewer', 'analyst'],
  'agent.run': ['owner', 'admin', 'data_manager', 'analyst'],
  'agent.configure': ownerAdmin,
  'audit.read': ownerAdmin,
  'api_key.manage': ownerAdmin,
}

export type WorkspacePermissionOverrides = {
  reviewerCanRunAgent?: boolean
}

export function roleHasPermission(
  role: WorkspaceRole | null | undefined,
  permission: Permission,
  overrides: WorkspacePermissionOverrides = {},
): boolean {
  if (!role) return false
  if (
    permission === 'agent.run'
    && role === 'reviewer'
    && overrides.reviewerCanRunAgent === true
  ) {
    return true
  }
  return permissionRoles[permission].includes(role)
}

export function rolesWithPermission(
  permission: Permission,
): readonly WorkspaceRole[] {
  return permissionRoles[permission]
}

export const workspaceRoleLabels: Record<WorkspaceRole, string> = {
  owner: '所有者',
  admin: '管理员',
  data_manager: '数据管理员',
  reviewer: '审核员',
  analyst: '分析师',
  viewer: '只读成员',
}

/**
 * Explains why a control is unavailable, so a disabled button can say which
 * roles may use it rather than leaving the user to guess.
 */
export const workspaceRoleLabelsEn: Record<WorkspaceRole, string> = {
  owner: 'Owner',
  admin: 'Admin',
  data_manager: 'Data manager',
  reviewer: 'Reviewer',
  analyst: 'Analyst',
  viewer: 'Viewer',
}

export function describeMissingPermission(
  permission: Permission,
  english = false,
): string {
  if (english) {
    const labels = permissionRoles[permission]
      .map((role) => workspaceRoleLabelsEn[role])
      .join(', ')
    return `Your current role does not have this permission; only ${labels} can perform this action.`
  }
  const labels = permissionRoles[permission]
    .map((role) => workspaceRoleLabels[role])
    .join('、')
  return `当前角色没有该权限，仅 ${labels} 可执行此操作。`
}
