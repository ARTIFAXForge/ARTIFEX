import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiRequestError } from '../../api/client'
import {
  analyzeEmergingRoles,
  editEmergingRoleCandidate,
  getEmergingRoleCandidate,
  listEmergingRoleCandidates,
  type EmergingRoleCandidateDetail,
  type EmergingRolePage,
} from './api'
import { EmergingJobsPage } from './EmergingJobsPage'

vi.mock('./api', () => ({
  analyzeEmergingRoles: vi.fn(),
  editEmergingRoleCandidate: vi.fn(),
  getEmergingRoleCandidate: vi.fn(),
  listEmergingRoleCandidates: vi.fn(),
}))

const candidatePage: EmergingRolePage = {
  items: [
    {
      candidate_id: 'emerging_llm',
      discovery_run_id: 'emerging_run_1',
      name: '大模型应用平台工程师',
      field_hint: 'artificial_intelligence',
      summary: '围绕检索增强与推理服务编排出现的新主题。',
      novelty: 0.78,
      coherence: 0.71,
      member_count: 3,
      status: 'needs_review',
      growing_share: 0.34,
      dynamic_evaluated_skills: 6,
      dynamic_sample_available: true,
    },
  ],
  page: 1,
  page_size: 20,
  total: 1,
  has_next: false,
}

const candidateDetail: EmergingRoleCandidateDetail = {
  ...candidatePage.items[0]!,
  members: [
    {
      job_id: 'job_ai_application_engineer',
      name: 'AI 应用工程师',
      field: 'artificial_intelligence',
      novelty: 0.78,
      weight: 0.9,
    },
  ],
  skills: [
    {
      skill_id: 'skill_rag',
      name: 'RAG 检索增强',
      requirement_type: 'required',
      weight: 0.88,
      member_count: 3,
    },
  ],
}

describe('EmergingJobsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(listEmergingRoleCandidates).mockResolvedValue(candidatePage)
    vi.mocked(getEmergingRoleCandidate).mockResolvedValue(candidateDetail)
    vi.mocked(analyzeEmergingRoles).mockResolvedValue({
      discovery_run_id: 'emerging_run_2',
      analysis_version: 'emerging-analysis/1.0',
      novelty_threshold: 0.62,
      min_cluster_members: 2,
      listed_count: 128,
      novel_count: 17,
      cluster_count: 4,
      candidate_count: 4,
    })
    vi.mocked(editEmergingRoleCandidate).mockResolvedValue({
      ...candidateDetail,
      status: 'approved',
    })
  })

  it('lists the candidate pool the discovery pipeline produced', async () => {
    render(<EmergingJobsPage />)

    expect(await screen.findByRole('button', { name: /大模型应用平台工程师/ })).toBeVisible()
    expect(screen.getByText(/新颖度 78% · 内聚度 71% · 增长份额 34%/)).toBeVisible()
    expect(listEmergingRoleCandidates).toHaveBeenCalledWith(
      expect.objectContaining({ page: 1, pageSize: 20, signal: expect.any(AbortSignal) }),
    )
  })

  it('opens a candidate and shows its member jobs and skill profile', async () => {
    const user = userEvent.setup()
    render(<EmergingJobsPage />)

    await user.click(await screen.findByRole('button', { name: /大模型应用平台工程师/ }))

    expect(await screen.findByRole('heading', { name: '大模型应用平台工程师' })).toBeVisible()
    expect(screen.getByText('RAG 检索增强')).toBeVisible()
    expect(screen.getByText('AI 应用工程师')).toBeVisible()
    expect(screen.getByText('6 项技能有动态证据')).toBeVisible()
  })

  it('runs an analysis and reports the real run summary', async () => {
    const user = userEvent.setup()
    render(<EmergingJobsPage canReview />)

    await screen.findByRole('button', { name: /大模型应用平台工程师/ })
    await user.click(screen.getByRole('button', { name: '运行发现分析' }))

    const summary = await screen.findByRole('group', { name: '本轮发现分析结果' })
    expect(within(summary).getByText('128')).toBeVisible()
    expect(within(summary).getByText('17')).toBeVisible()
    // 分析是同步的：跑完必须重新读候选池，而不是让用户手动刷新。
    await waitFor(() => expect(listEmergingRoleCandidates).toHaveBeenCalledTimes(2))
  })

  it('records a human review decision through the real PATCH contract', async () => {
    const user = userEvent.setup()
    render(<EmergingJobsPage canReview />)

    await user.click(await screen.findByRole('button', { name: /大模型应用平台工程师/ }))
    await user.click(await screen.findByRole('button', { name: /采纳为新岗位候选/ }))

    await waitFor(() => expect(editEmergingRoleCandidate).toHaveBeenCalledWith(
      'emerging_llm',
      { status: 'approved' },
    ))
    expect(await screen.findByText('已采纳')).toBeVisible()
  })

  it('hides the review controls when the role cannot edit the catalog', async () => {
    render(<EmergingJobsPage />)

    await screen.findByRole('button', { name: /大模型应用平台工程师/ })
    expect(screen.queryByRole('button', { name: '运行发现分析' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /采纳为新岗位候选/ })).not.toBeInTheDocument()
  })

  it('explains a 403 instead of showing a raw transport error', async () => {
    const user = userEvent.setup()
    vi.mocked(editEmergingRoleCandidate).mockRejectedValue(
      new ApiRequestError(403, 'FORBIDDEN', 'forbidden'),
    )
    render(<EmergingJobsPage canReview />)

    await user.click(await screen.findByRole('button', { name: /大模型应用平台工程师/ }))
    await user.click(await screen.findByRole('button', { name: /采纳为新岗位候选/ }))

    expect(await screen.findByText('当前角色没有这项操作的权限。')).toBeVisible()
  })

  it('keeps the empty state honest about who can start a discovery run', async () => {
    vi.mocked(listEmergingRoleCandidates).mockResolvedValue({
      ...candidatePage,
      items: [],
      total: 0,
    })
    render(<EmergingJobsPage />)

    expect(await screen.findByText('还没有新岗位候选')).toBeVisible()
    expect(screen.getByText(/具备岗位编辑权限的成员可以发起一轮分析/)).toBeVisible()
  })
})
