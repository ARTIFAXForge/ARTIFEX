import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'
import {
  ApiRequestError,
  apiRequest,
  formatApiRequestError,
} from './client.ts'

const originalFetch = globalThis.fetch

function jsonResponse(
  body: unknown,
  init: ResponseInit = {},
): Response {
  return new Response(JSON.stringify(body), {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...init.headers,
    },
  })
}

afterEach(() => {
  globalThis.fetch = originalFetch
})

describe('apiRequest', () => {
  it('returns data from a valid success envelope', async () => {
    let requestedUrl = ''
    let requestedHeaders = new Headers()

    globalThis.fetch = (async (input, init) => {
      requestedUrl = String(input)
      requestedHeaders = new Headers(init?.headers)

      return jsonResponse({
        success: true,
        data: { value: 42 },
        error: null,
        meta: {
          request_id: 'req-success',
          timestamp: '2026-08-01T00:00:00Z',
        },
      })
    }) as typeof fetch

    const data = await apiRequest<{ value: number }>('/health')

    assert.deepEqual(data, { value: 42 })
    assert.equal(requestedUrl, '/api/v1/health')
    assert.equal(requestedHeaders.get('Accept'), 'application/json')
  })

  it('preserves backend error details and request id', async () => {
    globalThis.fetch = (async () =>
      jsonResponse(
        {
          success: false,
          data: null,
          error: {
            code: 'FIELD_INVALID',
            message: '字段无效',
            details: [{ field: 'code', reason: '格式错误' }],
          },
          meta: {
            request_id: 'req-error',
            timestamp: '2026-08-01T00:00:00Z',
          },
        },
        { status: 422 },
      )) as typeof fetch

    await assert.rejects(
      apiRequest('/fields'),
      (error: unknown) => {
        assert.ok(error instanceof ApiRequestError)
        assert.equal(error.status, 422)
        assert.equal(error.code, 'FIELD_INVALID')
        assert.equal(error.requestId, 'req-error')
        assert.deepEqual(error.details, [
          { field: 'code', reason: '格式错误' },
        ])
        return true
      },
    )
  })

  it('rejects JSON that does not match the shared response envelope', async () => {
    globalThis.fetch = (async () =>
      jsonResponse(
        { unexpected: true },
        {
          headers: { 'x-request-id': 'req-header' },
        },
      )) as typeof fetch

    await assert.rejects(
      apiRequest('/jobs'),
      (error: unknown) => {
        assert.ok(error instanceof ApiRequestError)
        assert.equal(error.code, 'INVALID_RESPONSE')
        assert.equal(error.requestId, 'req-header')
        return true
      },
    )
  })

  it('turns an internal timeout into a stable frontend error', async () => {
    globalThis.fetch = ((_input, init) =>
      new Promise((_resolve, reject) => {
        init?.signal?.addEventListener(
          'abort',
          () => reject(new DOMException('Aborted', 'AbortError')),
          { once: true },
        )
      })) as typeof fetch

    await assert.rejects(
      apiRequest('/slow', { timeoutMs: 5 }),
      (error: unknown) => {
        assert.ok(error instanceof ApiRequestError)
        assert.equal(error.status, 0)
        assert.equal(error.code, 'REQUEST_TIMEOUT')
        return true
      },
    )
  })

  it('preserves an external cancellation as an AbortError', async () => {
    const controller = new AbortController()

    globalThis.fetch = ((_input, init) =>
      new Promise((_resolve, reject) => {
        init?.signal?.addEventListener(
          'abort',
          () => reject(new DOMException('Aborted', 'AbortError')),
          { once: true },
        )
      })) as typeof fetch

    const request = apiRequest('/cancelled', {
      signal: controller.signal,
      timeoutMs: 100,
    })
    controller.abort()

    await assert.rejects(
      request,
      (error: unknown) => {
        assert.ok(error instanceof DOMException)
        assert.equal(error.name, 'AbortError')
        return true
      },
    )
  })
})

describe('formatApiRequestError', () => {
  it('includes the backend request id when one is available', () => {
    const error = new ApiRequestError(
      422,
      'FIELD_INVALID',
      '字段无效',
      [],
      'req-error',
    )

    assert.equal(
      formatApiRequestError(error),
      '字段无效（FIELD_INVALID · 请求 ID：req-error）',
    )
  })

  it('keeps the existing compact message without a request id', () => {
    const error = new ApiRequestError(
      0,
      'REQUEST_TIMEOUT',
      '请求超时，请稍后重试',
    )

    assert.equal(
      formatApiRequestError(error),
      '请求超时，请稍后重试（REQUEST_TIMEOUT）',
    )
  })
})
