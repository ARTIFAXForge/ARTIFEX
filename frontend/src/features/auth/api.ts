import { apiRequest } from '../../api/client'

export type WorkspaceRole =
  | 'owner'
  | 'admin'
  | 'data_manager'
  | 'reviewer'
  | 'analyst'
  | 'viewer'

export type AuthMethodId = 'password' | 'feishu' | 'dingtalk' | 'wechat'

export type SSOProvider = Exclude<AuthMethodId, 'password'>

export type AuthMethodItem = {
  id: AuthMethodId
  type: 'local' | 'sso'
  display_name: string
}

export type AuthMethods = {
  methods: AuthMethodItem[]
}

export type SSOAuthorizationData = {
  provider: SSOProvider
  operation: 'login' | 'bind'
  authorization_url: string
  expires_at: string
}

export type SessionData = {
  user_id: string
  email: string | null
  display_name: string
  csrf_token: string
  expires_at: string
  requires_bootstrap_completion: boolean
}

export type WorkspaceAccessItem = {
  organization_id: string
  organization_name: string
  workspace_id: string
  workspace_name: string
  role: WorkspaceRole
  reviewer_can_run_agent: boolean
}

export type CurrentUser = {
  auth_kind: 'session' | 'development'
  user_id: string
  email: string | null
  display_name: string
  bootstrap_restricted: boolean
  workspaces: WorkspaceAccessItem[]
}

export type LoginInput = {
  email: string
  password: string
}

export type BootstrapCompleteInput = {
  email: string
  password: string
  display_name: string
  organization_name: string
  workspace_name: string
}

export type InvitationAcceptInput = {
  token: string
  password: string
  display_name: string
}

export type InviteLinkPreview = {
  workspace_name: string
  role: WorkspaceRole
  expires_at: string | null
}

export type InviteLinkJoinInput = {
  code: string
  email: string
  password: string
  display_name: string
}

export function getAuthMethods(signal?: AbortSignal) {
  return apiRequest<AuthMethods>('/auth/methods', {
    signal,
    suppressUnauthorizedHandler: true,
  })
}

export function authorizeSSOLogin(
  provider: SSOProvider,
  signal?: AbortSignal,
) {
  return apiRequest<SSOAuthorizationData>(
    `/auth/sso/${encodeURIComponent(provider)}/authorize`,
    { signal },
  )
}

export function loginWithPassword(input: LoginInput, signal?: AbortSignal) {
  return apiRequest<SessionData>('/auth/login', {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
    suppressUnauthorizedHandler: true,
  })
}

export function getCurrentUser(signal?: AbortSignal) {
  return apiRequest<CurrentUser>('/auth/me', {
    signal,
    suppressUnauthorizedHandler: true,
  })
}

export function completeOwnerBootstrap(
  input: BootstrapCompleteInput,
  signal?: AbortSignal,
) {
  return apiRequest<SessionData>('/auth/bootstrap/complete', {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  })
}

export function acceptWorkspaceInvitation(
  input: InvitationAcceptInput,
  signal?: AbortSignal,
) {
  return apiRequest<SessionData>('/auth/invitations/accept', {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
    suppressUnauthorizedHandler: true,
  })
}

/**
 * The code travels in the body, never the URL: it is a bearer credential, and a
 * query string ends up in gateway logs and browser history.
 */
export function previewWorkspaceInviteLink(code: string, signal?: AbortSignal) {
  return apiRequest<InviteLinkPreview>('/auth/invite-links/preview', {
    method: 'POST',
    body: JSON.stringify({ code }),
    signal,
    suppressUnauthorizedHandler: true,
  })
}

export function joinWorkspaceViaInviteLink(
  input: InviteLinkJoinInput,
  signal?: AbortSignal,
) {
  return apiRequest<SessionData>('/auth/invite-links/join', {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
    suppressUnauthorizedHandler: true,
  })
}

export function logoutCurrentSession(signal?: AbortSignal) {
  return apiRequest('/auth/logout', {
    method: 'POST',
    responseType: 'empty',
    signal,
  })
}
