import { apiRequest } from '../../api/client.ts'
export {
  buildOrganizationWorkspacesPath,
  createWorkspace,
  getOrganizations,
} from '../organizations/api.ts'
import type {
  BatchInvitationResult,
  ChangeMemberRoleInput,
  CreateApiKeyInput,
  CreateInviteLinkInput,
  InviteMemberInput,
  InviteMembersBatchInput,
  TransferWorkspaceInput,
  UpdateWorkspaceInput,
  WorkspaceApiKey,
  WorkspaceApiKeyCreated,
  WorkspaceDetail,
  WorkspaceInvitation,
  WorkspaceInvitationSummary,
  WorkspaceInviteLink,
  WorkspaceInviteLinkCreated,
  WorkspaceMember,
} from './types.ts'

function workspacePath(workspaceId: string): string {
  return `/workspaces/${encodeURIComponent(workspaceId)}`
}

export function buildWorkspacePath(workspaceId: string): string {
  return workspacePath(workspaceId)
}

export function buildMembersPath(workspaceId: string): string {
  return `${workspacePath(workspaceId)}/members`
}

export function buildMemberPath(
  workspaceId: string,
  userId: string,
): string {
  return `${buildMembersPath(workspaceId)}/${encodeURIComponent(userId)}`
}

export function buildInvitationsPath(workspaceId: string): string {
  return `${workspacePath(workspaceId)}/invitations`
}

export function buildInvitationPath(
  workspaceId: string,
  invitationId: string,
): string {
  return `${buildInvitationsPath(workspaceId)}/${encodeURIComponent(invitationId)}`
}

export function buildInviteLinksPath(workspaceId: string): string {
  return `${workspacePath(workspaceId)}/invite-links`
}

export function buildInviteLinkPath(
  workspaceId: string,
  inviteLinkId: string,
): string {
  return `${buildInviteLinksPath(workspaceId)}/${encodeURIComponent(inviteLinkId)}`
}

export function buildApiKeysPath(workspaceId: string): string {
  return `${workspacePath(workspaceId)}/api-keys`
}

export function buildApiKeyPath(
  workspaceId: string,
  apiKeyId: string,
): string {
  return `${buildApiKeysPath(workspaceId)}/${encodeURIComponent(apiKeyId)}`
}

export function getWorkspace(
  workspaceId: string,
  signal?: AbortSignal,
): Promise<WorkspaceDetail> {
  return apiRequest<WorkspaceDetail>(workspacePath(workspaceId), { signal })
}

export function updateWorkspace(
  workspaceId: string,
  input: UpdateWorkspaceInput,
  signal?: AbortSignal,
): Promise<WorkspaceDetail> {
  return apiRequest<WorkspaceDetail>(workspacePath(workspaceId), {
    method: 'PATCH',
    body: JSON.stringify(input),
    signal,
  })
}

export function deleteWorkspace(
  workspaceId: string,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest(workspacePath(workspaceId), {
    method: 'DELETE',
    responseType: 'empty',
    signal,
  })
}

export function transferWorkspace(
  workspaceId: string,
  input: TransferWorkspaceInput,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest(`${workspacePath(workspaceId)}/transfer`, {
    method: 'POST',
    body: JSON.stringify(input),
    responseType: 'empty',
    signal,
  })
}

export function getWorkspaceMembers(
  workspaceId: string,
  signal?: AbortSignal,
): Promise<WorkspaceMember[]> {
  return apiRequest<WorkspaceMember[]>(buildMembersPath(workspaceId), { signal })
}

export function inviteWorkspaceMember(
  workspaceId: string,
  input: InviteMemberInput,
  signal?: AbortSignal,
): Promise<WorkspaceInvitation> {
  return apiRequest<WorkspaceInvitation>(buildInvitationsPath(workspaceId), {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  })
}

export function getWorkspaceInvitations(
  workspaceId: string,
  signal?: AbortSignal,
): Promise<WorkspaceInvitationSummary[]> {
  return apiRequest<WorkspaceInvitationSummary[]>(
    buildInvitationsPath(workspaceId),
    { signal },
  )
}

export function inviteWorkspaceMembersInBatch(
  workspaceId: string,
  input: InviteMembersBatchInput,
  signal?: AbortSignal,
): Promise<BatchInvitationResult> {
  return apiRequest<BatchInvitationResult>(
    `${buildInvitationsPath(workspaceId)}/batch`,
    {
      method: 'POST',
      body: JSON.stringify(input),
      signal,
    },
  )
}

export function resendWorkspaceInvitation(
  workspaceId: string,
  invitationId: string,
  signal?: AbortSignal,
): Promise<WorkspaceInvitation> {
  return apiRequest<WorkspaceInvitation>(
    `${buildInvitationPath(workspaceId, invitationId)}/resend`,
    { method: 'POST', signal },
  )
}

export function revokeWorkspaceInvitation(
  workspaceId: string,
  invitationId: string,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest(buildInvitationPath(workspaceId, invitationId), {
    method: 'DELETE',
    responseType: 'empty',
    signal,
  })
}

export function getWorkspaceInviteLinks(
  workspaceId: string,
  signal?: AbortSignal,
): Promise<WorkspaceInviteLink[]> {
  return apiRequest<WorkspaceInviteLink[]>(buildInviteLinksPath(workspaceId), {
    signal,
  })
}

export function createWorkspaceInviteLink(
  workspaceId: string,
  input: CreateInviteLinkInput,
  signal?: AbortSignal,
): Promise<WorkspaceInviteLinkCreated> {
  return apiRequest<WorkspaceInviteLinkCreated>(
    buildInviteLinksPath(workspaceId),
    {
      method: 'POST',
      body: JSON.stringify(input),
      signal,
    },
  )
}

export function rotateWorkspaceInviteLink(
  workspaceId: string,
  inviteLinkId: string,
  signal?: AbortSignal,
): Promise<WorkspaceInviteLinkCreated> {
  return apiRequest<WorkspaceInviteLinkCreated>(
    `${buildInviteLinkPath(workspaceId, inviteLinkId)}/rotate`,
    { method: 'POST', signal },
  )
}

export function revokeWorkspaceInviteLink(
  workspaceId: string,
  inviteLinkId: string,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest(buildInviteLinkPath(workspaceId, inviteLinkId), {
    method: 'DELETE',
    responseType: 'empty',
    signal,
  })
}

export function changeWorkspaceMemberRole(
  workspaceId: string,
  userId: string,
  input: ChangeMemberRoleInput,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest(buildMemberPath(workspaceId, userId), {
    method: 'PATCH',
    body: JSON.stringify(input),
    responseType: 'empty',
    signal,
  })
}

export function removeWorkspaceMember(
  workspaceId: string,
  userId: string,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest(buildMemberPath(workspaceId, userId), {
    method: 'DELETE',
    responseType: 'empty',
    signal,
  })
}

export function getWorkspaceApiKeys(
  workspaceId: string,
  signal?: AbortSignal,
): Promise<WorkspaceApiKey[]> {
  return apiRequest<WorkspaceApiKey[]>(buildApiKeysPath(workspaceId), { signal })
}

export function createWorkspaceApiKey(
  workspaceId: string,
  input: CreateApiKeyInput,
  signal?: AbortSignal,
): Promise<WorkspaceApiKeyCreated> {
  return apiRequest<WorkspaceApiKeyCreated>(buildApiKeysPath(workspaceId), {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  })
}

export function revokeWorkspaceApiKey(
  workspaceId: string,
  apiKeyId: string,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest(buildApiKeyPath(workspaceId, apiKeyId), {
    method: 'DELETE',
    responseType: 'empty',
    signal,
  })
}

export type {
  ApiKeyRole,
  AssignableWorkspaceRole,
  BatchInvitationResult,
  ChangeMemberRoleInput,
  CreateApiKeyInput,
  CreateInviteLinkInput,
  CreateWorkspaceInput,
  InviteLinkRole,
  InviteLinkStatus,
  InviteMemberInput,
  InviteMembersBatchInput,
  OrganizationSummary,
  TransferWorkspaceInput,
  UpdateWorkspaceInput,
  WorkspaceApiKey,
  WorkspaceApiKeyCreated,
  WorkspaceDetail,
  WorkspaceInvitation,
  WorkspaceInvitationStatus,
  WorkspaceInvitationSummary,
  WorkspaceInviteLink,
  WorkspaceInviteLinkCreated,
  WorkspaceMember,
} from './types.ts'
