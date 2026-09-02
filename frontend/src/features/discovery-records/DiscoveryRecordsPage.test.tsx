import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { getAllDataSources } from '../data-sources/api.ts'
import { ApiRequestError } from '../../api/client.ts'
import { DiscoveryRecordsPage } from './DiscoveryRecordsPage.tsx'
import {
  getDiscoveryRunRecords,
  type DiscoveryRunRecordPage,
} from './api.ts'

vi.mock('../data-sources/api.ts', async () => {
  const actual = await vi.importActual<typeof import('../data-sources/api.ts')>(
    '../data-sources/api.ts',
  )
  return { ...actual, getAllDataSources: vi.fn() }
})

vi.mock('./api.ts', async () => {
  const actual = await vi.importActual<typeof import('./api.ts')>('./api.ts')
  return { ...actual, getDiscoveryRunRecords: vi.fn() }
})

const page: DiscoveryRunRecordPage = {
  items: [
    {
      source_name: '示例招聘官网',
      run_type: 'incremental',
      trigger_type: 'manual',
      status: 'succeeded',
      reason: 'manual',
      pages_fetched: 2,
      items_discovered: 8,
      known_items: 3,
      new_jobs: 5,
      imported_jobs: 3,
      locator_updates: 1,
      failed_items: 0,
      error_summary: null,
      duration_ms: 1540,
      input_tokens: 120,
      output_tokens: 80,
      total_tokens: 200,
      token_usage_available: true,
      new_job_previews: [
        { title: '智能体应用工程师', location: '上海' },
        { title: '数据治理工程师', location: '北京' },
      ],
      started_at: '2026-08-24T08:00:00Z',
      finished_at: '2026-08-24T08:00:01.540Z',
      created_at: '2026-08-24T08:00:00Z',
      updated_at: '2026-08-24T08:00:01.540Z',
    },
  ],
  page: 1,
  page_size: 20,
  total: 1,
  has_next: false,
}

describe('DiscoveryRecordsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(getAllDataSources).mockResolvedValue([
      {
        source_id: 'source_internal_001',
        name: '示例招聘官网',
        source_type: 'company_site',
        base_url: null,
        license: null,
        trust_level: 'high',
        description: null,
        status: 'active',
      },
    ])
    vi.mocked(getDiscoveryRunRecords).mockResolvedValue(page)
  })

  it('shows one record per discovery run with operational metrics and no identifiers', async () => {
    render(<DiscoveryRecordsPage />)

    expect(await screen.findByText('智能体应用工程师')).toBeVisible()
    expect(screen.getByText('发现运行')).toBeVisible()
    expect(screen.getAllByText('示例招聘官网')).toHaveLength(1)
    expect(screen.getByText('已完成')).toBeVisible()
    expect(screen.getByText(/增量发现/)).toBeVisible()
    expect(screen.getByText('1.5 秒')).toBeVisible()
    expect(screen.getByText('200 tokens')).toBeVisible()
    expect(screen.getByText('输入 120 · 输出 80')).toBeVisible()
    expect(screen.getByText('本次新发现')).toBeVisible()
    expect(screen.getByRole('region', { name: '发现变化' })).toBeVisible()
    expect(screen.getByRole('region', { name: '运行详情' })).toBeVisible()
    expect(screen.getByText('数据治理工程师')).toBeVisible()
    expect(screen.queryByText('数据源与运行')).not.toBeInTheDocument()
    expect(screen.queryByText('source_internal_001')).not.toBeInTheDocument()
    expect(screen.queryByText('candidate_internal_001')).not.toBeInTheDocument()
    expect(screen.queryByText('job_internal_001')).not.toBeInTheDocument()
    expect(screen.queryByText('岗位编号')).not.toBeInTheDocument()
    expect(
      screen.queryByRole('region', { name: '采集运行状况' }),
    ).not.toBeInTheDocument()
  })

  it('shows an incompatible backend response as a page-level error', async () => {
    vi.mocked(getDiscoveryRunRecords).mockRejectedValueOnce(new ApiRequestError(
      200,
      'INVALID_RESPONSE',
      '岗位发现运行接口与当前页面版本不一致，请确保前端和后端来自同一版本后重试',
    ))

    render(<DiscoveryRecordsPage />)

    expect(await screen.findByText('岗位发现运行记录不可用')).toBeVisible()
    expect(screen.getByText(/前端和后端来自同一版本/)).toBeVisible()
    expect(screen.getByRole('button', { name: '重新加载' })).toBeVisible()
  })

  it('honours the ?window= deep link as a created_from filter and shows it', async () => {
    render(<DiscoveryRecordsPage initialWindowDays={7} />)

    // 此前 window 被路由解析并回写地址栏，却从未进过请求：深链筛选静默失效。
    await waitFor(() =>
      expect(getDiscoveryRunRecords).toHaveBeenCalledWith(
        expect.objectContaining({ createdFrom: expect.any(String) }),
      ),
    )
    expect(screen.getByText('首次发现于最近 7 天')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '清除' })).toBeInTheDocument()
  })

  it('filters runs by visible source name and run status', async () => {
    const user = userEvent.setup()
    render(<DiscoveryRecordsPage />)
    await screen.findByText('智能体应用工程师')

    const sourceSelect = screen.getByRole('combobox', { name: '数据源名称' })
    await user.click(sourceSelect)
    await user.click(screen.getByRole('option', { name: '示例招聘官网' }))
    await user.click(screen.getByRole('combobox', { name: '运行状态' }))
    await user.click(screen.getByRole('option', { name: '已完成' }))
    await user.click(screen.getByRole('button', { name: '应用筛选' }))

    await waitFor(() => {
      expect(getDiscoveryRunRecords).toHaveBeenLastCalledWith(
        expect.objectContaining({
          keyword: undefined,
          sourceId: 'source_internal_001',
          status: 'succeeded',
        }),
      )
    })
  })
})
