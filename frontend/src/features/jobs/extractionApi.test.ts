import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { setApiRequestContext } from '../../api/client.ts'
import {
  getCurrentExtraction,
  getCurrentExtractionEvidence,
  getExtractionRevision,
  getExtractionRevisions,
  restoreExtractionRevision,
  updateCurrentExtraction,
} from './extractionApi.ts'

function responseEnvelope<T>(data: T): Response {
  return new Response(JSON.stringify({
    success: true,
    data,
    error: null,
    meta: { request_id: 'req_extraction_test', timestamp: '2026-08-19T08:00:00Z' },
  }), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('current extraction API', () => {
  it('uses the current revision read path and the guarded update path', async () => {
    const requests: Array<{ url: string; init?: RequestInit }> = []
    globalThis.fetch = (async (input, init) => {
      requests.push({ url: String(input), init })
      return responseEnvelope(requests.length === 1 ? { payload: {} } : { claims: [] })
    }) as typeof fetch
    setApiRequestContext({ csrfToken: null, workspaceId: 'ws_extraction' })
    const controller = new AbortController()

    await getCurrentExtraction('job/01', controller.signal)
    await getCurrentExtractionEvidence('job/01', controller.signal)
    await getExtractionRevisions('job/01', { page: 2, pageSize: 50, signal: controller.signal })
    await getExtractionRevision('job/01', 2, controller.signal)
    await updateCurrentExtraction(
      'job/01',
      { payload: {} as never, reason: '补充岗位职责' },
      { revisionNo: 3, idempotencyKey: 'idem-job-edit-1', signal: controller.signal },
    )

    assert.deepEqual(requests.map((request) => request.url), [
      '/api/v1/jobs/job%2F01/extraction',
      '/api/v1/jobs/job%2F01/extraction/evidence',
      '/api/v1/jobs/job%2F01/extraction/revisions?page=2&page_size=50',
      '/api/v1/jobs/job%2F01/extraction/revisions/2',
      '/api/v1/jobs/job%2F01/extraction',
    ])
    assert.equal(requests[0]?.init?.signal, controller.signal)
    assert.equal(
      new Headers(requests[0]?.init?.headers).get('X-Workspace-ID'),
      'ws_extraction',
    )
    assert.equal(requests[4]?.init?.method, 'PUT')
    assert.equal(new Headers(requests[4]?.init?.headers).get('If-Match'), '"3"')
    assert.equal(new Headers(requests[4]?.init?.headers).get('Idempotency-Key'), 'idem-job-edit-1')
  })

  it('uses guarded restore headers for an older revision', async () => {
    const requests: Array<{ url: string; init?: RequestInit }> = []
    globalThis.fetch = (async (input, init) => {
      requests.push({ url: String(input), init })
      return responseEnvelope({ changed: true, current: {}, revision: {} })
    }) as typeof fetch
    setApiRequestContext({ csrfToken: null, workspaceId: 'ws_extraction' })

    await restoreExtractionRevision(
      'job/01',
      2,
      { reason: '回滚错误抽取' },
      { revisionNo: 4, idempotencyKey: 'idem-restore-1' },
    )

    assert.equal(requests[0]?.url, '/api/v1/jobs/job%2F01/extraction/revisions/2/restore')
    assert.equal(requests[0]?.init?.method, 'POST')
    assert.equal(new Headers(requests[0]?.init?.headers).get('If-Match'), '"4"')
    assert.equal(new Headers(requests[0]?.init?.headers).get('Idempotency-Key'), 'idem-restore-1')
  })
})
