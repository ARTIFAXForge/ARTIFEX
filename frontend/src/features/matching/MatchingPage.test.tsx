import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiRequestError } from '../../api/client.ts'
import { getJob, getJobs, type JobDetail, type JobPage } from '../jobs/api.ts'
import {
  createLearningPath,
  createMatch,
  createRecommendation,
  getMatch,
  getMatchLearningPath,
  getMatchRecommendation,
  getMatches,
} from './api.ts'
import { MatchingPage } from './MatchingPage.tsx'
import type {
  LearningPath,
  MatchDetail,
  MatchPage,
  Recommendation,
} from './types.ts'

vi.mock('../jobs/api.ts', () => ({
  getJob: vi.fn(),
  getJobs: vi.fn(),
}))

vi.mock('./api.ts', () => ({
  createLearningPath: vi.fn(),
  createMatch: vi.fn(),
  createRecommendation: vi.fn(),
  getMatch: vi.fn(),
  getMatchLearningPath: vi.fn(),
  getMatchRecommendation: vi.fn(),
  getMatches: vi.fn(),
}))

const jobPage: JobPage = {
  items: [{
    job_id: 'job_ai',
    job_name: 'AI 应用工程师',
    normalized_name: 'ai应用工程师',
    field: '人工智能',
    level: 'senior',
    status: 'published',
    confidence: 0.95,
    published_at: '2026-08-10T08:00:00Z',
    updated_at: '2026-08-11T08:00:00Z',
  }],
  page: 1,
  page_size: 100,
  total: 1,
  has_next: false,
}

const jobDetail: JobDetail = {
  ...jobPage.items[0],
  job_version_id: 'job_version_ai',
  version: 3,
  definition: '负责 AI 应用设计与交付。',
  review_status: 'published',
  field_name: '人工智能',
  change_reason: null,
  core_responsibilities: ['交付 AI 应用'],
  application_scenarios: ['企业知识库'],
  required_skills: [{
    skill_id: 'skill_python',
    skill_name: 'Python',
    category: 'software_development',
    category_name: '软件研发',
    weight: 0.9,
    confidence: 0.96,
    evidence_ids: ['evidence_job_python'],
  }],
  preferred_skills: [],
  quality_scores: null,
  created_at: '2026-08-10T08:00:00Z',
  updated_at: '2026-08-11T08:00:00Z',
}

const matchDetail: MatchDetail = {
  match_id: 'match_01',
  target_job_id: 'job_ai',
  resume_id: null,
  candidate_name: '林同学',
  overall_score: 0.78,
  match_level: 'good',
  dimension_scores: {
    required_skills: 0.88,
    preferred_skills: 0.6,
    project_experience: 0.75,
    domain_experience: 0.5,
  },
  matched_skills: [{
    skill_id: 'skill_python',
    skill_name: 'Python',
    candidate_evidence: '项目中交付 Python 服务',
    job_evidence_ids: ['evidence_job_python'],
    score: 0.92,
    match_type: 'exact',
  }],
  missing_skills: [{
    skill_id: 'skill_rag',
    skill_name: 'RAG',
    importance: 0.8,
    reason: '候选证据不足',
    job_evidence_ids: ['evidence_job_rag'],
  }],
  advantage_skills: [],
  status: 'succeeded',
  error_message: null,
  recommendation_id: null,
  learning_path_id: null,
  created_at: '2026-08-11T08:00:00Z',
  updated_at: '2026-08-11T08:01:00Z',
}

const emptyMatchPage: MatchPage = {
  items: [],
  page: 1,
  page_size: 20,
  total: 0,
  has_next: false,
}

const recommendation: Recommendation = {
  recommendation_id: 'recommendation_01',
  match_id: 'match_01',
  target_job_id: 'job_ai',
  generation: 1,
  overall_score: 0.78,
  summary: '优先补齐 RAG 的工程证据。',
  items: [{
    item_id: 'item_01',
    skill_id: 'skill_rag',
    title: '补齐 RAG 项目',
    priority: 'high',
    reason: '岗位需要可验证的交付证据',
    evidence_ids: ['evidence_job_rag'],
    suggested_actions: ['完成一个可运行的检索增强应用'],
  }],
  created_at: '2026-08-11T08:02:00Z',
}

const learningPath: LearningPath = {
  learning_path_id: 'learning_path_01',
  match_id: 'match_01',
  target_job_id: 'job_ai',
  generation: 1,
  requested_time_budget_weeks: 8,
  weekly_hours: 10,
  total_weeks: 8,
  total_hours: 80,
  expected_duration: '8 周',
  steps: [{
    order: 1,
    title: '构建 RAG 基线',
    target_skills: ['RAG'],
    estimated_weeks: 2,
    weekly_hours: 10,
    deliverable: '可运行的检索增强服务',
    resources: ['内部知识库'],
  }],
  created_at: '2026-08-11T08:02:00Z',
}

const mockedGetJobs = vi.mocked(getJobs)
const mockedGetJob = vi.mocked(getJob)
const mockedGetMatches = vi.mocked(getMatches)
const mockedCreateMatch = vi.mocked(createMatch)
const mockedGetMatch = vi.mocked(getMatch)
const mockedGetMatchRecommendation = vi.mocked(getMatchRecommendation)
const mockedGetMatchLearningPath = vi.mocked(getMatchLearningPath)
const mockedCreateRecommendation = vi.mocked(createRecommendation)
const mockedCreateLearningPath = vi.mocked(createLearningPath)

function MatchingRouteHarness({
  initialMatchId,
  canUseResume = false,
}: {
  initialMatchId?: string
  canUseResume?: boolean
}) {
  const [matchId, setMatchId] = useState(initialMatchId)

  return (
    <MatchingPage
      initialMatchId={matchId}
      canUseResume={canUseResume}
      onMatchSelected={setMatchId}
      onMatchClosed={() => setMatchId(undefined)}
    />
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  mockedGetJobs.mockResolvedValue(jobPage)
  mockedGetJob.mockResolvedValue(jobDetail)
  mockedGetMatches.mockResolvedValue(emptyMatchPage)
  mockedCreateMatch.mockResolvedValue(matchDetail)
  mockedGetMatch.mockResolvedValue(matchDetail)
  mockedGetMatchRecommendation.mockRejectedValue(
    new ApiRequestError(404, 'RECOMMENDATION_NOT_FOUND', 'not found'),
  )
  mockedGetMatchLearningPath.mockRejectedValue(
    new ApiRequestError(404, 'LEARNING_PATH_NOT_FOUND', 'not found'),
  )
  mockedCreateRecommendation.mockResolvedValue(recommendation)
  mockedCreateLearningPath.mockResolvedValue(learningPath)
})

describe('MatchingPage', () => {
  it('does not call analysis APIs for a viewer', () => {
    render(
      <MatchingPage
        canAnalyze={false}
        canUseResume={false}
        onMatchSelected={() => undefined}
        onMatchClosed={() => undefined}
      />,
    )

    expect(screen.getByText('当前角色没有人岗分析权限')).toBeVisible()
    expect(mockedGetJobs).not.toHaveBeenCalled()
    expect(mockedGetMatches).not.toHaveBeenCalled()
  })

  it('creates a match from manual skills with explicit evidence metadata', async () => {
    const user = userEvent.setup()
    render(<MatchingRouteHarness />)

    await user.selectOptions(
      await screen.findByRole('combobox', { name: /目标岗位/ }),
      'job_ai',
    )
    await screen.findByText('负责 AI 应用设计与交付。')
    await user.type(screen.getByLabelText('候选人名称（选填）'), '林同学')
    await user.type(screen.getByLabelText('技能 ID'), 'skill_python')
    await user.type(screen.getByLabelText('技能名称'), 'Python')
    await user.selectOptions(screen.getByLabelText('证据来源'), 'project_experience')
    await user.type(screen.getByLabelText('熟练度（选填）'), '熟练')
    await user.type(screen.getByLabelText('经验年限（选填）'), '2.5')
    await user.type(screen.getByLabelText('候选证据（选填）'), '项目中交付 Python 服务')
    await user.click(screen.getByRole('button', { name: '开始匹配' }))

    await waitFor(() => {
      expect(mockedCreateMatch).toHaveBeenCalledWith({
        target_job_id: 'job_ai',
        candidate_name: '林同学',
        candidate_skills: [{
          skill_id: 'skill_python',
          skill_name: 'Python',
          source: 'project_experience',
          proficiency_level: '熟练',
          years_experience: 2.5,
          evidence: '项目中交付 Python 服务',
        }],
        options: {
          include_recommendations: false,
          include_learning_path: false,
        },
      }, expect.any(AbortSignal))
    })
    expect(mockedCreateRecommendation).toHaveBeenCalledWith(
      { match_id: 'match_01', target_job_id: 'job_ai' },
      expect.any(AbortSignal),
    )
    expect(mockedCreateLearningPath).toHaveBeenCalledWith({
      match_id: 'match_01',
      target_job_id: 'job_ai',
      time_budget_weeks: 8,
      weekly_hours: 10,
    }, expect.any(AbortSignal))
    expect(await screen.findByText('能力差距')).toBeVisible()
    expect(screen.getByText('evidence_job_rag')).toBeVisible()
  })

  it('generates missing derived results and exposes regeneration actions', async () => {
    const user = userEvent.setup()
    render(<MatchingRouteHarness initialMatchId="match_01" />)

    await user.click(await screen.findByRole('button', { name: '生成建议' }))
    expect(await screen.findByText('补齐 RAG 项目')).toBeVisible()
    expect(screen.getByRole('button', { name: '重新生成建议' })).toBeVisible()

    await user.click(await screen.findByRole('button', { name: '生成路径' }))
    expect(await screen.findByText('构建 RAG 基线')).toBeVisible()
    await user.click(screen.getByRole('button', { name: '重新生成路径' }))

    await waitFor(() => {
      expect(mockedCreateRecommendation).toHaveBeenCalledWith(
        { match_id: 'match_01', target_job_id: 'job_ai' },
        expect.any(AbortSignal),
      )
      expect(mockedCreateLearningPath).toHaveBeenCalledTimes(2)
      expect(mockedCreateLearningPath).toHaveBeenLastCalledWith({
        match_id: 'match_01',
        target_job_id: 'job_ai',
        time_budget_weeks: 8,
        weekly_hours: 10,
      }, expect.any(AbortSignal))
    })
  })
})
