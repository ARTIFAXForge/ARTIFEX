import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  createGraphSnapshot,
  getGraphSnapshotExport,
} from './api'
import { GraphsPage } from './GraphsPage'
import type {
  GraphSnapshotBuildResult,
  GraphSnapshotExport,
} from './types'

vi.mock('./api', async (importOriginal) => {
  const original = await importOriginal<typeof import('./api')>()
  return {
    ...original,
    createGraphSnapshot: vi.fn(),
    getGraphSnapshotExport: vi.fn(),
  }
})

vi.mock('./GraphCanvas', () => ({
  GraphCanvas: ({ snapshot }: { snapshot: GraphSnapshotExport }) => (
    <div data-testid="graph-canvas">{snapshot.snapshot_id}</div>
  ),
}))

const buildResult: GraphSnapshotBuildResult = {
  snapshot_id: 'snapshot_created',
  job_count: 1,
  skill_count: 1,
  field_count: 1,
  evidence_count: 0,
  source_count: 0,
  edge_count: 2,
  created_at: '2026-08-16T01:46:00Z',
  rebuild_performed: false,
}

const snapshotExport: GraphSnapshotExport = {
  snapshot_id: 'snapshot_loaded',
  label: '布局验收',
  created_at: '2026-08-16T01:46:00Z',
  nodes: [
    {
      element_id: 'job-1',
      labels: ['Job'],
      properties: { job_id: 'job-1', name: 'AI 应用工程师' },
    },
  ],
  edges: [],
  stats: {
    job_count: 1,
    skill_count: 0,
    field_count: 0,
    evidence_count: 0,
    source_count: 0,
    edge_count: 0,
  },
}

const mockedCreateGraphSnapshot = vi.mocked(createGraphSnapshot)
const mockedGetGraphSnapshotExport = vi.mocked(getGraphSnapshotExport)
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
      if (!this.open) return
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
  mockedCreateGraphSnapshot.mockResolvedValue(buildResult)
  mockedGetGraphSnapshotExport.mockResolvedValue(snapshotExport)
})

describe('GraphsPage snapshot workspace', () => {
  it('keeps snapshot forms in small dialogs and summarizes a created snapshot', async () => {
    const user = userEvent.setup()
    render(<GraphsPage />)

    await user.click(screen.getByRole('button', { name: '快照' }))
    expect(screen.queryByRole('dialog', { name: '创建图谱快照' })).toBeNull()

    await user.click(screen.getByRole('button', { name: '创建快照' }))
    const dialog = screen.getByRole('dialog', { name: '创建图谱快照' })
    const labelInput = within(dialog).getByLabelText('快照标签')
    expect(labelInput).toHaveFocus()

    await user.type(labelInput, '首轮验收')
    await user.click(within(dialog).getByRole('button', { name: '创建快照' }))

    expect(await screen.findByText('snapshot_created')).toBeVisible()
    expect(mockedCreateGraphSnapshot).toHaveBeenCalledWith(
      { rebuild: false, label: '首轮验收' },
      expect.any(AbortSignal),
    )
    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: '创建图谱快照' })).toBeNull()
    })
    expect(screen.queryByTestId('graph-canvas')).toBeNull()
  })

  it('opens a loaded snapshot in an inline three-pane workspace', async () => {
    const user = userEvent.setup()
    render(<GraphsPage />)

    await user.click(screen.getByRole('button', { name: '快照' }))
    const openButton = screen.getByRole('button', { name: '打开快照' })
    await user.click(openButton)

    const openDialog = screen.getByRole('dialog', { name: '打开图谱快照' })
    const idInput = within(openDialog).getByLabelText('快照 ID')
    expect(idInput).toHaveFocus()
    await user.type(idInput, snapshotExport.snapshot_id)
    await user.click(within(openDialog).getByRole('button', { name: '读取并打开' }))

    const workspace = await screen.findByRole('region', {
      name: '能力图谱工作区',
    })
    expect(within(workspace).getByTestId('graph-canvas')).toHaveTextContent(
      snapshotExport.snapshot_id,
    )
    expect(
      within(workspace).getByRole('heading', { name: '星云图谱' }),
    ).toHaveFocus()
    expect(within(workspace).getByRole('separator')).toBeVisible()
    expect(within(workspace).getByRole('button', { name: '探索' })).toBeVisible()
    expect(within(workspace).getByRole('button', { name: '打开快照' })).toBeVisible()
    expect(within(workspace).getByText('运行时事实边界')).toBeVisible()
    expect(within(workspace).getByRole('button', { name: '打开图谱' })).toBeVisible()
    expect(screen.queryByRole('dialog', { name: snapshotExport.snapshot_id })).toBeNull()
    expect(mockedGetGraphSnapshotExport).toHaveBeenCalledWith(
      snapshotExport.snapshot_id,
      expect.any(AbortSignal),
    )

    const openGraphButton = within(workspace).getByRole('button', { name: '打开图谱' })
    await user.click(openGraphButton)
    await user.click(within(workspace).getByRole('button', { name: '关闭图谱' }))
    await waitFor(() => {
      expect(screen.queryByTestId('graph-canvas')).toBeNull()
    })
    expect(openGraphButton).toHaveFocus()
    expect(screen.getByRole('button', { name: '打开快照' })).toBeVisible()
  })

  it('collapses and restores the canvas at the drag threshold and honors keyboard bounds', async () => {
    const user = userEvent.setup()
    render(<GraphsPage />)

    const workspace = screen.getByRole('region', { name: '能力图谱工作区' })
    vi.spyOn(workspace, 'getBoundingClientRect').mockReturnValue({
      x: 0,
      y: 0,
      top: 0,
      right: 1200,
      bottom: 800,
      left: 0,
      width: 1200,
      height: 800,
      toJSON: () => ({}),
    })

    await user.click(screen.getByRole('button', { name: '快照' }))
    await user.click(screen.getByRole('button', { name: '打开快照' }))
    const openDialog = screen.getByRole('dialog', { name: '打开图谱快照' })
    const idInput = within(openDialog).getByLabelText('快照 ID')
    await user.type(idInput, snapshotExport.snapshot_id)
    await user.click(within(openDialog).getByRole('button', { name: '读取并打开' }))

    const separator = await within(workspace).findByRole('separator')
    await waitFor(() => expect(separator).toHaveAttribute('aria-valuemax', '830'))

    fireEvent.pointerDown(separator, { clientX: 360 })
    fireEvent.pointerMove(window, { clientX: 1100 })
    await waitFor(() => {
      expect(screen.queryByTestId('graph-canvas')).toBeNull()
    })
    expect(screen.getByRole('button', { name: '显示图谱栏' })).toBeVisible()

    fireEvent.pointerMove(window, { clientX: 360 })
    await waitFor(() => {
      expect(screen.getByTestId('graph-canvas')).toBeVisible()
    })
    fireEvent.pointerUp(window)

    fireEvent.keyDown(separator, { key: 'Home' })
    await waitFor(() => expect(separator).toHaveAttribute('aria-valuenow', '320'))
    fireEvent.keyDown(separator, { key: 'End' })
    await waitFor(() => expect(screen.queryByTestId('graph-canvas')).toBeNull())
    expect(separator).toHaveAttribute('aria-valuenow', '1190')
  })

  it('supports independent panel and canvas shortcuts without unmounting the page panel', async () => {
    const user = userEvent.setup()
    render(<GraphsPage />)

    await user.click(screen.getByRole('button', { name: '快照' }))
    await user.click(screen.getByRole('button', { name: '打开快照' }))
    const openDialog = screen.getByRole('dialog', { name: '打开图谱快照' })
    const idInput = within(openDialog).getByLabelText('快照 ID')
    await user.type(idInput, snapshotExport.snapshot_id)
    await user.click(within(openDialog).getByRole('button', { name: '读取并打开' }))

    const workspace = await screen.findByRole('region', { name: '能力图谱工作区' })
    const panel = within(workspace).getByLabelText('能力图谱页面内容')
    expect(panel).toBeInTheDocument()

    window.dispatchEvent(new KeyboardEvent('keydown', {
      key: 'b',
      ctrlKey: true,
      altKey: true,
      bubbles: true,
    }))
    await waitFor(() => expect(workspace).toHaveClass('is-panel-hidden'))
    expect(panel).toBeInTheDocument()
    expect(screen.getByTestId('graph-canvas')).toBeVisible()

    window.dispatchEvent(new KeyboardEvent('keydown', {
      key: 'g',
      ctrlKey: true,
      altKey: true,
      bubbles: true,
    }))
    await waitFor(() => expect(screen.queryByTestId('graph-canvas')).toBeNull())
    expect(workspace).toHaveClass('is-panel-hidden')
    expect(screen.getByRole('button', { name: '显示图谱栏' })).toHaveAttribute(
      'aria-controls',
      'graphs-split-canvas',
    )

    window.dispatchEvent(new KeyboardEvent('keydown', {
      key: 'g',
      ctrlKey: true,
      altKey: true,
      bubbles: true,
    }))
    await waitFor(() => expect(screen.getByTestId('graph-canvas')).toBeVisible())

    window.dispatchEvent(new KeyboardEvent('keydown', {
      key: 'b',
      ctrlKey: true,
      altKey: true,
      bubbles: true,
    }))
    await waitFor(() => expect(workspace).not.toHaveClass('is-panel-hidden'))
  })

  it('hides snapshot creation when the current role cannot rebuild knowledge', async () => {
    const user = userEvent.setup()
    render(<GraphsPage canRebuild={false} />)

    await user.click(screen.getByRole('button', { name: '快照' }))
    expect(screen.queryByRole('button', { name: '创建快照' })).toBeNull()
    expect(screen.getByRole('button', { name: '打开快照' })).toBeVisible()
    expect(screen.getByText(/没有知识重建权限/)).toBeVisible()
  })
})
