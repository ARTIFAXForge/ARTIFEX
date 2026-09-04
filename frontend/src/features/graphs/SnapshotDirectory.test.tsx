import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiRequestError } from '../../api/client'
import { resourceClient } from '../../api/resource.ts'
import {
  deleteGraphSnapshot,
  getGraphSnapshotExport,
  listGraphSnapshots,
} from './api'
import { SnapshotDirectory } from './SnapshotDirectory.tsx'
import type { GraphSnapshotListPage, GraphSnapshotSummary } from './types'

vi.mock('./api', async (importOriginal) => {
  const original = await importOriginal<typeof import('./api')>()
  return {
    ...original,
    deleteGraphSnapshot: vi.fn(),
    getGraphSnapshotExport: vi.fn(),
    listGraphSnapshots: vi.fn(),
  }
})

const mockedList = vi.mocked(listGraphSnapshots)
const mockedDelete = vi.mocked(deleteGraphSnapshot)
const mockedExport = vi.mocked(getGraphSnapshotExport)

const now = new Date('2026-08-29T12:00:00Z')

function buildSnapshot(
  overrides: Partial<GraphSnapshotSummary> = {},
): GraphSnapshotSummary {
  return {
    snapshot_id: 'snapshot_001',
    label: null,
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

function buildPage(
  items: GraphSnapshotSummary[],
  overrides: Partial<GraphSnapshotListPage> = {},
): GraphSnapshotListPage {
  return {
    items,
    page: 1,
    page_size: 20,
    total: items.length,
    has_more: false,
    ...overrides,
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  // 查询层是应用级单例，缓存会跨用例泄漏；每个用例都要一份干净的缓存。
  resourceClient.clear()
  mockedList.mockResolvedValue(buildPage([buildSnapshot()]))
  mockedDelete.mockResolvedValue(undefined)
})

describe('SnapshotDirectory 目录', () => {
  it('给未命名快照一个名字，并把 ID、相对时间与六个计数都摆出来', async () => {
    render(<SnapshotDirectory now={now} />)

    expect(await screen.findByText('未命名快照')).toBeInTheDocument()
    expect(screen.getByText('snapshot_001')).toBeInTheDocument()
    expect(screen.getByText('3 小时前')).toBeInTheDocument()
    expect(screen.getByText('1 份快照')).toBeInTheDocument()

    const row = screen.getByText('未命名快照').closest('article')
    expect(row).not.toBeNull()
    const counts = within(row as HTMLElement)
    for (const label of ['岗位', '技能', '领域', '证据', '来源', '关系']) {
      expect(counts.getByText(label)).toBeInTheDocument()
    }
    expect(counts.getByText('1,200')).toBeInTheDocument()
  })

  it('缺 edge_count 的旧快照显示破折号而不是 0', async () => {
    mockedList.mockResolvedValue(
      buildPage([
        buildSnapshot({
          stats: {
            job_count: 1,
            skill_count: 0,
            field_count: 0,
            evidence_count: 0,
            source_count: 0,
            edge_count: null,
          },
        }),
      ]),
    )

    render(<SnapshotDirectory now={now} />)

    const row = (await screen.findByText('未命名快照')).closest('article')
    expect(within(row as HTMLElement).getByText('—')).toBeInTheDocument()
  })

  it('空态说明快照是什么；没有权限时改说需要哪些角色', async () => {
    mockedList.mockResolvedValue(buildPage([]))

    const { unmount } = render(<SnapshotDirectory now={now} />)

    const heading = await screen.findByText('尚无图谱快照')
    const empty = within(heading.closest('.rw-empty') as HTMLElement)

    // 空态必须自己说清「没有什么 / 为什么 / 下一步」，不能指望命令条那句说明。
    expect(
      empty.getByText(/快照是某一时刻已发布岗位图谱的冻结副本/),
    ).toBeInTheDocument()
    expect(empty.getByText(/所有者 \/ 管理员 \/ 数据管理员/)).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: '新建快照' }),
    ).not.toBeInTheDocument()

    unmount()
    resourceClient.clear()
    render(<SnapshotDirectory canRebuild now={now} onCreateSnapshot={() => {}} />)

    await screen.findByText('尚无图谱快照')
    // 主操作只保留页头一个，避免空状态与页头重复争抢注意力。
    expect(screen.getAllByRole('button', { name: '新建快照' })).toHaveLength(1)
  })

  it('按标签筛选时带上 label_contains，并回到第一页', async () => {
    const user = userEvent.setup()
    render(<SnapshotDirectory now={now} />)

    await screen.findByText('未命名快照')
    await user.type(screen.getByLabelText('标签关键词'), '  发布前  ')
    await user.click(screen.getByRole('button', { name: '筛选' }))

    await waitFor(() => {
      expect(mockedList).toHaveBeenLastCalledWith(
        { page: 1, pageSize: 20, labelContains: '发布前' },
        expect.anything(),
      )
    })
  })
})

describe('SnapshotDirectory 行内动作', () => {
  it('没有 knowledge.rebuild 时根本不给删除入口', async () => {
    render(<SnapshotDirectory now={now} />)

    await screen.findByText('未命名快照')
    expect(
      screen.queryByRole('button', { name: /删除快照/ }),
    ).not.toBeInTheDocument()
  })

  it('删除必须二次确认，取消后不发请求', async () => {
    const user = userEvent.setup()
    render(<SnapshotDirectory canRebuild now={now} />)

    await screen.findByText('未命名快照')
    await user.click(screen.getByRole('button', { name: /^删除快照/ }))

    expect(screen.getByText('删除后不可恢复')).toBeInTheDocument()
    expect(mockedDelete).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: '取消' }))
    expect(mockedDelete).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: /^删除快照/ }))
    await user.click(screen.getByRole('button', { name: /确认删除快照/ }))

    await waitFor(() => {
      expect(mockedDelete).toHaveBeenCalledWith('snapshot_001')
    })
  })

  it('删除一个已经不在的快照时给出口和 requestId，而不是一堵墙', async () => {
    const user = userEvent.setup()
    mockedDelete.mockRejectedValue(
      new ApiRequestError(
        404,
        'SNAPSHOT_NOT_FOUND',
        '图谱快照不存在: snapshot_001',
        [],
        null,
        'req_404',
      ),
    )

    render(<SnapshotDirectory canRebuild now={now} />)

    await screen.findByText('未命名快照')
    await user.click(screen.getByRole('button', { name: /^删除快照/ }))
    await user.click(screen.getByRole('button', { name: /确认删除快照/ }))

    expect(await screen.findByText('快照不存在或已被删除')).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /刷新快照目录/ }),
    ).toBeEnabled()
    expect(screen.getByText('req_404')).toBeInTheDocument()
  })

  it('被限流时禁用重试并倒计时，而不是让用户盲目狂点', async () => {
    mockedList.mockRejectedValue(
      new ApiRequestError(429, 'RATE_LIMITED', '请求过于频繁', [], 30, 'req_429'),
    )

    render(<SnapshotDirectory now={now} />)

    expect(await screen.findByText('请求过于频繁')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /重试（30 秒后）/ })).toBeDisabled()
    expect(screen.getByText('req_429')).toBeInTheDocument()
  })
})

describe('SnapshotDirectory 导出与导航', () => {
  it('下载走快照导出端点', async () => {
    const user = userEvent.setup()
    mockedExport.mockResolvedValue({
      snapshot_id: 'snapshot_001',
      label: null,
      created_at: '2026-08-29T09:00:00Z',
      part: 'all',
      included: [],
      omitted: ['evidence_text', 'source_url', 'job_definition'],
      redacted_fields: [],
      nodes: [],
      edges: [],
      stats: {
        job_count: 0,
        skill_count: 0,
        field_count: 0,
        evidence_count: 0,
        source_count: 0,
        edge_count: 0,
      },
      page: {
        returned_node_count: 0,
        returned_edge_count: 0,
        total_node_count: 0,
        total_edge_count: 0,
        next_cursor: null,
        has_more: false,
      },
    })

    render(<SnapshotDirectory now={now} />)

    await screen.findByText('未命名快照')
    await user.click(screen.getByRole('button', { name: /下载快照/ }))

    await waitFor(() => {
      expect(mockedExport).toHaveBeenCalledWith('snapshot_001')
    })
  })

  it('构建中的快照不给打开、下载和删除', async () => {
    mockedList.mockResolvedValue(
      buildPage([buildSnapshot({ status: 'building', label: '重建中' })]),
    )

    render(<SnapshotDirectory canRebuild now={now} />)

    await screen.findByText('重建中')
    expect(screen.getByText('构建中')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '打开' })).toBeDisabled()
    expect(screen.getByRole('button', { name: /下载快照/ })).toBeDisabled()
    expect(screen.getByRole('button', { name: /^删除快照/ })).toBeDisabled()
  })

  it('「打开」是真链接，左键交给宿主的客户端路由而不是整页重载', async () => {
    const user = userEvent.setup()
    const onOpenSnapshot = vi.fn()
    render(<SnapshotDirectory onOpenSnapshot={onOpenSnapshot} now={now} />)

    await screen.findByText('未命名快照')
    const open = screen.getByRole('link', { name: /打开快照/ })
    // href 必须留着：中键、右键复制、Cmd/Ctrl 点开新标签都要照常。
    expect(open).toHaveAttribute('href', '/app/graphs/s/snapshot_001')

    await user.click(open)
    expect(onOpenSnapshot).toHaveBeenCalledWith('snapshot_001')
  })

  it('标注本机最近查看过的那一份', async () => {
    render(
      <SnapshotDirectory recentSnapshotIds={['snapshot_001']} now={now} />,
    )

    await screen.findByText('未命名快照')
    expect(screen.getByText('最近查看')).toBeInTheDocument()
  })

  it('删除成功后把被删的 ID 交给宿主，并重新拉一次目录', async () => {
    const user = userEvent.setup()
    const onSnapshotDeleted = vi.fn()
    render(
      <SnapshotDirectory
        canRebuild
        onSnapshotDeleted={onSnapshotDeleted}
        now={now}
      />,
    )

    await screen.findByText('未命名快照')
    await user.click(screen.getByRole('button', { name: /^删除快照/ }))
    await user.click(screen.getByRole('button', { name: /确认删除快照/ }))

    await waitFor(() => {
      expect(onSnapshotDeleted).toHaveBeenCalledWith('snapshot_001')
    })
    // 列表要重新拉：留着已删的那一行，用户点「打开」只会撞一个 404。
    await waitFor(() => {
      expect(mockedList.mock.calls.length).toBeGreaterThan(1)
    })
  })

  it('deleting the only row on the last page returns to the new last page', async () => {
    const user = userEvent.setup()
    let deleted = false
    mockedDelete.mockImplementation(async () => { deleted = true })
    mockedList.mockImplementation(async (params = {}) => {
      if (params.page === 2) {
        return buildPage(
          deleted ? [] : [buildSnapshot({ snapshot_id: 'snapshot_tail', label: '尾页快照' })],
          { page: 2, total: deleted ? 20 : 21, has_more: false },
        )
      }
      return buildPage(
        [buildSnapshot({ snapshot_id: 'snapshot_first', label: '首页快照' })],
        { page: 1, total: deleted ? 20 : 21, has_more: !deleted },
      )
    })

    render(<SnapshotDirectory canRebuild now={now} />)
    await screen.findByText('首页快照')
    await user.click(screen.getByRole('button', { name: '下一页' }))
    await screen.findByText('尾页快照')
    await user.click(screen.getByRole('button', { name: /^删除快照/ }))
    await user.click(screen.getByRole('button', { name: /确认删除快照/ }))

    await waitFor(() => {
      expect(screen.getByRole('navigation', { name: '快照目录分页' }))
        .toHaveTextContent('1')
    })
    expect(screen.queryByText('尚无图谱快照')).toBeNull()
    expect(screen.getByText('首页快照')).toBeInTheDocument()
  })
})
