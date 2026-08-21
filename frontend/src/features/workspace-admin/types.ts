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
