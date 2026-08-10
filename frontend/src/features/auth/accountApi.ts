import { apiRequest } from '../../api/client.ts'
import type {
  SSOAuthorizationData,
  SSOProvider,
  WorkspaceRole,
} from './api.ts'

export const SSO_BINDING_PENDING_STORAGE_KEY =
  'artifex.auth.sso-binding-pending'
export const SSO_BINDING_PENDING_MAX_AGE_MS = 15 * 60 * 1000

export type AccountStorage = Pick<
  Storage,
  'getItem' | 'setItem' | 'removeItem'
>

export type SSOIdentitySummary = {
  display_name: string | null
  bound_at: string
}

export type SSOIdentityItem = {
  provider: SSOProvider
  display_name: string
  enabled: boolean
  bound: boolean
  identity: SSOIdentitySummary | null
}

export type SSOIdentitiesData = {
  identities: SSOIdentityItem[]
}

export type SSOUnbindData = {
  provider: SSOProvider
  removed: boolean
}

export type CreateOrganizationInput = {
  organization_name: string
  workspace_name: string
}

export type OrganizationWorkspace = {
  workspace_id: string
  organization_id: string
  name: string
  slug: string
  reviewer_can_run_agent: boolean
  role: WorkspaceRole | null
}

export type CreatedOrganization = {
  organization_id: string
  name: string
  slug: string
  workspaces: OrganizationWorkspace[]
}

export type CreateOrganizationData = {
  organization: CreatedOrganization
}

export type CreateOrganizationValues = {
  organizationName: string
  workspaceName: string
}

export type CreateOrganizationErrors = Partial<
  Record<keyof CreateOrganizationValues, string>
>

export type CreateOrganizationValidation =
  | {
      valid: true
      input: CreateOrganizationInput
      errors: Record<string, never>
    }
  | {
      valid: false
      input: null
      errors: CreateOrganizationErrors
    }

export type SSOBindingFeedback = {
  tone: 'success' | 'error'
  provider: SSOProvider
  message: string
}

export type SSOBindingCallbackResult = {
  feedback: SSOBindingFeedback | null
  verificationProvider: SSOProvider | null
  nextSearch: string
}

const ssoAuthorizationHosts: Record<SSOProvider, string> = {
  feishu: 'accounts.feishu.cn',
  dingtalk: 'login.dingtalk.com',
  wechat: 'open.weixin.qq.com',
}

const ssoProviderLabels: Record<SSOProvider, string> = {
  feishu: '飞书',
  dingtalk: '钉钉',
  wechat: '微信',
}

const ssoBindingErrorMessages: Record<string, string> = {
  AUTH_METHOD_DISABLED: '该登录方式当前未启用，请选择其他方式。',
  EXPIRED_SSO_STATE: '绑定请求已过期，请重新发起。',
  INVALID_SSO_STATE: '绑定请求已失效，请重新发起。',
  SSO_AUTHORIZATION_FAILED: '第三方授权未完成，请重新尝试。',
  SSO_IDENTITY_ALREADY_BOUND: '该第三方账号已经绑定其他 ARTIFEX 账号。',
  SSO_IDENTITY_CONFLICT: '该第三方账号与当前账号存在冲突。',
  SSO_STATE_ALREADY_USED: '该绑定请求已经使用，请重新发起。',
  SSO_TOKEN_EXCHANGE_FAILED: '第三方登录服务暂时不可用，请稍后重试。',
  SSO_USERINFO_FAILED: '暂时无法读取第三方账号信息，请稍后重试。',
  UNSUPPORTED_SSO_PROVIDER: '当前不支持该第三方登录方式。',
}

const bindingCallbackParameters = [
  'sso_result',
  'operation',
  'provider',
  'error',
] as const

function isSSOProvider(value: unknown): value is SSOProvider {
  return value === 'feishu' || value === 'dingtalk' || value === 'wechat'
}

function clearBindingCallbackParameters(search: string): string {
  const parameters = new URLSearchParams(search)
  for (const parameter of bindingCallbackParameters) {
    parameters.delete(parameter)
  }

  const nextSearch = parameters.toString()
  return nextSearch ? `?${nextSearch}` : ''
}

function readPendingSSOBinding(
  storage: AccountStorage | null,
  now: number,
  consume: boolean,
): SSOProvider | null {
  let rawValue: string | null

  try {
    rawValue = storage?.getItem(SSO_BINDING_PENDING_STORAGE_KEY) ?? null
    if (consume) {
      storage?.removeItem(SSO_BINDING_PENDING_STORAGE_KEY)
    }
  } catch {
    return null
  }

  if (!rawValue) return null

  try {
    const pending = JSON.parse(rawValue) as {
      provider?: unknown
      created_at?: unknown
    }
    if (
      !isSSOProvider(pending.provider) ||
      typeof pending.created_at !== 'number' ||
      !Number.isFinite(pending.created_at) ||
      pending.created_at > now + 60_000 ||
      now - pending.created_at > SSO_BINDING_PENDING_MAX_AGE_MS
    ) {
      return null
    }
    return pending.provider
  } catch {
    return null
  }
}

function isSuccessfulSSOBindingCallback(
  result: string | null,
  operation: string | null,
  provider: string | null,
): provider is SSOProvider {
  return result === 'success' && operation === 'bind' && isSSOProvider(provider)
}

export function getSSOProviderLabel(provider: SSOProvider): string {
  return ssoProviderLabels[provider]
}

export function validateCreateOrganization(
  values: CreateOrganizationValues,
): CreateOrganizationValidation {
  const organizationName = values.organizationName.trim()
  const workspaceName = values.workspaceName.trim()
  const errors: CreateOrganizationErrors = {}

  if (!organizationName) {
    errors.organizationName = '请输入组织名称。'
  } else if (organizationName.length > 200) {
    errors.organizationName = '组织名称不能超过 200 个字符。'
  }

  if (!workspaceName) {
    errors.workspaceName = '请输入首个工作区名称。'
  } else if (workspaceName.length > 200) {
    errors.workspaceName = '工作区名称不能超过 200 个字符。'
  }

  if (Object.keys(errors).length > 0) {
    return { valid: false, input: null, errors }
  }

  return {
    valid: true,
    input: {
      organization_name: organizationName,
      workspace_name: workspaceName,
    },
    errors: {},
  }
}

export function resolveSSOBindingAuthorizationUrl(
  authorization: SSOAuthorizationData,
  expectedProvider: SSOProvider,
  now = Date.now(),
): string {
  if (
    authorization.provider !== expectedProvider ||
    authorization.operation !== 'bind'
  ) {
    throw new Error('身份服务返回了不匹配的第三方绑定信息。')
  }

  const expiresAt = Date.parse(authorization.expires_at)
  if (!Number.isFinite(expiresAt) || expiresAt <= now) {
    throw new Error('第三方绑定请求已经过期，请重新发起。')
  }

  let target: URL
  try {
    target = new URL(authorization.authorization_url)
  } catch {
    throw new Error('身份服务返回了无效的第三方绑定地址。')
  }

  if (
    target.protocol !== 'https:' ||
    target.hostname !== ssoAuthorizationHosts[expectedProvider] ||
    (target.port !== '' && target.port !== '443') ||
    target.username !== '' ||
    target.password !== ''
  ) {
    throw new Error('身份服务返回了不安全的第三方绑定地址。')
  }

  return target.href
}

export function writePendingSSOBinding(
  storage: AccountStorage | null,
  provider: SSOProvider,
  now = Date.now(),
): void {
  try {
    storage?.setItem(
      SSO_BINDING_PENDING_STORAGE_KEY,
      JSON.stringify({ provider, created_at: now }),
    )
  } catch {
    // Binding can still complete when browser storage is unavailable. Only the
    // otherwise context-free error redirect loses its account-panel routing.
  }
}

export function clearPendingSSOBinding(
  storage: AccountStorage | null,
): void {
  try {
    storage?.removeItem(SSO_BINDING_PENDING_STORAGE_KEY)
  } catch {
    // This metadata is a best-effort routing hint, never session authority.
  }
}

export function isSSOBindingCallback(
  search: string,
  storage: AccountStorage | null,
  now = Date.now(),
): boolean {
  const parameters = new URLSearchParams(search)
  const result = parameters.get('sso_result')
  const operation = parameters.get('operation')
  const callbackProvider = parameters.get('provider')

  if (
    isSuccessfulSSOBindingCallback(result, operation, callbackProvider)
  ) {
    return (
      readPendingSSOBinding(storage, now, false) === callbackProvider
    )
  }

  if (
    result !== 'error' ||
    (operation !== null && operation !== 'bind') ||
    (callbackProvider !== null && !isSSOProvider(callbackProvider))
  ) {
    return false
  }

  const pendingProvider = readPendingSSOBinding(storage, now, false)
  return (
    pendingProvider !== null &&
    (callbackProvider === null || callbackProvider === pendingProvider)
  )
}

export function consumeSSOBindingCallback(
  search: string,
  storage: AccountStorage | null,
  now = Date.now(),
): SSOBindingCallbackResult | null {
  const parameters = new URLSearchParams(search)
  const result = parameters.get('sso_result')
  const operation = parameters.get('operation')
  const callbackProvider = parameters.get('provider')

  if (isSuccessfulSSOBindingCallback(result, operation, callbackProvider)) {
    const pendingProvider = readPendingSSOBinding(storage, now, true)
    if (pendingProvider !== callbackProvider) return null

    return {
      feedback: null,
      verificationProvider: callbackProvider,
      nextSearch: clearBindingCallbackParameters(search),
    }
  }

  if (
    result !== 'error' ||
    (operation !== null && operation !== 'bind') ||
    (callbackProvider !== null && !isSSOProvider(callbackProvider))
  ) {
    return null
  }

  const pendingProvider = readPendingSSOBinding(storage, now, true)
  if (
    !pendingProvider ||
    (callbackProvider !== null && callbackProvider !== pendingProvider)
  ) {
    return null
  }

  const code = parameters.get('error') ?? ''
  return {
    feedback: {
      tone: 'error',
      provider: pendingProvider,
      message:
        ssoBindingErrorMessages[code] ?? '第三方账号绑定未完成，请重新尝试。',
    },
    verificationProvider: null,
    nextSearch: clearBindingCallbackParameters(search),
  }
}

export function createOrganization(
  input: CreateOrganizationInput,
  signal?: AbortSignal,
) {
  return apiRequest<CreateOrganizationData>('/organizations', {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  })
}

export function getMySSOIdentities(signal?: AbortSignal) {
  return apiRequest<SSOIdentitiesData>('/users/me/sso-identities', { signal })
}

export function authorizeSSOBinding(
  provider: SSOProvider,
  signal?: AbortSignal,
) {
  return apiRequest<SSOAuthorizationData>(
    `/users/me/sso-identities/${encodeURIComponent(provider)}/authorize`,
    { method: 'POST', signal },
  )
}

export function unbindMySSOIdentity(
  provider: SSOProvider,
  signal?: AbortSignal,
) {
  return apiRequest<SSOUnbindData>(
    `/users/me/sso-identities/${encodeURIComponent(provider)}`,
    { method: 'DELETE', signal },
  )
}
