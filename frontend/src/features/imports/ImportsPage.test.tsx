import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {
  afterAll,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest'

import {
  getAllDataSources,
  type DataSource,
} from '../data-sources/api.ts'
import { ImportsPage } from './ImportsPage.tsx'
import {
  cancelImportTasks,
  clearImportTasks,
  getImportTasks,
  type ImportTaskPage,
} from './api.ts'

vi.mock('../data-sources/api.ts', async () => {
  const actual = await vi.importActual<typeof import('../data-sources/api.ts')>(
    '../data-sources/api.ts',
  )
  return { ...actual, getAllDataSources: vi.fn() }
})

vi.mock('./api.ts', async () => {
  const actual = await vi.importActual<typeof import('./api.ts')>('./api.ts')
  return {
    ...actual,
    cancelImportTasks: vi.fn(),
    clearImportTasks: vi.fn(),
    getImportTasks: vi.fn(),
  }
})

vi.mock('./ImportTaskDetail.tsx', () => ({
  ImportTaskDetail: () => null,
}))

vi.mock('./ImportJobPostingsForm.tsx', () => ({
  ImportJobPostingsForm: () => null,
}))

const taskPage: ImportTaskPage = {
  items: [
    {
      task_id: 'task_internal_001',
      source_id: 'source_internal_001',
      task_type: 'import_job_postings',
      status: 'succeeded',
      progress: 1,
      origin: 'manual',
      review_status: 'not_required',
      discovery_run_id: null,
      discovery_run_count: 0,
      reviewed_by_actor_id: null,
      reviewed_at: null,
      accepted_count: 2,
      pending_count: 0,
      rejected_count: 0,
      processed_count: 2,
      failed_count: 0,
      message: '岗位数据导入完成',
      created_at: '2026-08-24T09:00:00Z',
      updated_at: '2026-08-24T09:02:00Z',
    },
  ],
  page: 1,
  page_size: 20,
  total: 1,
  has_next: false,
}

const emptyTaskPage: ImportTaskPage = {
  ...taskPage,
  items: [],
  total: 0,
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
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', showModalDescriptor)
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
  }
  if (closeDescriptor) {
    Object.defineProperty(HTMLDialogElement.prototype, 'close', closeDescriptor)
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
  }
})

describe('ImportsPage', () => {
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
      {
        source_id: 'source_internal_002',
        name: '行业岗位样本',
        source_type: 'public_dataset',
        base_url: null,
        license: null,
        trust_level: 'medium',
        description: null,
        status: 'active',
      },
    ])
    vi.mocked(getImportTasks).mockResolvedValue(taskPage)
    vi.mocked(clearImportTasks).mockResolvedValue({
      deleted_count: 1,
      deleted_at: '2026-08-24T09:30:00Z',
    })
    vi.mocked(cancelImportTasks).mockResolvedValue({
      requested_count: 1,
      cancelled_count: 1,
      skipped_count: 0,
      cancelled_task_ids: ['task_internal_001'],
      skipped_task_ids: [],
    })
  })

  it('filters by source name and hides internal identifiers and removed copy', async () => {
    const user = userEvent.setup()
    render(<ImportsPage />)

    expect(await screen.findByText('示例招聘官网', { selector: 'strong' })).toBeVisible()
    expect(screen.getByText(/岗位导入 ·/, { selector: 'small' })).toBeVisible()
    expect(screen.queryByText('task_internal_001')).not.toBeInTheDocument()
    expect(screen.queryByText('source_internal_001')).not.toBeInTheDocument()
    expect(screen.queryByText('导入必须从具体数据源发起')).not.toBeInTheDocument()
    expect(screen.queryByText('打开来源目录')).not.toBeInTheDocument()
    expect(screen.queryByText('按状态与来源编号精确定位')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '应用' })).toBeVisible()
    expect(screen.getByText('待处理')).toBeVisible()
    expect(screen.queryByText('接收')).not.toBeInTheDocument()
    expect(screen.queryByText('拒绝')).not.toBeInTheDocument()
    const runCard = screen.getByRole('article')
    expect(within(runCard).getAllByRole('term')).toHaveLength(3)
    expect(within(runCard).getByText('处理')).toBeVisible()
    expect(within(runCard).getByText('失败')).toBeVisible()

    const sourceSelect = screen.getByRole('combobox', { name: '数据源名称' })
    await user.click(sourceSelect)
    expect(screen.getByRole('option', { name: '示例招聘官网' })).toBeVisible()
    await user.click(screen.getByRole('option', { name: '行业岗位样本' }))
    await user.click(screen.getByRole('button', { name: '应用' }))

    await waitFor(() => {
      expect(getImportTasks).toHaveBeenLastCalledWith(
        expect.objectContaining({ sourceId: 'source_internal_002' }),
      )
    })
  })

  it('clears visible history through soft-delete confirmation', async () => {
    const user = userEvent.setup()
    vi.mocked(getImportTasks)
      .mockResolvedValueOnce(taskPage)
      .mockResolvedValue(emptyTaskPage)
    render(<ImportsPage />)

    await screen.findByText('示例招聘官网', { selector: 'strong' })
    await user.click(screen.getByRole('button', { name: '清空运行记录' }))

    const dialog = screen.getByRole('dialog')
    expect(within(dialog).queryByText(/只标记为已删除/)).not.toBeInTheDocument()
    expect(within(dialog).queryByText(/不会被取消/)).not.toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: '确认清空' }))

    await waitFor(() => expect(clearImportTasks).toHaveBeenCalledTimes(1))
    expect(await screen.findByText(/已清空 1 条运行记录/)).toBeVisible()
  })

  it('keeps the import action visible when a source already has runs', async () => {
    const user = userEvent.setup()
    const source: DataSource = {
      source_id: 'source_internal_001',
      name: '示例招聘官网',
      source_type: 'company_site',
      base_url: null,
      license: null,
      trust_level: 'high',
      description: null,
      status: 'active',
    }

    render(<ImportsPage source={source} canManage />)

    expect(await screen.findByRole('heading', { name: '示例招聘官网' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: '导入岗位' }))
    expect(screen.getByRole('heading', { name: '创建岗位导入' })).toBeVisible()
    expect(screen.getByText(/数据源已锁定为 示例招聘官网/)).toBeVisible()
  })

  it('prioritizes the data source name for discovery batches without selection counters', async () => {
    vi.mocked(getImportTasks).mockResolvedValue({
      ...taskPage,
      items: [{
        ...taskPage.items[0],
        origin: 'discovery',
        review_status: 'pending',
        discovery_run_count: 3,
        accepted_count: 2,
        rejected_count: 3,
      }],
    })
    render(<ImportsPage />)

    expect(await screen.findByText('示例招聘官网', { selector: 'strong' })).toBeVisible()
    expect(screen.getByText(/岗位发现结果 · 汇总 3 次发现 ·/, { selector: 'small' })).toBeVisible()
    expect(screen.queryByText('1 个数据源有岗位发现结果待确认')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '审批岗位' })).toBeVisible()
    expect(screen.queryByText('已选')).not.toBeInTheDocument()
    expect(screen.queryByText('未选')).not.toBeInTheDocument()
    expect(screen.queryByText('接收')).not.toBeInTheDocument()
    expect(screen.queryByText('拒绝')).not.toBeInTheDocument()
    expect(screen.getByText('待处理')).toBeVisible()
  })

  it('supports selecting and batch-cancelling active import tasks', async () => {
    const user = userEvent.setup()
    vi.mocked(getImportTasks).mockResolvedValue({
      ...taskPage,
      items: [
        {
          ...taskPage.items[0],
          task_id: 'task_import_pending_001',
          status: 'pending',
          progress: 0,
          pending_count: 2,
          processed_count: 0,
          message: '等待处理',
        },
        {
          ...taskPage.items[0],
          task_id: 'task_import_pending_002',
          status: 'running',
          progress: 0.4,
          pending_count: 1,
          processed_count: 1,
          message: '处理中',
        },
        {
          ...taskPage.items[0],
          task_id: 'task_import_selected_003',
          status: 'pending',
          progress: 0,
          origin: 'discovery',
          review_status: 'preparing',
          discovery_run_id: 'crawl_selected_003',
          discovery_run_count: 1,
          pending_count: 1,
          processed_count: 0,
          message: '正在准备详情与导入数据',
        },
      ],
      total: 3,
    })
    vi.mocked(cancelImportTasks).mockResolvedValue({
      requested_count: 3,
      cancelled_count: 3,
      skipped_count: 0,
      cancelled_task_ids: [
        'task_import_pending_001',
        'task_import_pending_002',
        'task_import_selected_003',
      ],
      skipped_task_ids: [],
    })

    render(<ImportsPage canManage />)

    expect((await screen.findAllByText('等待处理'))[0]).toBeVisible()
    await user.click(screen.getByRole('checkbox', { name: '全选当前页可取消任务' }))
    expect(screen.getByText('已选 3 个')).toBeVisible()
    await user.click(screen.getByRole('button', { name: '批量取消' }))
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByText('取消 3 个导入任务')).toBeVisible()
    await user.click(within(dialog).getByRole('button', { name: '确认取消' }))

    await waitFor(() => {
      expect(cancelImportTasks).toHaveBeenCalledWith({
        task_ids: [
          'task_import_pending_001',
          'task_import_pending_002',
          'task_import_selected_003',
        ],
      })
    })
    expect(await screen.findByText('已取消 3 个导入任务。')).toBeVisible()
  })
})
