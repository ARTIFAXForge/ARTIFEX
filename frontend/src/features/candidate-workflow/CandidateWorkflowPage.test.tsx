import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiRequestError } from '../../api/client.ts'
import {
  archiveResume,
  archiveMatch,
  createRecommendation,
  createMatch,
  deleteResume,
  getJob,
  getMatchRecommendation,
  getMatch,
  getMatches,
  getResumeVersions,
  getAllPublishedJobs,
  getResume,
  getResumes,
} from './api.ts'
import { CandidateWorkflowPage } from './CandidateWorkflowPage.tsx'
import type {
  MatchDetail,
  Recommendation,
  ResumeDetail,
} from './types.ts'

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((nextResolve) => {
    resolve = nextResolve
  })
  return { promise, resolve }
}

vi.mock('./api.ts', () => ({
  archiveMatch: vi.fn(),
  archiveResume: vi.fn(),
  createMatch: vi.fn(),
  createRecommendation: vi.fn(),
  deleteResume: vi.fn(),
  getJob: vi.fn(),
  getMatch: vi.fn(),
  getMatchRecommendation: vi.fn(),
  getMatches: vi.fn(),
  getAllPublishedJobs: vi.fn(),
  getRecommendation: vi.fn(),
  getResume: vi.fn(),
  getResumeVersions: vi.fn(),
  getResumes: vi.fn(),
  parseResume: vi.fn(),
  unarchiveMatch: vi.fn(),
  unarchiveResume: vi.fn(),
}))

function makeGrowthMatch(): MatchDetail {
  return {
    match_id: 'match_growth',
    target_job_id: 'job_optical',
    resume_id: null,
    candidate_name: null,
    overall_score: 0.6181,
    match_level: 'fair',
    dimension_scores: {
      required_skills: 0.12,
      preferred_skills: 0.3,
      project_experience: 0.8,
      domain_experience: 0.2,
    },
    matched_skills: [],
    missing_skills: [],
    advantage_skills: [],
    status: 'succeeded',
    error_message: null,
    created_at: '2026-08-25T00:00:00Z',
    updated_at: '2026-08-25T00:00:00Z',
  }
}

function mockGrowthMatch(): void {
  vi.mocked(getMatches).mockResolvedValue({
    items: [],
    page: 1,
    page_size: 20,
    total: 0,
    has_next: false,
  })
  vi.mocked(getMatch).mockResolvedValue(makeGrowthMatch())
  vi.mocked(getJob).mockResolvedValue({
    job_id: 'job_optical',
    job_name: '光电嵌入式工程师',
    job_number: 'JOB-001',
    version: 1,
  } as Awaited<ReturnType<typeof getJob>>)
}

function growthRecommendation(): Recommendation {
  return {
    recommendation_id: 'rec_growth',
    match_id: 'match_growth',
    target_job_id: 'job_optical',
    target_job_title: '光电嵌入式工程师',
    overall_score: 0.6181,
    summary: '用现有光学项目补齐驱动板实操与岗位交付',
    positioning_summary: '已有 C++ 通信项目，ARM 外设驱动仍需通过作品证明。',
    strengths: ['在光学测试系统中完成 80 项系统测试'],
    risk_flags: ['没有 ARM 芯片驱动的实际交付证据'],
    interview_focus: ['如何把串口通信经验迁移到 ARM 驱动板？'],
    generator: 'structured_llm',
    model_name: 'stealth/ox-alpha',
    generation_warning: null,
    created_at: '2026-08-25T00:00:00Z',
    items: [{
      item_id: 'item_growth',
      skill_id: 'skill_arm',
      title: '完成 ARM UART 驱动和上位机联调',
      priority: 'high',
      reason: '岗位要求驱动开发，现有材料只证明上位机通信。',
      evidence_ids: ['seg_0123456789abcdef'],
      dimension: 'hands_on_delivery',
      current_state: '已有 C++ 仪器通信项目',
      target_state: '完成驱动板到上位机的通信闭环',
      learning_topics: ['UART 中断、环形缓冲区与超时恢复机制'],
      practice_tasks: ['实现 UART 收发并复现断线与缓冲区溢出故障'],
      deliverable: '可运行的 UART 驱动、联调日志与故障复盘',
      success_criteria: ['现场演示数据收发及断线恢复'],
      evidence_to_collect: ['驱动代码、联调日志、测试记录'],
      related_requirement_ids: ['requirement_0123456789abcdef01234567'],
    }],
  }
}

describe('CandidateWorkflowPage resume parsing status', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    // 打开任何一条记录都会拉历史版本；这些用例不关心版本，给个空列表即可。
    vi.mocked(getResumeVersions).mockResolvedValue({ items: [] })
  })

  it('updates the record after the opened resume finishes parsing', async () => {
    const resumeId = 'resume_status_sync'
    const runningSummary = {
      resume_id: resumeId,
      file_name: '候选人简历.pdf',
      parse_status: 'running' as const,
      created_at: '2026-08-27T00:00:00Z',
      updated_at: '2026-08-27T00:00:00Z',
    }
    const succeededSummary = {
      ...runningSummary,
      parse_status: 'succeeded' as const,
      updated_at: '2026-08-27T00:01:00Z',
    }
    const runningDetail: ResumeDetail = {
      resume_id: resumeId,
      file_name: runningSummary.file_name,
      parse_status: 'running',
      candidate_profile: null,
      warnings: [],
      failure: null,
    }
    const succeededDetail: ResumeDetail = {
      ...runningDetail,
      parse_status: 'succeeded',
      candidate_profile: {
        schema_version: '1.0.0',
        education: [],
        work_experience_years: 0,
        work_experiences: [],
        project_experiences: [],
        evidence_profile: null,
        skills: [],
        overall_confidence: 0.9,
        warnings: [],
      },
    }

    vi.mocked(getResumes)
      .mockResolvedValueOnce({
        items: [runningSummary],
        page: 1,
        page_size: 30,
        total: 1,
        has_next: false,
      })
      .mockResolvedValue({
        items: [succeededSummary],
        page: 1,
        page_size: 30,
        total: 1,
        has_next: false,
      })
    vi.mocked(getResume)
      .mockResolvedValueOnce(runningDetail)
      .mockResolvedValue(succeededDetail)

    render(
      <CandidateWorkflowPage
        surface="resumes"
        initialResumeId={resumeId}
        canManageResumes
        canAnalyze
        onResumeSelected={() => undefined}
        onResumeClosed={() => undefined}
        onMatchSelected={() => undefined}
        onMatchClosed={() => undefined}
      />,
    )

    const record = await screen.findByRole('button', {
      name: /候选人简历\.pdf/,
    })
    expect(within(record).getByText('处理中')).toBeVisible()

    await waitFor(() => {
      expect(within(record).getByText('已完成')).toBeVisible()
    }, { timeout: 3_000 })
    await waitFor(() => {
      expect(getResumes).toHaveBeenCalledTimes(2)
    })
  })
})

describe('CandidateWorkflowPage resume identity safety', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(getResumeVersions).mockResolvedValue({ items: [] })
  })

  it('never renders or mutates the previous resume while the next detail is loading', async () => {
    const resumeA: ResumeDetail = {
      resume_id: 'resume_a',
      file_name: '候选人 A.pdf',
      parse_status: 'succeeded',
      candidate_profile: null,
      warnings: [],
      failure: null,
    }
    const resumeB: ResumeDetail = {
      ...resumeA,
      resume_id: 'resume_b',
      file_name: '候选人 B.pdf',
    }
    const pendingB = deferred<ResumeDetail>()
    vi.mocked(getResumes).mockResolvedValue({
      items: [
        { resume_id: resumeA.resume_id, file_name: resumeA.file_name, parse_status: 'succeeded', created_at: '', updated_at: '' },
        { resume_id: resumeB.resume_id, file_name: resumeB.file_name, parse_status: 'succeeded', created_at: '', updated_at: '' },
      ],
      page: 1,
      page_size: 30,
      total: 2,
      has_next: false,
    })
    vi.mocked(getResume).mockImplementation((resumeId) => (
      resumeId === resumeA.resume_id ? Promise.resolve(resumeA) : pendingB.promise
    ))
    vi.mocked(archiveResume).mockResolvedValue({
      resource_type: 'resume',
      resource_id: resumeB.resume_id,
      status: 'archived',
    })
    vi.mocked(deleteResume).mockResolvedValue(undefined)
    const onResumeClosed = vi.fn()
    const commonProps = {
      surface: 'resumes' as const,
      canManageResumes: true,
      onResumeSelected: vi.fn(),
      onResumeClosed,
      onMatchSelected: vi.fn(),
      onMatchClosed: vi.fn(),
    }
    const { rerender } = render(
      <CandidateWorkflowPage {...commonProps} initialResumeId={resumeA.resume_id} />,
    )

    await screen.findByRole('heading', { level: 1, name: resumeA.file_name })
    fireEvent.click(screen.getByRole('button', { name: '删除' }))
    expect(screen.getByText(/确认删除“候选人 A\.pdf”/)).toBeVisible()

    rerender(<CandidateWorkflowPage {...commonProps} initialResumeId={resumeB.resume_id} />)

    expect(screen.queryByRole('heading', { level: 1, name: resumeA.file_name })).not.toBeInTheDocument()
    expect(screen.queryByText(/确认删除“候选人 A\.pdf”/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '删除' })).not.toBeInTheDocument()
    expect(deleteResume).not.toHaveBeenCalled()

    await act(async () => pendingB.resolve(resumeB))
    await screen.findByRole('heading', { level: 1, name: resumeB.file_name })
    fireEvent.click(screen.getByRole('button', { name: '归档' }))
    await waitFor(() => expect(archiveResume).toHaveBeenCalledWith(resumeB.resume_id))

    fireEvent.click(screen.getByRole('button', { name: '删除' }))
    expect(screen.getByText(/确认删除“候选人 B\.pdf”/)).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: '确认删除' }))
    await waitFor(() => expect(deleteResume).toHaveBeenCalledWith(resumeB.resume_id))
    expect(onResumeClosed).toHaveBeenCalledTimes(1)
  })
})

describe('CandidateWorkflowPage evidence-grounded matching', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('keeps analysis records and filters in a left rail', async () => {
    vi.mocked(getMatches).mockResolvedValue({
      items: [],
      page: 1,
      page_size: 20,
      total: 0,
      has_next: false,
    })

    render(
      <CandidateWorkflowPage
        surface="matching"
        canAnalyze
        onResumeSelected={() => undefined}
        onResumeClosed={() => undefined}
        onMatchSelected={() => undefined}
        onMatchClosed={() => undefined}
      />,
    )

    const rail = await screen.findByRole('complementary', { name: '匹配记录' })
    expect(within(rail).getByRole('heading', { name: '最近分析' })).toBeVisible()
    expect(within(rail).getByRole('textbox', { name: '搜索匹配记录' })).toBeVisible()
    expect(within(rail).getByRole('combobox', { name: '筛选匹配状态' })).toBeVisible()
    expect(await within(rail).findByText('暂无匹配记录')).toBeVisible()

    const main = screen.getByRole('region', { name: '匹配工作区' })
    expect(within(main).getByRole('heading', { name: '人岗匹配' })).toBeVisible()
    expect(within(main).queryByText('最近分析')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '收起记录' })).not.toBeInTheDocument()
  })

  it('does not request analysis data when the current role cannot run matches', async () => {
    render(
      <CandidateWorkflowPage
        surface="matching"
        onResumeSelected={() => undefined}
        onResumeClosed={() => undefined}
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
        onMatchSelected={() => undefined}
        onMatchClosed={() => undefined}
      />,
    )

    expect(await screen.findByText('建议带着具体问题复核')).toBeVisible()
    expect(screen.getAllByText('核心职责')[0]).toBeVisible()
    expect(screen.getAllByText('可迁移')[0]).toBeVisible()
    expect(screen.getAllByText(/可靠异步任务处理机制可迁移到 Celery/)[0]).toBeVisible()
    expect(screen.queryByText('seg_0123456789abcdef')).not.toBeInTheDocument()
    expect(
      screen.getByText('如何将 PostgreSQL Worker 重试机制迁移到 Celery？'),
    ).toBeVisible()
    expect(screen.getByText(/硬性条件待核实/)).toBeVisible()
    expect(screen.getByText('50%')).toBeVisible()
    expect(screen.queryByText('0.50')).not.toBeInTheDocument()
    expect(container.querySelector('.cw-workbench')).toBeNull()
    expect(screen.queryByRole('complementary', { name: '详情检查器' })).not.toBeInTheDocument()
  })

  it('shows alternative skill counts and the original JD evidence', async () => {
    const requirementIds = [
      'requirement_000000000000000000000001',
      'requirement_000000000000000000000002',
      'requirement_000000000000000000000003',
    ]
    const skillIds = ['skill_cpp', 'skill_java', 'skill_python']
    const skillNames = ['C++', 'Java', 'Python']
    const groupId = 'skill_group_0123456789abcdef01234567'
    const evidenceId = 'evidence_languages'
    const jdText = '掌握 C++、Java、Python 中任意一种编程语言。'
    const match: MatchDetail = {
      match_id: 'match_skill_group',
      target_job_id: 'job_skill_group',
      resume_id: null,
      candidate_name: '候选人',
      overall_score: 1,
      match_level: 'excellent',
      dimension_scores: {
        required_skills: 1,
        preferred_skills: 0,
        project_experience: 0,
        domain_experience: 0,
      },
      matched_skills: [{
        skill_id: 'skill_python',
        skill_name: 'Python',
        candidate_evidence: '在推荐项目中实际使用 Python 完成交付',
        job_evidence_ids: [evidenceId],
        score: 0.96,
        match_type: 'exact',
      }],
      missing_skills: [],
      advantage_skills: [],
      status: 'succeeded',
      error_message: null,
      created_at: '2026-08-28T00:00:00Z',
      updated_at: '2026-08-28T00:00:00Z',
      interview_recommendation: 'strong_interview_recommendation',
      eligibility_status: 'pass',
      evidence_report: {
        algorithm_version: 'evidence-grounded/2.3.0',
        prompt_version: '1.2.0',
        evaluator: 'structured_llm',
        model_name: 'evidence-review-model',
        job_profile: {
          builder_version: 'job-success-profile/1.1.0',
          job_profile_run_id: 'jprofile_skill_group',
          job_id: 'job_skill_group',
          job_version_id: 'jobv_skill_group',
          job_title: '多语言后端工程师',
          mission: null,
          core_responsibilities: [],
          application_scenarios: [],
          requirements: skillNames.map((skillName, index) => ({
            requirement_id: requirementIds[index],
            category: 'skill' as const,
            necessity: 'required' as const,
            priority: 1,
            statement: '必需能力：' + skillName,
            canonical_skill_id: skillIds[index],
            canonical_skill_name: skillName,
            job_evidence_ids: [evidenceId],
            mechanisms: [],
          })),
          job_evidence_catalog: [{ evidence_id: evidenceId, text: jdText }],
          skill_groups: [{
            skill_group_id: groupId,
            necessity: 'required',
            minimum_required: 1,
            member_requirement_ids: requirementIds,
            member_skill_ids: skillIds,
            member_skill_names: skillNames,
            statement: 'C++、Java、Python 中至少满足 1 项',
            source_logic: '原文要求三种编程语言中任意一种。',
            job_evidence_ids: [evidenceId],
          }],
          skill_group_prompt_version: '1.0.0',
          skill_group_model_name: 'evidence-review-model',
        },
        recommendation: 'strong_interview_recommendation',
        eligibility: 'pass',
        assessments: skillNames.map((skillName, index) => ({
          requirement_id: requirementIds[index],
          category: 'skill' as const,
          necessity: 'required' as const,
          statement: '必需能力：' + skillName,
          verdict: index === 2 ? 'direct' as const : 'no_evidence' as const,
          confidence: index === 2 ? 0.96 : 1,
          evidence_segment_ids: index === 2 ? ['seg_0123456789abcdef'] : [],
          episode_ids: index === 2 ? ['episode_0123456789abcdef01234567'] : [],
          claim_ids: [],
          proven_facts: index === 2 ? ['实际使用 Python 完成交付'] : [],
          transfer_reason: null,
          unknowns: index === 2 ? [] : ['当前材料未证明该备选技能'],
          missing_aspects: index === 2 ? [] : ['备选技能经历'],
          interview_questions: [],
          advocate_findings: index === 2 ? ['存在 Python 交付动作'] : [],
          skeptic_concerns: [],
        })),
        skill_group_assessments: [{
          skill_group_id: groupId,
          necessity: 'required',
          minimum_required: 1,
          matched_skill_count: 1,
          satisfied: true,
          supported_requirement_ids: [requirementIds[2]],
          direct_requirement_ids: [requirementIds[2]],
          supported_skill_ids: ['skill_python'],
          job_evidence_ids: [evidenceId],
        }],
        skill_coverage: {
          required_skill_count: 3,
          required_skill_target_count: 1,
          required_skill_matched_count: 1,
          required_skill_effective_matched_count: 1,
          preferred_skill_count: 0,
          preferred_skill_target_count: 0,
          preferred_skill_matched_count: 0,
          preferred_skill_effective_matched_count: 0,
        },
        strongest_episode_ids: ['episode_0123456789abcdef01234567'],
        critical_gaps: [],
        unknowns: [],
        interview_questions: [],
        decision_reasons: ['必需技能组已经满足最低数量'],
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
      job_id: 'job_skill_group',
      job_name: '多语言后端工程师',
      job_number: 'JOB-GROUP',
      version: 1,
    } as Awaited<ReturnType<typeof getJob>>)

    render(
      <CandidateWorkflowPage
        surface="matching"
        initialMatchId="match_skill_group"
        canAnalyze
        onResumeSelected={() => undefined}
        onResumeClosed={() => undefined}
        onStartMatching={() => undefined}
        onMatchSelected={() => undefined}
        onMatchClosed={() => undefined}
      />,
    )

    const matchedSummary = await screen.findByText('已满足技能')
    expect(within(matchedSummary.closest('div') as HTMLElement).getByText('1 项')).toBeVisible()
    const evidenceSummary = screen.getByText('可核验经历')
    expect(within(evidenceSummary.closest('div') as HTMLElement).getByText('1')).toBeVisible()
    expect(screen.getByText('必需技能最低需 1 项')).toBeVisible()
    expect(screen.getByText('C++ / Java / Python')).toBeVisible()
    expect(screen.getByText('已满足 1 项')).toBeVisible()
    expect(screen.getByText('最低需 1 项')).toBeVisible()
    fireEvent.click(screen.getByText('查看 JD 原文依据'))
    expect(screen.getByText(jdText)).toBeVisible()
    expect(screen.queryByText('优先核实的岗位能力')).not.toBeInTheDocument()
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
    vi.mocked(getAllPublishedJobs).mockResolvedValue([{
        job_id: 'job_optical',
        job_name: '光电软件工程师',
        job_number: 'JOB-001',
        level: 'senior',
      }] as Awaited<ReturnType<typeof getAllPublishedJobs>>)
    vi.mocked(getJob).mockResolvedValue({
      job_id: 'job_optical',
      job_number: 'JOB-001',
      note: null,
      job_name: '光电软件工程师',
      normalized_name: 'optical_software_engineer',
      field: 'optoelectronics',
      field_name: '光电',
      level: 'senior',
      status: 'published',
      confidence: 0.9,
      published_at: '2026-08-01T00:00:00Z',
      job_version_id: 'jobv_optical',
      version: 1,
      definition: '负责光电仪器上位机与驱动软件开发。',
      review_status: 'published',
      change_reason: null,
      core_responsibilities: [],
      application_scenarios: [],
      sources: [],
      required_skills: [],
      preferred_skills: [],
      quality_scores: null,
      generated_quality: null,
      created_at: '2026-08-01T00:00:00Z',
      updated_at: '2026-08-01T00:00:00Z',
    })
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

  it('ignores a late unfiltered job response after a newer server search', async () => {
    const initialJobs = deferred<Awaited<ReturnType<typeof getAllPublishedJobs>>>()
    const searchedJobs = deferred<Awaited<ReturnType<typeof getAllPublishedJobs>>>()
    vi.mocked(getMatches).mockResolvedValue({
      items: [],
      page: 1,
      page_size: 20,
      total: 0,
      has_next: false,
    })
    vi.mocked(getAllPublishedJobs).mockImplementation((options) => (
      options?.keyword ? searchedJobs.promise : initialJobs.promise
    ))

    render(
      <CandidateWorkflowPage
        surface="matching"
        initialNewAnalysis
        canAnalyze
        onResumeSelected={() => undefined}
        onResumeClosed={() => undefined}
        onMatchSelected={() => undefined}
        onMatchClosed={() => undefined}
      />,
    )

    await waitFor(() => expect(getAllPublishedJobs).toHaveBeenCalledWith(
      expect.objectContaining({ keyword: '' }),
    ))
    fireEvent.change(screen.getByPlaceholderText('检索已发布岗位'), {
      target: { value: '光电' },
    })
    await waitFor(() => expect(getAllPublishedJobs).toHaveBeenCalledWith(
      expect.objectContaining({ keyword: '光电' }),
    ))

    await act(async () => searchedJobs.resolve([{
      job_id: 'job_searched',
      job_name: '光电岗位',
      job_number: 'JOB-SEARCHED',
      level: 'senior',
    }] as Awaited<ReturnType<typeof getAllPublishedJobs>>))
    expect(await screen.findByRole('button', { name: /光电岗位/ })).toBeVisible()

    await act(async () => initialJobs.resolve([{
      job_id: 'job_stale',
      job_name: '迟到的默认岗位',
      job_number: 'JOB-STALE',
      level: 'junior',
    }] as Awaited<ReturnType<typeof getAllPublishedJobs>>))
    expect(screen.getByRole('button', { name: /光电岗位/ })).toBeVisible()
    expect(screen.queryByRole('button', { name: /迟到的默认岗位/ })).not.toBeInTheDocument()
  })

  it('shows multidimensional development advice with evidence, actions and acceptance criteria', async () => {
    mockGrowthMatch()
    vi.mocked(getMatchRecommendation).mockResolvedValue(growthRecommendation())

    const { container } = render(
      <CandidateWorkflowPage
        surface="matching"
        initialMatchId="match_growth"
        initialDevelopmentView="recommendations"
        canAnalyze
        onResumeSelected={() => undefined}
        onResumeClosed={() => undefined}
        onMatchSelected={() => undefined}
        onMatchClosed={() => undefined}
      />,
    )

    expect(await screen.findByText('完成 ARM UART 驱动和上位机联调')).toBeVisible()
    expect(screen.getByText('项目交付')).toBeVisible()
    expect(screen.getAllByText('优先处理')[0]).toBeVisible()
    expect(screen.getByText('已有 C++ 仪器通信项目')).toBeVisible()
    expect(screen.getByText('完成驱动板到上位机的通信闭环')).toBeVisible()
    expect(screen.getByText('岗位要求驱动开发，现有材料只证明上位机通信。')).toBeVisible()
    expect(screen.getByRole('heading', { name: '应该学什么' })).toBeVisible()
    expect(screen.getByText('UART 中断、环形缓冲区与超时恢复机制')).toBeVisible()
    expect(screen.getByText('实现 UART 收发并复现断线与缓冲区溢出故障')).toBeVisible()
    expect(screen.getByText('可运行的 UART 驱动、联调日志与故障复盘')).toBeVisible()
    expect(screen.getByText('现场演示数据收发及断线恢复')).toBeVisible()
    expect(screen.getByText('驱动代码、联调日志、测试记录')).toBeVisible()
    expect(screen.getByText('在光学测试系统中完成 80 项系统测试')).toBeVisible()
    expect(screen.getByText('如何把串口通信经验迁移到 ARM 驱动板？')).toBeVisible()
    expect(screen.getByText('62%')).toBeVisible()
    expect(screen.getByRole('heading', { name: '岗位定位' })).toBeVisible()
    expect(screen.queryByRole('heading', { name: '人岗匹配' })).not.toBeInTheDocument()
    expect(screen.queryByRole('complementary', { name: '匹配记录' })).not.toBeInTheDocument()
    expect(screen.queryByText('high')).not.toBeInTheDocument()
    expect(screen.queryByText(/seg_0123456789abcdef/)).not.toBeInTheDocument()
    expect(screen.queryByText('学习路径')).not.toBeInTheDocument()
    expect(screen.queryByText(/小时|第\s*\d+.*周|学习周期|每周投入/)).not.toBeInTheDocument()
    expect(container.querySelector('.cw-workbench')).toBeNull()
  })

  it('treats missing server-side development plans as a clean generation state', async () => {
    mockGrowthMatch()
    vi.mocked(getMatchRecommendation).mockRejectedValue(
      new ApiRequestError(404, 'RECOMMENDATION_NOT_FOUND', '当前匹配尚未生成改进建议'),
    )
    vi.mocked(createRecommendation).mockResolvedValue(growthRecommendation())

    render(
      <CandidateWorkflowPage
        surface="matching"
        initialMatchId="match_growth"
        initialDevelopmentView="recommendations"
        canAnalyze
        onResumeSelected={() => undefined}
        onResumeClosed={() => undefined}
        onMatchSelected={() => undefined}
        onMatchClosed={() => undefined}
      />,
    )

    const generate = await screen.findByRole('button', { name: '生成成长方案' })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    fireEvent.click(generate)

    expect(await screen.findByText('完成 ARM UART 驱动和上位机联调')).toBeVisible()
    expect(createRecommendation).toHaveBeenCalledWith({
      match_id: 'match_growth',
      target_job_id: 'job_optical',
    })
  })
})

/*
 * 职责边界：人才库 = 已入库候选人档案。
 *
 * 上传仍在「简历解析」。校对从人才库「编辑简历」进入。下面的用例把边界钉住。
 */
describe('CandidateWorkflowPage 人才库', () => {
  const summary = {
    resume_id: 'resume_archive_1',
    file_name: '已入库简历.pdf',
    parse_status: 'succeeded' as const,
    created_at: '2026-08-20T00:00:00Z',
    updated_at: '2026-08-21T00:00:00Z',
  }
  const detail: ResumeDetail = {
    resume_id: summary.resume_id,
    file_name: summary.file_name,
    parse_status: 'succeeded',
    candidate_profile: {
      schema_version: '1.0.0',
      education: [],
      work_experience_years: 2,
      work_experiences: [],
      project_experiences: [],
      evidence_profile: null,
      skills: [],
      overall_confidence: 0.91,
      warnings: [],
    },
    warnings: [],
    failure: null,
  }

  function renderArchive(initialResumeId?: string) {
    const onOpenParse = vi.fn()
    const onOpenReview = vi.fn()
    render(
      <CandidateWorkflowPage
        surface="resumes"
        initialResumeId={initialResumeId}
        canManageResumes
        canAnalyze
        onResumeSelected={() => undefined}
        onResumeClosed={() => undefined}
        onOpenParse={onOpenParse}
        onOpenReview={onOpenReview}
        onMatchSelected={() => undefined}
        onMatchClosed={() => undefined}
      />,
    )
    return { onOpenParse, onOpenReview }
  }

  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(getResumeVersions).mockResolvedValue({ items: [] })
    vi.mocked(getResumes).mockResolvedValue({
      items: [summary],
      page: 1,
      page_size: 30,
      total: 1,
      has_next: false,
    })
    vi.mocked(getResume).mockResolvedValue(detail)
  })

  it('不提供上传入口，只把人指回简历解析', async () => {
    const { onOpenParse } = renderArchive()

    await screen.findByRole('button', { name: /已入库简历\.pdf/ })
    expect(screen.queryByRole('button', { name: '上传' })).toBeNull()
    expect(screen.queryByRole('button', { name: /上传简历/ })).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: /前往简历解析/ }))
    expect(onOpenParse).toHaveBeenCalledTimes(1)
  })

  it('打开记录后提供编辑简历和版本管理，不提供检查器', async () => {
    const { onOpenReview } = renderArchive(summary.resume_id)

    await screen.findByRole('heading', { level: 1, name: '已入库简历.pdf' })
    expect(screen.queryByRole('button', { name: /开始匹配/ })).toBeNull()
    expect(screen.queryByRole('button', { name: '检查器' })).toBeNull()
    expect(screen.queryByRole('complementary', { name: '详情检查器' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /归档/ })).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: /编辑简历/ }))
    expect(onOpenReview).toHaveBeenCalledWith(summary.resume_id)
    expect(screen.getByRole('button', { name: /版本管理/ })).toBeVisible()
  })

  it('活跃与已归档是互斥的两侧，切换会真的换一边查', async () => {
    renderArchive()

    await screen.findByRole('button', { name: /已入库简历\.pdf/ })
    await waitFor(() => {
      expect(vi.mocked(getResumes).mock.calls[0]?.[0]).toMatchObject({
        archived: false,
      })
    })

    fireEvent.click(screen.getByRole('tab', { name: '已归档' }))

    await waitFor(() => {
      expect(
        vi.mocked(getResumes).mock.calls.some(
          (call) => call[0]?.archived === true,
        ),
      ).toBe(true)
    })
  })

  it('已归档的记录说明自己为何不能再校对', async () => {
    vi.mocked(getResume).mockResolvedValue({
      ...detail,
      archived_at: '2026-08-22T03:00:00Z',
    })

    renderArchive(summary.resume_id)

    expect(
      await screen.findByText(/已于.*归档，为只读档案/),
    ).toBeVisible()
  })

  it('历史版本是档案的内容之一', async () => {
    vi.mocked(getResumeVersions).mockResolvedValue({
      items: [
        {
          parse_run_id: 'rprun_2',
          run_no: 2,
          parse_status: 'succeeded',
          created_at: '2026-08-21T00:00:00Z',
          finished_at: '2026-08-21T00:01:00Z',
          overall_confidence: 0.91,
          trigger: 'reparse',
        },
        {
          parse_run_id: 'rprun_1',
          run_no: 1,
          parse_status: 'failed',
          created_at: '2026-08-20T00:00:00Z',
          finished_at: null,
          trigger: 'upload',
        },
      ],
    })

    renderArchive(summary.resume_id)

    expect(await screen.findByRole('heading', { name: '版本管理' })).toBeVisible()
    expect(screen.getByText('v2')).toBeVisible()
    expect(screen.getByText('重新解析')).toBeVisible()
    expect(screen.getByText('首次上传')).toBeVisible()
    // 未完成的版本不编造完成时间。
    expect(screen.getByText('未完成')).toBeVisible()
  })
})
