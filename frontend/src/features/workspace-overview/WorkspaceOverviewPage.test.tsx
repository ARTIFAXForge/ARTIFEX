import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  getPanoramaJobs,
  getPanoramaOverview,
  type PanoramaJobListData,
  type PanoramaOverviewData,
} from './api'
import { WorkspaceOverviewPage } from './WorkspaceOverviewPage'

vi.mock('./api', () => ({
  getPanoramaOverview: vi.fn(),
  getPanoramaJobs: vi.fn(),
}))

const overviewData: PanoramaOverviewData = {
  total_jobs: 1248,
  total_skills: 286,
  total_fields: 8,
  total_levels: 5,
  by_field: [
    { field: 'AI', name: '人工智能', job_count: 342 },
    { field: 'DATA', name: '大数据', job_count: 276 },
  ],
  by_level: [
    { level: 'junior', job_count: 225 },
    { level: 'intermediate', job_count: 487 },
    { level: 'senior', job_count: 387 },
    { level: 'expert', job_count: 149 },
  ],
  by_category: [
    { category: 'ai', name: '人工智能', job_count: 474 },
    { category: 'data', name: '数据工程', job_count: 387 },
  ],
  top_skills: [
    {
      skill_id: 'skill_python',
      name: 'Python',
      category: 'ai',
      demand_jobs: 486,
      avg_weight: 0.86,
    },
    {
      skill_id: 'skill_sql',
      name: 'SQL',
      category: 'data',
      demand_jobs: 421,
      avg_weight: 0.81,
    },
  ],
}

const jobsData: PanoramaJobListData = {
  items: [
    {
      job_id: 'job_ml',
      name: '机器学习工程师',
      field: 'AI',
      field_name: '人工智能',
      level: 'senior',
      skill_count: 18,
      top_skills: [
        { skill_id: 'skill_python', name: 'Python', weight: 0.95, required: true },
        { skill_id: 'skill_pytorch', name: 'PyTorch', weight: 0.9, required: true },
      ],
    },
  ],
  page: 1,
  page_size: 3,
  total: 1,
  has_next: false,
}

describe('WorkspaceOverviewPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(getPanoramaOverview).mockResolvedValue(overviewData)
    vi.mocked(getPanoramaJobs).mockResolvedValue(jobsData)
  })

  it('renders the real Panorama response across the dashboard', async () => {
    render(
      <WorkspaceOverviewPage
        role="owner"
        canRunAgent
        onNavigate={vi.fn()}
      />,
    )

    expect(screen.getByRole('heading', { name: '新一代信息技术岗位全景' })).toBeInTheDocument()
    expect(await screen.findByText('1,248')).toBeInTheDocument()
    expect(screen.getByText('286')).toBeInTheDocument()
    expect(screen.getByText('机器学习工程师')).toBeInTheDocument()
    expect(screen.getAllByText('Python').length).toBeGreaterThan(0)
    expect(screen.getByText('38%')).toBeInTheDocument()
    expect(screen.getAllByText('高级').length).toBeGreaterThan(0)

    const donut = document.querySelector('.workspace-overview__donut')
    expect(donut).toHaveAttribute('aria-hidden', 'true')
    expect(
      donut?.querySelector('.workspace-overview__donut-segment')
        ?.getAttribute('stroke'),
    ).toBe('var(--workspace-overview-accent)')
    expect(donut?.querySelectorAll('.workspace-overview__donut-segment')).toHaveLength(4)
    expect(document.querySelectorAll('.is-accent')).toHaveLength(3)
  })

  it('reloads Panorama data with the selected backend filters', async () => {
    const user = userEvent.setup()
    render(
      <WorkspaceOverviewPage
        role="owner"
        canRunAgent
        onNavigate={vi.fn()}
      />,
    )

    await screen.findByText('1,248')
    await user.selectOptions(
      screen.getByRole('combobox', { name: '技术栈' }),
      'ai',
    )

    await waitFor(() => {
      expect(getPanoramaOverview).toHaveBeenLastCalledWith(expect.objectContaining({
        category: 'ai',
        topN: 5,
      }))
      expect(getPanoramaJobs).toHaveBeenLastCalledWith(expect.objectContaining({
        category: 'ai',
        page: 1,
        pageSize: 3,
      }))
    })
  })

  it('points at the delivered job-dynamics page instead of a disabled shell', async () => {
    const user = userEvent.setup()
    const onNavigate = vi.fn()
    render(
      <WorkspaceOverviewPage
        role="owner"
        canRunAgent
        onNavigate={onNavigate}
      />,
    )

    await screen.findByText('1,248')

    // 这一段过去是「待接入」空壳：三个 disabled 的「待配置」控件加一张假图。
    // 它承诺的能力现在真实存在，首页只负责指路，绝不能再退回占位。
    expect(screen.queryByText('暂无动态采集数据')).not.toBeInTheDocument()
    expect(screen.queryByText('待接入')).not.toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: '招聘网站' })).not.toBeInTheDocument()
    expect(screen.queryByRole('textbox', { name: '岗位关键词' })).not.toBeInTheDocument()

    for (const [label, section] of [
      ['打开岗位动态', 'job-dynamics'],
      ['管理采集来源', 'data-sources'],
      ['查看发现岗位记录', 'discovery-records'],
    ] as const) {
      const trigger = screen.getByRole('button', { name: new RegExp(label) })
      expect(trigger).toBeEnabled()
      await user.click(trigger)
      expect(onNavigate).toHaveBeenLastCalledWith(section)
    }

    // 首页仍然只打这两个聚合请求：指路不该把动态数据也拉到落地页上。
    expect(getPanoramaOverview).toHaveBeenCalledTimes(1)
    expect(getPanoramaJobs).toHaveBeenCalledTimes(1)
  })

  it('shows independent API errors and retries both data surfaces', async () => {
    const user = userEvent.setup()
    vi.mocked(getPanoramaOverview).mockRejectedValueOnce(new Error('总览暂不可用'))
    vi.mocked(getPanoramaJobs).mockRejectedValueOnce(new Error('岗位暂不可用'))

    render(
      <WorkspaceOverviewPage
        role="owner"
        canRunAgent
        onNavigate={vi.fn()}
      />,
    )

    expect(await screen.findAllByText('总览暂不可用')).not.toHaveLength(0)
    expect(screen.getByText('岗位暂不可用')).toBeInTheDocument()
    await user.click(screen.getAllByRole('button', { name: '重试' })[0])

    await waitFor(() => {
      expect(getPanoramaOverview).toHaveBeenCalledTimes(2)
      expect(getPanoramaJobs).toHaveBeenCalledTimes(2)
    })
  })

  it('opens the existing岗位库 route without adding a new dynamic route', async () => {
    const user = userEvent.setup()
    const onNavigate = vi.fn()
    render(
      <WorkspaceOverviewPage
        role="owner"
        canRunAgent
        onNavigate={onNavigate}
      />,
    )

    await user.click(screen.getByRole('button', { name: /查看全部岗位/ }))
    expect(onNavigate).toHaveBeenCalledWith('jobs')
  })
})
