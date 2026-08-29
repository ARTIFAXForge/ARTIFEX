import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { ApiRequestError } from '../../api/client.ts'
import {
  classifyApiError,
  getApiErrorMessage,
  isNetworkError,
  isRetryableApiError,
} from './apiError.ts'

describe('classifyApiError', () => {
  it('carries the request id so a page error can be found in server logs', () => {
    const error = new ApiRequestError(
      500,
      'INTERNAL_ERROR',
      '服务内部错误',
      [],
      null,
      'req_abc123',
    )

    const classified = classifyApiError(error)

    assert.equal(classified.requestId, 'req_abc123')
    assert.equal(classified.status, 500)
    assert.equal(classified.retryable, true)
    assert.equal(classified.tone, 'error')
  })

  it('surfaces Retry-After on 429 instead of dropping it', () => {
    const error = new ApiRequestError(429, 'RATE_LIMITED', '请求过于频繁', [], 42)

    const classified = classifyApiError(error)

    assert.equal(classified.retryAfterSeconds, 42)
    assert.match(classified.detail, /42 秒/)
    assert.equal(classified.retryable, true)
  })

  it('gives a deleted snapshot two ways out instead of a dead end', () => {
    const error = new ApiRequestError(404, 'NOT_FOUND', '快照不存在')

    const classified = classifyApiError(error, {
      resourceKind: 'snapshot',
      notFoundActions: [
        { kind: 'navigate', label: '回到快照目录', href: '/app/graphs' },
        { kind: 'navigate', label: '创建新快照', href: '/app/graphs' },
      ],
    })

    assert.equal(classified.title, '快照不存在或已被删除')
    assert.equal(classified.retryable, false)
    assert.deepEqual(
      classified.actions.map((action) => action.label),
      ['回到快照目录', '创建新快照'],
    )
  })

  it('treats 409 as a conflict that must not be blindly retried', () => {
    const error = new ApiRequestError(409, 'CONFLICT', '版本已过期')

    const classified = classifyApiError(error)

    assert.equal(classified.retryable, false)
    assert.equal(classified.tone, 'warning')
    assert.deepEqual(
      classified.actions.map((action) => action.kind),
      ['reload'],
    )
  })

  it('recognises both shapes of a network failure', () => {
    const transportError = new ApiRequestError(0, 'NETWORK_ERROR', '无法连接服务')

    assert.equal(isNetworkError(transportError), true)
    assert.equal(isNetworkError(new TypeError('Failed to fetch')), true)
    assert.equal(classifyApiError(transportError).retryable, true)
    assert.equal(classifyApiError(new TypeError('x')).title, '无法连接服务')
  })

  it('falls back to the resource name for non-Error throwables', () => {
    assert.equal(
      classifyApiError('boom', { resource: '抽取记录' }).detail,
      '加载抽取记录时发生未知错误',
    )
    assert.equal(getApiErrorMessage(null, '图谱快照'), '加载图谱快照时发生未知错误')
  })
})

describe('isRetryableApiError', () => {
  it('retries transport faults and 5xx only', () => {
    assert.equal(
      isRetryableApiError(new ApiRequestError(0, 'NETWORK_ERROR', 'x')),
      true,
    )
    assert.equal(
      isRetryableApiError(new ApiRequestError(503, 'UNAVAILABLE', 'x')),
      true,
    )
    assert.equal(
      isRetryableApiError(new ApiRequestError(404, 'NOT_FOUND', 'x')),
      false,
    )
    // 429 走 Retry-After 倒计时，不参与自动退避重试。
    assert.equal(
      isRetryableApiError(new ApiRequestError(429, 'RATE_LIMITED', 'x')),
      false,
    )
  })

  it('never retries an aborted request', () => {
    const aborted = new Error('aborted')
    aborted.name = 'AbortError'
    assert.equal(isRetryableApiError(aborted), false)
  })
})
