import type { WorkspaceRole } from '../auth/api.ts'
import { workspaceRoleLabels } from '../auth/permissions.ts'
import type {
  ApiKeyRole,
  AssignableWorkspaceRole,
  CreateApiKeyInput,
  InviteMemberInput,
  WorkspaceApiKey,
  WorkspaceMember,
} from './types.ts'

export const assignableWorkspaceRoles: AssignableWorkspaceRole[] = [
  'admin',
  'data_manager',
  'reviewer',
  'analyst',
  'viewer',
]

export const apiKeyRoles: ApiKeyRole[] = [
  'data_manager',
  'reviewer',
  'analyst',
  'viewer',
]

export function getWorkspaceRoleLabel(role: string): string {
  return (
    workspaceRoleLabels[role as WorkspaceRole] ??
    `未知角色（${role || '空值'}）`
  )
}

export type ValidationResult<T> =
  | { ok: true; value: T }
  | { ok: false; errors: Record<string, string> }

/**
 * The server accepts any RFC-valid address; this only catches obviously
 * malformed input before a round trip, and never rejects what the server
 * would accept in a way the user cannot correct.
 */
function looksLikeEmail(value: string): boolean {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)
}

export function validateInviteForm(
  email: string,
  role: AssignableWorkspaceRole | '',
): ValidationResult<InviteMemberInput> {
  const errors: Record<string, string> = {}
  const trimmed = email.trim()

  if (!trimmed) {
    errors.email = '请填写受邀人邮箱'
  } else if (!looksLikeEmail(trimmed)) {
    errors.email = '邮箱格式不正确'
  }

  if (!role) {
    errors.role = '请选择成员角色'
  }

  if (Object.keys(errors).length > 0) return { ok: false, errors }

  return {
    ok: true,
    value: { email: trimmed, role: role as AssignableWorkspaceRole },
  }
}

export function validateApiKeyForm(
  name: string,
  role: ApiKeyRole | '',
  expiresAt: string,
): ValidationResult<CreateApiKeyInput> {
  const errors: Record<string, string> = {}
  const trimmedName = name.trim()
  const trimmedExpiry = expiresAt.trim()

  if (!trimmedName) {
    errors.name = '请填写密钥名称'
  } else if (trimmedName.length > 200) {
    errors.name = '密钥名称不能超过 200 个字符'
  }

  if (!role) {
    errors.role = '请选择密钥角色'
  }

  let expiresIso: string | undefined
  if (trimmedExpiry) {
    const parsed = new Date(trimmedExpiry)
    if (Number.isNaN(parsed.getTime())) {
      errors.expiresAt = '过期时间格式不正确'
    } else if (parsed.getTime() <= Date.now()) {
      errors.expiresAt = '过期时间必须晚于当前时间'
    } else {
      expiresIso = parsed.toISOString()
    }
  }

  if (Object.keys(errors).length > 0) return { ok: false, errors }

  return {
    ok: true,
    value: {
      name: trimmedName,
      role: role as ApiKeyRole,
      ...(expiresIso ? { expires_at: expiresIso } : {}),
    },
  }
}

export function validateWorkspaceName(
  name: string,
): ValidationResult<{ name: string }> {
  const trimmed = name.trim()
  if (!trimmed) {
    return { ok: false, errors: { name: '工作区名称不能为空' } }
  }
  if (trimmed.length > 200) {
    return { ok: false, errors: { name: '工作区名称不能超过 200 个字符' } }
  }
  return { ok: true, value: { name: trimmed } }
}

/** Deleting a workspace is irreversible, so require the exact name typed back. */
export function isDeleteConfirmationValid(
  typed: string,
  workspaceName: string,
): boolean {
  return typed.trim() === workspaceName.trim() && workspaceName.trim() !== ''
}

export function isApiKeyActive(
  key: WorkspaceApiKey,
  now: number = Date.now(),
): boolean {
  if (key.revoked_at) return false
  if (!key.expires_at) return true
  const expiry = Date.parse(key.expires_at)
  return Number.isNaN(expiry) ? true : expiry > now
}

export function describeApiKeyState(
  key: WorkspaceApiKey,
  now: number = Date.now(),
): string {
  if (key.revoked_at) return '已吊销'
  if (!key.expires_at) return '长期有效'
  const expiry = Date.parse(key.expires_at)
  if (Number.isNaN(expiry)) return '有效期未知'
  return expiry > now ? '有效' : '已过期'
}

/**
 * The owner cannot be demoted or removed through the member endpoints; the
 * server answers 409. Keeping the rule here means the row renders as
 * informational instead of offering an action that cannot succeed.
 */
export function canManageMember(member: WorkspaceMember): boolean {
  return member.role !== 'owner'
}

export function sortMembers(members: WorkspaceMember[]): WorkspaceMember[] {
  const rank: Record<WorkspaceRole, number> = {
    owner: 0,
    admin: 1,
    data_manager: 2,
    reviewer: 3,
    analyst: 4,
    viewer: 5,
  }
  return [...members].sort((left, right) => {
    const byRole = rank[left.role] - rank[right.role]
    if (byRole !== 0) return byRole
    return left.display_name.localeCompare(right.display_name, 'zh-CN')
  })
}

/**
 * The invitation endpoint returns a one-time token but no delivery channel;
 * the admin has to hand the link over out of band.
 */
export function buildInvitationLink(token: string, origin: string): string {
  return `${origin.replace(/\/+$/, '')}/accept-invitation?token=${encodeURIComponent(token)}`
}
