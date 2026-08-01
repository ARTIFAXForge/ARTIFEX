const API_BASE_URL = (
  import.meta.env?.VITE_API_BASE_URL ?? '/api/v1'
).replace(/\/+$/, '')

const fallbackApiRequestTimeoutMs = 15_000
const configuredApiRequestTimeoutMs = Number(
  import.meta.env?.VITE_API_REQUEST_TIMEOUT_MS,
)

export const defaultApiRequestTimeoutMs =
  Number.isFinite(configuredApiRequestTimeoutMs) &&
  configuredApiRequestTimeoutMs > 0
    ? configuredApiRequestTimeoutMs
    : fallbackApiRequestTimeoutMs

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

export type ApiRequestOptions = RequestInit & {
  responseType?: 'json' | 'empty'
  acceptSuccessEnvelopeOnErrorStatus?: boolean
  timeoutMs?: number
}

export class ApiRequestError extends Error {
  public readonly status: number
  public readonly code: string
  public readonly details: ApiErrorDetail[]
  public readonly requestId: string | null

  constructor(
    status: number,
    code: string,
    message: string,
    details: ApiErrorDetail[] = [],
    requestId: string | null = null,
  ) {
    super(message)
    this.name = 'ApiRequestError'
    this.status = status
    this.code = code
    this.details = details
    this.requestId = requestId
  }
}

export function formatApiRequestError(
  error: ApiRequestError,
): string {
  const context = error.requestId
    ? `${error.code} · 请求 ID：${error.requestId}`
    : error.code

  return `${error.message}（${context}）`
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function isApiErrorDetail(value: unknown): value is ApiErrorDetail {
  return (
    isRecord(value) &&
    (value.field === undefined || typeof value.field === 'string') &&
    (value.reason === undefined || typeof value.reason === 'string')
  )
}

function isApiResponse<T>(value: unknown): value is ApiResponse<T> {
  if (
    !isRecord(value) ||
    typeof value.success !== 'boolean' ||
    !Object.prototype.hasOwnProperty.call(value, 'data') ||
    !isRecord(value.meta) ||
    typeof value.meta.request_id !== 'string' ||
    typeof value.meta.timestamp !== 'string'
  ) {
    return false
  }

  if (value.error === null) {
    return true
  }

  return (
    isRecord(value.error) &&
    typeof value.error.code === 'string' &&
    typeof value.error.message === 'string' &&
    (value.error.details === undefined ||
      (Array.isArray(value.error.details) &&
        value.error.details.every(isApiErrorDetail)))
  )
}

function getResponseRequestId(
  response: Response,
  payload?: unknown,
): string | null {
  if (
    isRecord(payload) &&
    isRecord(payload.meta) &&
    typeof payload.meta.request_id === 'string'
  ) {
    return payload.meta.request_id
  }

  return response.headers.get('x-request-id')
}

async function readApiResponse<T>(
  response: Response,
  responseType: 'json' | 'empty',
  acceptSuccessEnvelopeOnErrorStatus: boolean,
): Promise<T | void> {
  if (responseType === 'empty' && response.ok) {
    return
  }

  if (response.status === 204) {
    throw new ApiRequestError(
      response.status,
      'EMPTY_RESPONSE',
      '服务未返回预期数据',
      [],
      getResponseRequestId(response),
    )
  }

  let payload: unknown

  try {
    payload = await response.json()
  } catch {
    throw new ApiRequestError(
      response.status,
      'INVALID_RESPONSE',
      '服务返回了无法解析的响应',
      [],
      getResponseRequestId(response),
    )
  }

  if (!isApiResponse<T>(payload)) {
    throw new ApiRequestError(
      response.status,
      'INVALID_RESPONSE',
      '服务返回了不符合接口约定的响应',
      [],
      getResponseRequestId(response, payload),
    )
  }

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
      payload.meta.request_id,
    )
  }

  if (payload.data === null) {
    throw new ApiRequestError(
      response.status,
      'EMPTY_RESPONSE',
      '服务未返回数据',
      [],
      payload.meta.request_id,
    )
  }

  return payload.data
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

export async function apiRequest<T>(
  path: string,
  init: ApiRequestOptions = {},
): Promise<T | void> {
  const {
    responseType = 'json',
    acceptSuccessEnvelopeOnErrorStatus = false,
    timeoutMs = defaultApiRequestTimeoutMs,
    ...requestInit
  } = init

  const headers = new Headers(requestInit.headers)
  headers.set('Accept', 'application/json')

  if (
    typeof requestInit.body === 'string' &&
    !headers.has('Content-Type')
  ) {
    headers.set('Content-Type', 'application/json')
  }

  const normalizedPath = path.startsWith('/')
    ? path
    : `/${path}`
  const requestController = new AbortController()
  const externalSignal = requestInit.signal
  let didTimeout = false

  const abortFromExternalSignal = () => {
    requestController.abort(externalSignal?.reason)
  }

  if (externalSignal?.aborted) {
    abortFromExternalSignal()
  } else {
    externalSignal?.addEventListener(
      'abort',
      abortFromExternalSignal,
      { once: true },
    )
  }

  const normalizedTimeoutMs =
    Number.isFinite(timeoutMs) && timeoutMs > 0
      ? timeoutMs
      : defaultApiRequestTimeoutMs
  const timeoutId = globalThis.setTimeout(() => {
    didTimeout = true
    requestController.abort()
  }, normalizedTimeoutMs)

  try {
    const response = await fetch(
      `${API_BASE_URL}${normalizedPath}`,
      {
        ...requestInit,
        headers,
        signal: requestController.signal,
      },
    )

    return await readApiResponse<T>(
      response,
      responseType,
      acceptSuccessEnvelopeOnErrorStatus,
    )
  } catch (error: unknown) {
    if (didTimeout) {
      throw new ApiRequestError(
        0,
        'REQUEST_TIMEOUT',
        '请求超时，请稍后重试',
      )
    }

    throw error
  } finally {
    globalThis.clearTimeout(timeoutId)
    externalSignal?.removeEventListener(
      'abort',
      abortFromExternalSignal,
    )
  }
}
