import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiRequestError } from '../../api/client.ts'
import {
  createLearningPath,
  createRecommendation,
  getLearningPath,
  getMatch,
  getMatchLearningPath,
  getMatchRecommendation,
  getMatches,
  getRecommendation,
} from './api.ts'
import { DevelopmentPlanPage } from './DevelopmentPlanPage.tsx'
import type {
  DevelopmentPlanView,
  LearningPath,
  MatchDetail,
  MatchPage,
  Recommendation,
} from './types.ts'

vi.mock('./api.ts', () => ({
  createLearningPath: vi.fn(),
  createRecommendation: vi.fn(),
  getLearningPath: vi.fn(),
  getMatch: vi.fn(),
  getMatchLearningPath: vi.fn(),
  getMatchRecommendation: vi.fn(),
  getMatches: vi.fn(),
  getRecommendation: vi.fn(),
}))

const matchDetail: MatchDetail = {
  match_id: 'match_01',
  target_job_id: 'job_ai',
  resume_id: 'resume_01',
  candidate_name: '林同学',
  overall_score: 0.72,
  match_level: 'good',
  dimension_scores: {
    required_skills: 0.78,
    preferred_skills: 0.66,
    project_experience: 0.7,
    domain_experience: 0.62,
  },
  matched_skills: [],
  missing_skills: [{
    skill_id: 'skill_rag',
    skill_name: 'RAG',
    importance: 0.9,
    reason: '缺少可验证项目证据',
    job_evidence_ids: ['evidence_rag'],
  }],
  advantage_skills: [],
  status: 'succeeded',
  error_message: null,
  recommendation_id: 'recommendation_01',
  learning_path_id: 'learning_path_01',
  created_at: '2026-08-11T08:00:00Z',
  updated_at: '2026-08-11T08:01:00Z',
}

const matchPage: MatchPage = {
  items: [{
    match_id: 'match_01',
    target_job_id: 'job_ai',
    target_job_title: 'AI 应用工程师',
    resume_id: 'resume_01',
    candidate_name: '林同学',
    overall_score: 0.72,
    match_level: 'good',
    status: 'succeeded',
    created_at: '2026-08-11T08:00:00Z',
  }],
  page: 1,
  page_size: 20,
  total: 1,
  has_next: false,
}

const recommendation: Recommendation = {
  recommendation_id: 'recommendation_01',
  match_id: 'match_01',
  target_job_id: 'job_ai',
  generation: 1,
  overall_score: 0.72,
  summary: '优先补齐 RAG 的项目交付证据。',
  items: [{
    item_id: 'item_01',
    skill_id: 'skill_rag',
    title: '交付 RAG 基线项目',
    priority: 'high',
    reason: '岗位需要可复核的工程证据。',
    evidence_ids: ['evidence_rag'],
    suggested_actions: ['完成检索评估并记录结果'],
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
    deliverable: '可运行且有评估记录的检索增强服务',
    resources: ['岗位知识库样例'],
  }],
  created_at: '2026-08-11T08:03:00Z',
}

const mockedGetMatches = vi.mocked(getMatches)
const mockedGetMatch = vi.mocked(getMatch)
const mockedGetMatchRecommendation = vi.mocked(getMatchRecommendation)
const mockedGetRecommendation = vi.mocked(getRecommendation)
const mockedGetMatchLearningPath = vi.mocked(getMatchLearningPath)
const mockedGetLearningPath = vi.mocked(getLearningPath)
const mockedCreateRecommendation = vi.mocked(createRecommendation)
const mockedCreateLearningPath = vi.mocked(createLearningPath)

function renderPage(options: {
  view?: DevelopmentPlanView
  recommendationId?: string
  learningPathId?: string
  canAnalyze?: boolean
} = {}) {
  const onArtifactSelected = vi.fn()
  render(
    <DevelopmentPlanPage
      initialMatchId="match_01"
      initialRecommendationId={options.recommendationId}
      initialLearningPathId={options.learningPathId}
      initialView={options.view}
      canAnalyze={options.canAnalyze}
      onMatchSelected={() => undefined}
      onMatchClosed={() => undefined}
      onViewChange={() => undefined}
      onArtifactSelected={onArtifactSelected}
      onOpenMatch={() => undefined}
      onStartMatching={() => undefined}
    />,
  )
  return { onArtifactSelected }
}

beforeEach(() => {
  vi.clearAllMocks()
  mockedGetMatches.mockResolvedValue(matchPage)
  mockedGetMatch.mockResolvedValue(matchDetail)
  mockedGetMatchRecommendation.mockResolvedValue(recommendation)
  mockedGetRecommendation.mockResolvedValue(recommendation)
  mockedGetMatchLearningPath.mockResolvedValue(learningPath)
  mockedGetLearningPath.mockResolvedValue(learningPath)
  mockedCreateRecommendation.mockResolvedValue({
    ...recommendation,
    recommendation_id: 'recommendation_02',
    generation: 2,
  })
  mockedCreateLearningPath.mockResolvedValue({
    ...learningPath,
    learning_path_id: 'learning_path_02',
    generation: 2,
  })
})

describe('DevelopmentPlanPage', () => {
  it('does not call analysis APIs for a viewer', () => {
    renderPage({ canAnalyze: false })

    expect(screen.getByText('当前角色没有成长方案权限')).toBeVisible()
    expect(mockedGetMatches).not.toHaveBeenCalled()
    expect(mockedGetMatch).not.toHaveBeenCalled()
  })

  it('restores an immutable recommendation version by its exact ID', async () => {
    renderPage({ recommendationId: 'recommendation_01' })

    expect(await screen.findByText('优先补齐 RAG 的项目交付证据。')).toBeVisible()
    expect(mockedGetRecommendation).toHaveBeenCalledWith(
      'recommendation_01',
      expect.any(AbortSignal),
    )
    expect(mockedGetMatchRecommendation).not.toHaveBeenCalled()
    expect(screen.getByText('建议编号 recommendation_01')).toBeVisible()
  })

  it('keeps the published recommendation visible while a new version is generated', async () => {
    const user = userEvent.setup()
    let resolveGeneration: ((value: Recommendation) => void) | undefined
    mockedCreateRecommendation.mockImplementation(() => new Promise((resolve) => {
      resolveGeneration = resolve
    }))
    const { onArtifactSelected } = renderPage()

    expect(await screen.findByText('优先补齐 RAG 的项目交付证据。')).toBeVisible()
    const countInput = screen.getByLabelText('建议条数')
    expect(countInput).toHaveValue(5)
    await user.clear(countInput)
    await user.type(countInput, '8')
    await user.click(screen.getByRole('button', { name: '重新生成建议' }))

    expect(screen.getByText('优先补齐 RAG 的项目交付证据。')).toBeVisible()
    expect(screen.getByRole('button', { name: '正在生成' })).toBeDisabled()
    expect(mockedCreateRecommendation).toHaveBeenCalledWith({
      match_id: 'match_01',
      target_job_id: 'job_ai',
      max_items: 8,
    }, expect.any(AbortSignal))

    resolveGeneration?.({
      ...recommendation,
      recommendation_id: 'recommendation_02',
      generation: 2,
    })
    await waitFor(() => {
      expect(onArtifactSelected).toHaveBeenCalledWith('recommendations', 'recommendation_02')
    })
  })

  it('keeps the previous recommendation readable when regeneration fails', async () => {
    const user = userEvent.setup()
    mockedCreateRecommendation.mockRejectedValue(
      new ApiRequestError(409, 'TARGET_JOB_MISMATCH', 'job mismatch'),
    )
    renderPage()

    expect(await screen.findByText('优先补齐 RAG 的项目交付证据。')).toBeVisible()
    await user.click(screen.getByRole('button', { name: '重新生成建议' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('生成失败')
    expect(screen.getByText('优先补齐 RAG 的项目交付证据。')).toBeVisible()
  })

  it('keeps the last successful recommendation when an exact version cannot be restored', async () => {
    const sharedProps = {
      initialMatchId: 'match_01',
      onMatchSelected: () => undefined,
      onMatchClosed: () => undefined,
      onViewChange: () => undefined,
      onArtifactSelected: () => undefined,
      onOpenMatch: () => undefined,
      onStartMatching: () => undefined,
    }
    const view = render(<DevelopmentPlanPage {...sharedProps} />)
    expect(await screen.findByText('优先补齐 RAG 的项目交付证据。')).toBeVisible()

    mockedGetRecommendation.mockRejectedValue(
      new ApiRequestError(404, 'RECOMMENDATION_NOT_FOUND', 'not found'),
    )
    view.rerender(
      <DevelopmentPlanPage
        {...sharedProps}
        initialRecommendationId="recommendation_missing"
      />,
    )

    expect(await screen.findByText('指定建议版本读取失败')).toBeVisible()
    expect(screen.getByText('优先补齐 RAG 的项目交付证据。')).toBeVisible()
  })

  it('renders an explicit empty learning plan and submits bounded planning inputs', async () => {
    const user = userEvent.setup()
    mockedGetLearningPath.mockResolvedValue({
      ...learningPath,
      total_weeks: 0,
      total_hours: 0,
      expected_duration: '0 周',
      requested_time_budget_weeks: null,
      steps: [],
    })
    const { onArtifactSelected } = renderPage({
      view: 'learning-path',
      learningPathId: 'learning_path_01',
    })

    expect(await screen.findByText('当前没有需要安排的学习步骤')).toBeVisible()
    expect(screen.getByRole('spinbutton', { name: /计划周期/ })).toHaveValue(8)
    expect(screen.getByRole('checkbox', { name: '由系统自动安排计划周期' })).toBeChecked()
    await user.click(screen.getByRole('button', { name: '重新生成路径' }))

    expect(mockedCreateLearningPath).toHaveBeenCalledWith({
      match_id: 'match_01',
      target_job_id: 'job_ai',
      time_budget_weeks: null,
      weekly_hours: 10,
    }, expect.any(AbortSignal))
    await waitFor(() => {
      expect(onArtifactSelected).toHaveBeenCalledWith('learning-path', 'learning_path_02')
    })
  })
})
