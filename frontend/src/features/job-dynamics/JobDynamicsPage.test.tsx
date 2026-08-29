import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, test, vi } from 'vitest'
import { ApiRequestError } from '../../api/client.ts'
import type {
  DashboardDynamicsData,
  DashboardPostingTrendData,
  DashboardRoleGrowthBySourceData,
  DashboardRoleGrowthData,
  DashboardRoleGrowthItem,
  DashboardRoleGrowthSourceCell,
  DiscoveryRecord,
  DiscoveryRecordPage,
} from './api.ts'
import { JobDynamicsPage } from './JobDynamicsPage.tsx'

vi.mock('./api.ts', async () => {
  const actual = await vi.importActual<typeof import('./api.ts')>('./api.ts')
  return {
    ...actual,
    getPanoramaOverview: vi.fn(),
    getDashboardDynamics: vi.fn(),
    getDashboardRoleGrowth: vi.fn(),
    getDashboardRoleGrowthBySource: vi.fn(),
    getDashboardPostingTrend: vi.fn(),
    getAllDataSources: vi.fn(),
    getDiscoveryRecords: vi.fn(),
  }
})

import * as api from './api.ts'

const mocked = vi.mocked(api)

/* -------------------------------------------------------------- 夹具 ---- */

function overviewFixture() {
  return {
    as_of: '2026-08-29T05:00:00Z',
    total_jobs: 120,
    total_skills: 900,
    total_fields: 6,
    total_levels: 5,
    by_field: [{ field: 'artificial_intelligence', name: '人工智能', count: 40 }],
    by_level: [{ level: 'senior', count: 30 }],
    by_category: [],
    top_skills: [],
  } as unknown as api.PanoramaOverviewData
}

function bucket(
  start: string,
  overrides: Partial<DashboardDynamicsData['buckets'][number]> = {},
): DashboardDynamicsData['buckets'][number] {
  return {
    start,
    end: start,
    complete: true,
    run_count: 0,
    succeeded: 0,
    failed: 0,
    items_discovered: 0,
    new_candidates: 0,
    new_jobs_created: 0,
    failed_items: 0,
    first_discovered_count: 0,
    ...overrides,
  }
}

function dynamicsFixture(
  overrides: Partial<DashboardDynamicsData> = {},
): DashboardDynamicsData {
  return {
    as_of: '2026-08-29T05:00:00Z',
    scope: {
      from: '2026-07-30T00:00:00Z',
      to: '2026-08-29T00:00:00Z',
      bucket: 'day',
      timezone: 'Asia/Shanghai',
      source_id: null,
      include_maintenance: false,
      included_run_types: ['incremental', 'extended', 'full'],
    },
    source_snapshot: {
      registered_count: 3,
      crawl_enabled_count: 2,
      collection_ready_count: 1,
      collection_ready_definition_version: 'v1',
      latest_discovery_at: '2026-08-28T10:00:00Z',
    },
    runs: {
      total: 4,
      by_status: { succeeded: 3, failed: 1 },
      pages_fetched: 40,
      items_discovered: 500,
      known_items: 400,
      new_candidates: 100,
      new_jobs_created: 12,
      failed_items: 2,
      success_rate: { value: 0.75, numerator: 3, denominator: 4 },
    },
    records: {
      first_discovered_count: 100,
      linked_job_count: 12,
      status_counts: { ingested: 12 },
      link_rate: { value: 0.12, numerator: 12, denominator: 100 },
    },
    backlog: { total: 5, status_counts: { pending_review: 5 } },
    buckets: [
      bucket('2026-08-26T00:00:00Z', {
        run_count: 2,
        succeeded: 2,
        items_discovered: 300,
        first_discovered_count: 60,
        new_jobs_created: 7,
      }),
      bucket('2026-08-27T00:00:00Z'),
      bucket('2026-08-28T00:00:00Z', {
        complete: false,
        run_count: 2,
        succeeded: 1,
        failed: 1,
        items_discovered: 200,
        first_discovered_count: 40,
        new_jobs_created: 5,
      }),
    ],
    ...overrides,
  }
}

function growthItem(
  overrides: Partial<DashboardRoleGrowthItem> = {},
): DashboardRoleGrowthItem {
  return {
    job_id: 'job_1',
    job_name: '推荐算法工程师',
    field: 'artificial_intelligence',
    level: 'senior',
    baseline_count: 20,
    current_count: 35,
    baseline_share: 0.05,
    current_share: 0.0673,
    delta_pp: 0.0173,
    growth_rate: 0.346,
    trend: 'growing',
    change_p_value: 0.0004,
    change_significant: true,
    support_source_count: 4,
    support_company_count: 9,
    ...overrides,
  }
}

function growthFixture(
  overrides: Partial<DashboardRoleGrowthData> = {},
): DashboardRoleGrowthData {
  return {
    as_of: '2026-08-29T05:00:00Z',
    baseline_window: { from: '2026-06-30T00:00:00Z', to: '2026-07-30T00:00:00Z' },
    current_window: { from: '2026-07-30T00:00:00Z', to: '2026-08-29T00:00:00Z' },
    baseline_total: 400,
    current_total: 520,
    minimum_window_sample: 30,
    items: [growthItem()],
    page: 1,
    page_size: 10,
    total: 1,
    has_next: false,
    ...overrides,
  }
}

function record(overrides: Partial<DiscoveryRecord> = {}): DiscoveryRecord {
  return {
    candidate_id: 'cand_1',
    job_id: 'job_1',
    job_number: 'J-1',
    job_title: '推荐算法工程师',
    source_name: '示例招聘网',
    location: '上海',
    source_url: 'https://example.test/jobs/1',
    status: 'ingested',
    date_posted: '2026-08-27T00:00:00Z',
    first_discovered_at: '2026-08-28T02:00:00Z',
    updated_at: '2026-08-28T02:00:00Z',
    error_message: null,
    ...overrides,
  }
}

function recordsFixture(
  overrides: Partial<DiscoveryRecordPage> = {},
): DiscoveryRecordPage {
  return {
    items: [record()],
    page: 1,
    page_size: 20,
    total: 1,
    has_next: false,
    ...overrides,
  }
}

function sourceCell(
  overrides: Partial<DashboardRoleGrowthSourceCell> = {},
): DashboardRoleGrowthSourceCell {
  return {
    source_id: 'src_1',
    job_id: 'job_1',
    job_name: '推荐算法工程师',
    field: 'artificial_intelligence',
    level: 'senior',
    baseline_count: 20,
    current_count: 35,
    baseline_share: 0.05,
    current_share: 0.0673,
    delta_pp: 0.0173,
    growth_rate: 0.346,
    trend: 'growing',
    change_p_value: 0.0004,
    change_significant: true,
    ...overrides,
  }
}

function bySourceFixture(
  overrides: Partial<DashboardRoleGrowthBySourceData> = {},
): DashboardRoleGrowthBySourceData {
  return {
    as_of: '2026-08-29T05:00:00Z',
    baseline_window: { from: '2026-06-30T00:00:00Z', to: '2026-07-30T00:00:00Z' },
    current_window: { from: '2026-07-30T00:00:00Z', to: '2026-08-29T00:00:00Z' },
    dedupe_basis: 'per_source_posting',
    minimum_window_sample: 30,
    job_limit: 10,
    total_jobs: 1,
    truncated: false,
    sources: [
      {
        source_id: 'src_1',
        source_name: '示例招聘网',
        baseline_total: 400,
        current_total: 520,
        published_at_coverage: {
          value: 0.9,
          numerator: 468,
          denominator: 520,
        },
      },
      {
        source_id: 'src_2',
        source_name: '另一个招聘网',
        baseline_total: 90,
        current_total: 100,
        published_at_coverage: {
          value: 0.4,
          numerator: 40,
          denominator: 100,
        },
      },
    ],
    cells: [sourceCell()],
    ...overrides,
  }
}

function postingTrendFixture(
  overrides: Partial<DashboardPostingTrendData> = {},
): DashboardPostingTrendData {
  return {
    as_of: '2026-08-29T05:00:00Z',
    scope: {
      from: '2026-08-26T00:00:00Z',
      to: '2026-08-29T00:00:00Z',
      bucket: 'day',
      timezone: 'Asia/Shanghai',
      field: null,
      level: null,
      time_basis: 'published',
      dedupe_basis: 'per_source_posting',
    },
    sources: [
      { source_id: 'src_1', source_name: '示例招聘网', total: 81 },
    ],
    buckets: [
      {
        start: '2026-08-26T00:00:00Z',
        end: '2026-08-27T00:00:00Z',
        complete: true,
        total: 50,
        by_source: { src_1: 50 },
      },
      {
        start: '2026-08-27T00:00:00Z',
        end: '2026-08-28T00:00:00Z',
        complete: false,
        total: 31,
        by_source: { src_1: 31 },
      },
    ],
    published_at_coverage: { value: 0.675, numerator: 81, denominator: 120 },
    published_at_coverage_by_source: [],
    ...overrides,
  }
}

/**
 * 轨道表头的文本被 JSX 插值切成了多个文本节点，`getByText` 只能匹配到碎片。
 * 直接读 textContent 并归一化空白，断言才稳。
 */
function normalize(node: Element | null): string {
  return (node?.textContent ?? '').replace(/\s+/g, ' ').trim()
}

function trackSummaries(scope: HTMLElement): string[] {
  return [...scope.querySelectorAll('.viz__track-head small')].map(normalize)
}

function trackNames(scope: HTMLElement): string[] {
  return [...scope.querySelectorAll('.viz__track-name')].map(normalize)
}

function renderPage(
  props: Partial<Parameters<typeof JobDynamicsPage>[0]> = {},
) {
  return render(
    <JobDynamicsPage windowDays={30} onFiltersChange={() => {}} {...props} />,
  )
}

beforeEach(() => {
  mocked.getPanoramaOverview.mockResolvedValue(overviewFixture())
  mocked.getDashboardDynamics.mockResolvedValue(dynamicsFixture())
  mocked.getDashboardRoleGrowth.mockResolvedValue(growthFixture())
  mocked.getAllDataSources.mockResolvedValue([
    {
      source_id: 'src_1',
      name: '示例招聘网',
      source_type: 'job_board',
      base_url: null,
      license: null,
      trust_level: 'medium',
      description: null,
      status: 'active',
      last_discovery_at: '2026-08-28T10:00:00Z',
    },
  ] as unknown as api.DataSource[])
  mocked.getDiscoveryRecords.mockResolvedValue(recordsFixture())
  mocked.getDashboardRoleGrowthBySource.mockResolvedValue(bySourceFixture())
  mocked.getDashboardPostingTrend.mockResolvedValue(postingTrendFixture())
})

/* ---------------------------------------------------------------- 用例 --- */

describe('口径披露', () => {
  test('把 dynamics.scope 的七个字段全部摆出来', async () => {
    renderPage()

    const scope = await screen.findByRole('region', { name: '本页口径' })
    // from / to
    expect(within(scope).getByText(/2026/)).toBeInTheDocument()
    // bucket + timezone：时区来自服务端回执，不是前端常量
    expect(within(scope).getByText('day · Asia/Shanghai')).toBeInTheDocument()
    // source_id
    expect(within(scope).getByText('未限定（全部来源）')).toBeInTheDocument()
    // include_maintenance
    expect(within(scope).getByText('已排除')).toBeInTheDocument()
    // included_run_types
    expect(
      within(scope).getByText('incremental、extended、full'),
    ).toBeInTheDocument()
  })

  test('时区跟着服务端 scope 走', async () => {
    mocked.getDashboardDynamics.mockResolvedValue(
      dynamicsFixture({
        scope: { ...dynamicsFixture().scope, timezone: 'UTC' },
      }),
    )

    renderPage()

    const scope = await screen.findByRole('region', { name: '本页口径' })
    expect(within(scope).getByText('day · UTC')).toBeInTheDocument()
  })

  /*
   * 这一页同屏放着三条不同的时间轴，混起来读会得出相反的结论，所以顶部必须
   * 一次性说清哪块用哪条。第 4 期之前这里还写着「暂不支持多来源对比」，
   * 补上分组接口后那句话就成了假话——页面自己打自己的脸比没写更糟。
   */
  test('顶部一次说清三条时间轴，并把跨来源比较指向真的分组接口', async () => {
    renderPage()

    const scope = await screen.findByRole('region', { name: '本页口径' })
    // 「采集时间」在这段里出现多次（到达量、招聘帖、岗位增长各说一次），用 All。
    expect(within(scope).getAllByText(/采集时间/).length).toBeGreaterThan(0)
    expect(within(scope).getByText(/first_discovered_at/)).toBeInTheDocument()
    expect(
      within(scope).getByText(/coalesce\(published_at, collected_at\)/),
    ).toBeInTheDocument()
    // 顶部的来源筛选是单选；跨来源比较由服务端分组，不是前端循环取数。
    expect(within(scope).getByText(/单选/)).toBeInTheDocument()
    expect(within(scope).getByText(/各来源用自己的分母/)).toBeInTheDocument()
    expect(within(scope).queryByText(/暂不支持多来源对比/)).toBeNull()
  })

  /*
   * 这一块过去是个说明白的占位。第 4 期补上 /dashboard/role-growth-by-source
   * 之后它变成真表，但那句「口径和上表不同」必须留下：两个接口的去重方式不同，
   * 数字不能相加也不能互校，读者没有别的办法知道这件事。
   */
  test('按来源对比声明自己的去重口径与上表不同', async () => {
    renderPage()

    const panel = await screen.findByRole('region', { name: '按来源对比' })
    expect(await within(panel).findByText(/口径与上表不同/)).toBeInTheDocument()
    expect(within(panel).getByText('per_source_posting')).toBeInTheDocument()
    expect(within(panel).getByText(/不是全体来源的合计/)).toBeInTheDocument()
  })
})

describe('按来源对比', () => {
  test('每个来源的表头写出自己的分母与发布时间覆盖率', async () => {
    renderPage()

    const panel = await screen.findByRole('region', { name: '按来源对比' })
    const rich = await within(panel).findByRole('columnheader', {
      name: /示例招聘网/,
    })
    // 分母是该来源自己的帖数，覆盖率决定这一列的时间轴可不可信。
    expect(within(rich).getByText(/本期 520 帖/)).toBeInTheDocument()
    expect(within(rich).getByText(/90\.0%/)).toBeInTheDocument()

    const poor = within(panel).getByRole('columnheader', {
      name: /另一个招聘网/,
    })
    expect(within(poor).getByText(/40\.0%/)).toBeInTheDocument()
  })

  test('某来源没有该岗位时留「—」，不伪造一个 0', async () => {
    renderPage()

    const panel = await screen.findByRole('region', { name: '按来源对比' })
    const row = await within(panel).findByRole('row', {
      name: /推荐算法工程师/,
    })
    // src_1 有格子，src_2 没有：缺失是「不知道」，0 是「一条都没登」，不能混。
    expect(within(row).getByText('+1.73 pp')).toBeInTheDocument()
    expect(within(row).getByText('—')).toBeInTheDocument()
  })

  test('截断时说明总数与取了多少', async () => {
    mocked.getDashboardRoleGrowthBySource.mockResolvedValue(
      bySourceFixture({ total_jobs: 137, truncated: true, job_limit: 10 }),
    )

    renderPage()

    const panel = await screen.findByRole('region', { name: '按来源对比' })
    expect(
      await within(panel).findByText(/共 137 个岗位/),
    ).toBeInTheDocument()
  })
})

describe('招聘帖到达量', () => {
  test('默认按发布时间，并把覆盖率而不是免责声明摆出来', async () => {
    renderPage()

    const panel = await screen.findByRole('region', {
      name: '招聘帖到达量（按来源）',
    })
    expect(await within(panel).findByText('按站点发布时间')).toBeInTheDocument()
    expect(within(panel).getByText(/81 \/ 120/)).toBeInTheDocument()
    expect(within(panel).getByText(/67\.5%/)).toBeInTheDocument()
    expect(mocked.getDashboardPostingTrend).toHaveBeenLastCalledWith(
      expect.objectContaining({ timeBasis: 'published' }),
    )
  })

  test('切到采集时间后重取，并说明这条轴衡量的是我们何时抓到', async () => {
    const user = userEvent.setup()
    renderPage()

    const panel = await screen.findByRole('region', {
      name: '招聘帖到达量（按来源）',
    })
    await user.click(within(panel).getByRole('button', { name: '按采集时间' }))

    await waitFor(() => {
      expect(mocked.getDashboardPostingTrend).toHaveBeenLastCalledWith(
        expect.objectContaining({ timeBasis: 'collected' }),
      )
    })
    expect(
      within(panel).getByText('按我们的采集时间'),
    ).toBeInTheDocument()
  })

  test('未走完的桶在按来源的轨道里同样标出来', async () => {
    renderPage()

    const panel = await screen.findByRole('region', {
      name: '招聘帖到达量（按来源）',
    })
    expect(
      await within(panel).findByText(/末尾 1 个时间桶尚未走完/),
    ).toBeInTheDocument()
  })
})

describe('岗位到达量趋势', () => {
  test('三条轨道各自标出自己的峰值，不共用纵轴', async () => {
    renderPage()

    const panel = await screen.findByRole('region', { name: '岗位到达量趋势' })
    // 首次发现峰值 60、落地岗位峰值 7、运行次数峰值 2——量纲差两个数量级，
    // 共用刻度会把后两条压成贴着轴线的直线，双轴则是凭空造相关性。
    // 峰值同时就是各自纵轴顶端的刻度。
    expect(trackSummaries(panel)).toEqual([
      '合计 100 · 峰值 60（本轨道独立刻度）',
      '合计 12 · 峰值 7（本轨道独立刻度）',
      '合计 4 · 峰值 2（本轨道独立刻度）',
    ])
  })

  test('未走完的时间桶画成虚线空心点并写明有几个', async () => {
    renderPage()

    const panel = await screen.findByRole('region', { name: '岗位到达量趋势' })
    expect(
      within(panel).getByText(/末尾 1 个时间桶尚未走完/),
    ).toBeInTheDocument()
    // 三条轨道各有一个末桶空心点
    expect(
      panel.querySelectorAll('.viz__marker--provisional'),
    ).toHaveLength(3)
    // 末桶那一段线也是虚线，不能和已走完的桶画成同一种实线
    expect(
      panel.querySelectorAll('.viz__line--provisional').length,
    ).toBeGreaterThan(0)
  })

  /*
   * 值必须有一条不依赖颜色和悬停的通路：悬停在触屏和键盘上都不好用，
   * 屏幕阅读器更是完全读不到 SVG 里的路径。
   */
  test('提供不依赖悬停的表格视图', async () => {
    renderPage()

    const panel = await screen.findByRole('region', { name: '岗位到达量趋势' })
    const table = within(panel).getByRole('table', {
      name: '各轨道按时间桶的数值',
    })
    // 表头覆盖三条轨道 + 时间桶 + 完整标记
    expect(within(table).getByText('首次发现记录')).toBeInTheDocument()
    expect(within(table).getByText('落地为标准岗位')).toBeInTheDocument()
    expect(within(table).getByText('进行中')).toBeInTheDocument()
  })

  test('把运行次数标成运维口径，不冒充市场信号', async () => {
    renderPage()

    const panel = await screen.findByRole('region', { name: '岗位到达量趋势' })
    // 轨道名同时出现在表头、SVG title 和表格视图里，这里只认表头那三个。
    expect(trackNames(panel)).toEqual([
      '首次发现记录',
      '落地为标准岗位',
      '采集运行次数（运维口径）',
    ])
    expect(within(panel).getByText(/不是市场/)).toBeInTheDocument()
  })
})

describe('岗位增长排行', () => {
  test('七列按后端真实键名渲染', async () => {
    renderPage()

    const panel = await screen.findByRole('region', { name: '岗位增长排行' })
    const row = await within(panel).findByRole('row', {
      name: /推荐算法工程师/,
    })

    expect(within(row).getByText('推荐算法工程师')).toBeInTheDocument()
    expect(within(row).getByText(/artificial_intelligence/)).toBeInTheDocument()
    expect(within(row).getByText('上升')).toBeInTheDocument()
    expect(within(row).getByText('35 / 20')).toBeInTheDocument()
    expect(within(row).getByText('+34.6%')).toBeInTheDocument()
    expect(within(row).getByText('+1.73 pp')).toBeInTheDocument()
    expect(within(row).getByText('4 / 9')).toBeInTheDocument()
    expect(within(row).getByText('显著')).toBeInTheDocument()
    expect(within(row).getByText('p<0.001')).toBeInTheDocument()
    expect(within(row).queryByText('—')).toBeNull()
  })

  /* 红线：放开 page_size 的同时必须把 p 值与最小样本量摆出来。 */
  test('放开每页行数的同时声明未做多重比较校正', async () => {
    renderPage()

    const panel = await screen.findByRole('region', { name: '岗位增长排行' })
    expect(within(panel).getByText(/未做多重比较校正/)).toBeInTheDocument()
    expect(within(panel).getByText(/招聘份额/)).toBeInTheDocument()
    expect(within(panel).getByText(/最小样本 30/)).toBeInTheDocument()
  })

  test('趋势切面只筛当前页，并且说清楚这一点', async () => {
    const user = userEvent.setup()
    mocked.getDashboardRoleGrowth.mockResolvedValue(
      growthFixture({
        total: 137,
        items: [
          growthItem(),
          growthItem({
            job_id: 'job_2',
            job_name: '数据工程师',
            trend: 'declining',
            delta_pp: -0.01,
            growth_rate: -0.2,
            change_p_value: 0.02,
          }),
        ],
      }),
    )

    renderPage()

    const panel = await screen.findByRole('region', { name: '岗位增长排行' })
    await within(panel).findByRole('row', { name: /数据工程师/ })

    await user.click(within(panel).getByRole('button', { name: '下降' }))

    // 文案被 <strong> 拆成两段，断言落在强调的那一段上。
    expect(
      within(panel).getByText('当前这一页已加载的 2 行'),
    ).toBeInTheDocument()
    expect(within(panel).getByRole('row', { name: /数据工程师/ })).toBeTruthy()
    expect(
      within(panel).queryByRole('row', { name: /推荐算法工程师/ }),
    ).toBeNull()
  })

  test('跌幅最大跳到最后一页，因为服务端按份额降序排', async () => {
    const user = userEvent.setup()
    mocked.getDashboardRoleGrowth.mockResolvedValue(
      growthFixture({ total: 45, page_size: 10, has_next: true }),
    )

    renderPage()

    const panel = await screen.findByRole('region', { name: '岗位增长排行' })
    await user.click(within(panel).getByRole('button', { name: '跌幅最大' }))

    await waitFor(() => {
      expect(mocked.getDashboardRoleGrowth).toHaveBeenLastCalledWith(
        expect.objectContaining({ page: 5 }),
      )
    })
  })

  test('切换每页行数会按新分页重取', async () => {
    const user = userEvent.setup()
    renderPage()

    await screen.findByRole('region', { name: '岗位增长排行' })
    await user.selectOptions(screen.getByLabelText('每页'), '50')

    await waitFor(() => {
      expect(mocked.getDashboardRoleGrowth).toHaveBeenLastCalledWith(
        expect.objectContaining({ page: 1, pageSize: 50 }),
      )
    })
  })
})

describe('跨站岗位明细流', () => {
  test('按时间窗过滤，用服务端一直支持的 first_discovered 区间', async () => {
    renderPage()

    await screen.findByRole('region', { name: '跨站岗位明细流' })
    expect(mocked.getDiscoveryRecords).toHaveBeenLastCalledWith(
      expect.objectContaining({
        firstDiscoveredFrom: expect.any(String),
        firstDiscoveredTo: expect.any(String),
        page: 1,
        pageSize: 20,
      }),
    )
  })

  /* 红线：分页结果不得反推全量统计。 */
  test('声明自己是明细而不是统计口径', async () => {
    renderPage()

    const panel = await screen.findByRole('region', { name: '跨站岗位明细流' })
    expect(
      within(panel).getByText(/不要用它们去算「哪个站点占比最高」/),
    ).toBeInTheDocument()
  })

  test('站点没给发布时间时说明白，不拿采集时间冒充', async () => {
    mocked.getDiscoveryRecords.mockResolvedValue(
      recordsFixture({ items: [record({ date_posted: null })] }),
    )

    renderPage()

    const panel = await screen.findByRole('region', { name: '跨站岗位明细流' })
    expect(await within(panel).findByText('站点未提供')).toBeInTheDocument()
  })

  test('关键词提交后按新条件重取并回到第一页', async () => {
    const user = userEvent.setup()
    renderPage()

    await screen.findByRole('region', { name: '跨站岗位明细流' })
    await user.type(screen.getByLabelText('岗位关键词'), '算法')
    await user.click(screen.getByRole('button', { name: '筛选' }))

    await waitFor(() => {
      expect(mocked.getDiscoveryRecords).toHaveBeenLastCalledWith(
        expect.objectContaining({ keyword: '算法', page: 1 }),
      )
    })
  })
})

describe('筛选与跳转', () => {
  test('窗口切换交给宿主写进路由，页面自己不改地址栏', async () => {
    const user = userEvent.setup()
    const onFiltersChange = vi.fn()
    renderPage({ onFiltersChange })

    await user.click(screen.getByRole('button', { name: '7 天' }))

    expect(onFiltersChange).toHaveBeenCalledWith({
      windowDays: 7,
      sourceId: undefined,
    })
  })

  test('来源切换同样走路由，并把 source_id 传给 dynamics', async () => {
    const user = userEvent.setup()
    const onFiltersChange = vi.fn()
    renderPage({ onFiltersChange })

    await waitFor(() => {
      expect(screen.getByLabelText('来源')).toBeInTheDocument()
    })
    await user.selectOptions(screen.getByLabelText('来源'), 'src_1')

    expect(onFiltersChange).toHaveBeenCalledWith({
      windowDays: 30,
      sourceId: 'src_1',
    })
  })

  test('传入 sourceId 时 dynamics 与明细流都按单来源取数', async () => {
    renderPage({ sourceId: 'src_1' })

    await screen.findByRole('region', { name: '岗位到达量趋势' })
    expect(mocked.getDashboardDynamics).toHaveBeenLastCalledWith(
      expect.objectContaining({ sourceId: 'src_1' }),
    )
    expect(mocked.getDiscoveryRecords).toHaveBeenLastCalledWith(
      expect.objectContaining({ sourceId: 'src_1' }),
    )
  })

  test('岗位名把 job_id 交给宿主做深链', async () => {
    const user = userEvent.setup()
    const onOpenJob = vi.fn()
    renderPage({ onOpenJob })

    const panel = await screen.findByRole('region', { name: '岗位增长排行' })
    await user.click(
      within(panel).getByRole('button', { name: '推荐算法工程师' }),
    )

    expect(onOpenJob).toHaveBeenCalledWith('job_1')
  })
})

describe('面板隔离', () => {
  test('增长排行失败不影响趋势图和明细流', async () => {
    mocked.getDashboardRoleGrowth.mockRejectedValue(
      new ApiRequestError(503, 'UNAVAILABLE', '增长统计暂不可用'),
    )

    renderPage()

    const growth = await screen.findByRole('region', { name: '岗位增长排行' })
    expect(await within(growth).findByText('增长统计暂不可用')).toBeInTheDocument()

    const arrivals = screen.getByRole('region', { name: '岗位到达量趋势' })
    await waitFor(() => {
      expect(trackSummaries(arrivals)[0]).toContain('峰值 60')
    })
    const records = screen.getByRole('region', { name: '跨站岗位明细流' })
    expect(within(records).getByText('示例招聘网')).toBeInTheDocument()
  })

  test('来源列表失败时说明来源筛选不可用，其余按全部来源统计', async () => {
    mocked.getAllDataSources.mockRejectedValue(
      new ApiRequestError(403, 'FORBIDDEN', '没有数据源读取权限'),
    )

    renderPage()

    expect(
      await screen.findByText(/数据源列表读取失败/),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('region', { name: '岗位到达量趋势' }),
    ).toBeInTheDocument()
  })
})
