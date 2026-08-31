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

import { ExtractionRunsPage } from './ExtractionRunsPage.tsx'
import {
  clearExtractionRuns,
  getExtractionRuns,
  type ExtractionRunPage,
} from './api.ts'

vi.mock('./api.ts', async () => {
  const actual = await vi.importActual<typeof import('./api.ts')>('./api.ts')
  return {
    ...actual,
    clearExtractionRuns: vi.fn(),
    getExtractionRuns: vi.fn(),
  }
})

const page: ExtractionRunPage = {
  items: [
    {
      extraction_id: 'extract_internal_001',
      job_id: 'job_internal_001',
      job_number: 'JOB-2026-001',
      job_name: '机器学习工程师',
      source_name: '示例招聘官网',
      status: 'succeeded',
      model_name: 'qwen-example',
      prompt_version: 'prompt/1.0',
      schema_version: '1.3.0',
      input_tokens: 1200,
      output_tokens: 380,
      latency_ms: 2450,
      error_message: null,
      created_at: '2026-08-24T09:30:00Z',
      finished_at: '2026-08-24T09:30:02Z',
    },
  ],
  page: 1,
  page_size: 20,
  total: 1,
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

describe('ExtractionRunsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(getExtractionRuns).mockResolvedValue(page)
    vi.mocked(clearExtractionRuns).mockResolvedValue({
      deleted_count: 1,
      deleted_at: '2026-08-24T10:00:00Z',
    })
  })

  it('shows readable extraction context without exposing internal identifiers', async () => {
    const user = userEvent.setup()
    const onOpenJob = vi.fn()
    render(<ExtractionRunsPage onOpenJob={onOpenJob} />)

    expect(await screen.findByText('机器学习工程师')).toBeVisible()
    expect(screen.queryByText('JOB-2026-001')).not.toBeInTheDocument()
    expect(screen.getByText('示例招聘官网')).toBeVisible()
    expect(screen.getByText('qwen-example')).toBeVisible()
    expect(screen.queryByText('extract_internal_001')).not.toBeInTheDocument()
    expect(screen.queryByText('job_internal_001')).not.toBeInTheDocument()
    expect(
      screen.queryByText('查看岗位文本结构化抽取的状态、耗时与模型信息。'),
    ).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '打开岗位' }))
    expect(onOpenJob).toHaveBeenCalledWith('job_internal_001')
  })

  it('applies name and status filters', async () => {
    const user = userEvent.setup()
    render(<ExtractionRunsPage />)
    await screen.findByText('机器学习工程师')

    await user.type(
      screen.getByRole('textbox', { name: '岗位或数据源名称' }),
      '招聘官网',
    )
    await user.click(screen.getByRole('combobox', { name: '抽取状态' }))
    await user.click(screen.getByRole('option', { name: '失败' }))
    await user.click(screen.getByRole('button', { name: '应用' }))

    await waitFor(() => {
      expect(getExtractionRuns).toHaveBeenLastCalledWith(
        expect.objectContaining({
          page: 1,
          status: 'failed',
          keyword: '招聘官网',
        }),
      )
    })
  })

  it('soft-clears extraction records after confirmation', async () => {
    const user = userEvent.setup()
    render(<ExtractionRunsPage canManage />)
    await screen.findByText('机器学习工程师')

    await user.click(screen.getByRole('button', { name: '清空记录' }))
    expect(screen.getByRole('heading', { name: '清空抽取记录' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: '确认清空' }))

    await waitFor(() => expect(clearExtractionRuns).toHaveBeenCalledTimes(1))
    expect(getExtractionRuns).toHaveBeenCalledTimes(2)
  })
})
