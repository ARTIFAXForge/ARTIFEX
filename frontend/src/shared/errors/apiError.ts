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
}

const retryAction: ApiErrorAction = { kind: 'retry', label: '重试' }
const reloadAction: ApiErrorAction = { kind: 'reload', label: '重新加载' }
const signInAction: ApiErrorAction = { kind: 'reauthenticate', label: '重新登录' }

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

function fallbackDetail(resource: string | undefined): string {
  return resource ? `加载${resource}时发生未知错误` : '请求过程中发生未知错误'
}

function notFoundTitle(kind: ApiErrorResourceKind): string {
  return kind === 'snapshot' ? '快照不存在或已被删除' : '未找到该资源'
}

function notFoundDetail(
  kind: ApiErrorResourceKind,
  message: string,
): string {
  if (kind !== 'snapshot') return message
  // 恢复上次浏览位置是本地行为，服务端并不知道这个快照曾经被打开过。
  return '上次浏览的快照已经不在了，可能已被删除或属于其它工作区。'
}

export function classifyApiError(
  error: unknown,
  options: ClassifyApiErrorOptions = {},
): ClassifiedApiError {
  const { resource, resourceKind = 'generic', notFoundActions = [] } = options

  if (isNetworkError(error)) {
    return {
      tone: 'error',
      title: '无法连接服务',
      detail: '网络似乎断开了，请检查连接后重试。',
      retryable: true,
      retryAfterSeconds: null,
      requestId: error instanceof ApiRequestError ? error.requestId : null,
      code: error instanceof ApiRequestError ? error.code : 'NETWORK_ERROR',
      status: 0,
      actions: [retryAction],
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
        title: '登录状态已失效',
        detail: '请重新登录后继续。',
        retryable: false,
        actions: [signInAction],
      }
    }

    if (error.status === 403) {
      return {
        ...base,
        tone: 'warning',
        title: '没有访问权限',
        detail: error.message,
        retryable: false,
        actions: [],
      }
    }

    if (error.status === 404) {
      return {
        ...base,
        tone: 'warning',
        title: notFoundTitle(resourceKind),
        detail: notFoundDetail(resourceKind, error.message),
        retryable: false,
        actions: notFoundActions,
      }
    }

    if (error.status === 409) {
      return {
        ...base,
        tone: 'warning',
        title: '数据已被他人更新',
        detail: `${error.message}。请重新加载后再操作，避免覆盖别人的修改。`,
        retryable: false,
        actions: [reloadAction],
      }
    }

    if (error.status === 429) {
      const wait = error.retryAfterSeconds
      return {
        ...base,
        tone: 'warning',
        title: '请求过于频繁',
        detail:
          wait === null
            ? '服务正在限流，请稍后再试。'
            : `服务正在限流，请在 ${wait} 秒后重试。`,
        retryable: true,
        actions: [retryAction],
      }
    }

    if (error.status >= 500) {
      return {
        ...base,
        tone: 'error',
        title: '服务暂时不可用',
        detail: `${error.message}。稍后重试通常就能恢复。`,
        retryable: true,
        actions: [retryAction],
      }
    }

    return {
      ...base,
      tone: 'error',
      title: '请求失败',
      detail: error.message,
      retryable: false,
      actions: [],
    }
  }

  if (error instanceof Error) {
    return {
      tone: 'error',
      title: '请求失败',
      detail: error.message || fallbackDetail(resource),
      retryable: false,
      retryAfterSeconds: null,
      requestId: null,
      code: null,
      status: null,
      actions: [retryAction],
    }
  }

  return {
    tone: 'error',
    title: '请求失败',
    detail: fallbackDetail(resource),
    retryable: false,
    retryAfterSeconds: null,
    requestId: null,
    code: null,
    status: null,
    actions: [retryAction],
  }
}

/**
 * 与全仓 11 份 `getErrorMessage` 同形的替身，让调用点可以一行换掉本地副本，
 * 之后再按页面节奏升级到完整的 `classifyApiError`。
 */
export function getApiErrorMessage(
  error: unknown,
  resource?: string,
): string {
  return classifyApiError(error, resource === undefined ? {} : { resource })
    .detail
}
