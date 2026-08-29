const API_BASE_URL = (
  import.meta.env?.VITE_API_BASE_URL ?? '/api/v1'
).replace(/\/+$/, '')

const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS', 'TRACE'])

export type ApiErrorDetail = {
  field?: string
  reason?: string
}

export type ApiResponse<T> = {
  success: boolean
  data: T | null
  error: {
    code: string
    message: string
    details?: ApiErrorDetail[]
  } | null
  meta: {
    request_id: string
    timestamp: string
  }
}

export type ApiRequestContext = {
  // normalizeContextValue 会把空串折叠成 undefined，所以写回来的对象一定带
  // `string | undefined`；不显式接纳 undefined，setApiRequestContext 自己就过不了
  // exactOptionalPropertyTypes。
  csrfToken?: string | null | undefined
  workspaceId?: string | null | undefined
}

export type ApiUnauthorizedHandler = () => void

export type ApiRequestOptions = Omit<RequestInit, 'signal'> & {
  /**
   * 各 feature 的 api.ts 普遍把自己的 `signal?: AbortSignal` 原样透传进来，所以传到
   * 这里的实参类型是 `AbortSignal | undefined`；而 `RequestInit.signal` 声明的是
   * `AbortSignal | null`。在 `exactOptionalPropertyTypes` 下这两者不兼容，于是同一个
   * 根因会在严格子配置里放大成几十条 TS2379。把 undefined 显式写进契约，调用点就
   * 不必各自做条件展开；fetch 那一侧由本模块负责把 undefined 摘掉。
   */
  signal?: AbortSignal | null | undefined
  responseType?: 'json' | 'empty' | 'blob'
  acceptSuccessEnvelopeOnErrorStatus?: boolean
  suppressUnauthorizedHandler?: boolean
}

let apiRequestContext: ApiRequestContext = {}
let apiUnauthorizedHandler: ApiUnauthorizedHandler | null = null

export function setApiRequestContext(context: ApiRequestContext): void {
  apiRequestContext = {
    csrfToken: normalizeContextValue(context.csrfToken),
    workspaceId: normalizeContextValue(context.workspaceId),
  }
}

export function getApiRequestContext(): Readonly<ApiRequestContext> {
  return apiRequestContext
}

/**
 * Absolute URL for an API path. A browser WebSocket cannot carry the workspace
 * header, so the stream has to build its own URL from the same base the fetch
 * calls use instead of assuming the page origin serves the API.
 */
export function resolveApiUrl(path: string): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`
  return new URL(
    `${API_BASE_URL}${normalizedPath}`,
    window.location.href,
  ).toString()
}

export function setApiUnauthorizedHandler(
  handler: ApiUnauthorizedHandler | null,
): void {
  apiUnauthorizedHandler = handler
}

export class ApiRequestError extends Error {
  public readonly status: number
  public readonly code: string
  public readonly details: ApiErrorDetail[]
  public readonly retryAfterSeconds: number | null
  /**
   * 响应信封里的 `meta.request_id`。之前它被解析出来后当场丢弃，页面上的报错因此
   * 无法和服务端日志对上；错误分类层要把它展示出来，所以必须先在这里留住。
   */
  public readonly requestId: string | null

  constructor(
    status: number,
    code: string,
    message: string,
    details: ApiErrorDetail[] = [],
    retryAfterSeconds: number | null = null,
    requestId: string | null = null,
  ) {
    super(message)
    this.name = 'ApiRequestError'
    this.status = status
    this.code = code
    this.details = details
    this.retryAfterSeconds = retryAfterSeconds
    this.requestId = requestId
  }
}

function normalizeContextValue(value: string | null | undefined): string | undefined {
  const normalizedValue = value?.trim()
  return normalizedValue || undefined
}

function isSafeMethod(method: string | undefined): boolean {
  return SAFE_METHODS.has((method ?? 'GET').toUpperCase())
}

function isAbortError(error: unknown): boolean {
  return (
    typeof error === 'object' &&
    error !== null &&
    'name' in error &&
    error.name === 'AbortError'
  )
}

function parseRetryAfterSeconds(response: Response): number | null {
  const retryAfter = response.headers.get('Retry-After')?.trim()

  if (!retryAfter || !/^\d+$/.test(retryAfter)) {
    return null
  }

  const retryAfterSeconds = Number.parseInt(retryAfter, 10)
  return Number.isSafeInteger(retryAfterSeconds) ? retryAfterSeconds : null
}

function notifyUnauthorized(): void {
  try {
    apiUnauthorizedHandler?.()
  } catch {
    // A UI callback must not replace the request's authoritative API error.
  }
}

export function apiRequest<T>(
  path: string,
  init?: ApiRequestOptions & {
    responseType?: 'json'
  },
): Promise<T>

export function apiRequest(
  path: string,
  init: ApiRequestOptions & {
    responseType: 'empty'
  },
): Promise<void>

export function apiRequest(
  path: string,
  init: ApiRequestOptions & {
    responseType: 'blob'
  },
): Promise<Blob>

export async function apiRequest<T>(
  path: string,
  init: ApiRequestOptions = {},
): Promise<T | void> {
  const {
    responseType = 'json',
    acceptSuccessEnvelopeOnErrorStatus = false,
    suppressUnauthorizedHandler = false,
    ...requestInit
  } = init

  const headers = new Headers(requestInit.headers)
  // 二进制端点（如简历页面预览图）返回的不是 success envelope，
  // 强制 Accept: application/json 会让内容协商拿不到图片。
  if (!headers.has('Accept')) {
    headers.set(
      'Accept',
      responseType === 'blob' ? '*/*' : 'application/json',
    )
  }

  if (
    typeof requestInit.body === 'string' &&
    !headers.has('Content-Type')
  ) {
    headers.set('Content-Type', 'application/json')
  }

  if (
    apiRequestContext.workspaceId &&
    !headers.has('X-Workspace-ID')
  ) {
    headers.set('X-Workspace-ID', apiRequestContext.workspaceId)
  }

  if (
    !isSafeMethod(requestInit.method) &&
    apiRequestContext.csrfToken &&
    !headers.has('X-CSRF-Token')
  ) {
    headers.set('X-CSRF-Token', apiRequestContext.csrfToken)
  }

  const normalizedPath = path.startsWith('/')
    ? path
    : `/${path}`

  let response: Response

  // signal 的类型放宽到了 `AbortSignal | null | undefined`，但 fetch 在
  // exactOptionalPropertyTypes 下不接受显式的 undefined，所以在这里摘掉再展开。
  const { signal, ...fetchInit } = requestInit

  try {
    response = await fetch(
      `${API_BASE_URL}${normalizedPath}`,
      {
        ...fetchInit,
        credentials: requestInit.credentials ?? 'include',
        headers,
        ...(signal ? { signal } : {}),
      },
    )
  } catch (error) {
    if (isAbortError(error)) {
      throw error
    }

    throw new ApiRequestError(
      0,
      'NETWORK_ERROR',
      '无法连接服务，请检查网络后重试',
    )
  }

  if (response.status === 401 && !suppressUnauthorizedHandler) {
    notifyUnauthorized()
  }

  const retryAfterSeconds = parseRetryAfterSeconds(response)

  if (responseType === 'blob' && response.ok) {
    return (await response.blob()) as T
  }

  if (responseType === 'empty' && response.ok) {
    return
  }

  if (response.status === 204) {
    throw new ApiRequestError(
      response.status,
      'EMPTY_RESPONSE',
      '服务未返回预期数据',
      [],
      retryAfterSeconds,
    )
  }

  let payload: ApiResponse<T>

  try {
    payload = (await response.json()) as ApiResponse<T>
  } catch {
    throw new ApiRequestError(
      response.status,
      'INVALID_RESPONSE',
      '服务返回了无法解析的响应',
      [],
      retryAfterSeconds,
    )
  }

  const requestId = payload.meta?.request_id ?? null

  if (
    (!response.ok && !acceptSuccessEnvelopeOnErrorStatus) ||
    !payload.success ||
    payload.error
  ) {
    throw new ApiRequestError(
      response.status,
      payload.error?.code ?? 'REQUEST_FAILED',
      payload.error?.message ?? '请求失败',
      payload.error?.details,
      retryAfterSeconds,
      requestId,
    )
  }

  if (payload.data === null) {
    throw new ApiRequestError(
      response.status,
      'EMPTY_RESPONSE',
      '服务未返回数据',
      [],
      retryAfterSeconds,
      requestId,
    )
  }

  return payload.data
}
