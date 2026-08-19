import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { getDataSources } from '../data-sources/api'
import { getHealth } from '../health/api'
import { getImportTasks } from '../imports/api'
import { getJobs } from '../jobs/api'
import { getReviewItems } from '../reviews/api'
import { WorkspaceOverviewPage } from './WorkspaceOverviewPage'

vi.mock('../data-sources/api', () => ({ getDataSources: vi.fn() }))
vi.mock('../health/api', () => ({ getHealth: vi.fn() }))
vi.mock('../imports/api', () => ({ getImportTasks: vi.fn() }))
vi.mock('../jobs/api', () => ({ getJobs: vi.fn() }))
vi.mock('../reviews/api', () => ({ getReviewItems: vi.fn() }))

const importTask = {
  task_id: 'task_01',
  source_id: 'source_01',
  task_type: 'import_job_postings' as const,
  status: 'running' as const,
  progress: 50,
  accepted_count: 4,
  rejected_count: 0,
  processed_count: 2,
  failed_count: 0,
  message: '后端工程师岗位导入',
  created_at: '2026-08-16T01:00:00Z',
  updated_at: '2026-08-16T01:05:00Z',
}

describe('WorkspaceOverviewPage', () => {
  beforeEach(() => {
    vi.mocked(getHealth).mockResolvedValue({
      status: 'ok',
      service: 'artifex',
      version: 'test',
    })
    vi.mocked(getDataSources).mockResolvedValue({
      items: [],
      page: 1,
      page_size: 1,
      total: 6,
      has_next: true,
    })
    vi.mocked(getJobs).mockResolvedValue({
      items: [],
      page: 1,
      page_size: 1,
      total: 18,
      has_next: true,
    })
    vi.mocked(getReviewItems).mockResolvedValue({
      items: [],
      page: 1,
      page_size: 1,
      total: 3,
      has_next: true,
    })
    vi.mocked(getImportTasks).mockResolvedValue({
      items: [importTask],
      page: 1,
      page_size: 4,
      total: 1,
      has_next: false,
    })
  })

  it('renders real workspace facts and recent imports', async () => {
    render(
      <WorkspaceOverviewPage
        role="owner"
        canRunAgent
        onNavigate={vi.fn()}
      />,
    )

    expect(screen.getByRole('heading', { name: '工作区概况' })).toBeInTheDocument()
    expect(screen.queryByText('从岗位、候选人或治理对象进入稳定工作流。概览数字和运行状态直接读取当前工作区接口，不用演示数据补齐缺口。')).not.toBeInTheDocument()
    expect(screen.queryByText('每条路径都从真实资源页面开始，Agent 不替代人工治理与确定性操作。')).not.toBeInTheDocument()
    await waitFor(() => {
      expect(screen.getByText('服务在线')).toBeInTheDocument()
      expect(screen.getByText('6 个')).toBeInTheDocument()
      expect(screen.getByText('18 个')).toBeInTheDocument()
      expect(screen.getByText('3 项')).toBeInTheDocument()
    })
    expect(screen.getByText('后端工程师岗位导入')).toBeInTheDocument()
  })

  it('navigates through stable object workflows and opens Agent separately', async () => {
    const user = userEvent.setup()
    const onNavigate = vi.fn()
    render(
      <WorkspaceOverviewPage
        role="owner"
        canRunAgent
        onNavigate={onNavigate}
      />,
    )

    await user.click(screen.getByRole('button', { name: /岗位库/ }))
    expect(onNavigate).toHaveBeenLastCalledWith('jobs')

    await user.click(screen.getByRole('button', { name: /打开 Agent 预览/ }))
    expect(onNavigate).toHaveBeenLastCalledWith('agent')
  })

  it('respects role boundaries without blocking stable workflows', () => {
    render(
      <WorkspaceOverviewPage
        role="viewer"
        canRunAgent={false}
        onNavigate={vi.fn()}
      />,
    )

    expect(screen.queryByRole('button', { name: /打开 Agent 预览/ })).not.toBeInTheDocument()
    expect(screen.getByText(/当前角色没有 Agent 运行权限/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /简历解析/ })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /技能复核/ })).toBeInTheDocument()
  })
})
