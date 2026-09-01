import type { WorkspaceRole } from '../auth/api.ts'
import { workspaceRoleLabels } from '../auth/permissions.ts'
import type {
  ApiKeyRole,
  AssignableWorkspaceRole,
  CreateApiKeyInput,
  CreateInviteLinkInput,
  InviteLinkRole,
  InviteLinkStatus,
  InviteMemberInput,
  InviteMembersBatchInput,
  WorkspaceApiKey,
  WorkspaceInvitationStatus,
  WorkspaceInvitationSummary,
  WorkspaceInviteLink,
  WorkspaceMember,
} from './types.ts'
import {
  createWorkspaceIdempotencyKey,
  validateWorkspaceName as validateSharedWorkspaceName,
} from '../organizations/workspaceCreation.ts'

export { createWorkspaceIdempotencyKey }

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

export const inviteLinkRoles: InviteLinkRole[] = [
  'data_manager',
  'reviewer',
  'analyst',
  'viewer',
]

/** Mirrors INVITE_BATCH_MAX_EMAILS in backend/src/artifex/api/schemas/workspace.py. */
export const INVITE_BATCH_MAX_EMAILS = 50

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
  const result = validateSharedWorkspaceName(name)
  if (!result.ok && result.reason === 'required') {
    return { ok: false, errors: { name: '工作区名称不能为空' } }
  }
  if (!result.ok) {
    return { ok: false, errors: { name: '工作区名称不能超过 200 个字符' } }
  }
  return result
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

/** The multi-use counterpart: one code, handed to a whole group. */
export function buildInviteLinkUrl(code: string, origin: string): string {
  return `${origin.replace(/\/+$/, '')}/join?code=${encodeURIComponent(code)}`
}

export const invitationStatusLabels: Record<WorkspaceInvitationStatus, string> = {
  pending: '待接受',
  accepted: '已加入',
  expired: '已过期',
  revoked: '已撤销',
}

export const inviteLinkStatusLabels: Record<InviteLinkStatus, string> = {
  active: '可用',
  exhausted: '名额已满',
  expired: '已过期',
  revoked: '已吊销',
}

export type InvitationFunnel = {
  total: number
  pending: number
  accepted: number
  expired: number
  revoked: number
  /** Share of issued invitations that turned into members, 0–1. */
  acceptanceRate: number
  /** Sends per invitation; above 1 means people had to be chased. */
  averageSends: number
}

/**
 * Derived on the client from the same rows the board renders.
 *
 * A dedicated stats endpoint would compute this from the same table, so the
 * only thing it would buy is a second place for the two numbers to disagree.
 */
export function summariseInvitationFunnel(
  invitations: WorkspaceInvitationSummary[],
): InvitationFunnel {
  const counts = { pending: 0, accepted: 0, expired: 0, revoked: 0 }
  let sends = 0
  for (const invitation of invitations) {
    counts[invitation.status] += 1
    sends += invitation.send_count
  }
  const total = invitations.length
  /*
   * Revoked invitations are excluded from the denominator: they were pulled
   * back by an admin, so counting them as "did not convert" would punish good
   * hygiene and make the rate drift down every time someone tidies the list.
   */
  const decidable = total - counts.revoked
  return {
    total,
    ...counts,
    acceptanceRate: decidable === 0 ? 0 : counts.accepted / decidable,
    averageSends: total === 0 ? 0 : sends / total,
  }
}

export function formatPercentage(value: number): string {
  return `${Math.round(value * 100)}%`
}

/** Only a pending or expired invitation can still be chased or pulled back. */
export function canActOnInvitation(
  invitation: WorkspaceInvitationSummary,
): boolean {
  return invitation.status !== 'accepted'
}

export function canRotateInviteLink(link: WorkspaceInviteLink): boolean {
  return link.status !== 'revoked'
}

export function describeInviteLinkUsage(link: WorkspaceInviteLink): string {
  if (link.max_uses === null) return `${link.used_count} 次 / 不限`
  return `${link.used_count} 次 / ${link.max_uses}`
}

/**
 * Accepts whatever an admin pastes out of a spreadsheet or chat window:
 * newlines, commas, semicolons, spaces, and the trailing separator that always
 * comes with a copied column.
 */
export function parseEmailList(raw: string): string[] {
  const seen = new Set<string>()
  const result: string[] = []
  for (const candidate of raw.split(/[\s,;]+/)) {
    const trimmed = candidate.trim()
    if (!trimmed) continue
    const key = trimmed.toLowerCase()
    if (seen.has(key)) continue
    seen.add(key)
    result.push(trimmed)
  }
  return result
}

export function validateBatchInviteForm(
  raw: string,
  role: AssignableWorkspaceRole | '',
): ValidationResult<InviteMembersBatchInput> {
  const errors: Record<string, string> = {}
  const emails = parseEmailList(raw)

  if (emails.length === 0) {
    errors.emails = '请至少填写一个受邀人邮箱'
  } else if (emails.length > INVITE_BATCH_MAX_EMAILS) {
    errors.emails = `一次最多邀请 ${INVITE_BATCH_MAX_EMAILS} 人，当前 ${emails.length} 人`
  } else {
    const malformed = emails.filter((email) => !looksLikeEmail(email))
    if (malformed.length > 0) {
      errors.emails = `以下邮箱格式不正确：${malformed.slice(0, 3).join('、')}${
        malformed.length > 3 ? ` 等 ${malformed.length} 个` : ''
      }`
    }
  }

  if (!role) {
    errors.role = '请选择成员角色'
  }

  if (Object.keys(errors).length > 0) return { ok: false, errors }

  return { ok: true, value: { emails, role: role as AssignableWorkspaceRole } }
}

export function validateInviteLinkForm(
  label: string,
  role: InviteLinkRole | '',
  maxUses: string,
  expiresAt: string,
): ValidationResult<CreateInviteLinkInput> {
  const errors: Record<string, string> = {}
  const trimmedLabel = label.trim()
  const trimmedMaxUses = maxUses.trim()
  const trimmedExpiry = expiresAt.trim()

  if (!trimmedLabel) {
    errors.label = '请填写用途标签'
  } else if (trimmedLabel.length > 200) {
    errors.label = '用途标签不能超过 200 个字符'
  }

  if (!role) {
    errors.role = '请选择加入角色'
  }

  let parsedMaxUses: number | undefined
  if (trimmedMaxUses) {
    const value = Number(trimmedMaxUses)
    if (!Number.isInteger(value) || value < 1 || value > 1000) {
      errors.maxUses = '可用次数需为 1–1000 的整数，留空表示不限'
    } else {
      parsedMaxUses = value
    }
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
      label: trimmedLabel,
      role: role as InviteLinkRole,
      ...(parsedMaxUses === undefined ? {} : { max_uses: parsedMaxUses }),
      ...(expiresIso ? { expires_at: expiresIso } : {}),
    },
  }
}
