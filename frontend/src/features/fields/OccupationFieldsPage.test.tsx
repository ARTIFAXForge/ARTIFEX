import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { OccupationFieldsPage } from './OccupationFieldsPage'
import {
  archiveOccupationField,
  getOccupationFields,
  type OccupationField,
  type OccupationFieldPage,
} from './api'

vi.mock('./api', async () => {
  const actual = await vi.importActual<typeof import('./api')>('./api')

  return {
    ...actual,
    archiveOccupationField: vi.fn(),
    getOccupationFields: vi.fn(),
  }
})

vi.mock('./OccupationFieldDetail', () => ({
  OccupationFieldDetail: ({ code }: { code: string }) => (
    <div role="dialog" aria-label="领域详情">
      {code}
    </div>
  ),
}))

vi.mock('./OccupationFieldFormDrawer', () => ({
  OccupationFieldFormDrawer: () => <div role="dialog">领域表单</div>,
}))

const fields: OccupationField[] = [
  {
    code: 'artificial_intelligence',
    display_name: '人工智能',
    description: '面向智能系统与大模型应用的岗位领域。',
    status: 'published',
  },
  {
    code: 'software_engineering',
    display_name: '软件工程',
    description: '覆盖后端、平台与工程效率岗位。',
    status: 'archived',
  },
  {
    code: 'data_engineering',
    display_name: '数据工程',
    description: null,
    status: 'published',
  },
]

function fieldPage(
  overrides: Partial<OccupationFieldPage> = {},
): OccupationFieldPage {
  return {
    items: fields,
    page: 1,
    page_size: 20,
    total: fields.length,
    has_next: false,
    ...overrides,
  }
}

describe('OccupationFieldsPage', () => {
  beforeEach(() => {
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
    vi.mocked(getOccupationFields).mockResolvedValue(fieldPage())
    vi.mocked(archiveOccupationField).mockResolvedValue({
      resource_type: 'occupation_field',
      resource_id: 'artificial_intelligence',
      status: 'archived',
    })
  })

  it('renders a lifecycle-sorted governance directory without repeated metadata', async () => {
    const user = userEvent.setup()
    render(<OccupationFieldsPage />)

    const table = await screen.findByRole('table', { name: '领域清单' })
    expect(within(table).getAllByRole('columnheader')).toHaveLength(5)

    const rows = within(table).getAllByRole('row').slice(1)
    expect(
      rows.map((row) => within(row).getAllByRole('cell')[0].textContent),
    ).toEqual(['人工智能', '数据工程', '软件工程'])
    expect(screen.getByText('—')).toBeVisible()
    expect(screen.queryByText('生效范围')).not.toBeInTheDocument()
    expect(screen.queryByText('稳定代码不可编辑')).not.toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: '领域分页' })).toBeNull()

    expect(
      screen.getByRole('button', { name: '打开领域 数据工程' }),
    ).toBeVisible()
    await user.click(rows[1])
    expect(screen.getByRole('dialog', { name: '领域详情' })).toHaveTextContent(
      'data_engineering',
    )
  })

  it('uses pressed segmented controls and skips a duplicate active filter request', async () => {
    const user = userEvent.setup()
    render(<OccupationFieldsPage />)

    await screen.findByRole('table', { name: '领域清单' })
    const filters = screen.getByRole('group', { name: '生命周期筛选' })
    expect(
      within(filters).getAllByRole('button').map((button) => button.textContent),
    ).toEqual(['全部', '已归档', '已发布'])
    const allButton = within(filters).getByRole('button', { name: '全部' })
    const publishedButton = within(filters).getByRole('button', {
      name: '已发布',
    })

    expect(allButton).toHaveAttribute('aria-pressed', 'true')
    expect(publishedButton).toHaveAttribute('aria-pressed', 'false')

    await user.click(publishedButton)
    expect(publishedButton).toHaveAttribute('aria-pressed', 'true')
    await waitFor(() => {
      expect(getOccupationFields).toHaveBeenLastCalledWith(
        expect.objectContaining({ page: 1, status: 'published' }),
      )
    })
    expect(getOccupationFields).toHaveBeenCalledTimes(2)

    await user.click(publishedButton)
    expect(getOccupationFields).toHaveBeenCalledTimes(2)
  })

  it('switches the active status filter after a lifecycle change', async () => {
    const user = userEvent.setup()
    render(<OccupationFieldsPage />)

    await screen.findByRole('table', { name: '领域清单' })
    const filters = screen.getByRole('group', { name: '生命周期筛选' })
    await user.click(within(filters).getByRole('button', { name: '已发布' }))

    await waitFor(() => {
      expect(getOccupationFields).toHaveBeenLastCalledWith(
        expect.objectContaining({ page: 1, status: 'published' }),
      )
    })

    const aiRow = within(screen.getByRole('table', { name: '领域清单' }))
      .getAllByRole('row')
      .find((row) => row.textContent?.includes('人工智能'))
    expect(aiRow).toBeDefined()
    await user.click(within(aiRow as HTMLElement).getByRole('button', { name: '归档' }))
    await user.click(screen.getByRole('button', { name: '确认归档' }))

    await waitFor(() => {
      expect(
        within(filters).getByRole('button', { name: '已归档' }),
      ).toHaveAttribute('aria-pressed', 'true')
      expect(getOccupationFields).toHaveBeenLastCalledWith(
        expect.objectContaining({ page: 1, status: 'archived' }),
      )
    })
  })

  it('shows pagination only when another page can be reached', async () => {
    vi.mocked(getOccupationFields).mockResolvedValue(
      fieldPage({ page: 2, total: 23, has_next: false }),
    )
    render(<OccupationFieldsPage />)

    expect(
      await screen.findByRole('navigation', { name: '领域分页' }),
    ).toBeVisible()
  })

  it('keeps unknown contract states human-readable with the shared warning tone', async () => {
    const unknownField = {
      code: 'future_field',
      display_name: '未来领域',
      description: '用于验证契约外状态的韧性。',
      status: 'unknown_stage',
    } as unknown as OccupationField
    vi.mocked(getOccupationFields).mockResolvedValue(
      fieldPage({ items: [unknownField], total: 1 }),
    )
    render(<OccupationFieldsPage />)

    const status = await screen.findByText('未知状态')
    expect(status).toHaveClass('rw-pill', 'rw-pill--warning')
    expect(screen.queryByText('unknown_stage')).not.toBeInTheDocument()
  })

  it('renders a full page of long values with user-visible field codes', async () => {
    const statuses = [
      'published',
      'archived',
    ] as const
    const longName = '面向跨组织复杂业务协作与知识治理的超长领域名称'
    const longDescription =
      '这是一段用于验证目录行长文本收敛方式的领域说明，完整内容仍可通过标题提示与领域详情读取。'
    const denseFields: OccupationField[] = Array.from(
      { length: 20 },
      (_, index) => ({
        code: `field_${String(index + 1).padStart(2, '0')}_stable_code`,
        display_name: index === 0 ? longName : `领域 ${index + 1}`,
        description: index === 0 ? longDescription : `领域说明 ${index + 1}`,
        status: statuses[index % statuses.length],
      }),
    )
    vi.mocked(getOccupationFields).mockResolvedValue(
      fieldPage({ items: denseFields, total: denseFields.length }),
    )
    render(<OccupationFieldsPage />)

    const table = await screen.findByRole('table', { name: '领域清单' })
    expect(within(table).getAllByRole('row')).toHaveLength(21)
    expect(screen.getByTitle(longName)).toBeVisible()
    expect(screen.getByTitle(longDescription)).toBeVisible()
    expect(screen.getByText('field_01_stable_code')).toBeVisible()
  })

  it('keeps a refresh action visible while the directory is loading', () => {
    vi.mocked(getOccupationFields).mockReturnValue(
      new Promise<OccupationFieldPage>(() => {
        // Keep the request pending so the loading surface can be inspected.
      }),
    )
    render(<OccupationFieldsPage />)

    expect(screen.getByText('正在读取领域字典……')).toBeVisible()
    expect(
      screen.getByRole('button', { name: '刷新领域字典' }),
    ).toBeVisible()
  })

  it('keeps the directory refresh available for empty and failed responses', async () => {
    const user = userEvent.setup()
    vi.mocked(getOccupationFields)
      .mockResolvedValueOnce(fieldPage({ items: [], total: 0 }))
      .mockRejectedValueOnce(new TypeError('network unavailable'))
    render(<OccupationFieldsPage />)

    expect(await screen.findByText('当前阶段没有领域')).toBeVisible()
    const refreshButton = screen.getByRole('button', { name: '刷新领域字典' })
    await user.click(refreshButton)

    expect(await screen.findByRole('alert')).toHaveTextContent(
      '领域服务暂不可用，请稍后重试',
    )
    expect(refreshButton).toBeVisible()
  })
})
