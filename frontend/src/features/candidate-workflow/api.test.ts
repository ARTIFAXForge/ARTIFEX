import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import {
  archiveMatch,
  archiveResume,
  createMatch,
  getAllPublishedJobs,
  getMatches,
  getMatchRecommendation,
  getPublishedJobs,
  getResumes,
  unarchiveMatch,
  unarchiveResume,
} from './api.ts'

const originalFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = originalFetch
})

function responseEnvelope<T>(data: T): Response {
  return new Response(
    JSON.stringify({
      success: true,
      data,
      error: null,
      meta: {
        request_id: 'req_candidate_workflow_test',
        timestamp: '2026-08-22T00:00:00Z',
      },
    }),
    {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    },
  )
}

describe('candidate workflow API', () => {
  it('maps resume list filters to the real query contract', async () => {
    let requestedUrl = ''
    globalThis.fetch = (async (input) => {
      requestedUrl = String(input)
      return responseEnvelope({
        items: [],
        page: 2,
        page_size: 20,
        total: 0,
        has_next: false,
      })
    }) as typeof fetch

    await getResumes({ page: 2, keyword: '候选人 01', status: 'running' })

    assert.equal(
      requestedUrl,
      '/api/v1/resumes?page=2&page_size=20&keyword=%E5%80%99%E9%80%89%E4%BA%BA+01&status=running',
    )
  })

  it('keeps match creation server-aligned and normalizes omitted gap evidence', async () => {
    let requestBody: Record<string, unknown> | undefined
    globalThis.fetch = (async (_input, init) => {
      requestBody = JSON.parse(String(init?.body)) as Record<string, unknown>
      return responseEnvelope({
        match_id: 'match_01',
        target_job_id: 'job_01',
        resume_id: null,
        candidate_name: null,
        overall_score: 0.5,
        match_level: 'fair',
        dimension_scores: {
          required_skills: 0.5,
          preferred_skills: 0,
          project_experience: 0,
          domain_experience: 0,
        },
        matched_skills: [],
        missing_skills: [{
          skill_id: 'skill_01',
          skill_name: 'Python',
          importance: 1,
          reason: '未覆盖',
        }],
        advantage_skills: [],
        status: 'succeeded',
        error_message: null,
        interview_recommendation: 'conditional_review',
        eligibility_status: 'unknown',
        evidence_report: {
          algorithm_version: 'evidence-grounded/2.0.0',
          recommendation: 'conditional_review',
          eligibility: 'unknown',
          assessments: [{
            requirement_id: 'requirement_000000000000000000000001',
            category: 'responsibility',
            statement: '实现异步任务重试与恢复',
            verdict: 'transferable',
            transfer_reason: '真实项目使用 PostgreSQL Worker 实现相同恢复机制',
            evidence_segment_ids: ['seg_0123456789abcdef'],
          }],
          interview_questions: ['是否实际操作过目标岗位使用的 Celery？'],
        },
        created_at: '2026-08-22T00:00:00Z',
        updated_at: '2026-08-22T00:00:00Z',
      })
    }) as typeof fetch

    const result = await createMatch({
      target_job_id: 'job_01',
      candidate_skills: [{ skill_name: 'Python', source: 'skills' }],
    })

    assert.deepEqual(requestBody?.options, {
      include_recommendations: false,
      include_learning_path: false,
    })
    assert.deepEqual(result.missing_skills[0]?.job_evidence_ids, [])
    assert.equal(result.interview_recommendation, 'conditional_review')
    assert.equal(result.eligibility_status, 'unknown')
    assert.equal(result.evidence_report?.assessments[0]?.verdict, 'transferable')
    assert.deepEqual(result.evidence_report?.assessments[0]?.evidence_segment_ids, [
      'seg_0123456789abcdef',
    ])
  })

  it('uses the bodyless resume archive and unarchive routes', async () => {
    const requests: Array<{ url: string; method: string | undefined; body: BodyInit | null | undefined }> = []
    globalThis.fetch = (async (input, init) => {
      requests.push({ url: String(input), method: init?.method, body: init?.body })
      return responseEnvelope({
        resource_type: 'resume',
        resource_id: 'resume/01',
        status: requests.length === 1 ? 'archived' : 'active',
      })
    }) as typeof fetch

    await archiveResume('resume/01')
    await unarchiveResume('resume/01')

    assert.deepEqual(requests, [
      {
        url: '/api/v1/resumes/resume%2F01/archive',
        method: 'POST',
        body: undefined,
      },
      {
        url: '/api/v1/resumes/resume%2F01/unarchive',
        method: 'POST',
        body: undefined,
      },
    ])
  })

  it('lists archived matching records only when the archive view is requested', async () => {
    let requestedUrl = ''
    globalThis.fetch = (async (input) => {
      requestedUrl = String(input)
      return responseEnvelope({
        items: [],
        page: 1,
        page_size: 20,
        total: 0,
        has_next: false,
      })
    }) as typeof fetch

    await getMatches({ archived: true, status: 'failed' })

    assert.equal(
      requestedUrl,
      '/api/v1/matches?page=1&page_size=20&status=failed&archived=true',
    )
  })

  it('searches all published jobs through the server instead of only filtering page one', async () => {
    let requestedUrl = ''
    globalThis.fetch = (async (input) => {
      requestedUrl = String(input)
      return responseEnvelope({
        items: [],
        page: 1,
        page_size: 100,
        total: 0,
        has_next: false,
      })
    }) as typeof fetch

    await getPublishedJobs({ keyword: '  光电嵌入式  ' })

    assert.equal(
      requestedUrl,
      '/api/v1/jobs?page=1&page_size=100&keyword=%E5%85%89%E7%94%B5%E5%B5%8C%E5%85%A5%E5%BC%8F&status=published',
    )
  })

  it('loads every published-job page so options after the first 100 remain reachable', async () => {
    const requestedUrls: string[] = []
    globalThis.fetch = (async (input) => {
      const url = String(input)
      requestedUrls.push(url)
      const secondPage = url.includes('page=2')
      return responseEnvelope({
        items: [{
          job_id: secondPage ? 'job_101' : 'job_001',
          job_name: secondPage ? '第 101 个岗位' : '第 1 个岗位',
          job_number: secondPage ? 'JOB-101' : 'JOB-001',
          level: 'senior',
        }],
        page: secondPage ? 2 : 1,
        page_size: 100,
        total: 2,
        has_next: !secondPage,
      })
    }) as typeof fetch

    const jobs = await getAllPublishedJobs({ keyword: '光电' })

    assert.deepEqual(jobs.map((job) => job.job_id), ['job_001', 'job_101'])
    assert.deepEqual(requestedUrls, [
      '/api/v1/jobs?page=1&page_size=100&keyword=%E5%85%89%E7%94%B5&status=published',
      '/api/v1/jobs?page=2&page_size=100&keyword=%E5%85%89%E7%94%B5&status=published',
    ])
  })

  it('uses reversible, bodyless match archive routes', async () => {
    const requests: Array<{ url: string; method: string | undefined }> = []
    globalThis.fetch = (async (input, init) => {
      requests.push({ url: String(input), method: init?.method })
      return responseEnvelope({
        resource_type: 'match',
        resource_id: 'match/01',
        status: requests.length === 1 ? 'archived' : 'active',
      })
    }) as typeof fetch

    await archiveMatch('match/01')
    await unarchiveMatch('match/01')

    assert.deepEqual(requests, [
      { url: '/api/v1/matches/match%2F01/archive', method: 'POST' },
      { url: '/api/v1/matches/match%2F01/unarchive', method: 'POST' },
    ])
  })

  it('restores the latest growth plan from the workspace-scoped match route', async () => {
    const requests: string[] = []
    globalThis.fetch = (async (input) => {
      const url = String(input)
      requests.push(url)
      return responseEnvelope({ recommendation_id: 'rec_latest', match_id: 'match/01' })
    }) as typeof fetch

    await getMatchRecommendation('match/01')

    assert.deepEqual(requests, [
      '/api/v1/matches/match%2F01/recommendation',
    ])
  })
})
