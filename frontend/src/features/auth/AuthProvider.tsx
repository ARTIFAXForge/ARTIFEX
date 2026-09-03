import { clearAllRecentNavigationEntries } from '../../components/navigation/recentNavigation.ts'
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import {
  ApiRequestError,
  setApiRequestContext,
  setApiUnauthorizedHandler,
} from '../../api/client'
import {
  acceptWorkspaceInvitation,
  completeOwnerBootstrap,
  getAuthMethods,
  getCurrentUser,
  joinWorkspaceViaInviteLink,
  loginWithPassword,
  logoutCurrentSession,
  type AuthMethods,
  type BootstrapCompleteInput,
  type CurrentUser,
  type InvitationAcceptInput,
  type InviteLinkJoinInput,
  type LoginInput,
  type SessionData,
  type WorkspaceAccessItem,
} from './api'
import {
  clearSessionMetadata,
  normalizeCsrfToken,
  readCookieValue,
  readSessionMetadata,
  resolveAuthRestoreDecision,
  selectAccessibleWorkspace,
  writeCsrfToken,
  writeWorkspacePreference,
  type SessionMetadataStorage,
} from './authState'
import {
  AuthContext,
  type AuthContextValue,
  type AuthStatus,
  type AuthUnavailable,
} from './authContext'
import { authText } from './authText.ts'

const csrfCookieName =
  import.meta.env.VITE_AUTH_CSRF_COOKIE_NAME?.trim() || 'artifex_csrf'

function getSessionStorage(): SessionMetadataStorage | null {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

function getDocumentCookies(): string {
  try {
    return document.cookie
  } catch {
    return ''
  }
}

function getUnavailable(error: unknown): AuthUnavailable {
  if (error instanceof ApiRequestError) {
    if (error.status === 0) {
      return {
        reason: 'network',
        message: authText('无法连接身份服务，请检查网络或稍后重试。', 'Could not connect to the identity service. Check your network or try again later.'),
      }
    }
    if (error.status === 404) {
      return {
        reason: 'not-supported',
        message: authText('当前环境暂不支持登录。', 'Sign-in is not supported in this environment.'),
      }
    }
  }

  return {
    reason: 'service',
    message: authText('身份服务暂时不可用，请稍后重试。', 'The identity service is temporarily unavailable. Try again later.'),
  }
}

function getIssuedSessionUnavailable(error: unknown): AuthUnavailable {
  if (error instanceof ApiRequestError) {
    if (error.status === 401) {
      return {
        reason: 'session-recovery',
        message: authText(
          '身份服务已接受登录信息，但浏览器未能恢复新会话。请重新检查，或返回登录后重新登录。',
          'The identity service accepted the credentials, but the browser could not restore the new session. Check again or return to sign-in.',
        ),
      }
    }
    if (error.status === 0) {
      return {
        reason: 'session-recovery',
        message: authText(
          '登录会话已经建立，但暂时无法读取账号信息。请检查网络后重新检查，请勿重复提交。',
          'The session was created, but account information is temporarily unavailable. Check your network and try the status check again; do not resubmit.',
        ),
      }
    }
  }

  return {
    reason: 'session-recovery',
    message: authText(
      '登录会话已经建立，但账号信息暂时无法恢复。请重新检查，请勿重复提交。',
      'The session was created, but account information could not be restored. Check again; do not resubmit.',
    ),
  }
}

// 每次取用时才求值：模块级常量会把 authText 在首次导入时选定的语言固化下来，
// 之后切换语言这条提示仍是旧语言。
function missingCsrfUnavailable(): AuthUnavailable {
  return {
    reason: 'csrf-missing',
    message: authText(
      '登录会话有效，但浏览器缺少安全校验信息，暂时不能执行写操作。请重新检查，或返回登录后重新登录。',
      'The session is valid, but the browser is missing security verification data, so write actions are unavailable. Check again or return to sign-in.',
    ),
  }
}

// 每次取用时才求值：模块级常量会把 authText 在首次导入时选定的语言固化下来，
// 之后切换语言这条提示仍是旧语言。
function noAuthMethodsUnavailable(): AuthUnavailable {
  return {
    reason: 'not-enabled',
    message: authText('当前运行环境没有启用任何登录方式，请联系系统管理员。', 'No sign-in method is enabled in this environment. Contact the system administrator.'),
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [storage] = useState<SessionMetadataStorage | null>(getSessionStorage)
  const [initialMetadata] = useState(() => readSessionMetadata(storage))
  const csrfTokenRef = useRef<string | null>(
    normalizeCsrfToken(
      readCookieValue(getDocumentCookies(), csrfCookieName) ??
        initialMetadata.csrfToken,
    ),
  )
  const currentWorkspaceRef = useRef<WorkspaceAccessItem | null>(null)
  const restoreControllerRef = useRef<AbortController | null>(null)
  const [status, setStatus] = useState<AuthStatus>('checking')
  const [authMethods, setAuthMethods] = useState<AuthMethods | null>(null)
  const [user, setUser] = useState<CurrentUser | null>(null)
  const [bootstrapSession, setBootstrapSession] =
    useState<SessionData | null>(null)
  const [currentWorkspace, setCurrentWorkspace] =
    useState<WorkspaceAccessItem | null>(null)
  const [unavailable, setUnavailable] = useState<AuthUnavailable | null>(null)
  const [contextVersion, setContextVersion] = useState(0)
  const [switchingWorkspaceId, setSwitchingWorkspaceId] =
    useState<string | null>(null)
  const [isLogoutPending, setIsLogoutPending] = useState(false)

  const applyRequestContext = useCallback(
    (csrfToken: string | null, workspace: WorkspaceAccessItem | null) => {
      csrfTokenRef.current = csrfToken
      currentWorkspaceRef.current = workspace
      setApiRequestContext({
        csrfToken,
        workspaceId: workspace?.workspace_id ?? null,
      })
    },
    [],
  )

  const clearAuthenticatedState = useCallback(() => {
    restoreControllerRef.current?.abort()
    restoreControllerRef.current = null
    clearSessionMetadata(storage)
    applyRequestContext(null, null)
    setUser(null)
    setBootstrapSession(null)
    setCurrentWorkspace(null)
    setUnavailable(null)
    setSwitchingWorkspaceId(null)
    setIsLogoutPending(false)
    setContextVersion((version) => version + 1)
    setStatus('unauthenticated')
  }, [applyRequestContext, storage])

  const hydrateAuthenticatedUser = useCallback(
    (nextUser: CurrentUser) => {
      const storedWorkspaceId = readSessionMetadata(
        storage,
      ).workspaceId
      const nextWorkspace = selectAccessibleWorkspace(
        nextUser,
        storedWorkspaceId,
      )

      setUser(nextUser)
      setBootstrapSession(null)
      setCurrentWorkspace(nextWorkspace)
      writeWorkspacePreference(
        storage,
        nextWorkspace?.workspace_id ?? null,
      )
      applyRequestContext(
        nextUser.auth_kind === 'development' ? null : csrfTokenRef.current,
        nextWorkspace,
      )
      setUnavailable(null)
      setContextVersion((version) => version + 1)
      setStatus(
        nextUser.bootstrap_restricted
          ? 'bootstrap-required'
          : 'authenticated',
      )
    },
    [applyRequestContext, storage],
  )

  const adoptIssuedSession = useCallback(
    async (session: SessionData) => {
      const csrfToken = normalizeCsrfToken(session.csrf_token)

      setUser(null)
      setCurrentWorkspace(null)
      setBootstrapSession(session)
      setUnavailable(null)
      applyRequestContext(csrfToken, null)

      if (!csrfToken) {
        setUnavailable(missingCsrfUnavailable())
        setStatus('unavailable')
        return
      }

      writeCsrfToken(storage, csrfToken)
      if (session.requires_bootstrap_completion) {
        setStatus('bootstrap-required')
        return
      }

      setStatus('checking')
      try {
        const nextUser = await getCurrentUser()
        hydrateAuthenticatedUser(nextUser)
      } catch (error) {
        setUnavailable(getIssuedSessionUnavailable(error))
        setStatus('unavailable')
      }
    },
    [applyRequestContext, hydrateAuthenticatedUser, storage],
  )

  const restore = useCallback(
    async (externalSignal?: AbortSignal) => {
      restoreControllerRef.current?.abort()
      const controller = new AbortController()
      restoreControllerRef.current = controller
      const abortFromExternal = () => controller.abort()
      externalSignal?.addEventListener('abort', abortFromExternal, {
        once: true,
      })

      setStatus('checking')
      setUnavailable(null)
      const cookieCsrfToken = normalizeCsrfToken(
        readCookieValue(getDocumentCookies(), csrfCookieName),
      )
      if (cookieCsrfToken) {
        csrfTokenRef.current = cookieCsrfToken
        writeCsrfToken(storage, cookieCsrfToken)
      } else {
        csrfTokenRef.current = normalizeCsrfToken(csrfTokenRef.current)
      }
      setApiRequestContext({
        csrfToken: csrfTokenRef.current,
        workspaceId:
          currentWorkspaceRef.current?.workspace_id ??
          initialMetadata.workspaceId,
      })

      try {
        const [authMethodsResult, currentUserResult] =
          await Promise.allSettled([
            getAuthMethods(controller.signal),
            getCurrentUser(controller.signal),
          ] as const)
        if (controller.signal.aborted) return

        if (authMethodsResult.status === 'fulfilled') {
          setAuthMethods(authMethodsResult.value)
        } else if (currentUserResult.status === 'rejected') {
          setAuthMethods(null)
        }

        const decision = resolveAuthRestoreDecision(
          authMethodsResult,
          currentUserResult,
        )
        if (decision.type === 'authenticated') {
          if (
            decision.user.auth_kind !== 'development' &&
            !normalizeCsrfToken(csrfTokenRef.current)
          ) {
            applyRequestContext(null, null)
            setUser(null)
            setBootstrapSession(null)
            setCurrentWorkspace(null)
            setUnavailable(missingCsrfUnavailable())
            setStatus('unavailable')
            return
          }
          hydrateAuthenticatedUser(decision.user)
          return
        }

        if (decision.type === 'unauthenticated') {
          clearAuthenticatedState()
          return
        }

        if (decision.type === 'not-enabled') {
          clearAuthenticatedState()
          setUnavailable(noAuthMethodsUnavailable())
          setStatus('unavailable')
          return
        }

        if (decision.clearSession) {
          clearAuthenticatedState()
        }
        setUnavailable(getUnavailable(decision.error))
        setStatus('unavailable')
      } catch (error) {
        if (controller.signal.aborted) return
        setAuthMethods(null)
        setUnavailable(getUnavailable(error))
        setStatus('unavailable')
      } finally {
        externalSignal?.removeEventListener('abort', abortFromExternal)
        if (restoreControllerRef.current === controller) {
          restoreControllerRef.current = null
        }
      }
    },
    [
      applyRequestContext,
      clearAuthenticatedState,
      hydrateAuthenticatedUser,
      initialMetadata.workspaceId,
      storage,
    ],
  )

  useEffect(() => {
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      void restore(controller.signal)
    }, 0)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [restore])

  useEffect(() => {
    setApiUnauthorizedHandler(clearAuthenticatedState)
    return () => setApiUnauthorizedHandler(null)
  }, [clearAuthenticatedState])

  const login = useCallback(
    async (input: LoginInput) => {
      const session = await loginWithPassword(input)
      await adoptIssuedSession(session)
    },
    [adoptIssuedSession],
  )

  const completeBootstrap = useCallback(
    async (input: BootstrapCompleteInput) => {
      const session = await completeOwnerBootstrap(input)
      await adoptIssuedSession(session)
    },
    [adoptIssuedSession],
  )

  const acceptInvitation = useCallback(
    async (input: InvitationAcceptInput) => {
      const session = await acceptWorkspaceInvitation(input)
      await adoptIssuedSession(session)
    },
    [adoptIssuedSession],
  )

  const joinViaInviteLink = useCallback(
    async (input: InviteLinkJoinInput) => {
      const session = await joinWorkspaceViaInviteLink(input)
      await adoptIssuedSession(session)
    },
    [adoptIssuedSession],
  )

  const switchWorkspace = useCallback(
    async (workspaceId: string) => {
      if (!user) return
      if (workspaceId === currentWorkspaceRef.current?.workspace_id) return

      setSwitchingWorkspaceId(workspaceId)
      try {
        let nextUser = user
        let nextWorkspace = nextUser.workspaces.find(
          (workspace) => workspace.workspace_id === workspaceId,
        )

        // A newly created Workspace is not present in the render-time /auth/me
        // snapshot yet. Refresh only when needed, then switch the authoritative
        // context without issuing the creation request again.
        if (!nextWorkspace) {
          nextUser = await getCurrentUser()
          nextWorkspace = nextUser.workspaces.find(
            (workspace) => workspace.workspace_id === workspaceId,
          )
        }
        if (!nextWorkspace) {
          throw new Error(authText('当前账号无权访问该工作区。', 'This account does not have access to the workspace.'))
        }

        setUser(nextUser)
        applyRequestContext(csrfTokenRef.current, nextWorkspace)
        writeWorkspacePreference(storage, workspaceId)
        setCurrentWorkspace(nextWorkspace)
        setContextVersion((version) => version + 1)
      } finally {
        setSwitchingWorkspaceId(null)
      }
    },
    [applyRequestContext, storage, user],
  )

  const logout = useCallback(async () => {
    setIsLogoutPending(true)
    try {
      await logoutCurrentSession()
      clearAuthenticatedState()
      clearAllRecentNavigationEntries()
    } catch (error) {
      if (error instanceof ApiRequestError && error.status === 401) {
        clearAuthenticatedState()
        clearAllRecentNavigationEntries()
        return
      }
      setIsLogoutPending(false)
      throw error
    }
  }, [clearAuthenticatedState])

  const retry = useCallback(async () => {
    await restore()
  }, [restore])

  const restartAuthentication = useCallback(async () => {
    restoreControllerRef.current?.abort()
    clearAuthenticatedState()
    setStatus('checking')

    const controller = new AbortController()
    restoreControllerRef.current = controller
    try {
      const nextAuthMethods = await getAuthMethods(controller.signal)
      if (controller.signal.aborted) return
      setAuthMethods(nextAuthMethods)
      if (nextAuthMethods.methods.length === 0) {
        setUnavailable(noAuthMethodsUnavailable())
        setStatus('unavailable')
        return
      }
      setStatus('unauthenticated')
    } catch (error) {
      if (controller.signal.aborted) return
      setAuthMethods(null)
      setUnavailable(getUnavailable(error))
      setStatus('unavailable')
    } finally {
      if (restoreControllerRef.current === controller) {
        restoreControllerRef.current = null
      }
    }
  }, [clearAuthenticatedState])

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      authMethods,
      user,
      bootstrapSession,
      currentWorkspace,
      unavailable,
      contextVersion,
      switchingWorkspaceId,
      isLogoutPending,
      login,
      completeBootstrap,
      acceptInvitation,
      joinViaInviteLink,
      restartAuthentication,
      switchWorkspace,
      logout,
      retry,
    }),
    [
      status,
      authMethods,
      user,
      bootstrapSession,
      currentWorkspace,
      unavailable,
      contextVersion,
      switchingWorkspaceId,
      isLogoutPending,
      login,
      completeBootstrap,
      acceptInvitation,
      joinViaInviteLink,
      restartAuthentication,
      switchWorkspace,
      logout,
      retry,
    ],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
