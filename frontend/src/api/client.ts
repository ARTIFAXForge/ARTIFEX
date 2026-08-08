const API_BASE_URL = (
  import.meta.env?.VITE_API_BASE_URL ?? '/api/v1'
).replace(/\/+$/, '')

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
}

export class ApiRequestError extends Error {
  public readonly status: number
  public readonly code: string
  public readonly details: ApiErrorDetail[]

  constructor(
    status: number,
    code: string,
    message: string,
    details: ApiErrorDetail[] = [],
  ) {
    super(message)
    this.name = 'ApiRequestError'
    this.status = status
    this.code = code
    this.details = details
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

export async function apiRequest<T>(
  path: string,
  init: ApiRequestOptions = {},
): Promise<T | void> {
  const {
    responseType = 'json',
    acceptSuccessEnvelopeOnErrorStatus = false,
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

  const response = await fetch(
    `${API_BASE_URL}${normalizedPath}`,
    {
      ...requestInit,
      headers,
    },
  )

  if (responseType === 'empty' && response.ok) {
    return
  }

  if (response.status === 204) {
    throw new ApiRequestError(
      response.status,
      'EMPTY_RESPONSE',
      '服务未返回预期数据',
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
    )
  }

  if (payload.data === null) {
    throw new ApiRequestError(
      response.status,
      'EMPTY_RESPONSE',
      '服务未返回数据',
    )
  }

  return payload.data
}
