import type { WorkspaceRole } from '../auth/api.ts'

/**
 * Mirrors AssignableWorkspaceRole in backend/src/artifex/identity/permissions.py.
 * Ownership moves through the transfer endpoint, so `owner` is never assignable
 * through the member-role endpoint.
 */
export type AssignableWorkspaceRole = Exclude<WorkspaceRole, 'owner'>

/** Mirrors ApiKeyRole: keys never carry owner or admin authority. */
export type ApiKeyRole = 'data_manager' | 'reviewer' | 'analyst' | 'viewer'

export type WorkspaceDetail = {
  workspace_id: string
  organization_id: string
  name: string
  slug: string
  reviewer_can_run_agent: boolean
  role: WorkspaceRole | null
}

export type WorkspaceMember = {
  user_id: string
  email: string
  display_name: string
  role: WorkspaceRole
  joined_at: string
}

export type WorkspaceInvitation = {
  invitation_id: string
  email: string
  role: AssignableWorkspaceRole
  token: string
  expires_at: string
}

/** Mirrors InvitationStatus in backend/src/artifex/identity/workspaces.py. */
export type WorkspaceInvitationStatus =
  | 'pending'
  | 'accepted'
  | 'revoked'
  | 'expired'

/**
 * The board row. It deliberately has no `token`: the plaintext is returned only
 * when an invitation is issued or resent, so listing it would turn a one-time
 * secret into something any member manager could read back at will.
 */
export type WorkspaceInvitationSummary = {
  invitation_id: string
  email: string
  role: AssignableWorkspaceRole
  status: WorkspaceInvitationStatus
  send_count: number
  invited_by_user_id: string
  expires_at: string
  last_sent_at: string
  created_at: string
  accepted_at: string | null
  revoked_at: string | null
}

export type BatchInvitationResult = {
  issued: WorkspaceInvitation[]
  skipped: { email: string; reason: string }[]
}

/** Mirrors InviteLinkRole: shareable codes never mint owners or admins. */
export type InviteLinkRole = 'data_manager' | 'reviewer' | 'analyst' | 'viewer'

/** Mirrors InviteLinkStatus in backend/src/artifex/identity/workspaces.py. */
export type InviteLinkStatus = 'active' | 'exhausted' | 'revoked' | 'expired'

export type WorkspaceInviteLink = {
  invite_link_id: string
  label: string
  code_prefix: string
  role: InviteLinkRole
  status: InviteLinkStatus
  max_uses: number | null
  used_count: number
  expires_at: string | null
  revoked_at: string | null
  last_used_at: string | null
  created_by_user_id: string
  created_at: string
}

/** The plaintext code comes back exactly once, at creation or rotation. */
export type WorkspaceInviteLinkCreated = WorkspaceInviteLink & {
  code: string
}

export type WorkspaceApiKey = {
  api_key_id: string
  name: string
  token_prefix: string
  role: ApiKeyRole
  expires_at: string | null
  revoked_at: string | null
  last_used_at: string | null
  created_at: string
}

/** The plaintext token is returned exactly once, at creation. */
export type WorkspaceApiKeyCreated = WorkspaceApiKey & {
  token: string
}

export type UpdateWorkspaceInput = {
  name?: string
  reviewer_can_run_agent?: boolean
}

export type InviteMemberInput = {
  email: string
  role: AssignableWorkspaceRole
}

export type InviteMembersBatchInput = {
  emails: string[]
  role: AssignableWorkspaceRole
}

export type CreateInviteLinkInput = {
  label: string
  role: InviteLinkRole
  max_uses?: number
  expires_at?: string
}

export type ChangeMemberRoleInput = {
  role: AssignableWorkspaceRole
}

export type TransferWorkspaceInput = {
  target_user_id: string
}

export type CreateApiKeyInput = {
  name: string
  role: ApiKeyRole
  expires_at?: string
}
