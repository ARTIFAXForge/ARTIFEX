import { render, screen, waitFor, within } from '@testing-library/react'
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

  it('opens a loaded snapshot in one large viewer and restores focus on close', async () => {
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

    const viewer = await screen.findByRole('dialog', {
      name: snapshotExport.snapshot_id,
    })
    expect(within(viewer).getByTestId('graph-canvas')).toHaveTextContent(
      snapshotExport.snapshot_id,
    )
    expect(screen.getByTestId('graph-canvas').closest('dialog')).toBe(viewer)
    expect(
      within(viewer).getByRole('heading', { name: snapshotExport.snapshot_id }),
    ).toHaveFocus()
    expect(mockedGetGraphSnapshotExport).toHaveBeenCalledWith(
      snapshotExport.snapshot_id,
      expect.any(AbortSignal),
    )

    await user.click(within(viewer).getByRole('button', { name: '关闭图谱视窗' }))
    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: snapshotExport.snapshot_id }))
        .toBeNull()
    })
    expect(openButton).toHaveFocus()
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
