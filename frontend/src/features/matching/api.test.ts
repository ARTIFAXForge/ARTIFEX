import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import {
  buildMatchesPath,
  createLearningPath,
  createMatch,
  createRecommendation,
  getMatches,
  getLearningPath,
  getMatch,
  getMatchLearningPath,
  getMatchRecommendation,
  getRecommendation,
} from './api.ts'
import {
  clearDerivedArtifactRegistry,
  rememberMatchId,
} from './artifactRegistry.ts'
import type {
  LearningPath,
  MatchDetail,
  Recommendation,
} from './types.ts'

const originalFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = originalFetch
  clearDerivedArtifactRegistry()
})

const matchDetailFixture: MatchDetail = {
  match_id: 'match_01',
  target_job_id: 'job_01',
  resume_id: 'resume_01',
  candidate_name: '候选人',
  overall_score: 0.72,
  match_level: 'good',
  dimension_scores: {
    required_skills: 0.8,
    preferred_skills: 0.6,
    project_experience: 0.7,
    domain_experience: 0.6,
  },
  matched_skills: [],
  missing_skills: [],
  advantage_skills: [],
  status: 'succeeded',
  error_message: null,
  recommendation_id: 'recommendation_01',
  learning_path_id: 'learning_path_01',
  created_at: '2026-08-11T00:00:00Z',
  updated_at: '2026-08-11T00:00:00Z',
}

const recommendationFixture: Recommendation = {
  recommendation_id: 'recommendation_01',
  match_id: 'match_01',
  target_job_id: 'job_01',
  generation: 1,
  overall_score: 0.72,
  summary: '建议摘要',
  items: [],
  created_at: '2026-08-11T00:00:00Z',
}

const learningPathFixture: LearningPath = {
  learning_path_id: 'learning_path_01',
  match_id: 'match_01',
  target_job_id: 'job_01',
  generation: 1,
  requested_time_budget_weeks: 8,
  weekly_hours: 10,
  total_weeks: 8,
  total_hours: 80,
  expected_duration: '约 8 周',
  steps: [],
  created_at: '2026-08-11T00:00:00Z',
}

function responseEnvelope<T>(data: T, status = 200): Response {
  return new Response(JSON.stringify({
    success: true,
    data,
    error: null,
    meta: {
      request_id: 'req_matching_test',
      timestamp: '2026-08-11T00:00:00Z',
    },
  }), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('matching API', () => {
  it('builds the runtime list query and encodes filters', () => {
    assert.equal(
      buildMatchesPath({
        page: 2,
        pageSize: 50,
        jobId: '岗位/AI',
        resumeId: '简历 01',
        status: 'succeeded',
      }),
      '/matches?page=2&page_size=50&job_id=%E5%B2%97%E4%BD%8D%2FAI&resume_id=%E7%AE%80%E5%8E%86+01&status=succeeded',
    )
  })

  it('creates a match with both derived-result options enabled', async () => {
    let requestedUrl = ''
    let requestedInit: RequestInit | undefined
    globalThis.fetch = (async (input, init) => {
      requestedUrl = String(input)
      requestedInit = init
      return responseEnvelope(matchDetailFixture, 201)
    }) as typeof fetch

    await createMatch({
      target_job_id: 'job_01',
      resume_id: 'resume_01',
      options: {
        include_recommendations: true,
        include_learning_path: true,
      },
    })

    assert.equal(requestedUrl, '/api/v1/matches')
    assert.equal(requestedInit?.method, 'POST')
    assert.deepEqual(JSON.parse(String(requestedInit?.body)), {
      target_job_id: 'job_01',
      resume_id: 'resume_01',
      options: {
        include_recommendations: true,
        include_learning_path: true,
      },
    })
  })

  it('restores derived results through remembered exact IDs without new backend routes', async () => {
    const requestedUrls: string[] = []
    globalThis.fetch = (async (input) => {
      requestedUrls.push(String(input))
      if (String(input).includes('/recommendations/')) {
        return responseEnvelope({ ...recommendationFixture, match_id: '匹配/01' })
      }
      if (String(input).includes('/learning-paths/')) {
        return responseEnvelope({ ...learningPathFixture, match_id: '匹配/01' })
      }
      return responseEnvelope({ ...matchDetailFixture, match_id: '匹配/01' })
    }) as typeof fetch

    await getMatch('匹配/01')
    await getMatchRecommendation('匹配/01')
    await getMatchLearningPath('匹配/01')

    assert.deepEqual(requestedUrls, [
      '/api/v1/matches/%E5%8C%B9%E9%85%8D%2F01',
      '/api/v1/recommendations/recommendation_01',
      '/api/v1/learning-paths/learning_path_01',
    ])
  })

  it('encodes immutable recommendation and learning-path version IDs', async () => {
    const requestedUrls: string[] = []
    globalThis.fetch = (async (input) => {
      requestedUrls.push(String(input))
      return String(input).includes('/recommendations/')
        ? responseEnvelope({ ...recommendationFixture, recommendation_id: '建议/01' })
        : responseEnvelope({ ...learningPathFixture, learning_path_id: '路径/01' })
    }) as typeof fetch

    await getRecommendation('建议/01')
    await getLearningPath('路径/01')

    assert.deepEqual(requestedUrls, [
      '/api/v1/recommendations/%E5%BB%BA%E8%AE%AE%2F01',
      '/api/v1/learning-paths/%E8%B7%AF%E5%BE%84%2F01',
    ])
  })

  it('posts recommendation and learning-path generation parameters', async () => {
    const requests: Array<{ url: string; body: unknown }> = []
    globalThis.fetch = (async (input, init) => {
      requests.push({
        url: String(input),
        body: JSON.parse(String(init?.body)),
      })
      return String(input).endsWith('/recommendations')
        ? responseEnvelope(recommendationFixture, 201)
        : responseEnvelope(learningPathFixture, 201)
    }) as typeof fetch

    await createRecommendation({
      match_id: 'match_01',
      target_job_id: 'job_01',
      max_items: 8,
    })
    await createLearningPath({
      match_id: 'match_01',
      target_job_id: 'job_01',
      time_budget_weeks: 12,
      weekly_hours: 8,
    })

    assert.deepEqual(requests, [
      {
        url: '/api/v1/recommendations',
        body: { match_id: 'match_01', target_job_id: 'job_01', max_items: 8 },
      },
      {
        url: '/api/v1/learning-paths',
        body: {
          match_id: 'match_01',
          target_job_id: 'job_01',
          time_budget_weeks: 12,
          weekly_hours: 8,
        },
      },
    ])
  })

  it('normalizes the existing backend response without inventing unavailable fields', async () => {
    globalThis.fetch = (async (input) => {
      const url = String(input)
      if (url.includes('/matches/')) {
        const {
          error_message: _errorMessage,
          recommendation_id: _recommendationId,
          learning_path_id: _learningPathId,
          ...legacyMatch
        } = matchDetailFixture
        void _errorMessage
        void _recommendationId
        void _learningPathId
        return responseEnvelope({
          ...legacyMatch,
          match_id: 'match_legacy',
          missing_skills: [{
            skill_id: 'skill_gap',
            skill_name: '缺口技能',
            importance: 0.8,
            reason: '岗位要求但候选材料未覆盖',
          }],
        })
      }
      if (url.includes('/recommendations/')) {
        const { generation: _generation, ...legacyRecommendation } = recommendationFixture
        void _generation
        return responseEnvelope({
          ...legacyRecommendation,
          recommendation_id: 'recommendation_legacy',
        })
      }
      const {
        generation: _generation,
        requested_time_budget_weeks: _requestedWeeks,
        weekly_hours: _weeklyHours,
        total_weeks: _totalWeeks,
        ...legacyPath
      } = learningPathFixture
      void _generation
      void _requestedWeeks
      void _weeklyHours
      void _totalWeeks
      return responseEnvelope({
        ...legacyPath,
        learning_path_id: 'learning_path_legacy',
        steps: [{
          order: 1,
          title: '补齐技能',
          target_skills: ['Python'],
          estimated_weeks: 3,
          deliverable: '完成项目',
          resources: [],
        }],
      })
    }) as typeof fetch

    const match = await getMatch('match_legacy')
    const recommendation = await getRecommendation('recommendation_legacy')
    const path = await getLearningPath('learning_path_legacy')

    assert.equal(match.error_message, null)
    assert.equal(match.recommendation_id, null)
    assert.deepEqual(match.missing_skills[0]?.job_evidence_ids, [])
    assert.equal(recommendation.generation, null)
    assert.equal(path.generation, null)
    assert.equal(path.requested_time_budget_weeks, null)
    assert.equal(path.weekly_hours, null)
    assert.equal(path.total_weeks, 3)
    assert.equal(path.steps[0]?.weekly_hours, null)
  })

  it('recovers only remembered exact matches when the baseline list endpoint returns 5xx', async () => {
    rememberMatchId('match_01')
    const requestedUrls: string[] = []
    globalThis.fetch = (async (input) => {
      const url = String(input)
      requestedUrls.push(url)
      if (url.includes('/matches?')) {
        return new Response(JSON.stringify({
          success: false,
          data: null,
          error: { code: 'INTERNAL_ERROR', message: 'list failed' },
          meta: {
            request_id: 'req_matching_list_error',
            timestamp: '2026-08-11T00:00:00Z',
          },
        }), {
          status: 500,
          headers: { 'Content-Type': 'application/json' },
        })
      }
      return responseEnvelope(matchDetailFixture)
    }) as typeof fetch

    const page = await getMatches({ page: 1, pageSize: 20 })

    assert.equal(page.total, 1)
    assert.equal(page.recovery_mode, 'exact_id_fallback')
    assert.equal(page.items[0]?.match_id, 'match_01')
    assert.equal(page.items[0]?.target_job_title, null)
    assert.deepEqual(requestedUrls, [
      '/api/v1/matches?page=1&page_size=20',
      '/api/v1/matches/match_01',
    ])
  })
})
