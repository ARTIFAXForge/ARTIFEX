import type {
  AuthMethods,
  CurrentUser,
  SSOAuthorizationData,
  SSOProvider,
  WorkspaceAccessItem,
} from './api'

export const AUTH_CSRF_STORAGE_KEY = 'artifex.auth.csrf-token'
export const AUTH_WORKSPACE_STORAGE_KEY = 'artifex.auth.workspace-id'
export const AUTH_SSO_REDIRECT_STORAGE_KEY = 'artifex.auth.sso-redirect'
export const AUTH_SSO_REDIRECT_MAX_AGE_MS = 15 * 60 * 1000

export type SessionMetadataStorage = Pick<
  Storage,
  'getItem' | 'setItem' | 'removeItem'
>

export type SSOLoginFeedback = {
  message: string
  tone: 'error'
}

export type AuthRestoreDecision =
  | { type: 'authenticated'; user: CurrentUser }
  | { type: 'unauthenticated' }
  | { type: 'not-enabled' }
  | { type: 'unavailable'; error: unknown; clearSession: boolean }

const ssoErrorMessages: Record<string, string> = {
  AUTH_METHOD_DISABLED: '该登录方式当前未启用，请刷新后选择其他方式。',
  EXPIRED_SSO_STATE: '第三方登录请求已过期，请重新发起。',
  INVALID_SSO_STATE: '第三方登录请求已失效，请重新发起。',
  SSO_AUTHORIZATION_FAILED: '第三方授权未完成，请重新尝试。',
  SSO_IDENTITY_ALREADY_BOUND: '该第三方账号已经绑定其他账号。',
  SSO_IDENTITY_CONFLICT: '该第三方账号无法用于当前账号登录。',
  SSO_STATE_ALREADY_USED: '该第三方登录请求已经使用，请重新发起。',
  SSO_TOKEN_EXCHANGE_FAILED: '第三方登录服务暂时不可用，请稍后重试。',
  SSO_USERINFO_FAILED: '暂时无法读取第三方账号信息，请稍后重试。',
  UNSUPPORTED_SSO_PROVIDER: '当前不支持该第三方登录方式。',
}

const ssoAuthorizationHosts: Record<SSOProvider, string> = {
  feishu: 'accounts.feishu.cn',
  dingtalk: 'login.dingtalk.com',
  wechat: 'open.weixin.qq.com',
}

const ssoCallbackParameters = [
  'sso_result',
  'operation',
  'provider',
  'error',
] as const

function hasStatusCode(error: unknown, status: number): boolean {
  return (
    typeof error === 'object' &&
    error !== null &&
    'status' in error &&
    error.status === status
  )
}

export function resolveAuthRestoreDecision(
  authMethodsResult: PromiseSettledResult<AuthMethods>,
  currentUserResult: PromiseSettledResult<CurrentUser>,
): AuthRestoreDecision {
  if (currentUserResult.status === 'fulfilled') {
    return { type: 'authenticated', user: currentUserResult.value }
  }

  if (!hasStatusCode(currentUserResult.reason, 401)) {
    return {
      type: 'unavailable',
      error: currentUserResult.reason,
      clearSession: false,
    }
  }

  if (authMethodsResult.status === 'rejected') {
    return {
      type: 'unavailable',
      error: authMethodsResult.reason,
      clearSession: true,
    }
  }

  if (authMethodsResult.value.methods.length === 0) {
    return { type: 'not-enabled' }
  }

  return { type: 'unauthenticated' }
}

export function resolveSafeAppRedirect(
  search: string,
  origin = 'http://localhost',
): string {
  const redirect = new URLSearchParams(search).get('redirect')

  if (
    !redirect ||
    !redirect.startsWith('/') ||
    redirect.startsWith('//') ||
    redirect.includes('\\')
  ) {
    return '/app'
  }

  try {
    const target = new URL(redirect, origin)
    if (
      target.origin !== origin ||
      (target.pathname !== '/agent-test' &&
        target.pathname !== '/app' &&
        !target.pathname.startsWith('/app/'))
    ) {
      return '/app'
    }
    return `${target.pathname}${target.search}${target.hash}`
  } catch {
    return '/app'
  }
}

export function buildLoginHref(target: string): string {
  return `/login?redirect=${encodeURIComponent(target)}`
}

export function readCookieValue(
  cookieHeader: string,
  cookieName: string,
): string | null {
  const normalizedName = cookieName.trim()
  if (!normalizedName) return null

  for (const entry of cookieHeader.split(';')) {
    const normalizedEntry = entry.trim()
    const separator = normalizedEntry.indexOf('=')
    if (separator < 0) continue
    if (normalizedEntry.slice(0, separator) !== normalizedName) continue

    const value = normalizedEntry.slice(separator + 1)
    try {
      return decodeURIComponent(value)
    } catch {
      return value
    }
  }

  return null
}

export function writePendingSSORedirect(
  storage: SessionMetadataStorage | null,
  target: string,
  origin = 'http://localhost',
  now = Date.now(),
) {
  const safeTarget = resolveSafeAppRedirect(
    `?redirect=${encodeURIComponent(target)}`,
    origin,
  )

  try {
    storage?.setItem(
      AUTH_SSO_REDIRECT_STORAGE_KEY,
      JSON.stringify({ target: safeTarget, created_at: now }),
    )
  } catch {
    // The backend callback still defaults to /app when storage is unavailable.
  }
}

export function consumePendingSSORedirect(
  storage: SessionMetadataStorage | null,
  origin = 'http://localhost',
  now = Date.now(),
): string | null {
  let rawValue: string | null

  try {
    rawValue = storage?.getItem(AUTH_SSO_REDIRECT_STORAGE_KEY) ?? null
    storage?.removeItem(AUTH_SSO_REDIRECT_STORAGE_KEY)
  } catch {
    return null
  }

  if (!rawValue) return null

  try {
    const pending = JSON.parse(rawValue) as {
      target?: unknown
      created_at?: unknown
    }
    if (
      typeof pending.target !== 'string' ||
      typeof pending.created_at !== 'number' ||
      !Number.isFinite(pending.created_at) ||
      pending.created_at > now + 60_000 ||
      now - pending.created_at > AUTH_SSO_REDIRECT_MAX_AGE_MS
    ) {
      return null
    }

    return resolveSafeAppRedirect(
      `?redirect=${encodeURIComponent(pending.target)}`,
      origin,
    )
  } catch {
    return null
  }
}

export function isSuccessfulSSOLogin(search: string): boolean {
  const parameters = new URLSearchParams(search)
  return (
    parameters.get('sso_result') === 'success' &&
    parameters.get('operation') === 'login'
  )
}

export function getSSOLoginFeedback(search: string): SSOLoginFeedback | null {
  const parameters = new URLSearchParams(search)
  const result = parameters.get('sso_result')

  if (result === 'error') {
    const code = parameters.get('error') ?? ''
    return {
      tone: 'error',
      message:
        ssoErrorMessages[code] ?? '第三方登录未完成，请重新尝试。',
    }
  }

  if (result === 'success' && parameters.get('operation') === 'login') {
    return {
      tone: 'error',
      message: '第三方授权已完成，但登录会话未能恢复，请重新登录。',
    }
  }

  return null
}

export function clearSSOCallbackParameters(
  search: string,
  preservedRedirect?: string | null,
): string {
  const parameters = new URLSearchParams(search)
  for (const parameter of ssoCallbackParameters) {
    parameters.delete(parameter)
  }
  if (preservedRedirect) {
    parameters.set('redirect', preservedRedirect)
  }

  const nextSearch = parameters.toString()
  return nextSearch ? `?${nextSearch}` : ''
}

export function resolveSSOAuthorizationUrl(
  authorization: SSOAuthorizationData,
  expectedProvider: SSOProvider,
  origin = 'http://localhost',
  now = Date.now(),
): string {
  if (
    authorization.provider !== expectedProvider ||
    authorization.operation !== 'login'
  ) {
    throw new Error('身份服务返回了不匹配的第三方登录信息。')
  }

  const expiresAt = Date.parse(authorization.expires_at)
  if (!Number.isFinite(expiresAt) || expiresAt <= now) {
    throw new Error('第三方登录请求已经过期，请重新发起。')
  }

  const target = new URL(authorization.authorization_url, origin)
  if (
    target.protocol !== 'https:' ||
    target.hostname !== ssoAuthorizationHosts[expectedProvider] ||
    (target.port !== '' && target.port !== '443') ||
    target.username !== '' ||
    target.password !== ''
  ) {
    throw new Error('身份服务返回了不安全的第三方登录地址。')
  }

  return target.href
}

export function normalizeCsrfToken(
  token: string | null | undefined,
): string | null {
  const normalizedToken = token?.trim()
  return normalizedToken || null
}

export function selectAccessibleWorkspace(
  user: CurrentUser,
  preferredWorkspaceId: string | null,
): WorkspaceAccessItem | null {
  if (preferredWorkspaceId) {
    const preferred = user.workspaces.find(
      (workspace) => workspace.workspace_id === preferredWorkspaceId,
    )
    if (preferred) return preferred
  }

  return user.workspaces[0] ?? null
}

export function readSessionMetadata(
  storage: SessionMetadataStorage | null,
): { csrfToken: string | null; workspaceId: string | null } {
  if (!storage) return { csrfToken: null, workspaceId: null }

  try {
    return {
      csrfToken: storage.getItem(AUTH_CSRF_STORAGE_KEY),
      workspaceId: storage.getItem(AUTH_WORKSPACE_STORAGE_KEY),
    }
  } catch {
    return { csrfToken: null, workspaceId: null }
  }
}

export function writeCsrfToken(
  storage: SessionMetadataStorage | null,
  csrfToken: string,
) {
  try {
    storage?.setItem(AUTH_CSRF_STORAGE_KEY, csrfToken)
  } catch {
    // A private browsing policy may disable Web Storage. The in-memory token
    // still keeps the current page usable.
  }
}

export function writeWorkspacePreference(
  storage: SessionMetadataStorage | null,
  workspaceId: string | null,
) {
  try {
    if (workspaceId) {
      storage?.setItem(AUTH_WORKSPACE_STORAGE_KEY, workspaceId)
    } else {
      storage?.removeItem(AUTH_WORKSPACE_STORAGE_KEY)
    }
  } catch {
    // Workspace preference is optional and never establishes authentication.
  }
}

export function clearSessionMetadata(storage: SessionMetadataStorage | null) {
  try {
    storage?.removeItem(AUTH_CSRF_STORAGE_KEY)
    storage?.removeItem(AUTH_WORKSPACE_STORAGE_KEY)
  } catch {
    // Clearing client hints is best effort; the HttpOnly server cookie remains
    // the only source of session truth.
  }
}
