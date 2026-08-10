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
  completeOwnerBootstrap,
  getAuthMethods,
  getCurrentUser,
  loginWithPassword,
  logoutCurrentSession,
  type AuthMethods,
  type BootstrapCompleteInput,
  type CurrentUser,
  type LoginInput,
  type SessionData,
  type WorkspaceAccessItem,
} from './api'
import {
  clearSessionMetadata,
  readCookieValue,
  readSessionMetadata,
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
        message: '无法连接身份服务，请检查网络或稍后重试。',
      }
    }
    if (error.status === 404) {
      return {
        reason: 'not-supported',
        message: '当前后端版本尚未提供身份服务，不能建立真实登录会话。',
      }
    }
  }

  return {
    reason: 'service',
    message: '身份服务暂时不可用，请稍后重试。',
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [storage] = useState<SessionMetadataStorage | null>(getSessionStorage)
  const [initialMetadata] = useState(() => readSessionMetadata(storage))
  const csrfTokenRef = useRef<string | null>(
    readCookieValue(getDocumentCookies(), csrfCookieName) ??
      initialMetadata.csrfToken,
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
      applyRequestContext(csrfTokenRef.current, nextWorkspace)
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
      const cookieCsrfToken = readCookieValue(
        getDocumentCookies(),
        csrfCookieName,
      )
      if (cookieCsrfToken) {
        csrfTokenRef.current = cookieCsrfToken
        writeCsrfToken(storage, cookieCsrfToken)
      }
      setApiRequestContext({
        csrfToken: csrfTokenRef.current,
        workspaceId:
          currentWorkspaceRef.current?.workspace_id ??
          initialMetadata.workspaceId,
      })

      try {
        const nextAuthMethods = await getAuthMethods(controller.signal)
        if (controller.signal.aborted) return
        setAuthMethods(nextAuthMethods)

        if (nextAuthMethods.methods.length === 0) {
          setUser(null)
          setCurrentWorkspace(null)
          setUnavailable({
            reason: 'not-enabled',
            message: '当前运行环境没有启用任何登录方式，请联系系统管理员。',
          })
          setStatus('unavailable')
          return
        }

        try {
          const nextUser = await getCurrentUser(controller.signal)
          if (!controller.signal.aborted) hydrateAuthenticatedUser(nextUser)
        } catch (error) {
          if (controller.signal.aborted) return
          if (error instanceof ApiRequestError && error.status === 401) {
            clearAuthenticatedState()
            return
          }
          setUnavailable(getUnavailable(error))
          setStatus('unavailable')
        }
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
      writeCsrfToken(storage, session.csrf_token)
      applyRequestContext(session.csrf_token, null)
      setBootstrapSession(session)
      setUnavailable(null)

      if (session.requires_bootstrap_completion) {
        setUser(null)
        setCurrentWorkspace(null)
        setStatus('bootstrap-required')
        return
      }

      const nextUser = await getCurrentUser()
      hydrateAuthenticatedUser(nextUser)
    },
    [applyRequestContext, hydrateAuthenticatedUser, storage],
  )

  const completeBootstrap = useCallback(
    async (input: BootstrapCompleteInput) => {
      const session = await completeOwnerBootstrap(input)
      writeCsrfToken(storage, session.csrf_token)
      applyRequestContext(session.csrf_token, null)
      const nextUser = await getCurrentUser()
      hydrateAuthenticatedUser(nextUser)
    },
    [applyRequestContext, hydrateAuthenticatedUser, storage],
  )

  const switchWorkspace = useCallback(
    async (workspaceId: string) => {
      if (!user) return
      const nextWorkspace = user.workspaces.find(
        (workspace) => workspace.workspace_id === workspaceId,
      )
      if (!nextWorkspace) {
        throw new Error('当前账号无权访问该 Workspace。')
      }
      if (nextWorkspace.workspace_id === currentWorkspaceRef.current?.workspace_id) {
        return
      }

      setSwitchingWorkspaceId(workspaceId)
      try {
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
    } catch (error) {
      if (error instanceof ApiRequestError && error.status === 401) {
        clearAuthenticatedState()
        return
      }
      setIsLogoutPending(false)
      throw error
    }
  }, [clearAuthenticatedState])

  const retry = useCallback(async () => {
    await restore()
  }, [restore])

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
      switchWorkspace,
      logout,
      retry,
    ],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
