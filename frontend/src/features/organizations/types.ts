import type { WorkspaceRole } from '../auth/api.ts'

export type OrganizationRole = 'owner' | 'admin' | 'member'

export type WorkspaceDetail = {
  workspace_id: string
  organization_id: string
  name: string
  slug: string
  reviewer_can_run_agent: boolean
  role: WorkspaceRole | null
}

export type OrganizationWorkspaceSummary = Omit<WorkspaceDetail, 'role'> & {
  role: WorkspaceRole
}

/** Mirrors OrganizationData from GET /organizations. */
export type OrganizationSummary = {
  organization_id: string
  name: string
  slug: string
  role: OrganizationRole
  can_create_workspace: boolean
  /** Only workspaces the current user can access, never the full org directory. */
  workspaces: OrganizationWorkspaceSummary[]
}

/** Mirrors CreateWorkspaceRequest for an existing Organization. */
export type CreateWorkspaceInput = {
  name: string
}

/** Mirrors the organization-only POST /organizations contract. */
export type CreateOrganizationInput = {
  organization_name: string
}

export type CreateOrganizationData = {
  organization: OrganizationSummary
}

export type UpdateOrganizationInput = {
  name: string
}

export type DeleteOrganizationInput = {
  confirmation_name: string
}
