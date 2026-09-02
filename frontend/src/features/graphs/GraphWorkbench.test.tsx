import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import type { WorkspaceRoute } from '../../components/navigation/workspaceLocation'
import { resourceClient } from '../../api/resource.ts'
import {
  createGraphSnapshot,
  deleteGraphSnapshot,
  getGraphFreshness,
  listGraphSnapshots,
} from './api'
import { getRecentSnapshotStorageKey } from './graphPreferences'
import { GraphWorkbench } from './GraphWorkbench'
import type {
  GraphFreshness,
  GraphSnapshotListPage,
  GraphSnapshotSummary,
} from './types'

const explorerMounts = { count: 0 }

vi.mock('./api', async (importOriginal) => {
  const original = await importOriginal<typeof import('./api')>()
  return {
    ...original,
    createGraphSnapshot: vi.fn(),
    deleteGraphSnapshot: vi.fn(),
    getGraphFreshness: vi.fn(),
    getGraphSnapshotExport: vi.fn(() => new Promise(() => {})),
    listGraphSnapshots: vi.fn(),
  }
})

const mockedCreate = vi.mocked(createGraphSnapshot), mockedList = vi.mocked(listGraphSnapshots)
const mockedDelete = vi.mocked(deleteGraphSnapshot), mockedFreshness = vi.mocked(getGraphFreshness)

function buildSnapshot(
  overrides: Partial<GraphSnapshotSummary> = {},
): GraphSnapshotSummary {
  return {
    snapshot_id: 'snap_remembered',
    label: '八月基线',
    status: 'ready',
    created_at: '2026-08-29T09:00:00Z',
    rebuild_started_at: null,
    rebuild_completed_at: null,
    rebuild_duration_ms: null,
    rebuild_performed: false,
    stats: {
      job_count: 12,
      skill_count: 340,
      field_count: 4,
      evidence_count: 980,
      source_count: 7,
      edge_count: 1_200,
    },
    created_by: 'user_1',
    ...overrides,
  }
}

function buildSnapshotPage(items: GraphSnapshotSummary[]): GraphSnapshotListPage {
  return { items, page: 1, page_size: 20, total: items.length, has_more: false }
}

const freshness: GraphFreshness = {
  as_of: '2026-08-29T12:00:00Z', overall: 'lagging',
  synced_count: 40, pending_count: 3, failed_count: 0, max_revision_lag: 2,
  oldest_pending_since: '2026-08-29T11:00:00Z', last_synced_at: '2026-08-29T11:58:00Z',
  failures: [], latest_snapshot: null,
}

vi.mock('../jobs/api', async (importOriginal) => {
  const original = await importOriginal<typeof import('../jobs/api')>()
  return { ...original, getJobs: vi.fn(() => new Promise(() => {})) }
})

/**
 * 用挂载计数替身盯住「钻取不重挂」。这正是旧实现的病灶：WorkbenchRoute 与
 * GraphsPage 各拼了一层 key，换一次领域就把整棵子树销毁重建。
 */
vi.mock('./GraphExplorer', async () => {
  const { useEffect, useRef, useState } = await import('react')

  return {
    GraphExplorer: ({
      graphField,
      graphJobId,
      viewMode,
      hops,
      onViewModeChange,
      onHopsChange,
    }: {
      graphField?: string
      graphJobId?: string
      viewMode?: 'graph' | 'table'
      hops?: number
      onViewModeChange?: (view: 'graph' | 'table') => void
      onHopsChange?: (hops: 1 | 2 | 3) => void
    }) => {
      const instanceRef = useRef<number | null>(null)
      // 挂载时才递增；重渲染不会走这里。
      if (instanceRef.current === null) {
        explorerMounts.count += 1
        instanceRef.current = explorerMounts.count
      }
      // 画布上的「本地状态」替身：选中的节点、视口这类东西活在这里。
      const [canvasState, setCanvasState] = useState('')
      useEffect(() => {
        setCanvasState('pinned-node')
      }, [])

      return (
        <div data-testid="graph-explorer">
          <span data-testid="explorer-instance">{instanceRef.current}</span>
          <span data-testid="explorer-slice">{graphJobId ?? graphField ?? ''}</span>
          <span data-testid="explorer-canvas-state">{canvasState}</span>
          <button type="button" aria-pressed={viewMode === 'table'} onClick={() => onViewModeChange?.('table')}>表格</button>
          <button type="button" aria-pressed={hops === 2} onClick={() => onHopsChange?.(2)}>2 跳</button>
        </div>
      )
    },
  }
})

/*
 * jsdom 没有实现 <dialog>.showModal / .close。CreateSnapshotDialog 用的是原生
 * dialog（焦点陷阱、Esc、惰性背景都交给平台），所以这里补一个够用的替身。
 */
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
    Object.defineProperty(HTMLDialogElement.prototype, 'close', closeDescriptor)
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
  }
})

function renderWorkbench(route: WorkspaceRoute, workspaceId = 'workspace-a') {
  const onNavigate = vi.fn()
  const view = render(
    <GraphWorkbench
      workspaceId={workspaceId}
      route={route}
      onNavigate={onNavigate}
    />,
  )

  function rerender(nextRoute: WorkspaceRoute) {
    view.rerender(
      <GraphWorkbench
        workspaceId={workspaceId}
        route={nextRoute}
        onNavigate={onNavigate}
      />,
    )
  }

  return { ...view, onNavigate, rerender }
}

function registerGraphWorkbenchLifecycle() {
  beforeEach(() => {
    explorerMounts.count = 0
    window.localStorage.clear()
    window.sessionStorage.clear()
    // 查询层是应用级单例，缓存会跨用例泄漏。
    resourceClient.clear()
    mockedList.mockResolvedValue(buildSnapshotPage([buildSnapshot()]))
    mockedDelete.mockResolvedValue(undefined)
    mockedFreshness.mockResolvedValue(freshness)
  })

  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
  })
}

describe('GraphWorkbench routing shell', () => {
  registerGraphWorkbenchLifecycle()

  it('keeps the stage mounted while drilling from one field to another', async () => {
    const view = renderWorkbench({
      section: 'graphs',
      snapshotId: 'snap_1',
      graphField: 'ai',
    })

    await waitFor(() => {
      expect(screen.getByTestId('explorer-canvas-state')).toHaveTextContent(
        'pinned-node',
      )
    })
    expect(screen.getByTestId('explorer-instance')).toHaveTextContent('1')

    view.rerender({
      section: 'graphs',
      snapshotId: 'snap_1',
      graphField: 'robotics',
    })

    // 换的是数据，不是外壳：实例号不变，画布上的本地状态原样留着。
    expect(screen.getByTestId('explorer-slice')).toHaveTextContent('robotics')
    expect(screen.getByTestId('explorer-instance')).toHaveTextContent('1')
    expect(screen.getByTestId('explorer-canvas-state')).toHaveTextContent(
      'pinned-node',
    )
    expect(explorerMounts.count).toBe(1)

    // 再钻一层到岗位，同样不重挂。
    view.rerender({
      section: 'graphs',
      snapshotId: 'snap_1',
      graphJobId: 'job_1',
    })
    expect(screen.getByTestId('explorer-slice')).toHaveTextContent('job_1')
    expect(explorerMounts.count).toBe(1)
  })

  it('walks the whole hierarchy in one breadcrumb and pushes history for each step', async () => {
    const user = userEvent.setup()
    const view = renderWorkbench({
      section: 'graphs',
      snapshotId: 'snap_1',
      graphSkillId: 'skill_1',
    })

    const breadcrumb = screen.getByRole('navigation', { name: '图谱层级路径' })
    const steps = within(breadcrumb).getAllByRole('button')
    expect(steps.map((step) => step.textContent)).toEqual([
      '快照目录',
      '快照 snap_1',
      '技能 skill_1',
    ])
    expect(steps.at(-1)).toHaveAttribute('aria-current', 'page')

    await user.click(steps[1])
    // 换切片是「我去了另一个地方」，必须压历史，后退键才退得回来。
    expect(view.onNavigate).toHaveBeenCalledWith(
      expect.objectContaining({ section: 'graphs', snapshotId: 'snap_1' }),
    )
    expect(view.onNavigate.mock.calls[0][1]).toBeUndefined()
  })

  it('says out loud when the slice is live data rather than a snapshot', () => {
    const view = renderWorkbench({
      section: 'graphs',
      graphLive: true,
      graphField: 'ai',
    })
    expect(screen.getByTestId('graph-workbench-source'))
      .toHaveTextContent('实时数据，非快照')

    view.rerender({ section: 'graphs', snapshotId: 'snap_1', graphField: 'ai' })
    expect(screen.getByTestId('graph-workbench-source'))
      .toHaveTextContent('快照数据 snap_1')
  })

  it('writes view state into the URL with replace instead of stacking history', async () => {
    const user = userEvent.setup()
    const view = renderWorkbench({
      section: 'graphs',
      snapshotId: 'snap_1',
      graphField: 'ai',
    })

    await user.click(screen.getByRole('button', { name: '表格' }))
    expect(view.onNavigate).toHaveBeenLastCalledWith(
      expect.objectContaining({
        snapshotId: 'snap_1',
        graphField: 'ai',
        graphQuery: { view: 'table' },
      }),
      { replace: true },
    )

    await user.click(screen.getByRole('button', { name: '2 跳' }))
    expect(view.onNavigate).toHaveBeenLastCalledWith(
      expect.objectContaining({ graphQuery: { hops: 2 } }),
      { replace: true },
    )
  })
})

describe('GraphWorkbench route persistence', () => {
  registerGraphWorkbenchLifecycle()

  it('drops the previous slice pivot and selection when the lens changes', async () => {
    const user = userEvent.setup()
    const view = renderWorkbench({
      section: 'graphs',
      snapshotId: 'snap_1',
      graphField: 'ai',
      graphQuery: { view: 'table', pivot: 'job_1', sel: 'skill_1' },
    })

    await user.click(
      within(screen.getByRole('navigation', { name: '图谱层级路径' }))
        .getByRole('button', { name: '快照 snap_1' }),
    )

    // view 是跨切片的偏好，跟着走；pivot/sel 是上一个切片里的业务 ID，
    // 留着只会让新切片「打开了但什么都没选中」且没有任何报错。
    expect(view.onNavigate).toHaveBeenLastCalledWith({
      section: 'graphs',
      snapshotId: 'snap_1',
      graphQuery: { view: 'table' },
    })
  })

  it('lifts a remembered snapshot into the URL so the link stays reproducible', async () => {
    window.localStorage.setItem(
      getRecentSnapshotStorageKey('workspace-a'),
      'snap_remembered',
    )

    const view = renderWorkbench({ section: 'graphs' })

    await waitFor(() => {
      expect(view.onNavigate).toHaveBeenCalledWith(
        { section: 'graphs', snapshotId: 'snap_remembered' },
        { replace: true },
      )
    })
  })

  it('stays in the snapshot directory when nothing was remembered', async () => {
    renderWorkbench({ section: 'graphs' }, 'workspace-empty')

    const breadcrumb = screen.getByRole('navigation', { name: '图谱层级路径' })
    expect(within(breadcrumb).getAllByRole('button')).toHaveLength(1)
    expect(screen.getByTestId('graph-workbench-source'))
      .toHaveTextContent('尚未选择快照')
  })

  it('目录层给的是快照目录本身，不是一句「暂无全景快照」', async () => {
    renderWorkbench({ section: 'graphs' }, 'workspace-empty')

    // 这一层以前落到 GraphsPage 的空态：既列不出已有快照，也没有删除与导出。
    expect(await screen.findByText('八月基线')).toBeInTheDocument()
    expect(screen.queryByText('暂无全景快照')).toBeNull()
    expect(screen.getByRole('link', { name: /打开快照/ }))
      .toHaveAttribute('href', '/app/graphs/s/snap_remembered')
  })

  it('目录里点「打开」走客户端路由，而不是让浏览器整页重载', async () => {
    const user = userEvent.setup()
    const view = renderWorkbench({ section: 'graphs' }, 'workspace-empty')

    await screen.findByText('八月基线')
    await user.click(screen.getByRole('link', { name: /打开快照/ }))

    expect(view.onNavigate).toHaveBeenLastCalledWith(
      { section: 'graphs', snapshotId: 'snap_remembered' },
    )
  })
})

describe('GraphWorkbench snapshot lifecycle', () => {
  registerGraphWorkbenchLifecycle()

  it('目录里的「新建快照」走的就是快照层那一套流程，建完落到新快照的地址', async () => {
    const user = userEvent.setup()
    mockedCreate.mockResolvedValue({
      snapshot_id: 'snap_new',
      created_at: '2026-08-30T00:00:00Z',
      rebuild_performed: false,
      job_count: 1,
      skill_count: 1,
      field_count: 1,
      evidence_count: 1,
      source_count: 1,
      edge_count: 1,
    })

    const view = renderWorkbench({ section: 'graphs' }, 'workspace-empty')

    await screen.findByText('八月基线')
    await user.click(screen.getByRole('button', { name: /新建快照/ }))

    const dialog = screen.getByRole('dialog', { name: '创建图谱快照' })
    await user.type(within(dialog).getByLabelText('快照标签'), '首轮验收')
    await user.click(within(dialog).getByRole('button', { name: '创建快照' }))

    await waitFor(() => {
      expect(mockedCreate).toHaveBeenCalledWith(
        { rebuild: false, label: '首轮验收' },
        expect.any(AbortSignal),
      )
    })
    expect(view.onNavigate).toHaveBeenLastCalledWith(
      { section: 'graphs', snapshotId: 'snap_new' },
    )
  })

  it('删掉的快照不会再被地址栏恢复，也不留在最近快照里', async () => {
    const user = userEvent.setup()
    window.localStorage.setItem(
      getRecentSnapshotStorageKey('workspace-recent'),
      'snap_remembered',
    )

    const view = renderWorkbench(
      { section: 'graphs', snapshotId: 'snap_remembered' },
      'workspace-recent',
    )

    expect(
      within(screen.getByRole('navigation', { name: '图谱层级路径' }))
        .getByRole('button', { name: '快照 snap_remembered' }),
    ).toBeInTheDocument()

    // 从快照层退回目录层，再删掉刚才看的那一份。
    view.rerender({ section: 'graphs' })
    await screen.findByText('八月基线')
    await user.click(screen.getByRole('button', { name: /^删除快照/ }))
    await user.click(screen.getByRole('button', { name: /确认删除快照/ }))

    await waitFor(() => {
      expect(mockedDelete).toHaveBeenCalledWith('snap_remembered')
    })
    // 旧键还留着的话，下一次冷启动会把用户直接送进一个 404 的快照层级。
    await waitFor(() => {
      expect(
        window.localStorage.getItem(
          getRecentSnapshotStorageKey('workspace-recent'),
        ),
      ).toBeNull()
    })
  })

  it('顶栏说出这张图落后事实源多少', async () => {
    renderWorkbench({ section: 'graphs', snapshotId: 'snap_1' })

    const badge = await screen.findByRole('region', { name: '图谱新鲜度' })
    expect(within(badge).getByText('最大版本落后')).toBeInTheDocument()
    expect(within(badge).getByText('2')).toBeInTheDocument()
  })
})
