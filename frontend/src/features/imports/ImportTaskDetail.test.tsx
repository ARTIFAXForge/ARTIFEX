import { render, screen, waitFor } from '@testing-library/react'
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

import { ImportTaskDetail } from './ImportTaskDetail'
import {
  cancelImportTask,
  getImportTask,
  getImportTaskItems,
  reviewDiscoveryImportTask,
  type ImportTaskDetail as ImportTaskDetailData,
} from './api'

vi.mock('./api', async () => {
  const actual = await vi.importActual<typeof import('./api')>('./api')
  return {
    ...actual,
    cancelImportTask: vi.fn(),
    getImportTask: vi.fn(),
    getImportTaskItems: vi.fn(),
    rerunImportTask: vi.fn(),
    reviewDiscoveryImportTask: vi.fn(),
    retryFailedImportTask: vi.fn(),
  }
})

const task: ImportTaskDetailData = {
  task_id: 'task_discovery_1',
  task_type: 'import_job_postings',
  status: 'pending',
  progress: 0,
  origin: 'discovery',
  review_status: 'pending',
  discovery_run_id: 'crawl_1',
  discovery_run_count: 2,
  reviewed_by_actor_id: null,
  reviewed_at: null,
  message: '岗位发现批次包含 2 条候选，等待人工选择；默认不会导入',
  result: {
    accepted_count: 0,
    rejected_count: 0,
    processed_count: 0,
    failed_count: 0,
  },
  created_at: '2026-08-24T03:00:00Z',
  updated_at: '2026-08-24T03:00:00Z',
}

const reviewItems = {
  items: [
    {
      item_id: 1,
      raw_posting_id: null,
      candidate_id: 'candidate_1',
      external_id: 'source:external:1',
      title: 'AI 工程师',
      location: '上海',
      source_url: 'https://jobs.example.com/1',
      published_at: '2026-08-23T00:00:00Z',
      status: 'pending_review' as const,
      error_code: null,
      error_message: null,
      created_at: '2026-08-24T03:00:00Z',
      updated_at: '2026-08-24T03:00:00Z',
    },
    {
      item_id: 2,
      raw_posting_id: null,
      candidate_id: 'candidate_2',
      external_id: 'source:external:2',
      title: '数据工程师',
      location: '深圳',
      source_url: 'https://jobs.example.com/2',
      published_at: null,
      status: 'pending_review' as const,
      error_code: null,
      error_message: null,
      created_at: '2026-08-24T03:00:00Z',
      updated_at: '2026-08-24T03:00:00Z',
    },
  ],
  page: 1,
  page_size: 100,
  total: 2,
  has_next: false,
}

const emptyFailedItems = {
  items: [],
  page: 1,
  page_size: 1,
  total: 0,
  has_next: false,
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
      this.dispatchEvent(new Event('close'))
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

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(getImportTask).mockResolvedValue(task)
  vi.mocked(getImportTaskItems).mockImplementation((_taskId, options) =>
    Promise.resolve(options?.status === 'failed' ? emptyFailedItems : reviewItems),
  )
  vi.mocked(reviewDiscoveryImportTask).mockResolvedValue({
    task_id: task.task_id,
    import_task_id: 'task_import_selected_1',
    status: 'pending',
    review_status: 'pending',
    selected_count: 1,
    rejected_count: 0,
    pending_count: 1,
    reviewed_at: '2026-08-24T03:05:00Z',
    reviewed_by_actor_id: 'actor_admin',
  })
  vi.mocked(cancelImportTask).mockResolvedValue({
    task_id: 'task_import_manual_1',
    status: 'cancelled',
  })
})

describe('ImportTaskDetail discovery review', () => {
  it('sends manual imports directly to extraction without a review action', async () => {
    vi.mocked(getImportTask).mockResolvedValue({
      ...task,
      origin: 'manual',
      review_status: 'not_required',
      discovery_run_id: null,
      discovery_run_count: 0,
      message: '岗位数据已完成清洗，已进入结构化抽取队列',
    })

    render(
      <ImportTaskDetail
        taskId={task.task_id}
        onClose={vi.fn()}
        onTaskCreated={vi.fn()}
      />,
    )

    expect(await screen.findByText('提交后直接抽取')).toBeVisible()
    expect(screen.queryByRole('heading', { name: '人工决定导入范围' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /导入已选/ })).not.toBeInTheDocument()
  })

  it('imports only explicitly selected items after confirmation', async () => {
    const user = userEvent.setup()
    const onTaskUpdated = vi.fn()
    const onTaskCreated = vi.fn()

    render(
      <ImportTaskDetail
        taskId={task.task_id}
        onClose={vi.fn()}
        onTaskCreated={onTaskCreated}
        onTaskUpdated={onTaskUpdated}
      />,
    )

    expect(
      await screen.findByRole('heading', { name: '选择导入岗位' }),
    ).toBeVisible()
    expect(screen.getAllByText('待人工确认')).toHaveLength(2)
    expect(screen.queryByText(/默认不导入/)).not.toBeInTheDocument()
    expect(screen.queryByText(task.task_id)).not.toBeInTheDocument()
    expect(screen.queryByText(task.discovery_run_id as string)).not.toBeInTheDocument()
    expect(screen.queryByText('source:external:1')).not.toBeInTheDocument()
    const importButton = screen.getByRole('button', { name: '导入已选（0）' })
    expect(importButton).toBeDisabled()
    expect(
      screen.getByText('可分批提交已选岗位；未选条目会继续保留，稍后仍可处理。'),
    ).toBeVisible()

    const checkboxes = await screen.findAllByRole('checkbox', {
      name: '导入此岗位',
    })
    await user.click(checkboxes[1])
    expect(
      screen.getByRole('button', { name: '导入已选（1）' }),
    ).toBeEnabled()
    expect(screen.getByText(/已选 1 条 · 共 2 条/)).toBeVisible()

    await user.click(screen.getByRole('button', { name: '导入已选（1）' }))
    expect(screen.getByText('确认导入已选的 1 条岗位？')).toBeVisible()
    expect(
      screen.getByText('已选岗位会创建新的导入运行，其余 1 条继续保留待确认。'),
    ).toBeVisible()
    await user.click(
      screen.getByRole('button', { name: '提交已选岗位' }),
    )

    await waitFor(() => {
      expect(reviewDiscoveryImportTask).toHaveBeenCalledWith(
        task.task_id,
        {
          decision: 'approve',
          selection_mode: 'selected',
          selected_item_ids: [2],
        },
        expect.any(AbortSignal),
      )
    })
    expect(onTaskUpdated).toHaveBeenCalledTimes(1)
    expect(onTaskCreated).toHaveBeenCalledWith({
      task_id: 'task_import_selected_1',
      status: 'pending',
      accepted_count: 1,
      rejected_count: 0,
    })
  })

  it('keeps selections while paging through a batch larger than one page', async () => {
    const user = userEvent.setup()
    const secondPage = {
      items: [
        {
          ...reviewItems.items[0],
          item_id: 101,
          candidate_id: 'candidate_101',
          external_id: 'source:external:101',
          title: '平台架构师',
        },
      ],
      page: 2,
      page_size: 100,
      total: 101,
      has_next: false,
    }
    vi.mocked(getImportTaskItems).mockImplementation((_taskId, options) => {
      if (options?.status === 'failed') return Promise.resolve(emptyFailedItems)
      if (options?.page === 2) return Promise.resolve(secondPage)
      return Promise.resolve({
        ...reviewItems,
        total: 101,
        has_next: true,
      })
    })

    render(
      <ImportTaskDetail
        taskId={task.task_id}
        onClose={vi.fn()}
        onTaskCreated={vi.fn()}
      />,
    )

    const firstPageCheckboxes = await screen.findAllByRole('checkbox', {
      name: '导入此岗位',
    })
    await user.click(firstPageCheckboxes[0])
    await user.click(screen.getByRole('button', { name: '下一页' }))
    expect(await screen.findByText('平台架构师')).toBeVisible()
    await user.click(screen.getByRole('checkbox', { name: '导入此岗位' }))
    expect(screen.getByText(/已选 2 条 · 共 101 条/)).toBeVisible()

    await user.click(screen.getByRole('button', { name: '导入已选（2）' }))
    await user.click(
      screen.getByRole('button', { name: '提交已选岗位' }),
    )

    await waitFor(() => {
      expect(reviewDiscoveryImportTask).toHaveBeenCalledWith(
        task.task_id,
        {
          decision: 'approve',
          selection_mode: 'selected',
          selected_item_ids: [1, 101],
        },
        expect.any(AbortSignal),
      )
    })
  })

  it('imports all source results without selecting or loading every page', async () => {
    const user = userEvent.setup()
    vi.mocked(reviewDiscoveryImportTask).mockResolvedValue({
      task_id: task.task_id,
      import_task_id: task.task_id,
      status: 'pending',
      review_status: 'preparing',
      selected_count: 2,
      rejected_count: 0,
      pending_count: 0,
      reviewed_at: '2026-08-24T03:05:00Z',
      reviewed_by_actor_id: 'actor_admin',
    })

    render(
      <ImportTaskDetail
        taskId={task.task_id}
        onClose={vi.fn()}
        onTaskCreated={vi.fn()}
      />,
    )

    const importAllButton = await screen.findByRole('button', {
      name: '全部导入（2）',
    })
    expect(getImportTaskItems).toHaveBeenCalledTimes(1)
    await user.click(importAllButton)
    expect(screen.getByText('确认全部导入 2 条岗位？')).toBeVisible()
    await user.click(screen.getByRole('button', { name: '确认全部导入' }))

    await waitFor(() => {
      expect(reviewDiscoveryImportTask).toHaveBeenCalledWith(
        task.task_id,
        {
          decision: 'approve',
          selection_mode: 'all',
          selected_item_ids: [],
        },
        expect.any(AbortSignal),
      )
    })
  })

  it('can explicitly reject all source results without selecting an item', async () => {
    const user = userEvent.setup()
    vi.mocked(reviewDiscoveryImportTask).mockResolvedValue({
      task_id: task.task_id,
      import_task_id: null,
      status: 'cancelled',
      review_status: 'rejected',
      selected_count: 0,
      rejected_count: 2,
      pending_count: 0,
      reviewed_at: '2026-08-24T03:05:00Z',
      reviewed_by_actor_id: 'actor_admin',
    })

    render(
      <ImportTaskDetail
        taskId={task.task_id}
        onClose={vi.fn()}
        onTaskCreated={vi.fn()}
      />,
    )

    await user.click(
      await screen.findByRole('button', { name: '全部不导入（2）' }),
    )
    expect(screen.getByText('确认全部不导入？')).toBeVisible()
    await user.click(screen.getByRole('button', { name: '确认全部不导入' }))

    await waitFor(() => {
      expect(reviewDiscoveryImportTask).toHaveBeenCalledWith(
        task.task_id,
        {
          decision: 'reject',
          selection_mode: 'selected',
          selected_item_ids: [],
        },
        expect.any(AbortSignal),
      )
    })
  })

  it('cancels a pending manual import after confirmation', async () => {
    const user = userEvent.setup()
    const onTaskUpdated = vi.fn()
    vi.mocked(getImportTask).mockResolvedValue({
      ...task,
      task_id: 'task_import_manual_1',
      origin: 'manual',
      review_status: 'not_required',
      discovery_run_id: null,
      discovery_run_count: 0,
      message: '岗位数据已完成清洗，已进入结构化抽取队列',
    })

    render(
      <ImportTaskDetail
        taskId="task_import_manual_1"
        onClose={vi.fn()}
        onTaskCreated={vi.fn()}
        onTaskUpdated={onTaskUpdated}
      />,
    )

    await user.click(await screen.findByRole('button', { name: '取消任务' }))
    expect(screen.getByText('确认取消导入任务？')).toBeVisible()
    await user.click(screen.getByRole('button', { name: '确认取消任务' }))

    await waitFor(() => {
      expect(cancelImportTask).toHaveBeenCalledWith(
        'task_import_manual_1',
        expect.any(AbortSignal),
      )
    })
    expect(onTaskUpdated).toHaveBeenCalledTimes(1)
  })

  it('can cancel a newly selected discovery task while it is preparing', async () => {
    const user = userEvent.setup()
    const onTaskUpdated = vi.fn()
    const preparingTask: ImportTaskDetailData = {
      ...task,
      task_id: 'task_import_selected_1',
      review_status: 'preparing',
      reviewed_by_actor_id: 'actor_admin',
      reviewed_at: '2026-08-24T03:05:00Z',
      message: '人工已选择 1 条岗位，正在准备详情与导入数据',
    }
    vi.mocked(getImportTask)
      .mockResolvedValueOnce(preparingTask)
      .mockResolvedValue({
        ...preparingTask,
        status: 'cancelled',
        progress: 1,
        message: '导入任务已取消，未处理的岗位不会继续导入',
      })
    vi.mocked(cancelImportTask).mockResolvedValue({
      task_id: 'task_import_selected_1',
      status: 'cancelled',
    })

    render(
      <ImportTaskDetail
        taskId="task_import_selected_1"
        onClose={vi.fn()}
        onTaskCreated={vi.fn()}
        onTaskUpdated={onTaskUpdated}
      />,
    )

    const cancelButton = await screen.findByRole('button', {
      name: '取消任务',
    })
    expect(cancelButton).toBeEnabled()
    await user.click(cancelButton)
    await user.click(screen.getByRole('button', { name: '确认取消任务' }))

    await waitFor(() => {
      expect(cancelImportTask).toHaveBeenCalledWith(
        'task_import_selected_1',
        expect.any(AbortSignal),
      )
    })
    expect(await screen.findByText('已取消')).toBeVisible()
    expect(screen.getByText('已确认，任务已取消')).toBeVisible()
    expect(onTaskUpdated).toHaveBeenCalledTimes(1)
  })
})
