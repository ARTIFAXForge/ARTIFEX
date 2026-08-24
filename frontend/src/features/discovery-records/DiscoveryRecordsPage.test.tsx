import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { getAllDataSources } from '../data-sources/api.ts'
import { DiscoveryRecordsPage } from './DiscoveryRecordsPage.tsx'
import {
  getDiscoveryRecords,
  type DiscoveryRecordPage,
} from './api.ts'

vi.mock('../data-sources/api.ts', async () => {
  const actual = await vi.importActual<typeof import('../data-sources/api.ts')>(
    '../data-sources/api.ts',
  )
  return { ...actual, getAllDataSources: vi.fn() }
})

vi.mock('./api.ts', async () => {
  const actual = await vi.importActual<typeof import('./api.ts')>('./api.ts')
  return { ...actual, getDiscoveryRecords: vi.fn() }
})

const page: DiscoveryRecordPage = {
  items: [
    {
      candidate_id: 'candidate_internal_001',
      job_id: 'job_internal_001',
      job_number: 'JOB-2026-021',
      job_title: '智能体应用工程师',
      source_name: '示例招聘官网',
      location: '上海',
      source_url: 'https://jobs.example.com/21',
      status: 'ingested',
      date_posted: '2026-08-23T08:00:00Z',
      first_discovered_at: '2026-08-24T08:00:00Z',
      updated_at: '2026-08-24T08:05:00Z',
      error_message: null,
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
    vi.mocked(getDiscoveryRecords).mockResolvedValue(page)
  })

  it('shows discovered jobs without exposing internal identifiers', async () => {
    const user = userEvent.setup()
    const onOpenJob = vi.fn()
    render(<DiscoveryRecordsPage onOpenJob={onOpenJob} />)

    expect(await screen.findByText('智能体应用工程师')).toBeVisible()
    expect(screen.getByText('JOB-2026-021')).toBeVisible()
    expect(screen.getAllByText('示例招聘官网')).toHaveLength(2)
    expect(screen.getAllByText('已导入')).toHaveLength(2)
    expect(screen.queryByText('candidate_internal_001')).not.toBeInTheDocument()
    expect(screen.queryByText('job_internal_001')).not.toBeInTheDocument()
    expect(screen.queryByText('source_internal_001')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '打开岗位' }))
    expect(onOpenJob).toHaveBeenCalledWith('job_internal_001')
  })

  it('filters by visible source name and discovery status', async () => {
    const user = userEvent.setup()
    render(<DiscoveryRecordsPage />)
    await screen.findByText('智能体应用工程师')

    const sourceSelect = screen.getByRole('combobox', { name: '数据源名称' })
    expect(within(sourceSelect).getByRole('option', { name: '示例招聘官网' })).toBeVisible()
    await user.selectOptions(sourceSelect, 'source_internal_001')
    await user.selectOptions(
      screen.getByRole('combobox', { name: '发现状态' }),
      'pending_review',
    )
    await user.type(screen.getByRole('textbox', { name: '岗位名称' }), '智能体')
    await user.click(screen.getByRole('button', { name: '应用' }))

    await waitFor(() => {
      expect(getDiscoveryRecords).toHaveBeenLastCalledWith(
        expect.objectContaining({
          keyword: '智能体',
          sourceId: 'source_internal_001',
          status: 'pending_review',
        }),
      )
    })
  })
})
