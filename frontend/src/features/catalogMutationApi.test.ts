import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import { setApiRequestContext, type ApiResponse } from '../api/client.ts'
import {
  archiveOccupationField,
  unarchiveOccupationField,
} from './fields/api.ts'
import { archiveJob, unarchiveJob, updateJob } from './jobs/api.ts'
import { archiveSkill, unarchiveSkill } from './skills/api.ts'

const originalFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = originalFetch
  setApiRequestContext({ csrfToken: null, workspaceId: null })
})

function responseEnvelope<T>(data: T): Response {
  const body: ApiResponse<T> = {
    success: true,
    data,
    error: null,
    meta: {
      request_id: 'req_catalog_mutation_test',
      timestamp: '2026-08-19T08:00:00Z',
    },
  }

  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('catalog mutation API routes', () => {
  it('uses bodyless archive and unarchive POSTs for all catalog resources', async () => {
    const requests: Array<{ url: string; init?: RequestInit }> = []
    globalThis.fetch = (async (input, init) => {
      requests.push({ url: String(input), init })
      return responseEnvelope({
        resource_type: 'catalog',
        resource_id: 'resource-1',
        status: 'published',
      })
    }) as typeof fetch

    await archiveJob('job/01')
    await unarchiveJob('job/01')
    await archiveSkill('skill/01')
    await unarchiveSkill('skill/01')
    await archiveOccupationField('data/platform')
    await unarchiveOccupationField('data/platform')

    assert.deepEqual(
      requests.map((request) => [request.url, request.init?.method, request.init?.body]),
      [
        ['/api/v1/jobs/job%2F01/archive', 'POST', undefined],
        ['/api/v1/jobs/job%2F01/unarchive', 'POST', undefined],
        ['/api/v1/skills/skill%2F01/archive', 'POST', undefined],
        ['/api/v1/skills/skill%2F01/unarchive', 'POST', undefined],
        ['/api/v1/fields/data%2Fplatform/archive', 'POST', undefined],
        ['/api/v1/fields/data%2Fplatform/unarchive', 'POST', undefined],
      ],
    )
  })

  it('sends the narrowed PATCH shape with a required note key', async () => {
    let request: { url: string; init?: RequestInit } | undefined
    globalThis.fetch = (async (input, init) => {
      request = { url: String(input), init }
      return responseEnvelope({
        job_id: 'job-01',
        job_number: 'JOB-000001',
        note: null,
      })
    }) as typeof fetch

    await updateJob('job-01', { note: null })

    assert.equal(request?.url, '/api/v1/jobs/job-01')
    assert.equal(request?.init?.method, 'PATCH')
    assert.deepEqual(JSON.parse(String(request?.init?.body)), { note: null })
  })
})
