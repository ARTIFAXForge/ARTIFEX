import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import { ApiRequestError, setApiRequestContext, type ApiResponse } from '../../api/client.ts'
import {
  generateEmergingJob,
  getJob,
  getLatestEcosystemTrends,
  getLatestGenerationTrends,
  optimizeJob,
} from './api.ts'
import { buildJobsPath } from './jobQuery.ts'

const originalFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = originalFetch
  setApiRequestContext({ csrfToken: null, workspaceId: null })
})

function responseEnvelope<T>(data: T): Response {
  const payload: ApiResponse<T> = {
    success: true,
    data,
    error: null,
    meta: {
      request_id: 'request_optimization',
      timestamp: '2026-08-25T08:00:00Z',
    },
  }
  return new Response(JSON.stringify(payload), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('jobs API query', () => {
  it('uses the runtime list parameters and encodes values', () => {
    assert.equal(
      buildJobsPath({
        page: 2,
        pageSize: 50,
        keyword: 'AI 平台',
        field: 'data_governance',
        level: 'senior',
        status: 'published',
      }),
      '/jobs?page=2&page_size=50&keyword=AI+%E5%B9%B3%E5%8F%B0&field=data_governance&level=senior&status=published',
    )
  })

  it('keeps job details loadable during a rolling backend upgrade', async () => {
    let requestedUrl = ''
    globalThis.fetch = (async (input) => {
      requestedUrl = String(input)
      return responseEnvelope({
        job_id: 'job_legacy',
        job_name: '旧版岗位详情',
      })
    }) as typeof fetch

    const detail = await getJob('岗位/01')

    assert.equal(requestedUrl, '/api/v1/jobs/%E5%B2%97%E4%BD%8D%2F01')
    assert.deepEqual(detail.sources, [])
  })
})

describe('existing job capability evolution API', () => {
  it('posts the real optimization contract with workspace, CSRF and idempotency guards', async () => {
    let requestedUrl = ''
    let requestedInit: RequestInit | undefined
    globalThis.fetch = (async (input, init) => {
      requestedUrl = String(input)
      requestedInit = init
      return responseEnvelope({ job_id: '岗位/01', status: 'published', version: 4 })
    }) as typeof fetch
    setApiRequestContext({ csrfToken: 'csrf_optimization', workspaceId: 'ws_optimization' })
    const controller = new AbortController()

    const result = await optimizeJob(
      '岗位/01',
      { idempotencyKey: 'optimization_request_01', signal: controller.signal },
    )

    assert.equal(requestedUrl, '/api/v1/jobs/%E5%B2%97%E4%BD%8D%2F01/evolution/optimize')
    assert.equal(requestedInit?.method, 'POST')
    assert.equal(requestedInit?.credentials, 'include')
    assert.equal(requestedInit?.signal, controller.signal)
    assert.deepEqual(JSON.parse(String(requestedInit?.body)), {})
    const headers = new Headers(requestedInit?.headers)
    assert.equal(headers.get('Idempotency-Key'), 'optimization_request_01')
    assert.equal(headers.get('X-Workspace-ID'), 'ws_optimization')
    assert.equal(headers.get('X-CSRF-Token'), 'csrf_optimization')
    assert.equal(result.version, 4)
  })

  it('reads an existing ecosystem snapshot without triggering a trend scan', async () => {
    let requestedUrl = ''
    let requestedInit: RequestInit | undefined
    globalThis.fetch = (async (input, init) => {
      requestedUrl = String(input)
      requestedInit = init
      return responseEnvelope({ scan_run_id: 'scan_01', topics: [] })
    }) as typeof fetch
    setApiRequestContext({ csrfToken: 'csrf_optimization', workspaceId: 'ws_optimization' })
    const controller = new AbortController()

    const snapshot = await getLatestEcosystemTrends('岗位/01', controller.signal)

    assert.equal(requestedUrl, '/api/v1/ecosystem-trends/latest?job_id=%E5%B2%97%E4%BD%8D%2F01')
    assert.equal(requestedInit?.method, undefined)
    assert.equal(requestedInit?.signal, controller.signal)
    const headers = new Headers(requestedInit?.headers)
    assert.equal(headers.get('X-Workspace-ID'), 'ws_optimization')
    assert.equal(headers.get('X-CSRF-Token'), null)
    assert.equal(snapshot.scan_run_id, 'scan_01')
  })

  it('propagates LLM-unavailable failures without retrying or using a rules fallback', async () => {
    let requestCount = 0
    globalThis.fetch = (async () => {
      requestCount += 1
      return new Response(JSON.stringify({
        success: false,
        data: null,
        error: {
          code: 'JOB_OPTIMIZATION_LLM_UNAVAILABLE',
          message: '真实 LLM 暂时不可用',
        },
        meta: { request_id: 'request_503', timestamp: '2026-08-25T08:00:00Z' },
      }), {
        status: 503,
        headers: { 'Content-Type': 'application/json' },
      })
    }) as typeof fetch

    await assert.rejects(
      optimizeJob(
        'job_01',
        { idempotencyKey: 'optimization_request_503' },
      ),
      (error: unknown) => (
        error instanceof ApiRequestError &&
        error.status === 503 &&
        error.code === 'JOB_OPTIMIZATION_LLM_UNAVAILABLE'
      ),
    )
    assert.equal(requestCount, 1)
  })
})

describe('directed emerging job generation API', () => {
  it('posts a bounded natural-language request with workspace, CSRF and idempotency guards', async () => {
    let requestedUrl = ''
    let requestedInit: RequestInit | undefined
    globalThis.fetch = (async (input, init) => {
      requestedUrl = String(input)
      requestedInit = init
      return responseEnvelope({ job_id: 'job_new', status: 'published', version: 1 })
    }) as typeof fetch
    setApiRequestContext({ csrfToken: 'csrf_generation', workspaceId: 'ws_generation' })
    const controller = new AbortController()

    const result = await generateEmergingJob(
      {
        direction: '生成企业知识库检索与智能体编排岗位',
        field: 'artificial_intelligence',
        level: 'senior',
        allow_web_search: false,
      },
      { idempotencyKey: 'generation_request_01', signal: controller.signal },
    )

    assert.equal(requestedUrl, '/api/v1/emerging-jobs/generate')
    assert.equal(requestedInit?.method, 'POST')
    assert.equal(requestedInit?.credentials, 'include')
    assert.equal(requestedInit?.signal, controller.signal)
    assert.deepEqual(JSON.parse(String(requestedInit?.body)), {
      direction: '生成企业知识库检索与智能体编排岗位',
      field: 'artificial_intelligence',
      level: 'senior',
      allow_web_search: false,
    })
    const headers = new Headers(requestedInit?.headers)
    assert.equal(headers.get('Idempotency-Key'), 'generation_request_01')
    assert.equal(headers.get('X-Workspace-ID'), 'ws_generation')
    assert.equal(headers.get('X-CSRF-Token'), 'csrf_generation')
    assert.equal(result.version, 1)
  })

  it('reads the cached global hotspot snapshot without claiming an existing job', async () => {
    let requestedUrl = ''
    globalThis.fetch = (async (input) => {
      requestedUrl = String(input)
      return responseEnvelope({ scan_run_id: 'scan_global', topics: [] })
    }) as typeof fetch

    const result = await getLatestGenerationTrends()

    assert.equal(requestedUrl, '/api/v1/ecosystem-trends/latest')
    assert.equal(result.scan_run_id, 'scan_global')
  })

  it('does not downgrade to fabricated content after a real model failure', async () => {
    let requestCount = 0
    globalThis.fetch = (async () => {
      requestCount += 1
      return new Response(JSON.stringify({
        success: false,
        data: null,
        error: {
          code: 'JOB_GENERATION_LLM_UNAVAILABLE',
          message: '真实 LLM 暂时不可用；未创建岗位',
        },
        meta: { request_id: 'request_503', timestamp: '2026-08-26T08:00:00Z' },
      }), {
        status: 503,
        headers: { 'Content-Type': 'application/json' },
      })
    }) as typeof fetch

    await assert.rejects(
      generateEmergingJob(
        { direction: '生成企业知识库检索与智能体编排岗位' },
        { idempotencyKey: 'generation_503' },
      ),
      (error: unknown) => error instanceof ApiRequestError
        && error.status === 503
        && error.code === 'JOB_GENERATION_LLM_UNAVAILABLE',
    )
    assert.equal(requestCount, 1)
  })
})
