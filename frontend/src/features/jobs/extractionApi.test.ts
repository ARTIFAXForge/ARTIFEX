import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import { setApiRequestContext, type ApiResponse } from '../../api/client.ts'
import {
  formatRevisionETag,
  getCurrentExtraction,
  getExtractionRevision,
  getExtractionRevisions,
  restoreExtractionRevision,
  updateCurrentExtraction,
  type ExtractionMutationData,
  type ExtractionPayload,
  type ExtractionRevisionData,
  type ExtractionRevisionPage,
} from './extractionApi.ts'

const originalFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = originalFetch
  setApiRequestContext({ csrfToken: null, workspaceId: null })
})

const payload: ExtractionPayload = {
  title: 'AI 应用工程师',
  field: 'artificial_intelligence',
  level: 'junior',
  definition: {
    text: '构建 AI 应用。',
    confidence: 0.9,
    evidence_ids: ['ev_01'],
  },
  responsibilities: [],
  application_scenarios: [],
  skills: [],
  overall_confidence: 0.9,
  warnings: [],
}

const revision: ExtractionRevisionData = {
  job_id: 'job/01',
  revision_id: 'rev_03',
  revision_no: 3,
  source: 'human',
  parent_revision_id: 'rev_02',
  restored_from_revision_id: null,
  run_id: null,
  created_by: 'user_01',
  created_at: '2026-08-19T08:00:00Z',
  change_reason: '补充岗位定义',
  schema_version: '1',
  normalizer_version: '1',
  diff_version: '1',
  payload_digest: 'sha256:payload',
  source_revision_id: null,
  source_content_digest: null,
  diff_from_previous: null,
  diff_summary: '补充岗位定义',
  payload,
}

function responseEnvelope<T>(data: T): Response {
  const body: ApiResponse<T> = {
    success: true,
    data,
    error: null,
    meta: {
      request_id: 'req_extraction_test',
      timestamp: '2026-08-19T08:00:00Z',
    },
  }

  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('extraction API', () => {
  it('uses encoded read paths, pagination, abort signals, and workspace context', async () => {
    const requests: Array<{ url: string; init?: RequestInit }> = []
    globalThis.fetch = (async (input, init) => {
      requests.push({ url: String(input), init })
      if (requests.length === 1) return responseEnvelope(revision)
      if (requests.length === 2) {
        const page: ExtractionRevisionPage = {
          items: [revision],
          page: 2,
          page_size: 20,
          total: 1,
          has_next: false,
        }
        return responseEnvelope(page)
      }
      return responseEnvelope(revision)
    }) as typeof fetch
    setApiRequestContext({ csrfToken: null, workspaceId: 'ws_extraction' })
    const controller = new AbortController()

    await getCurrentExtraction('job/01', controller.signal)
    await getExtractionRevisions('job/01', 2, 20, controller.signal)
    await getExtractionRevision('job/01', 3, controller.signal)

    assert.deepEqual(requests.map((request) => request.url), [
      '/api/v1/jobs/job%2F01/extraction',
      '/api/v1/jobs/job%2F01/extraction/revisions?page=2&page_size=20',
      '/api/v1/jobs/job%2F01/extraction/revisions/3',
    ])
    assert.equal(requests[0]?.init?.signal, controller.signal)
    assert.equal(
      new Headers(requests[0]?.init?.headers).get('X-Workspace-ID'),
      'ws_extraction',
    )
  })

  it('sends If-Match and the same idempotency key for update and restore', async () => {
    const requests: Array<{ url: string; init?: RequestInit }> = []
    const mutation: ExtractionMutationData = {
      changed: true,
      current: revision,
      revision,
    }
    globalThis.fetch = (async (input, init) => {
      requests.push({ url: String(input), init })
      return responseEnvelope(mutation)
    }) as typeof fetch
    const controller = new AbortController()
    const idempotencyKey = 'extraction-test-key'

    await updateCurrentExtraction(
      'job/01',
      { payload, reason: '人工优化' },
      { revisionNo: 3, idempotencyKey, signal: controller.signal },
    )
    await restoreExtractionRevision(
      'job/01',
      1,
      { reason: '恢复评审版本' },
      { revisionNo: 3, idempotencyKey, signal: controller.signal },
    )

    assert.equal(formatRevisionETag(3), '"3"')
    assert.deepEqual(requests.map((request) => request.url), [
      '/api/v1/jobs/job%2F01/extraction',
      '/api/v1/jobs/job%2F01/extraction/revisions/1/restore',
    ])
    for (const request of requests) {
      assert.equal(request.init?.method, request.url.endsWith('restore') ? 'POST' : 'PUT')
      const headers = new Headers(request.init?.headers)
      assert.equal(headers.get('If-Match'), '"3"')
      assert.equal(headers.get('Idempotency-Key'), idempotencyKey)
      assert.equal(request.init?.signal, controller.signal)
    }
    assert.deepEqual(JSON.parse(String(requests[0]?.init?.body)), {
      payload,
      reason: '人工优化',
    })
    assert.deepEqual(JSON.parse(String(requests[1]?.init?.body)), {
      reason: '恢复评审版本',
    })
  })

  it('omits the restore body when the optional reason is not supplied', async () => {
    const requests: Array<{ url: string; init?: RequestInit }> = []
    globalThis.fetch = (async (input, init) => {
      requests.push({ url: String(input), init })
      return responseEnvelope<ExtractionMutationData>({
        changed: true,
        current: revision,
        revision,
      })
    }) as typeof fetch

    await restoreExtractionRevision('job/01', 1, undefined, {
      revisionNo: 3,
      idempotencyKey: 'restore-without-body',
    })

    assert.equal(requests[0]?.init?.body, undefined)
    assert.equal(
      new Headers(requests[0]?.init?.headers).get('If-Match'),
      '"3"',
    )
    assert.equal(
      new Headers(requests[0]?.init?.headers).get('Idempotency-Key'),
      'restore-without-body',
    )
  })
})
