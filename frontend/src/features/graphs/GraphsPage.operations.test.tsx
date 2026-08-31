import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { ApiRequestError } from '../../api/client'
import {
  emptyJobsPage,
  jobDirectResult,
  mockedCreateGraphSnapshot,
  mockedGetGraphSnapshotExport,
  mockedGetJobs,
  recentSnapshotKey,
  renderGraphsPage,
} from '../../test/graphsPageTestSupport'

describe('GraphsPage 快照创建与错误恢复', () => {
  it('routes a successful snapshot creation and supplies an AbortController signal', async () => {
    const user = userEvent.setup()
    const { onOpenSnapshot } = renderGraphsPage({ workspaceId: 'workspace-create' })
    await user.click(screen.getByRole('button', { name: '创建快照' }))
    const dialog = screen.getByRole('dialog', { name: '创建图谱快照' })
    await user.type(within(dialog).getByLabelText('快照标签'), '首轮验收')
    await user.click(within(dialog).getByRole('button', { name: '创建快照' }))
    await waitFor(() => {
      expect(mockedCreateGraphSnapshot).toHaveBeenCalledWith(
        { rebuild: false, label: '首轮验收' },
        expect.any(AbortSignal),
      )
      expect(onOpenSnapshot).toHaveBeenCalledWith('snapshot_created')
    })
    expect(window.localStorage.getItem(recentSnapshotKey('workspace-create')))
      .toBe('snapshot_created')
  })

  it('快照读不出来时给出 requestId 和一条回目录的出口，而不是一堵墙', async () => {
    mockedGetGraphSnapshotExport.mockRejectedValueOnce(
      new ApiRequestError(
        404,
        'SNAPSHOT_NOT_FOUND',
        '图谱快照不存在: snapshot_gone',
        [],
        null,
        'req_snap_404',
      ),
    )
    renderGraphsPage({ snapshotId: 'snapshot_gone' })
    expect(await screen.findByText('快照不存在或已被删除')).toBeInTheDocument()
    expect(screen.getByText('req_snap_404')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '回到快照目录' }))
      .toHaveAttribute('href', '/app/graphs')
    expect(screen.getByRole('button', { name: /岗位直达/ })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^重试/ })).toBeNull()
  })

  it('服务端抖动时的重试是真的再发一次请求，不是只把错误框擦掉', async () => {
    const user = userEvent.setup()
    mockedGetGraphSnapshotExport.mockRejectedValueOnce(
      new ApiRequestError(503, 'UPSTREAM', '图谱服务暂时不可用', [], null, 'req_503'),
    )
    renderGraphsPage({ snapshotId: 'snapshot_loaded' })
    expect(await screen.findByText('服务暂时不可用')).toBeInTheDocument()
    mockedGetGraphSnapshotExport.mockClear()
    await user.click(screen.getByRole('button', { name: /^重试/ }))
    await waitFor(() => {
      expect(mockedGetGraphSnapshotExport).toHaveBeenCalledWith(
        'snapshot_loaded',
        expect.any(AbortSignal),
      )
    })
    expect(await screen.findByLabelText('快照全景')).toBeInTheDocument()
  })

  it('被限流时禁用重试并倒计时，而不是让用户对着必然再失败一次的按钮猛点', async () => {
    mockedGetGraphSnapshotExport.mockRejectedValueOnce(
      new ApiRequestError(429, 'RATE_LIMITED', '请求过于频繁', [], 45, 'req_429'),
    )
    renderGraphsPage({ snapshotId: 'snapshot_limited' })
    expect(await screen.findByText('请求过于频繁')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /重试（45 秒后）/ })).toBeDisabled()
  })
})

describe('GraphsPage 岗位直达权限', () => {
  it('keeps name-based job direct search without exposing IDs', async () => {
    const user = userEvent.setup()
    renderGraphsPage({ workspaceId: 'workspace-job-direct' })
    await user.click(screen.getByRole('button', { name: '岗位直达' }))
    const dialog = screen.getByRole('dialog', { name: '岗位直达' })
    const searchQuery = within(dialog).getByLabelText('岗位名称')
    await user.type(searchQuery, '机审策略')
    await user.click(within(dialog).getByRole('button', { name: '搜索名称' }))
    await waitFor(() => {
      expect(mockedGetJobs).toHaveBeenCalledWith({
        page: 1,
        pageSize: 20,
        keyword: '机审策略',
        signal: expect.any(AbortSignal),
      })
    })
  })

  it('hides snapshot mutation for readers while keeping job direct routing', async () => {
    const user = userEvent.setup()
    mockedGetJobs.mockResolvedValue({
      ...emptyJobsPage,
      items: [jobDirectResult],
      total: 1,
    })
    const { onOpenJob } = renderGraphsPage({
      canRebuild: false,
      workspaceId: 'workspace-reader',
    })
    expect(screen.queryByRole('button', { name: /创建.*快照/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /(?:打开已有|切换)快照/ })).not.toBeInTheDocument()
    expect(screen.queryByText(/快照.*(?:ID|标识)/)).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '岗位直达' }))
    const dialog = screen.getByRole('dialog', { name: '岗位直达' })
    await user.type(within(dialog).getByLabelText('岗位名称'), '机审策略')
    await user.click(within(dialog).getByRole('button', { name: '搜索名称' }))
    await user.click(await within(dialog).findByRole('button', { name: /机审策略/ }))
    expect(onOpenJob).toHaveBeenCalledWith('job-direct-hit')
  })
})
