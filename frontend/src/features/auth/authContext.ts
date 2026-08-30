import { createContext, useContext } from 'react'
import type {
  AuthMethods,
  BootstrapCompleteInput,
  CurrentUser,
  InvitationAcceptInput,
  InviteLinkJoinInput,
  LoginInput,
  SessionData,
  WorkspaceAccessItem,
} from './api'

export type AuthStatus =
  | 'checking'
  | 'unauthenticated'
  | 'authenticated'
  | 'bootstrap-required'
  | 'unavailable'

export type AuthUnavailableReason =
  | 'not-supported'
  | 'not-enabled'
  | 'network'
  | 'service'
  | 'session-recovery'
  | 'csrf-missing'

export type AuthUnavailable = {
  reason: AuthUnavailableReason
  message: string
}

export type AuthContextValue = {
  status: AuthStatus
  authMethods: AuthMethods | null
  user: CurrentUser | null
  bootstrapSession: SessionData | null
  currentWorkspace: WorkspaceAccessItem | null
  unavailable: AuthUnavailable | null
  contextVersion: number
  switchingWorkspaceId: string | null
  isLogoutPending: boolean
  login: (input: LoginInput) => Promise<void>
  completeBootstrap: (input: BootstrapCompleteInput) => Promise<void>
  acceptInvitation: (input: InvitationAcceptInput) => Promise<void>
  joinViaInviteLink: (input: InviteLinkJoinInput) => Promise<void>
  restartAuthentication: () => Promise<void>
  switchWorkspace: (workspaceId: string) => Promise<void>
  logout: () => Promise<void>
  retry: () => Promise<void>
}

export const AuthContext = createContext<AuthContextValue | null>(null)

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext)
  if (!value) {
    throw new Error('useAuth 必须在 AuthProvider 内使用。')
  }
  return value
}
