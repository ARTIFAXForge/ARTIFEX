import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import {
  mockedGetFieldGraph,
  mockedGetGraphSnapshotExport,
  mockedGetJobGraph,
  recentSnapshotKey,
  renderGraphsPage,
} from '../../test/graphsPageTestSupport'

describe('GraphsPage 快照首帧与全景', () => {
  it('offers snapshot creation without exposing implementation details', () => {
    const view = renderGraphsPage({ workspaceId: 'workspace-empty' })
    expect(screen.getByText('暂无全景快照')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '创建快照' })).toBeInTheDocument()
    expect(mockedGetGraphSnapshotExport).not.toHaveBeenCalled()
    expect(mockedGetFieldGraph).not.toHaveBeenCalled()
    expect(mockedGetJobGraph).not.toHaveBeenCalled()
    expect(view.onOpenOverview).not.toHaveBeenCalled()
    expect(view.onOpenSnapshot).not.toHaveBeenCalled()
    expect(view.onOpenField).not.toHaveBeenCalled()
    expect(view.onOpenJob).not.toHaveBeenCalled()
  })

  it('paints a loading frame instead of a false empty state on a deep link', () => {
    renderGraphsPage({
      workspaceId: 'workspace-first-frame',
      snapshotId: 'snapshot_first_frame',
    })
    expect(screen.getAllByText('正在读取全景快照……').length).toBeGreaterThan(0)
    expect(screen.getByLabelText('全景读取状态')).toBeInTheDocument()
    expect(screen.queryByText('暂无全景快照')).toBeNull()
    expect(screen.queryByRole('button', { name: '创建快照' })).toBeNull()
  })

  it('loads an explicit snapshot into the overview, reports its source and opens the nebula with both view switches', async () => {
    const user = userEvent.setup()
    renderGraphsPage({
      workspaceId: 'workspace-snapshot',
      snapshotId: 'snapshot_fcdf8881c2a349f1',
    })
    await waitFor(() => {
      expect(mockedGetGraphSnapshotExport).toHaveBeenCalledWith(
        'snapshot_fcdf8881c2a349f1',
        expect.any(AbortSignal),
      )
    })
    const source = await screen.findByLabelText('全景数据来源')
    expect(source).not.toHaveTextContent('snapshot_fcdf8881')
    expect(source).toHaveTextContent('快照时间')
    expect(source).toHaveTextContent('9 节点')
    expect(source).toHaveTextContent('5 关系')
    expect(source).toHaveTextContent('1 个领域')
    expect(screen.getByLabelText('快照全景')).toHaveTextContent('构成概览')
    const canvas = await screen.findByTestId('graph-canvas')
    const nebula = within(canvas).getByRole('button', { name: '星云全景' })
    const progressive = within(canvas).getByRole('button', { name: '逐层展开' })
    const technology = within(canvas).getByRole('button', { name: '按技术栈' })
    const level = within(canvas).getByRole('button', { name: '按级别' })
    expect(nebula).toHaveAttribute('aria-pressed', 'true')
    expect(progressive).toHaveAttribute('aria-pressed', 'false')
    expect(technology).toHaveAttribute('aria-pressed', 'true')
    expect(level).toHaveAttribute('aria-pressed', 'false')
    await user.click(progressive)
    expect(progressive).toHaveAttribute('aria-pressed', 'true')
    expect(nebula).toHaveAttribute('aria-pressed', 'false')
    await user.click(level)
    expect(level).toHaveAttribute('aria-pressed', 'true')
    expect(technology).toHaveAttribute('aria-pressed', 'false')
  })
})

describe('GraphsPage 快照画布开合', () => {
  it('collapses the canvas from the button, breadcrumb or Escape and always keeps a way back', async () => {
    const user = userEvent.setup()
    renderGraphsPage({
      workspaceId: 'workspace-close-nebula',
      snapshotId: 'snapshot_close_nebula',
    })
    await screen.findByTestId('graph-canvas')
    const overview = screen.getByLabelText('快照全景')
    const viewer = screen.getByRole('region', { name: '星云图谱' })
    const breadcrumb = within(viewer).getByRole('navigation', { name: '图谱查看路径' })
    expect(within(breadcrumb).getByRole('button', { name: '能力图谱' })).toBeVisible()
    expect(within(viewer).queryByRole('button', { name: '关闭图谱' })).toBeNull()
    expect(within(viewer).getByRole('button', { name: '收起图谱栏' })).toBeVisible()
    expect(within(viewer).getByText('按 Esc 收起图谱栏。')).toBeVisible()
    async function reopenCanvas() {
      const entry = screen.getByRole('button', { name: '显示图谱栏' })
      expect(entry).toBeVisible()
      await user.click(entry)
      return screen.findByRole('region', { name: '星云图谱' })
    }
    await user.click(within(viewer).getByRole('button', { name: '收起图谱栏' }))
    await waitFor(() => {
      expect(screen.queryByRole('region', { name: '星云图谱' })).toBeNull()
      expect(overview).toHaveFocus()
    })
    const reopened = await reopenCanvas()
    await user.click(within(reopened).getByRole('button', { name: '能力图谱' }))
    await waitFor(() => {
      expect(screen.queryByRole('region', { name: '星云图谱' })).toBeNull()
    })
    await reopenCanvas()
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => {
      expect(screen.queryByRole('region', { name: '星云图谱' })).toBeNull()
    })
    expect(screen.getByRole('button', { name: '显示图谱栏' })).toBeVisible()
  })

  it('keeps a persistent re-entry after the canvas is hidden from the panel bar', async () => {
    const user = userEvent.setup()
    renderGraphsPage({
      workspaceId: 'workspace-canvas-toggle',
      snapshotId: 'snapshot_canvas_toggle',
    })
    await screen.findByTestId('graph-canvas')
    const viewer = screen.getByRole('region', { name: '星云图谱' })
    await user.click(within(viewer).getByRole('button', { name: '收起图谱栏' }))
    await waitFor(() => expect(screen.queryByTestId('graph-canvas')).toBeNull())
    const reopen = screen.getByRole('button', { name: '显示图谱栏' })
    expect(reopen).toBeVisible()
    expect(reopen).toHaveAttribute('aria-controls', 'graphs-split-canvas')
    await user.click(reopen)
    expect(await screen.findByTestId('graph-canvas')).toBeInTheDocument()
    expect(screen.getByRole('region', { name: '星云图谱' })).toBeInTheDocument()
  })

  it('lets a native dialog consume Escape before collapsing the canvas', async () => {
    const user = userEvent.setup()
    renderGraphsPage({
      workspaceId: 'workspace-dialog-escape',
      snapshotId: 'snapshot_dialog_escape',
    })
    await screen.findByTestId('graph-canvas')
    const viewer = screen.getByRole('region', { name: '星云图谱' })
    await user.click(screen.getAllByRole('button', { name: '岗位直达' })[0])
    const dialog = screen.getByRole('dialog', { name: '岗位直达' })
    const closeDialog = within(dialog).getByRole('button', { name: '关闭岗位直达' })
    closeDialog.focus()
    fireEvent.keyDown(closeDialog, { key: 'Escape' })
    expect(viewer).toBeInTheDocument()
    expect(dialog).toHaveAttribute('open')
    fireEvent(dialog, new Event('cancel', { cancelable: true }))
    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: '岗位直达' })).toBeNull()
    })
    expect(screen.getByRole('region', { name: '星云图谱' })).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => {
      expect(screen.queryByRole('region', { name: '星云图谱' })).toBeNull()
    })
    expect(screen.getByRole('button', { name: '显示图谱栏' })).toBeVisible()
  })
})

describe('GraphsPage 快照恢复', () => {
  it('restores the most recent successful snapshot per workspace and lets an explicit snapshot win', async () => {
    const first = renderGraphsPage({ workspaceId: 'workspace-a', snapshotId: 'snapshot_first' })
    await screen.findByLabelText('全景数据来源')
    expect(window.localStorage.getItem(recentSnapshotKey('workspace-a'))).toBe('snapshot_first')
    first.unmount()
    mockedGetGraphSnapshotExport.mockClear()
    const restored = renderGraphsPage({ workspaceId: 'workspace-a' })
    await waitFor(() => {
      expect(mockedGetGraphSnapshotExport).toHaveBeenCalledWith(
        'snapshot_first',
        expect.any(AbortSignal),
      )
    })
    expect(restored.onOpenSnapshot).not.toHaveBeenCalled()
    expect(restored.onOpenOverview).not.toHaveBeenCalled()
    restored.unmount()
    mockedGetGraphSnapshotExport.mockClear()
    renderGraphsPage({
      workspaceId: 'workspace-a',
      snapshotId: 'snapshot_explicit',
    })
    await waitFor(() => {
      expect(mockedGetGraphSnapshotExport).toHaveBeenCalledWith(
        'snapshot_explicit',
        expect.any(AbortSignal),
      )
    })
    expect(mockedGetGraphSnapshotExport).not.toHaveBeenCalledWith(
      'snapshot_first',
      expect.anything(),
    )
    expect(window.localStorage.getItem(recentSnapshotKey('workspace-a'))).toBe('snapshot_explicit')
    expect(window.localStorage.getItem(recentSnapshotKey('workspace-b'))).toBeNull()
  })
})
