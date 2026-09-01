/**
 * 统一的 API 错误分类。
 *
 * 背景：全仓有 11 份逐字重复的 `getErrorMessage`，每份都只做「ApiRequestError →
 * message，其它 → 兜底文案」。它们共同丢掉了三件用户和值班同学真正需要的东西：
 *
 * 1. `meta.request_id` —— 客户端已经从响应信封里解析到了，但从来没往上传，
 *    结果页面上的报错在服务端日志里定位不到。
 * 2. `Retry-After` —— `ApiRequestError.retryAfterSeconds` 早就解析好了，
 *    却没有任何一个调用点读它，429 之后用户只能盲目狂点重试。
 * 3. 出口 —— 404 尤其致命：从 localStorage 恢复到一个已被删除的快照时，
 *    用户会停在一个没有任何按钮的错误页上。
 *
 * 本模块把这些统一收进 `classifyApiError`，并保留一个与旧签名同形的
 * `getApiErrorMessage`，让 11 个调用点可以逐个平移过来。
 */

import { ApiRequestError } from '../../api/client.ts'

export type ApiErrorTone = 'error' | 'warning' | 'info'

/**
 * 出口按钮的语义类型。调用点据此决定渲染成 `<a href>` 还是 `<button onClick>`，
 * 分类层只负责说明「这里应该给用户一条什么样的路」。
 */
export type ApiErrorActionKind =
  | 'retry'
  | 'reload'
  | 'reauthenticate'
  | 'navigate'

export type ApiErrorAction = {
  kind: ApiErrorActionKind
  label: string
  /** 仅 `navigate` 使用。 */
  href?: string
}

export type ClassifiedApiError = {
  tone: ApiErrorTone
  title: string
  detail: string
  /** 是否值得让用户原地重试（4xx 一律 false，网络错误 / 5xx / 429 为 true）。 */
  retryable: boolean
  /**
   * 服务端给的冷却秒数。非 null 时调用点应当禁用重试按钮并倒计时，
   * 而不是把它当成一个可有可无的提示。
   */
  retryAfterSeconds: number | null
  /** 服务端请求 ID，用于把页面报错和服务端日志对上。没有就是 null。 */
  requestId: string | null
  code: string | null
  status: number | null
  /**
   * 出口。刻意是数组而不是单个 action：404 的快照场景必须同时给出
   * 「回到快照目录」和「创建新快照」两条路，只给一条就等于把用户按在死路上。
   */
  actions: readonly ApiErrorAction[]
}

/** 404 时希望呈现的资源语义。快照有专属文案与专属出口。 */
export type ApiErrorResourceKind = 'snapshot' | 'generic'

export type ClassifyApiErrorOptions = {
  /** 兜底文案里的资源名，例如「图谱快照」「抽取记录」。 */
  resource?: string
  resourceKind?: ApiErrorResourceKind
  /** 命中 404 时提供给用户的出口，由调用点注入（分类层不认识路由）。 */
  notFoundActions?: readonly ApiErrorAction[]
  /** UI locale. Omitted callers keep the original Simplified Chinese behavior. */
  locale?: 'zh-CN' | 'en-US'
}

function actionLabels(locale: 'zh-CN' | 'en-US') {
  return {
    retry: { kind: 'retry', label: locale === 'en-US' ? 'Retry' : '重试' },
    reload: { kind: 'reload', label: locale === 'en-US' ? 'Reload' : '重新加载' },
    signIn: { kind: 'reauthenticate', label: locale === 'en-US' ? 'Sign in again' : '重新登录' },
  } satisfies Record<string, ApiErrorAction>
}

/**
 * fetch 在网络层失败时抛的是 TypeError；`apiRequest` 会把它转成 status 0 的
 * `ApiRequestError`，但仍有直接用 fetch 的调用点，两种形态都要认。
 */
export function isNetworkError(error: unknown): boolean {
  if (error instanceof ApiRequestError) {
    return error.status === 0 || error.code === 'NETWORK_ERROR'
  }
  return error instanceof TypeError
}

export function isAbortError(error: unknown): boolean {
  return (
    typeof error === 'object' &&
    error !== null &&
    'name' in error &&
    (error as { name?: unknown }).name === 'AbortError'
  )
}

/**
 * 只有网络抖动和服务端 5xx 值得自动重试。4xx 是请求本身的问题，重试只会把同一个
 * 错误再撞一遍；429 单独排除，它要走「等 Retry-After」而不是「立刻退避重试」。
 */
export function isRetryableApiError(error: unknown): boolean {
  if (isAbortError(error)) return false
  if (isNetworkError(error)) return true
  if (error instanceof ApiRequestError) {
    return error.status >= 500 && error.status <= 599
  }
  return false
}

function fallbackDetail(resource: string | undefined, locale: 'zh-CN' | 'en-US'): string {
  if (locale === 'en-US') {
    return resource ? `An unknown error occurred while loading ${resource}.` : 'An unknown request error occurred.'
  }
  return resource ? `加载${resource}时发生未知错误` : '请求过程中发生未知错误'
}

function notFoundTitle(kind: ApiErrorResourceKind, locale: 'zh-CN' | 'en-US'): string {
  if (locale === 'en-US') {
    return kind === 'snapshot' ? 'Snapshot not found or deleted' : 'Resource not found'
  }
  return kind === 'snapshot' ? '快照不存在或已被删除' : '未找到该资源'
}

function notFoundDetail(
  kind: ApiErrorResourceKind,
  message: string,
  locale: 'zh-CN' | 'en-US',
): string {
  if (kind !== 'snapshot') return message
  // 恢复上次浏览位置是本地行为，服务端并不知道这个快照曾经被打开过。
  return locale === 'en-US'
    ? 'The last viewed snapshot is no longer available. It may have been deleted or belong to another workspace.'
    : '上次浏览的快照已经不在了，可能已被删除或属于其它工作区。'
}

export function classifyApiError(
  error: unknown,
  options: ClassifyApiErrorOptions = {},
): ClassifiedApiError {
  const {
    resource,
    resourceKind = 'generic',
    notFoundActions = [],
    locale = 'zh-CN',
  } = options
  const labels = actionLabels(locale)
  const english = locale === 'en-US'

  if (isNetworkError(error)) {
    return {
      tone: 'error',
      title: english ? 'Unable to connect' : '无法连接服务',
      detail: english ? 'The network appears to be offline. Check your connection and try again.' : '网络似乎断开了，请检查连接后重试。',
      retryable: true,
      retryAfterSeconds: null,
      requestId: error instanceof ApiRequestError ? error.requestId : null,
      code: error instanceof ApiRequestError ? error.code : 'NETWORK_ERROR',
      status: 0,
      actions: [labels.retry],
    }
  }

  if (error instanceof ApiRequestError) {
    const base = {
      retryAfterSeconds: error.retryAfterSeconds,
      requestId: error.requestId,
      code: error.code,
      status: error.status,
    }

    if (error.status === 401) {
      return {
        ...base,
        tone: 'warning',
        title: english ? 'Session expired' : '登录状态已失效',
        detail: english ? 'Sign in again to continue.' : '请重新登录后继续。',
        retryable: false,
        actions: [labels.signIn],
      }
    }

    if (error.status === 403) {
      return {
        ...base,
        tone: 'warning',
        title: english ? 'Access denied' : '没有访问权限',
        detail: english ? 'Your current workspace role does not allow this action.' : error.message,
        retryable: false,
        actions: [],
      }
    }

    if (error.status === 404) {
      return {
        ...base,
        tone: 'warning',
        title: notFoundTitle(resourceKind, locale),
        detail: notFoundDetail(resourceKind, error.message, locale),
        retryable: false,
        actions: notFoundActions,
      }
    }

    if (error.status === 409) {
      return {
        ...base,
        tone: 'warning',
        title: english ? 'Data changed elsewhere' : '数据已被他人更新',
        detail: english
          ? 'Reload the latest data before trying again to avoid overwriting another change.'
          : `${error.message}。请重新加载后再操作，避免覆盖别人的修改。`,
        retryable: false,
        actions: [labels.reload],
      }
    }

    if (error.status === 429) {
      const wait = error.retryAfterSeconds
      return {
        ...base,
        tone: 'warning',
        title: english ? 'Too many requests' : '请求过于频繁',
        detail:
          wait === null
            ? (english ? 'The service is rate-limited. Try again shortly.' : '服务正在限流，请稍后再试。')
            : (english ? `The service is rate-limited. Try again in ${wait} seconds.` : `服务正在限流，请在 ${wait} 秒后重试。`),
        retryable: true,
        actions: [labels.retry],
      }
    }

    if (error.status >= 500) {
      return {
        ...base,
        tone: 'error',
        title: english ? 'Service temporarily unavailable' : '服务暂时不可用',
        detail: english ? 'The service failed to complete the request. Try again shortly.' : `${error.message}。稍后重试通常就能恢复。`,
        retryable: true,
        actions: [labels.retry],
      }
    }

    return {
      ...base,
      tone: 'error',
      title: english ? 'Request failed' : '请求失败',
      detail: english ? 'The request could not be completed.' : error.message,
      retryable: false,
      actions: [],
    }
  }

  if (error instanceof Error) {
    return {
      tone: 'error',
      title: english ? 'Request failed' : '请求失败',
      detail: error.message || fallbackDetail(resource, locale),
      retryable: false,
      retryAfterSeconds: null,
      requestId: null,
      code: null,
      status: null,
      actions: [labels.retry],
    }
  }

  return {
    tone: 'error',
    title: english ? 'Request failed' : '请求失败',
    detail: fallbackDetail(resource, locale),
    retryable: false,
    retryAfterSeconds: null,
    requestId: null,
    code: null,
    status: null,
    actions: [labels.retry],
  }
}

/**
 * 与全仓 11 份 `getErrorMessage` 同形的替身，让调用点可以一行换掉本地副本，
 * 之后再按页面节奏升级到完整的 `classifyApiError`。
 */
export function getApiErrorMessage(
  error: unknown,
  resource?: string,
  locale: 'zh-CN' | 'en-US' = 'zh-CN',
): string {
  return classifyApiError(error, resource === undefined ? { locale } : { resource, locale })
    .detail
}
