import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import { setApiRequestContext, type ApiResponse } from '../../api/client.ts'
import type { JobDetail } from '../jobs/api.ts'
import { getJobEvidenceQuality } from './api.ts'
import { evidenceQualityReportFixture } from './testFixtures.ts'

const originalFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = originalFetch
  setApiRequestContext({ csrfToken: null, workspaceId: null })
})

describe('evidence quality API', () => {
  it('encodes the job id, forwards the abort signal and workspace context', async () => {
    let requestedUrl = ''
    let requestedInit: RequestInit | undefined
    globalThis.fetch = (async (input, init) => {
      requestedUrl = String(input)
      requestedInit = init
      const payload: ApiResponse<typeof evidenceQualityReportFixture> = {
        success: true,
        data: evidenceQualityReportFixture,
        error: null,
        meta: {
          request_id: 'req_evidence_quality',
          timestamp: '2026-08-11T08:20:00Z',
        },
      }
      return new Response(JSON.stringify(payload), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    }) as typeof fetch
    setApiRequestContext({ csrfToken: null, workspaceId: 'ws_quality' })
    const controller = new AbortController()

    const report = await getJobEvidenceQuality('岗位/01', controller.signal)

    assert.equal(
      requestedUrl,
      '/api/v1/jobs/%E5%B2%97%E4%BD%8D%2F01/evidence-quality',
    )
    assert.equal(requestedInit?.signal, controller.signal)
    assert.equal(
      new Headers(requestedInit?.headers).get('X-Workspace-ID'),
      'ws_quality',
    )
    assert.equal(report.job_id, evidenceQualityReportFixture.job_id)
  })

  it('falls back to visible job evidence when the baseline backend has no audit route', async () => {
    const requestedUrls: string[] = []
    const job: JobDetail = {
      job_id: 'job_01',
      job_version_id: 'jobv_01',
      job_name: 'AI 应用工程师',
      normalized_name: 'ai_application_engineer',
      field: 'artificial_intelligence',
      field_name: '人工智能',
      level: 'junior',
      status: 'published',
      confidence: 0.92,
      version: 3,
      definition: '构建 AI 应用。',
      review_status: 'published',
      change_reason: null,
      core_responsibilities: ['构建 RAG 应用'],
      application_scenarios: ['企业知识库'],
      required_skills: [{
        skill_id: 'skill_python',
        skill_name: 'Python',
        category: 'software_development',
        category_name: '软件研发',
        weight: 0.9,
        confidence: 0.95,
        evidence_ids: ['ev_01'],
      }],
      preferred_skills: [],
      created_at: '2026-08-01T00:00:00Z',
      updated_at: '2026-08-11T00:00:00Z',
    }

    globalThis.fetch = (async (input) => {
      requestedUrls.push(String(input))
      if (requestedUrls.length === 1) {
        return new Response(JSON.stringify({
          success: false,
          data: null,
          error: { code: 'HTTP_404', message: 'Not Found' },
          meta: { request_id: 'req_missing_route', timestamp: '2026-08-11T00:00:00Z' },
        }), {
          status: 404,
          headers: { 'Content-Type': 'application/json' },
        })
      }
      return responseEnvelope(job)
    }) as typeof fetch

    const report = await getJobEvidenceQuality('job_01')

    assert.deepEqual(requestedUrls, [
      '/api/v1/jobs/job_01/evidence-quality',
      '/api/v1/jobs/job_01',
    ])
    assert.equal(report.report_mode, 'job_detail_fallback')
    assert.equal(report.overall_score, null)
    assert.equal(report.claim_support.find((claim) => claim.claim_type === 'skill')?.referenced_evidence_count, 1)
    assert.equal(report.dimensions.grounding.semantic_verification, 'not_assessed')
  })
})

function responseEnvelope<T>(data: T, status = 200): Response {
  return new Response(JSON.stringify({
    success: true,
    data,
    error: null,
    meta: {
      request_id: 'req_evidence_quality_fallback',
      timestamp: '2026-08-11T00:00:00Z',
    },
  }), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}
