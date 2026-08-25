import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiRequestError } from '../../api/client.ts'
import {
  archiveMatch,
  createMatch,
  getJob,
  getMatch,
  getMatches,
  getPublishedJobs,
} from './api.ts'
import { CandidateWorkflowPage } from './CandidateWorkflowPage.tsx'
import type { MatchDetail } from './types.ts'

vi.mock('./api.ts', () => ({
  archiveMatch: vi.fn(),
  archiveResume: vi.fn(),
  createLearningPath: vi.fn(),
  createMatch: vi.fn(),
  createRecommendation: vi.fn(),
  deleteResume: vi.fn(),
  getJob: vi.fn(),
  getLearningPath: vi.fn(),
  getMatch: vi.fn(),
  getMatchLearningPath: vi.fn(),
  getMatchRecommendation: vi.fn(),
  getMatches: vi.fn(),
  getPublishedJobs: vi.fn(),
  getRecommendation: vi.fn(),
  getResume: vi.fn(),
  getResumes: vi.fn(),
  parseResume: vi.fn(),
  unarchiveMatch: vi.fn(),
  unarchiveResume: vi.fn(),
}))

describe('CandidateWorkflowPage evidence-grounded matching', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('does not request analysis data when the current role cannot run matches', async () => {
    render(
      <CandidateWorkflowPage
        surface="matching"
        onResumeSelected={() => undefined}
        onResumeClosed={() => undefined}
        onStartMatch={() => undefined}
        onMatchSelected={() => undefined}
        onMatchClosed={() => undefined}
      />,
    )

    expect(await screen.findByText('没有人岗匹配权限')).toBeVisible()
    expect(getMatches).not.toHaveBeenCalled()
    expect(getMatch).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: '新建匹配' })).toBeDisabled()
  })

  it('shows responsibility evidence, transfer reasoning and interview questions', async () => {
    const requirementId = 'requirement_0123456789abcdef01234567'
    const match: MatchDetail = {
      match_id: 'match_evidence',
      target_job_id: 'job_evidence',
      resume_id: null,
      candidate_name: null,
      overall_score: 0.5,
      match_level: 'fair',
      dimension_scores: {
        required_skills: 0,
        preferred_skills: 0,
        project_experience: 1,
        domain_experience: 0,
      },
      matched_skills: [],
      missing_skills: [],
      advantage_skills: [],
      status: 'succeeded',
      error_message: null,
      created_at: '2026-08-25T00:00:00Z',
      updated_at: '2026-08-25T00:00:00Z',
      interview_recommendation: 'conditional_review',
      eligibility_status: 'unknown',
      evidence_report: {
        algorithm_version: 'evidence-grounded/2.0.0',
        prompt_version: '1.0.0',
        evaluator: 'structured_llm',
        model_name: 'evidence-review-model',
        job_profile: {
          builder_version: 'job-success-profile/1.0.0',
          job_profile_run_id: 'jprofile_evidence',
          job_id: 'job_evidence',
          job_version_id: 'jobv_evidence',
          job_title: '异步任务平台工程师',
          mission: '交付可靠异步任务系统',
          core_responsibilities: ['实现任务重试与故障恢复'],
          application_scenarios: [],
          requirements: [{
            requirement_id: requirementId,
            category: 'responsibility',
            necessity: 'core',
            priority: 1,
            statement: '实现任务重试与故障恢复',
            canonical_skill_id: null,
            canonical_skill_name: null,
            job_evidence_ids: [],
            mechanisms: ['可靠异步任务处理'],
          }],
        },
        recommendation: 'conditional_review',
        eligibility: 'unknown',
        assessments: [{
          requirement_id: requirementId,
          category: 'responsibility',
          necessity: 'core',
          statement: '实现任务重试与故障恢复',
          verdict: 'transferable',
          confidence: 0.82,
          evidence_segment_ids: ['seg_0123456789abcdef'],
          episode_ids: ['episode_0123456789abcdef01234567'],
          claim_ids: [],
          proven_facts: ['项目中独立实现 PostgreSQL Worker 租约与重试'],
          transfer_reason: '可靠异步任务处理机制可迁移到 Celery',
          unknowns: ['Celery 生产环境经验尚未明确'],
          missing_aspects: ['目标工具的生产环境经验'],
          interview_questions: ['如何将 PostgreSQL Worker 重试机制迁移到 Celery？'],
          advocate_findings: ['存在实际任务恢复动作'],
          skeptic_concerns: ['目标 Celery 环境需要面试核实'],
        }],
        strongest_episode_ids: ['episode_0123456789abcdef01234567'],
        critical_gaps: [],
        unknowns: ['Celery 生产环境经验尚未明确'],
        interview_questions: ['如何将 PostgreSQL Worker 重试机制迁移到 Celery？'],
        decision_reasons: ['真实项目具备可迁移的任务恢复机制'],
        warnings: [],
      },
    }

    vi.mocked(getMatches).mockResolvedValue({
      items: [],
      page: 1,
      page_size: 30,
      total: 0,
      has_next: false,
    })
    vi.mocked(getMatch).mockResolvedValue(match)
    vi.mocked(getJob).mockResolvedValue({
      job_id: 'job_evidence',
      job_name: '异步任务平台工程师',
      job_number: 'JOB-001',
      version: 1,
    } as Awaited<ReturnType<typeof getJob>>)

    const { container } = render(
      <CandidateWorkflowPage
        surface="matching"
        initialMatchId="match_evidence"
        canAnalyze
        onResumeSelected={() => undefined}
        onResumeClosed={() => undefined}
        onStartMatch={() => undefined}
        onMatchSelected={() => undefined}
        onMatchClosed={() => undefined}
      />,
    )

    expect(await screen.findByText('建议带着具体问题复核')).toBeVisible()
    expect(screen.getAllByText('核心职责')[0]).toBeVisible()
    expect(screen.getAllByText('可迁移')[0]).toBeVisible()
    expect(screen.getAllByText(/可靠异步任务处理机制可迁移到 Celery/)[0]).toBeVisible()
    expect(screen.getByText('seg_0123456789abcdef')).not.toBeVisible()
    expect(
      screen.getByText('如何将 PostgreSQL Worker 重试机制迁移到 Celery？'),
    ).toBeVisible()
    expect(screen.getByText(/硬性条件待核实/)).toBeVisible()
    expect(screen.getByText('50%')).toBeVisible()
    expect(screen.queryByText('0.50')).not.toBeInTheDocument()
    expect(container.querySelector('.cw-workbench')).toBeNull()
    expect(screen.queryByRole('complementary', { name: '详情检查器' })).not.toBeInTheDocument()
  })

  it('explains operational failures without pretending they are a zero-percent match', async () => {
    const failed: MatchDetail = {
      match_id: 'match_failed',
      target_job_id: 'job_optical',
      resume_id: null,
      candidate_name: null,
      overall_score: 0,
      match_level: 'poor',
      dimension_scores: {
        required_skills: 0,
        preferred_skills: 0,
        project_experience: 0,
        domain_experience: 0,
      },
      matched_skills: [],
      missing_skills: [],
      advantage_skills: [],
      status: 'failed',
      error_message: '模型服务暂时限流（HTTP 429），请稍后重新发起匹配',
      created_at: '2026-08-25T00:00:00Z',
      updated_at: '2026-08-25T00:00:00Z',
    }
    vi.mocked(getMatches).mockResolvedValue({
      items: [],
      page: 1,
      page_size: 30,
      total: 0,
      has_next: false,
    })
    vi.mocked(getMatch).mockResolvedValue(failed)
    vi.mocked(getJob).mockResolvedValue({
      job_id: 'job_optical',
      job_name: '光电嵌入式工程师',
    } as Awaited<ReturnType<typeof getJob>>)

    render(
      <CandidateWorkflowPage
        surface="matching"
        initialMatchId="match_failed"
        canAnalyze
        onResumeSelected={() => undefined}
        onResumeClosed={() => undefined}
        onStartMatch={() => undefined}
        onMatchSelected={() => undefined}
        onMatchClosed={() => undefined}
      />,
    )

    expect(await screen.findByRole('alert')).toHaveTextContent('HTTP 429')
    expect(screen.getByText(/不代表候选人不符合岗位/)).toBeVisible()
    expect(screen.queryByText('0%')).not.toBeInTheDocument()
    expect(screen.queryByText('面试判断')).not.toBeInTheDocument()
  })

  it('archives a completed analysis from the single-flow history', async () => {
    vi.mocked(getMatches).mockResolvedValue({
      items: [{
        match_id: 'match_archive',
        target_job_id: 'job_optical',
        target_job_title: '光电嵌入式工程师',
        resume_id: null,
        candidate_name: null,
        overall_score: 0.72,
        match_level: 'good',
        status: 'succeeded',
        created_at: '2026-08-25T00:00:00Z',
      }],
      page: 1,
      page_size: 30,
      total: 1,
      has_next: false,
    })
    vi.mocked(archiveMatch).mockResolvedValue({
      resource_type: 'match',
      resource_id: 'match_archive',
      status: 'archived',
    })

    render(
      <CandidateWorkflowPage
        surface="matching"
        canAnalyze
        onResumeSelected={() => undefined}
        onResumeClosed={() => undefined}
        onStartMatch={() => undefined}
        onMatchSelected={() => undefined}
        onMatchClosed={() => undefined}
      />,
    )

    const archive = await screen.findByRole('button', { name: '归档光电嵌入式工程师' })
    expect(screen.getByText('72%')).toBeVisible()
    fireEvent.click(archive)

    await waitFor(() => {
      expect(archiveMatch).toHaveBeenCalledWith('match_archive')
      expect(getMatches).toHaveBeenCalledTimes(2)
    })
  })

  it('opens the durable failed record when the matching model is rate-limited', async () => {
    const onMatchSelected = vi.fn()
    vi.mocked(getMatches).mockResolvedValue({
      items: [],
      page: 1,
      page_size: 20,
      total: 0,
      has_next: false,
    })
    vi.mocked(getPublishedJobs).mockResolvedValue({
      items: [{
        job_id: 'job_optical',
        job_name: '光电软件工程师',
        job_number: 'JOB-001',
        level: 'senior',
      }],
      page: 1,
      page_size: 100,
      total: 1,
      has_next: false,
    } as Awaited<ReturnType<typeof getPublishedJobs>>)
    vi.mocked(getJob).mockResolvedValue({
      job_id: 'job_optical',
      job_name: '光电软件工程师',
      job_number: 'JOB-001',
      version: 1,
      required_skills: [],
      preferred_skills: [],
    } as Awaited<ReturnType<typeof getJob>>)
    vi.mocked(createMatch).mockRejectedValue(
      new ApiRequestError(
        503,
        'MATCH_MODEL_RATE_LIMITED',
        '模型服务暂时限流（HTTP 429），请稍后重新发起匹配',
        [{ field: 'match_id', reason: 'match_failed' }],
        15,
      ),
    )

    render(
      <CandidateWorkflowPage
        surface="matching"
        initialNewAnalysis
        canAnalyze
        onResumeSelected={() => undefined}
        onResumeClosed={() => undefined}
        onStartMatch={() => undefined}
        onMatchSelected={onMatchSelected}
        onMatchClosed={() => undefined}
      />,
    )

    fireEvent.click(await screen.findByRole('button', { name: /光电软件工程师/ }))
    fireEvent.change(await screen.findByRole('textbox', { name: '候选技能' }), {
      target: { value: 'C++' },
    })
    fireEvent.click(screen.getByRole('button', { name: '创建匹配' }))

    await waitFor(() => {
      expect(onMatchSelected).toHaveBeenCalledWith('match_failed')
    })
  })
})
