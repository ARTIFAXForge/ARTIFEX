import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import { deleteResume, getResume, getResumes, parseResume } from './api.ts'

const originalFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = originalFetch
})

function responseEnvelope<T>(data: T, status = 200): Response {
  return new Response(JSON.stringify({
    success: true,
    data,
    error: null,
    meta: {
      request_id: 'req_resume_test',
      timestamp: '2026-08-11T00:00:00Z',
    },
  }), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('resume API', () => {
  it('lists resumes with pagination, keyword and parse status filters', async () => {
    let requestedUrl = ''
    globalThis.fetch = (async (input) => {
      requestedUrl = String(input)
      return responseEnvelope({
        items: [],
        page: 2,
        page_size: 50,
        total: 0,
        has_next: false,
      })
    }) as typeof fetch

    const result = await getResumes({
      page: 2,
      pageSize: 50,
      keyword: 'Python 简历',
      status: 'succeeded',
    })

    assert.equal(
      requestedUrl,
      '/api/v1/resumes?page=2&page_size=50&keyword=Python+%E7%AE%80%E5%8E%86&status=succeeded',
    )
    assert.equal(result.page_size, 50)
  })

  it('uploads multipart data without overriding the browser boundary', async () => {
    let requestedUrl = ''
    let requestedInit: RequestInit | undefined
    globalThis.fetch = (async (input, init) => {
      requestedUrl = String(input)
      requestedInit = init
      return responseEnvelope({
        resume_id: 'resume_01',
        file_name: 'candidate.pdf',
        parse_status: 'pending',
      }, 202)
    }) as typeof fetch

    const file = new File(['resume'], 'candidate.pdf', {
      type: 'application/pdf',
    })
    const accepted = await parseResume(file)

    assert.equal(requestedUrl, '/api/v1/resumes/parse')
    assert.equal(requestedInit?.method, 'POST')
    assert.ok(requestedInit?.body instanceof FormData)
    assert.equal(new Headers(requestedInit?.headers).get('Content-Type'), null)
    const body = requestedInit?.body as FormData
    assert.equal(body.has('skill_review_mode'), false)
    const uploadedFile = body.get('file')
    assert.ok(uploadedFile instanceof File)
    assert.equal(uploadedFile.name, 'candidate.pdf')
    assert.equal(accepted.resume_id, 'resume_01')
  })

  it('encodes identifiers when reading a result', async () => {
    let requestedUrl = ''
    globalThis.fetch = (async (input) => {
      requestedUrl = String(input)
      return responseEnvelope({
        resume_id: '简历/01',
        file_name: 'candidate.txt',
        parse_status: 'running',
        candidate_profile: null,
        warnings: [],
        failure: null,
      })
    }) as typeof fetch

    const result = await getResume('简历/01')

    assert.equal(requestedUrl, '/api/v1/resumes/%E7%AE%80%E5%8E%86%2F01')
    assert.equal(result.parse_status, 'running')
  })

  it('accepts the empty 204 deletion response', async () => {
    let requestedUrl = ''
    let requestedInit: RequestInit | undefined
    globalThis.fetch = (async (input, init) => {
      requestedUrl = String(input)
      requestedInit = init
      return new Response(null, { status: 204 })
    }) as typeof fetch

    assert.equal(await deleteResume('resume/01'), undefined)
    assert.equal(requestedUrl, '/api/v1/resumes/resume%2F01')
    assert.equal(requestedInit?.method, 'DELETE')
  })
})
