import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import {
  ApiRequestError,
  apiRequest,
  setApiRequestContext,
  setApiUnauthorizedHandler,
  type ApiErrorDetail,
  type ApiResponse,
} from './client.ts'

const originalFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = originalFetch
  setApiRequestContext({ csrfToken: null, workspaceId: null })
  setApiUnauthorizedHandler(null)
})

function responseEnvelope<T>(
  data: T | null,
  options: {
    status?: number
    success?: boolean
    error?: ApiResponse<T>['error']
    headers?: HeadersInit
  } = {},
): Response {
  const headers = new Headers(options.headers)
  if (!headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  return new Response(
    JSON.stringify({
      success: options.success ?? true,
      data,
      error: options.error ?? null,
      meta: {
        request_id: 'req_test',
        timestamp: '2026-08-08T00:00:00Z',
      },
    } satisfies ApiResponse<T>),
    {
      status: options.status ?? 200,
      headers,
    },
  )
}

async function expectApiRequestError(
  promise: Promise<unknown>,
  expected: {
    status: number
    code: string
    message: string
    details?: ApiErrorDetail[]
    retryAfterSeconds?: number | null
  },
): Promise<void> {
  await assert.rejects(promise, (error: unknown) => {
    assert.ok(error instanceof ApiRequestError)
    assert.equal(error.status, expected.status)
    assert.equal(error.code, expected.code)
    assert.equal(error.message, expected.message)
    assert.deepEqual(error.details, expected.details ?? [])
    assert.equal(
      error.retryAfterSeconds,
      expected.retryAfterSeconds ?? null,
    )
    return true
  })
}

describe('apiRequest', () => {
  it('normalizes the path, includes credentials, and adds JSON request headers', async () => {
    let requestedUrl = ''
    let requestedInit: RequestInit | undefined
    globalThis.fetch = (async (input, init) => {
      requestedUrl = String(input)
      requestedInit = init
      return responseEnvelope({ job_id: 'job_1' })
    }) as typeof fetch

    const result = await apiRequest<{ job_id: string }>('jobs', {
      method: 'POST',
      body: JSON.stringify({ job_name: 'AI 工程师' }),
      headers: { 'X-Trace-ID': 'trace_1' },
    })

    assert.deepEqual(result, { job_id: 'job_1' })
    assert.equal(requestedUrl, '/api/v1/jobs')
    assert.equal(requestedInit?.method, 'POST')
    assert.equal(requestedInit?.credentials, 'include')
    const headers = new Headers(requestedInit?.headers)
    assert.equal(headers.get('Accept'), 'application/json')
    assert.equal(headers.get('Content-Type'), 'application/json')
    assert.equal(headers.get('X-Trace-ID'), 'trace_1')
  })

  it('preserves an explicit credentials mode', async () => {
    let requestedCredentials: RequestCredentials | undefined
    globalThis.fetch = (async (_input, init) => {
      requestedCredentials = init?.credentials
      return responseEnvelope({ ok: true })
    }) as typeof fetch

    await apiRequest('/health', { credentials: 'same-origin' })

    assert.equal(requestedCredentials, 'same-origin')
  })

  it('preserves an explicit content type for string bodies', async () => {
    let requestedHeaders: Headers | undefined
    globalThis.fetch = (async (_input, init) => {
      requestedHeaders = new Headers(init?.headers)
      return responseEnvelope({ imported: true })
    }) as typeof fetch

    await apiRequest('/imports/job-postings', {
      method: 'POST',
      body: 'plain text',
      headers: { 'Content-Type': 'text/plain' },
    })

    assert.equal(requestedHeaders?.get('Content-Type'), 'text/plain')
  })

  it('injects workspace context and adds CSRF only to unsafe requests', async () => {
    const requestedHeaders: Headers[] = []
    globalThis.fetch = (async (_input, init) => {
      requestedHeaders.push(new Headers(init?.headers))
      return responseEnvelope({ ok: true })
    }) as typeof fetch
    setApiRequestContext({
      csrfToken: 'csrf_context',
      workspaceId: 'workspace_context',
    })

    await apiRequest('/jobs')
    await apiRequest('/jobs/job_1', {
      method: 'PATCH',
      body: JSON.stringify({ title: 'Updated' }),
    })

    assert.equal(
      requestedHeaders[0]?.get('X-Workspace-ID'),
      'workspace_context',
    )
    assert.equal(requestedHeaders[0]?.get('X-CSRF-Token'), null)
    assert.equal(
      requestedHeaders[1]?.get('X-Workspace-ID'),
      'workspace_context',
    )
    assert.equal(
      requestedHeaders[1]?.get('X-CSRF-Token'),
      'csrf_context',
    )
  })

  it('lets explicit workspace and CSRF headers override request context', async () => {
    let requestedHeaders: Headers | undefined
    globalThis.fetch = (async (_input, init) => {
      requestedHeaders = new Headers(init?.headers)
      return responseEnvelope({ ok: true })
    }) as typeof fetch
    setApiRequestContext({
      csrfToken: 'csrf_context',
      workspaceId: 'workspace_context',
    })

    await apiRequest('/jobs/job_1', {
      method: 'DELETE',
      headers: {
        'X-CSRF-Token': 'csrf_explicit',
        'X-Workspace-ID': 'workspace_explicit',
      },
      responseType: 'empty',
    })

    assert.equal(
      requestedHeaders?.get('X-Workspace-ID'),
      'workspace_explicit',
    )
    assert.equal(
      requestedHeaders?.get('X-CSRF-Token'),
      'csrf_explicit',
    )
  })

  it('accepts an empty successful response only when requested', async () => {
    globalThis.fetch = (async () =>
      new Response(null, { status: 204 })) as typeof fetch

    assert.equal(
      await apiRequest('/resumes/resume_1', {
        method: 'DELETE',
        responseType: 'empty',
      }),
      undefined,
    )
  })

  it('rejects an unexpected 204 response for a JSON request', async () => {
    globalThis.fetch = (async () =>
      new Response(null, { status: 204 })) as typeof fetch

    await expectApiRequestError(apiRequest('/jobs/job_1'), {
      status: 204,
      code: 'EMPTY_RESPONSE',
      message: '服务未返回预期数据',
    })
  })

  it('maps an unreadable response body to INVALID_RESPONSE', async () => {
    globalThis.fetch = (async () =>
      new Response('not-json', { status: 502 })) as typeof fetch

    await expectApiRequestError(apiRequest('/jobs'), {
      status: 502,
      code: 'INVALID_RESPONSE',
      message: '服务返回了无法解析的响应',
    })
  })

  it('maps transport failures to a network ApiRequestError', async () => {
    globalThis.fetch = (async () => {
      throw new TypeError('fetch failed')
    }) as typeof fetch

    await expectApiRequestError(apiRequest('/jobs'), {
      status: 0,
      code: 'NETWORK_ERROR',
      message: '无法连接服务，请检查网络后重试',
    })
  })

  it('rethrows AbortError unchanged', async () => {
    const abortError = new Error('request aborted')
    abortError.name = 'AbortError'
    globalThis.fetch = (async () => {
      throw abortError
    }) as typeof fetch

    await assert.rejects(apiRequest('/jobs'), (error: unknown) => {
      assert.equal(error, abortError)
      return true
    })
  })

  it('preserves backend error codes and validation details', async () => {
    const details = [{ field: 'source_id', reason: '数据源不存在' }]
    globalThis.fetch = (async () =>
      responseEnvelope(null, {
        status: 404,
        success: false,
        error: {
          code: 'SOURCE_NOT_FOUND',
          message: '数据源不存在',
          details,
        },
      })) as typeof fetch

    await expectApiRequestError(apiRequest('/data-sources/missing'), {
      status: 404,
      code: 'SOURCE_NOT_FOUND',
      message: '数据源不存在',
      details,
    })
  })

  it('parses an integer Retry-After header on API errors', async () => {
    globalThis.fetch = (async () =>
      responseEnvelope(null, {
        status: 429,
        success: false,
        error: {
          code: 'AUTH_LOGIN_RATE_LIMITED',
          message: '登录尝试过于频繁',
        },
        headers: { 'Retry-After': '37' },
      })) as typeof fetch

    await expectApiRequestError(apiRequest('/auth/login'), {
      status: 429,
      code: 'AUTH_LOGIN_RATE_LIMITED',
      message: '登录尝试过于频繁',
      retryAfterSeconds: 37,
    })
  })

  it('notifies the unauthorized handler unless the request suppresses it', async () => {
    let unauthorizedCount = 0
    setApiUnauthorizedHandler(() => {
      unauthorizedCount += 1
    })
    globalThis.fetch = (async () =>
      responseEnvelope(null, {
        status: 401,
        success: false,
        error: {
          code: 'AUTH_REQUIRED',
          message: '需要登录',
        },
      })) as typeof fetch

    await assert.rejects(apiRequest('/jobs'), ApiRequestError)
    await assert.rejects(
      apiRequest('/auth/me', { suppressUnauthorizedHandler: true }),
      ApiRequestError,
    )

    assert.equal(unauthorizedCount, 1)
  })

  it('can read a success envelope from a dependency-health error status', async () => {
    globalThis.fetch = (async () =>
      responseEnvelope(
        { status: 'unhealthy', dependencies: { postgres: 'down' } },
        { status: 503 },
      )) as typeof fetch

    const result = await apiRequest<{
      status: string
      dependencies: Record<string, string>
    }>('/health/dependencies', {
      acceptSuccessEnvelopeOnErrorStatus: true,
    })

    assert.deepEqual(result, {
      status: 'unhealthy',
      dependencies: { postgres: 'down' },
    })
  })

  it('still rejects a failed envelope returned with HTTP 200', async () => {
    globalThis.fetch = (async () =>
      responseEnvelope(null, {
        success: false,
        error: null,
      })) as typeof fetch

    await expectApiRequestError(apiRequest('/jobs'), {
      status: 200,
      code: 'REQUEST_FAILED',
      message: '请求失败',
    })
  })

  it('rejects a successful JSON envelope with null data', async () => {
    globalThis.fetch = (async () =>
      responseEnvelope(null)) as typeof fetch

    await expectApiRequestError(apiRequest('/jobs/job_1'), {
      status: 200,
      code: 'EMPTY_RESPONSE',
      message: '服务未返回数据',
    })
  })
})
