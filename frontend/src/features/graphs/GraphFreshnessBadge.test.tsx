import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiRequestError } from '../../api/client'
import { resourceClient } from '../../api/resource.ts'
import { getGraphFreshness } from './api'
import { GraphFreshnessBadge } from './GraphFreshnessBadge.tsx'
import type { GraphFreshness } from './types'

vi.mock('./api', async (importOriginal) => {
  const original = await importOriginal<typeof import('./api')>()
  return { ...original, getGraphFreshness: vi.fn() }
})

const mockedFreshness = vi.mocked(getGraphFreshness)
const now = new Date('2026-08-29T12:00:00Z')

function buildFreshness(
  overrides: Partial<GraphFreshness> = {},
): GraphFreshness {
  return {
    as_of: '2026-08-29T12:00:00Z',
    overall: 'fresh',
    synced_count: 40,
    pending_count: 0,
    failed_count: 0,
    max_revision_lag: 0,
    oldest_pending_since: null,
    last_synced_at: '2026-08-29T11:00:00Z',
    failures: [],
    latest_snapshot: null,
    ...overrides,
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  resourceClient.clear()
})

describe('GraphFreshnessBadge', () => {
  it('同步时说清「图和事实源同版本」，而不是只给一个绿点', async () => {
    mockedFreshness.mockResolvedValue(buildFreshness())

    render(<GraphFreshnessBadge now={now} />)

    expect(await screen.findByText('图与事实源同步')).toBeInTheDocument()
    expect(
      screen.getByText('图上的岗位与 PostgreSQL 中的记录同版本'),
    ).toBeInTheDocument()
    expect(screen.getByText('最大版本落后')).toBeInTheDocument()
    expect(screen.getByText('1 小时前')).toBeInTheDocument()
  })

  it('落后时给出落后多少个版本、最早从什么时候开始等', async () => {
    mockedFreshness.mockResolvedValue(
      buildFreshness({
        overall: 'lagging',
        pending_count: 3,
        max_revision_lag: 2,
        oldest_pending_since: '2026-08-29T10:00:00Z',
      }),
    )

    render(<GraphFreshnessBadge now={now} />)

    const pill = await screen.findByText('图落后于事实源')
    // degraded 在设计系统里是警告色；lagging 才是警告，两者不能共用一个类名。
    expect(pill).toHaveClass('rw-pill--warning')
    expect(
      screen.getByText('3 个岗位待同步，最多落后 2 个版本'),
    ).toBeInTheDocument()
    expect(screen.getByText('2 小时前')).toBeInTheDocument()
  })

  it('同步失败时可以展开失败岗位清单，并且只有展开才去取它', async () => {
    const user = userEvent.setup()
    mockedFreshness.mockImplementation(async (params = {}) => buildFreshness({
      overall: 'degraded',
      failed_count: 1,
      pending_count: 1,
      max_revision_lag: 4,
      failures: params.includeFailures
        ? [
          {
            resource_id: 'job_001',
            desired_revision_no: 7,
            synced_revision_no: 3,
            retry_count: 2,
            next_retry_at: '2026-08-29T12:30:00Z',
            updated_at: '2026-08-29T11:50:00Z',
            last_error: 'Neo4j 连接超时',
          },
        ]
        : [],
    }))

    render(<GraphFreshnessBadge now={now} />)

    const badge = await screen.findByText('同步出错')
    expect(badge).toHaveClass('rw-pill--danger')
    expect(mockedFreshness).toHaveBeenCalledTimes(1)
    expect(mockedFreshness).toHaveBeenCalledWith({}, expect.anything())

    const toggle = screen.getByRole('button', { name: /查看 1 个同步失败的岗位/ })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await user.click(toggle)

    expect(await screen.findByText('job_001')).toBeInTheDocument()
    expect(screen.getByText(/图上是第 3 版/)).toBeInTheDocument()
    expect(screen.getByText('Neo4j 连接超时')).toBeInTheDocument()
    await waitFor(() => {
      expect(mockedFreshness).toHaveBeenCalledWith(
        { includeFailures: true, failureLimit: 10 },
        expect.anything(),
      )
    })
  })

  it('详情请求失败时显示明确错误，而不是永久显示加载中', async () => {
    const user = userEvent.setup()
    mockedFreshness.mockImplementation(async (params = {}) => {
      if (params.includeFailures) {
        throw new ApiRequestError(403, 'FORBIDDEN', '无权读取失败岗位清单')
      }
      return buildFreshness({
        overall: 'degraded',
        failed_count: 1,
        pending_count: 1,
      })
    })

    render(<GraphFreshnessBadge now={now} />)
    await user.click(await screen.findByRole('button', { name: /查看 1 个同步失败的岗位/ }))

    expect(await screen.findByText('无权读取失败岗位清单')).toBeVisible()
    expect(screen.queryByText('正在读取失败岗位清单……')).not.toBeInTheDocument()
  })

  it('取数失败时给出可重试的错误，而不是无声消失', async () => {
    mockedFreshness.mockRejectedValue(
      new ApiRequestError(
        403,
        'FORBIDDEN',
        '当前角色没有 catalog.read 权限',
        [],
        null,
        'req_403',
      ),
    )

    render(<GraphFreshnessBadge now={now} />)

    expect(await screen.findByText('没有访问权限')).toBeInTheDocument()
    expect(
      screen.getByText('当前角色没有 catalog.read 权限'),
    ).toBeInTheDocument()
    expect(screen.getByText('req_403')).toBeInTheDocument()
  })

  it('enabled=false 时一个请求都不发', () => {
    mockedFreshness.mockResolvedValue(buildFreshness())

    render(<GraphFreshnessBadge enabled={false} now={now} />)

    expect(mockedFreshness).not.toHaveBeenCalled()
  })
})
