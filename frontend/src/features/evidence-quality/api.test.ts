import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import { setApiRequestContext, type ApiResponse } from '../../api/client.ts'
import type { JobDetail } from '../jobs/api.ts'
import { getJobEvidenceQuality, getJobQualityReasons } from './api.ts'
import { evidenceQualityReportFixture } from '../../test/evidenceQualityReportFixture.ts'
import type { JobQualityReasons } from './types.ts'

const originalFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = originalFetch
  setApiRequestContext({ csrfToken: null, workspaceId: null })
})

describe('evidence quality API', () => {
  it('requests score reasons with bounded dimension details and evidence opt-in', async () => {
    const requestedUrls: string[] = []
    let requestedInit: RequestInit | undefined
    const reasons: JobQualityReasons = {
      available: true,
      evaluation_id: 'jdeval_preview_001',
      job_version_id: 'jv_preview_001',
      rubric_version: 'jd_comprehensive_rubric_v3.0',
      score_as_of: '2026-08-11T08:00:00Z',
      score_status: 'scored',
      dimensions: [],
      selected_dimension: 'content_quality',
      detail: null,
    }
    globalThis.fetch = (async (input, init) => {
      requestedUrls.push(String(input))
      requestedInit = init
      return responseEnvelope(reasons)
    }) as typeof fetch
    const controller = new AbortController()

    const result = await getJobQualityReasons('岗位/01', {
      dimension: 'content_quality',
      limit: 10,
      offset: 0,
      includeEvidence: true,
      signal: controller.signal,
    })

    assert.deepEqual(requestedUrls, [
      '/api/v1/jobs/%E5%B2%97%E4%BD%8D%2F01/quality-reasons?dimension=content_quality&limit=10&offset=0&include_evidence=true',
    ])
    assert.equal(requestedInit?.signal, controller.signal)
    assert.equal(result.selected_dimension, 'content_quality')
  })

  it('encodes the job id, forwards the abort signal and workspace context', async () => {
    const requestedUrls: string[] = []
    let requestedInit: RequestInit | undefined
    globalThis.fetch = (async (input, init) => {
      requestedUrls.push(String(input))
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

    assert.deepEqual(requestedUrls, [
      '/api/v1/jobs/%E5%B2%97%E4%BD%8D%2F01/evidence-quality',
    ])
    assert.equal(requestedInit?.signal, controller.signal)
    assert.equal(
      new Headers(requestedInit?.headers).get('X-Workspace-ID'),
      'ws_quality',
    )
    assert.equal(report.job_id, evidenceQualityReportFixture.job_id)
  })

  it('hydrates JD scores from job detail when the audit response omits them', async () => {
    const requestedUrls: string[] = []
    const job: JobDetail = {
      job_id: evidenceQualityReportFixture.job_id,
      job_number: 'JOB-001',
      note: null,
      published_at: '2026-08-10T00:00:00Z',
      job_version_id: evidenceQualityReportFixture.job_version_id,
      job_name: evidenceQualityReportFixture.job_name,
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
      sources: [],
      required_skills: [],
      preferred_skills: [],
      quality_scores: evidenceQualityReportFixture.jd_quality ?? null,
      generated_quality: null,
      created_at: '2026-08-01T00:00:00Z',
      updated_at: '2026-08-11T00:00:00Z',
    }

    globalThis.fetch = (async (input) => {
      const url = String(input)
      requestedUrls.push(url)
      return requestedUrls.length === 1
        ? responseEnvelope({
          ...evidenceQualityReportFixture,
          jd_quality: undefined,
          job_context: undefined,
        })
        : responseEnvelope(job)
    }) as typeof fetch

    const report = await getJobEvidenceQuality(evidenceQualityReportFixture.job_id)

    assert.deepEqual(requestedUrls, [
      `/api/v1/jobs/${evidenceQualityReportFixture.job_id}/evidence-quality`,
      `/api/v1/jobs/${evidenceQualityReportFixture.job_id}`,
    ])
    assert.equal(report.jd_quality?.jd_overall_score, 91)
  })

  it('falls back to visible job evidence when the baseline backend has no audit route', async () => {
    const requestedUrls: string[] = []
    const job: JobDetail = {
      job_id: 'job_01',
      job_number: 'JOB-001',
      note: null,
      published_at: '2026-08-10T00:00:00Z',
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
      sources: [],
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
      quality_scores: null,
      generated_quality: null,
      created_at: '2026-08-01T00:00:00Z',
      updated_at: '2026-08-11T00:00:00Z',
    }

    globalThis.fetch = (async (input) => {
      const url = String(input)
      requestedUrls.push(url)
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
      if (url.endsWith('/extraction')) {
        return responseEnvelope({
          payload: {
            title: job.job_name,
            field: job.field,
            level: job.level,
            definition: { text: job.definition, confidence: 1, evidence_ids: ['ev_01'] },
            responsibilities: [],
            application_scenarios: [],
            skills: [],
            overall_confidence: 1,
            warnings: [],
          },
        })
      }
      if (url.endsWith('/extraction/evidence')) {
        return responseEnvelope({
          claims: [
            {
              claim_type: 'title',
              text: job.job_name,
              requirement_type: null,
              evidence: [{
                evidence_id: 'ev_01',
                segment_id: 'seg_01',
                text_span: 'AI 应用工程师',
                source_text: '招聘岗位：AI 应用工程师。',
              }],
            },
            {
              claim_type: 'field',
              text: job.field,
              requirement_type: null,
              evidence: [{
                evidence_id: 'ev_01',
                segment_id: 'seg_01',
                text_span: 'AI 应用工程师',
                source_text: '招聘岗位：AI 应用工程师。',
              }],
            },
            {
              claim_type: 'definition',
              text: job.definition,
              requirement_type: null,
              evidence: [{
                evidence_id: 'ev_01',
                segment_id: 'seg_01',
                text_span: '构建 AI 应用',
                source_text: '负责构建 AI 应用。',
              }],
            },
            {
              claim_type: 'skill',
              text: 'Python',
              requirement_type: 'required',
              evidence: [{
                evidence_id: 'ev_01',
                segment_id: 'seg_01',
                text_span: '熟悉 Python',
                source_text: '1. 熟悉 Python，具备服务开发经验。',
              }],
            },
          ],
        })
      }
      return url.includes('/graphs/jobs/')
        ? responseEnvelope({
          evidences: [{
            evidence: {
              evidence_id: 'ev_01',
              segment_id: 'seg_01',
              text_span: '- 熟悉 Python',
              source_text: '1. 熟悉 Python，具备服务开发经验。',
            },
            source: {
              source_id: 'src_01',
              name: '岗位原始来源',
              source_type: 'public_dataset',
            },
          }],
          })
        : responseEnvelope(job)
    }) as typeof fetch

    const report = await getJobEvidenceQuality('job_01')

    assert.deepEqual(requestedUrls, [
      '/api/v1/jobs/job_01/evidence-quality',
      '/api/v1/jobs/job_01',
      '/api/v1/jobs/job_01/extraction',
      '/api/v1/jobs/job_01/extraction/evidence',
      '/api/v1/graphs/jobs/job_01',
    ])
    assert.equal(report.report_mode, 'job_detail_fallback')
    assert.equal(report.jd_quality, null)
    assert.equal(report.overall_score, null)
    assert.equal(report.claim_support.find((claim) => claim.claim_type === 'title')?.referenced_evidence_count, 1)
    assert.equal(report.claim_support.find((claim) => claim.claim_type === 'skill')?.referenced_evidence_count, 1)
    assert.equal(report.claim_support.find((claim) => claim.claim_type === 'definition')?.referenced_evidence_count, 1)
    assert.equal(report.scope.field, '人工智能')
    assert.equal(report.evidence_excerpts[0]?.source_text, '1. 熟悉 Python，具备服务开发经验。')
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
