import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { getJob, getMatch, getMatches } from './api.ts'
import { CandidateWorkflowPage } from './CandidateWorkflowPage.tsx'
import type { MatchDetail } from './types.ts'

vi.mock('./api.ts', () => ({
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
  unarchiveResume: vi.fn(),
}))

describe('CandidateWorkflowPage evidence-grounded matching', () => {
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

    render(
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
    expect(screen.getByText('核心职责')).toBeVisible()
    expect(screen.getByText('可迁移')).toBeVisible()
    expect(screen.getByText(/可靠异步任务处理机制可迁移到 Celery/)).toBeVisible()
    expect(screen.getByText('seg_0123456789abcdef')).toBeVisible()
    expect(
      screen.getByText('如何将 PostgreSQL Worker 重试机制迁移到 Celery？'),
    ).toBeVisible()
    expect(screen.getByText('硬性条件待核实')).toBeVisible()
  })
})
