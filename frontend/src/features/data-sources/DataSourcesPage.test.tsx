import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { DataSourcesPage } from './DataSourcesPage'
import {
  getDataSources,
  getDiscoveryRun,
  startDataSourceDiscovery,
  type CrawlRun,
  type DataSource,
} from './api'

vi.mock('./api', async () => {
  const actual = await vi.importActual<typeof import('./api')>('./api')
  return {
    ...actual,
    getDataSources: vi.fn(),
    getDiscoveryRun: vi.fn(),
    probeDataSource: vi.fn(),
    reprofileDataSource: vi.fn(),
    startDataSourceDiscovery: vi.fn(),
  }
})

const source: DataSource = {
  source_id: 'src_tencent',
  name: '腾讯招聘',
  source_type: 'company_site',
  base_url: 'https://careers.tencent.com',
  license: '公开页面',
  trust_level: 'high',
  description: '岗位入口',
  status: 'active',
  crawl_enabled: true,
  active_profile_id: 'profile_tencent',
  endpoints: [
    {
      endpoint_id: 'endpoint_tencent',
      name: '岗位入口',
      url: 'https://careers.tencent.com/home.html',
      endpoint_type: 'auto',
      fetch_mode: 'auto',
      scope_json: {},
      priority: 100,
      enabled: true,
      endpoint_status: 'active',
    },
  ],
}

const completedRun: CrawlRun = {
  run_id: 'crawl_tencent_1',
  source_id: source.source_id,
  endpoint_id: 'endpoint_tencent',
  profile_id: 'profile_tencent',
  run_type: 'incremental',
  trigger_type: 'manual',
  status: 'succeeded',
  reason: 'manual_data_source_page',
  pages_fetched: 2,
  items_discovered: 8,
  known_items: 3,
  new_candidates: 5,
  new_jobs_created: 3,
  locator_updates: 0,
  failed_items: 0,
  error_summary: null,
  stats: {},
  candidate_status_counts: { ingested: 3, queued: 2 },
  candidate_processing_complete: true,
  started_at: '2026-08-24T02:00:00Z',
  finished_at: '2026-08-24T02:00:03Z',
  created_at: '2026-08-24T02:00:00Z',
  updated_at: '2026-08-24T02:00:03Z',
}

afterEach(() => {
  vi.clearAllMocks()
})

beforeEach(() => {
  vi.mocked(getDataSources).mockResolvedValue({
    items: [source],
    page: 1,
    page_size: 20,
    total: 1,
    has_next: false,
  })
})

describe('DataSourcesPage discovery controls', () => {
  it('starts an incremental discovery and reports the completed counters', async () => {
    vi.mocked(startDataSourceDiscovery).mockResolvedValue({
      run_id: completedRun.run_id,
      status: 'pending',
    })
    vi.mocked(getDiscoveryRun).mockResolvedValue(completedRun)

    const user = userEvent.setup()
    render(<DataSourcesPage onManageImports={() => undefined} />)

    await screen.findByText('腾讯招聘')
    await user.click(screen.getByRole('button', { name: '发现岗位' }))

    await waitFor(() => {
      expect(startDataSourceDiscovery).toHaveBeenCalledWith(
        source.source_id,
        {
          run_type: 'incremental',
          reason: 'manual_data_source_page',
        },
      )
    })
    expect(await screen.findByText(/已落库 3 个岗位/)).toBeInTheDocument()
  })
})
