import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, test, vi } from 'vitest'
import { ApiRequestError } from '../../api/client.ts'
import type { DashboardDynamicsData } from '../dashboard-panorama/types.ts'
import { CollectionHealthSection } from './CollectionHealthSection.tsx'

vi.mock('../dashboard-panorama/api.ts', () => ({
  getDashboardDynamics: vi.fn(),
}))

import * as dashboardApi from '../dashboard-panorama/api.ts'

const mocked = vi.mocked(dashboardApi)

/*
 * 这些用例原本挂在工作区概览上，随「采集动态与去重漏斗」面板一起搬到这里。
 * 断言内容基本原样保留：搬家不该顺手改口径。
 */

function dynamicsFixture(): DashboardDynamicsData {
  return {
    as_of: '2026-08-25T05:00:00Z',
    scope: {
      from: '2026-07-26T00:00:00Z',
      to: '2026-08-25T00:00:00Z',
      bucket: 'day',
      timezone: 'Asia/Shanghai',
      source_id: null,
      include_maintenance: false,
      included_run_types: ['incremental'],
    },
    source_snapshot: {
      registered_count: 9,
      crawl_enabled_count: 8,
      collection_ready_count: 8,
      collection_ready_definition_version: 'dashboard-dynamics-v1',
      latest_discovery_at: '2026-08-25T05:20:15Z',
    },
    runs: {
      total: 29,
      by_status: { succeeded: 26, failed: 3 },
      pages_fetched: 112,
      items_discovered: 1104,
      known_items: 412,
      new_candidates: 692,
      new_jobs_created: 86,
      failed_items: 37,
      success_rate: { value: 0.896552, numerator: 26, denominator: 29 },
    },
    records: {
      first_discovered_count: 692,
      linked_job_count: 86,
      status_counts: { ingested: 86, pending_review: 324 },
      link_rate: { value: 0.124277, numerator: 86, denominator: 692 },
    },
    backlog: {
      total: 13327,
      status_counts: { pending_review: 10858, queued: 294 },
    },
    buckets: [],
  }
}

function renderSection(
  props: Partial<Parameters<typeof CollectionHealthSection>[0]> = {},
) {
  return render(
    <CollectionHealthSection
      windowDays={30}
      onWindowChange={() => {}}
      {...props}
    />,
  )
}

async function panel() {
  return screen.findByRole('region', { name: '采集运行状况' })
}

beforeEach(() => {
  mocked.getDashboardDynamics.mockResolvedValue(dynamicsFixture())
})

describe('采集漏斗与堆叠条', () => {
  test('漏斗每级的转化率按各自的上一级计算', async () => {
    renderSection()
    const region = await panel()

    // 已知 / 新候选相对「发现条目」1,104。
    expect(await within(region).findByText('1,104')).toBeInTheDocument()
    expect(within(region).getByText('412')).toBeInTheDocument()
    expect(within(region).getByText('占发现条目 37.3%')).toBeInTheDocument()
    expect(within(region).getByText('占发现条目 62.7%')).toBeInTheDocument()
    // 新建岗位相对「新候选」692，而不是相对发现条目。
    expect(within(region).getByText('占新候选 12.4%')).toBeInTheDocument()
    expect(within(region).getByText('占发现条目 3.4%')).toBeInTheDocument()
  })

  test('没有抓到条目时漏斗显示空状态而不是一排 0%', async () => {
    const empty = dynamicsFixture()
    empty.runs = {
      ...empty.runs,
      total: 0,
      by_status: {},
      pages_fetched: 0,
      items_discovered: 0,
      known_items: 0,
      new_candidates: 0,
      new_jobs_created: 0,
      failed_items: 0,
      success_rate: { value: null, numerator: 0, denominator: 0 },
    }
    mocked.getDashboardDynamics.mockResolvedValue(empty)

    renderSection()
    const region = await panel()

    expect(
      await within(region).findByText('该窗口内没有抓取到任何条目。'),
    ).toBeInTheDocument()
    expect(within(region).getByText('该窗口内没有采集运行。')).toBeInTheDocument()
    expect(within(region).queryByText(/占发现条目/)).toBeNull()
    expect(within(region).getByText('窗口内没有采集运行')).toBeInTheDocument()
  })

  test('堆叠条图例写出真实计数与占比，不只靠颜色', async () => {
    renderSection()
    const region = await panel()

    // 运行状态：26 成功 / 3 失败。
    const runStatus = await within(region).findByRole('region', {
      name: '采集运行状态',
    })
    expect(within(runStatus).getByText('成功')).toBeInTheDocument()
    expect(within(runStatus).getByText('26')).toBeInTheDocument()
    expect(within(runStatus).getByText('89.7%')).toBeInTheDocument()
    expect(within(runStatus).getByText('失败')).toBeInTheDocument()
    expect(within(runStatus).getByText('10.3%')).toBeInTheDocument()
    // 计数为 0 的状态不占图例。
    expect(within(runStatus).queryByText('已取消')).toBeNull()

    // 候选去向：ingested 86 / pending_review 324，共 410。
    const pipeline = within(region).getByRole('region', {
      name: '首次发现记录的去向',
    })
    expect(within(pipeline).getByText('已入库')).toBeInTheDocument()
    expect(within(pipeline).getByText('21.0%')).toBeInTheDocument()
    expect(within(pipeline).getByText('待审核')).toBeInTheDocument()
    expect(within(pipeline).getByText('79.0%')).toBeInTheDocument()
  })

  test('数据源覆盖按登记总数拆段并夹掉负值', async () => {
    const drifted = dynamicsFixture()
    // 口径漂移：就绪数大于已启用数，不能画出负宽度的分段。
    drifted.source_snapshot = {
      ...drifted.source_snapshot,
      registered_count: 9,
      crawl_enabled_count: 8,
      collection_ready_count: 12,
    }
    mocked.getDashboardDynamics.mockResolvedValue(drifted)

    renderSection()
    const region = await panel()

    expect(await within(region).findByText('可采集')).toBeInTheDocument()
    // 8 - 12 与 9 - 8 分别夹到 0 和 1，只剩「可采集」与「未启用爬取」两段。
    expect(within(region).queryByText('已启用未就绪')).toBeNull()
    expect(within(region).getByText('未启用爬取')).toBeInTheDocument()
  })
})

describe('运维口径的披露', () => {
  /* 红线：快照与时间窗指标不混排。 */
  test('把积压与来源覆盖标成截至当前的快照', async () => {
    renderSection()
    const region = await panel()

    expect(
      await within(region).findByText(/候选记录积压 · 共 13,327 条/),
    ).toBeInTheDocument()
    expect(within(region).getByText(/截至当前/)).toBeInTheDocument()
  })

  test('写明分桶时区与维护类运行是否计入', async () => {
    renderSection()
    const region = await panel()

    expect(
      await within(region).findByText(/Asia\/Shanghai（服务端）/),
    ).toBeInTheDocument()
    expect(within(region).getByText(/已排除维护类运行/)).toBeInTheDocument()
    expect(within(region).getByText(/全部来源/)).toBeInTheDocument()
  })

  test('限定单一来源时说明白，不让读者以为是全局口径', async () => {
    renderSection({ sourceId: 'src_1' })
    const region = await panel()

    expect(
      await within(region).findByText(/已限定单一来源/),
    ).toBeInTheDocument()
    expect(mocked.getDashboardDynamics).toHaveBeenLastCalledWith(
      expect.objectContaining({ sourceId: 'src_1' }),
    )
  })
})

describe('时间窗与失败处理', () => {
  test('切换窗口交给宿主写进路由，自己不改天数', async () => {
    const user = userEvent.setup()
    const onWindowChange = vi.fn()
    renderSection({ onWindowChange })

    await panel()
    const firstCall = mocked.getDashboardDynamics.mock.calls[0][0]

    await user.click(screen.getByRole('button', { name: '7 天' }))

    // 天数是受控的：组件只上报，等宿主把新的 windowDays 通过路由传回来。
    expect(onWindowChange).toHaveBeenCalledWith(7)
    expect(
      new Date(firstCall.window.to).getTime() -
        new Date(firstCall.window.from).getTime(),
    ).toBe(30 * 24 * 60 * 60 * 1000)
  })

  test('宿主回传新天数后按新的半开区间重取', async () => {
    const { rerender } = renderSection()
    await panel()
    expect(mocked.getDashboardDynamics).toHaveBeenCalledTimes(1)

    rerender(
      <CollectionHealthSection windowDays={7} onWindowChange={() => {}} />,
    )

    await waitFor(() => {
      expect(mocked.getDashboardDynamics).toHaveBeenCalledTimes(2)
    })
    const secondCall = mocked.getDashboardDynamics.mock.calls[1][0]
    expect(
      new Date(secondCall.window.to).getTime() -
        new Date(secondCall.window.from).getTime(),
    ).toBe(7 * 24 * 60 * 60 * 1000)
  })

  test('读取失败时给出重试而不是空白', async () => {
    mocked.getDashboardDynamics.mockRejectedValue(
      new ApiRequestError(500, 'INTERNAL_ERROR', '服务器内部错误，请稍后重试'),
    )

    renderSection()
    const region = await panel()

    expect(
      await within(region).findByText('服务器内部错误，请稍后重试'),
    ).toBeInTheDocument()
    expect(within(region).getByRole('button', { name: '重试' })).toBeTruthy()
  })
})
