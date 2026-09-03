import {
  afterAll,
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { DataSourcesPage } from './DataSourcesPage'
import {
  archiveDataSource,
  getDataSources,
  getDiscoveryRun,
  startDataSourceDiscovery,
  updateDataSource,
  type CrawlRun,
  type DataSource,
} from './api'

vi.mock('./api', async () => {
  const actual = await vi.importActual<typeof import('./api')>('./api')
  return {
    ...actual,
    archiveDataSource: vi.fn(),
    deleteDataSource: vi.fn(),
    getDataSources: vi.fn(),
    getDiscoveryRun: vi.fn(),
    probeDataSource: vi.fn(),
    reprofileDataSource: vi.fn(),
    startDataSourceDiscovery: vi.fn(),
    unarchiveDataSource: vi.fn(),
    updateDataSource: vi.fn(),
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

const showModalDescriptor = Object.getOwnPropertyDescriptor(
  HTMLDialogElement.prototype,
  'showModal',
)
const closeDescriptor = Object.getOwnPropertyDescriptor(
  HTMLDialogElement.prototype,
  'close',
)

beforeAll(() => {
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.setAttribute('open', '')
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.removeAttribute('open')
    },
  })
})

afterAll(() => {
  if (showModalDescriptor) {
    Object.defineProperty(
      HTMLDialogElement.prototype,
      'showModal',
      showModalDescriptor,
    )
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
  }
  if (closeDescriptor) {
    Object.defineProperty(
      HTMLDialogElement.prototype,
      'close',
      closeDescriptor,
    )
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
  }
})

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
  it('keeps source type and state aligned without repeating state in details', async () => {
    render(<DataSourcesPage onManageImports={() => undefined} />)

    await screen.findByText('腾讯招聘')

    expect(screen.getByText('类型')).toBeVisible()
    expect(screen.getByText('状态与可信度')).toBeVisible()
    expect(
      screen.getByText('企业官网', { selector: '.rw-source-row__type' }),
    ).toBeVisible()
    expect(screen.getByText('可采集')).toBeVisible()
    expect(screen.getByText('高可信')).toBeVisible()
    expect(screen.queryByText('采集配置已激活')).not.toBeInTheDocument()
  })

  it('does not present an unconfigured source as collectible or healthy', async () => {
    vi.mocked(getDataSources).mockResolvedValue({
      items: [{
        ...source,
        endpoints: [],
        active_profile_id: null,
        health_score: 1,
        crawl_interval_seconds: 3600,
      }],
      page: 1,
      page_size: 20,
      total: 1,
      has_next: false,
    })

    render(<DataSourcesPage onManageImports={() => undefined} />)

    await screen.findByText('腾讯招聘')
    expect(screen.getByText('未配置入口')).toBeVisible()
    expect(screen.getByText('自动发现不可用')).toBeVisible()
    expect(screen.queryByText('可采集')).not.toBeInTheDocument()
    expect(screen.queryByText('100% 健康')).not.toBeInTheDocument()
    expect(screen.queryByText(/频率|1 小时/)).not.toBeInTheDocument()
  })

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
    expect(await screen.findByText(/已导入 3 个岗位/)).toBeInTheDocument()
  })

  it('keeps tracking the other runs when one run status query fails', async () => {
    const otherSource = { ...source, source_id: 'src_bytedance', name: '字节招聘' }
    vi.mocked(getDataSources).mockResolvedValue({
      items: [source, otherSource],
      page: 1,
      page_size: 20,
      total: 2,
      has_next: false,
    })
    vi.mocked(startDataSourceDiscovery).mockImplementation(async (sourceId) => ({
      run_id: sourceId === source.source_id ? 'crawl_tencent_fail' : 'crawl_bytedance_ok',
      status: 'pending',
    }))
    vi.mocked(getDiscoveryRun).mockImplementation(async (runId) => {
      if (runId === 'crawl_tencent_fail') throw new Error('状态查询超时')
      return { ...completedRun, run_id: runId, source_id: otherSource.source_id }
    })

    const user = userEvent.setup()
    render(<DataSourcesPage onManageImports={() => undefined} />)

    await screen.findByText('字节招聘')
    const buttons = screen.getAllByRole('button', { name: '发现岗位' })
    await user.click(buttons[0] as HTMLElement)
    await user.click(buttons[1] as HTMLElement)

    // 腾讯那条查询失败，字节那条的完成通知仍然要送达（此前 Promise.all 会把两条一起丢掉）。
    expect(await screen.findByText(/已导入 3 个岗位/)).toBeInTheDocument()
  })

  it('keeps manual import available regardless of source status', async () => {
    vi.mocked(getDataSources).mockResolvedValue({
      items: [{ ...source, status: 'unsupported', crawl_enabled: false }],
      page: 1,
      page_size: 20,
      total: 1,
      has_next: false,
    })
    const onManageImports = vi.fn()
    const user = userEvent.setup()
    render(<DataSourcesPage onManageImports={onManageImports} />)

    await screen.findByText('腾讯招聘')
    expect(screen.queryByText('暂不可导入')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '进入导入' }))

    expect(onManageImports).toHaveBeenCalledWith(
      expect.objectContaining({ source_id: source.source_id }),
    )
  })

  it('enables crawl by editing the existing source and endpoint', async () => {
    const crawlDisabledSource = { ...source, crawl_enabled: false }
    vi.mocked(getDataSources).mockResolvedValue({
      items: [crawlDisabledSource],
      page: 1,
      page_size: 20,
      total: 1,
      has_next: false,
    })
    vi.mocked(updateDataSource).mockResolvedValue(source)
    const user = userEvent.setup()
    render(<DataSourcesPage onManageImports={() => undefined} />)

    await screen.findByText('腾讯招聘')
    await user.click(screen.getByRole('button', { name: '编辑' }))
    await user.click(
      screen.getByRole('checkbox', { name: /启用自动岗位发现/ }),
    )
    await user.click(screen.getByRole('button', { name: '保存数据源' }))

    await waitFor(() => {
      expect(updateDataSource).toHaveBeenCalledWith(
        source.source_id,
        expect.objectContaining({
          crawl_enabled: true,
          endpoints: [
            expect.objectContaining({
              endpoint_id: 'endpoint_tencent',
              enabled: true,
            }),
          ],
        }),
      )
    })
  })

  it('warns that archiving cascades to source-owned jobs', async () => {
    vi.mocked(archiveDataSource).mockResolvedValue({
      source_id: source.source_id,
      status: 'archived',
      affected_job_count: 3,
      shared_job_count: 1,
    })
    const user = userEvent.setup()
    render(<DataSourcesPage onManageImports={() => undefined} />)

    await screen.findByText('腾讯招聘')
    await user.click(screen.getByRole('button', { name: '归档' }))
    expect(screen.queryByText(source.source_id)).not.toBeInTheDocument()
    expect(
      screen.getByText(/归档会一并归档该数据源的独占岗位/),
    ).toBeVisible()
    await user.click(screen.getByRole('button', { name: '确认归档' }))

    await waitFor(() => {
      expect(archiveDataSource).toHaveBeenCalledWith(source.source_id)
    })
    expect(await screen.findByText(/归档 3 个独占岗位/)).toBeVisible()
  })
})
