import { apiRequest } from '../../api/client.ts'
import type {
  ChangeMemberRoleInput,
  CreateApiKeyInput,
  InviteMemberInput,
  TransferWorkspaceInput,
  UpdateWorkspaceInput,
  WorkspaceApiKey,
  WorkspaceApiKeyCreated,
  WorkspaceDetail,
  WorkspaceInvitation,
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
  ChangeMemberRoleInput,
  CreateApiKeyInput,
  InviteMemberInput,
  TransferWorkspaceInput,
  UpdateWorkspaceInput,
  WorkspaceApiKey,
  WorkspaceApiKeyCreated,
  WorkspaceDetail,
  WorkspaceInvitation,
  WorkspaceMember,
} from './types.ts'
