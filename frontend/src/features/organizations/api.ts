import { apiRequest } from '../../api/client.ts'
import type {
  DeleteOrganizationInput,
  CreateWorkspaceInput,
  OrganizationSummary,
  UpdateOrganizationInput,
  WorkspaceDetail,
} from './types.ts'

export function buildOrganizationPath(organizationId: string): string {
  return `/organizations/${encodeURIComponent(organizationId)}`
}

export function buildOrganizationWorkspacesPath(
  organizationId: string,
): string {
  return `/organizations/${encodeURIComponent(organizationId)}/workspaces`
}

export function getOrganizations(
  signal?: AbortSignal,
): Promise<OrganizationSummary[]> {
  return apiRequest<OrganizationSummary[]>('/organizations', { signal })
}

export function updateOrganization(
  organizationId: string,
  input: UpdateOrganizationInput,
  signal?: AbortSignal,
): Promise<OrganizationSummary> {
  return apiRequest<OrganizationSummary>(buildOrganizationPath(organizationId), {
    method: 'PATCH',
    body: JSON.stringify(input),
    signal,
  })
}

export function deleteOrganization(
  organizationId: string,
  input: DeleteOrganizationInput,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest(buildOrganizationPath(organizationId), {
    method: 'DELETE',
    body: JSON.stringify(input),
    responseType: 'empty',
    signal,
  })
}

/**
 * The caller owns the idempotency key so an ambiguous response can be retried
 * without accidentally creating a duplicate Workspace.
 */
export function createWorkspace(
  organizationId: string,
  input: CreateWorkspaceInput,
  options: { idempotencyKey: string; signal?: AbortSignal },
): Promise<WorkspaceDetail> {
  return apiRequest<WorkspaceDetail>(
    buildOrganizationWorkspacesPath(organizationId),
    {
      method: 'POST',
      headers: { 'Idempotency-Key': options.idempotencyKey },
      body: JSON.stringify(input),
      signal: options.signal,
    },
  )
}
