import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, test, vi } from 'vitest'
import { ApiRequestError } from '../../api/client.ts'
import type { EcosystemTrendSnapshot } from '../jobs/api.ts'
import type {
  PanoramaJobListData,
  PanoramaOverviewData,
} from '../workspace-overview/api.ts'
import { DashboardPanoramaPage } from './DashboardPanoramaPage.tsx'
import type {
  DashboardCleaningMetric,
  DashboardCleaningValidationData,
  DashboardDynamicsData,
  DashboardQualitySummaryData,
  DashboardRoleGrowthData,
  DashboardRoleGrowthItem,
} from './types.ts'

vi.mock('./api.ts', () => ({
  getPanoramaOverview: vi.fn(),
  getPanoramaJobs: vi.fn(),
  getDashboardGraph: vi.fn(),
  getDashboardDynamics: vi.fn(),
  getDashboardQualitySummary: vi.fn(),
  getDashboardAttentionItems: vi.fn(),
  getDashboardEvaluationSummary: vi.fn(),
  getDashboardRoleGrowth: vi.fn(),
  getDashboardCleaningValidation: vi.fn(),
  getLatestGenerationTrends: vi.fn(),
}))

import * as api from './api.ts'

const mocked = vi.mocked(api)

function overviewFixture(): PanoramaOverviewData {
  return {
    total_jobs: 136,
    total_skills: 1189,
    total_fields: 19,
    total_levels: 5,
    by_field: [
      { field: 'artificial_intelligence', name: '人工智能', job_count: 35 },
      { field: 'software_development', name: '软件开发', job_count: 23 },
      { field: 'content_operations', name: '内容与用户运营', job_count: 18 },
      { field: 'sales', name: '销售与商务拓展', job_count: 12 },
      { field: 'marketing', name: '市场与品牌', job_count: 9 },
    ],
    by_level: [{ level: 'senior', job_count: 48 }],
    by_category: [
      { category: 'data_ai', name: '数据与人工智能', job_count: 91 },
    ],
    top_skills: [
      {
        skill_id: 'skill_internal_1',
        name: 'Python',
        category: 'software_development',
        demand_jobs: 40,
        avg_weight: 0.7888,
      },
      {
        skill_id: 'skill_internal_2',
        name: 'SQL',
        category: 'data',
        demand_jobs: 24,
        avg_weight: 0.64,
      },
    ],
  }
}

function jobsFixture(): PanoramaJobListData {
  return {
    items: [
      {
        job_id: 'job_internal_1',
        name: '数据平台工程师',
        field: 'software_development',
        field_name: '软件开发',
        level: 'intermediate',
        skill_count: 18,
        top_skills: [
          {
            skill_id: 'skill_internal_1',
            name: 'Python',
            weight: 0.95,
            required: true,
          },
        ],
      },
    ],
    page: 1,
    page_size: 6,
    total: 136,
    has_next: true,
  }
}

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
      total: 11152,
      status_counts: { pending_review: 10858, queued: 294 },
    },
    buckets: [
      {
        start: '2026-08-23T16:00:00Z',
        end: '2026-08-24T16:00:00Z',
        complete: true,
        run_count: 2,
        succeeded: 2,
        failed: 0,
        items_discovered: 70,
        new_candidates: 10,
        new_jobs_created: 7,
        failed_items: 0,
        first_discovered_count: 10,
      },
      {
        start: '2026-08-24T16:00:00Z',
        end: '2026-08-25T00:00:00Z',
        complete: false,
        run_count: 1,
        succeeded: 0,
        failed: 1,
        items_discovered: 12,
        new_candidates: 5,
        new_jobs_created: 0,
        failed_items: 1,
        first_discovered_count: 5,
      },
    ],
  }
}

function hourlyDynamicsFixture(): DashboardDynamicsData {
  const base = dynamicsFixture()
  return {
    ...base,
    scope: {
      ...base.scope,
      from: '2026-08-24T16:00:00Z',
      to: '2026-08-25T00:00:00Z',
      bucket: 'hour',
    },
    buckets: Array.from({ length: 8 }, (_, index) => {
      const start = new Date(Date.UTC(2026, 7, 24, 16 + index))
      const idle = index === 5
      const failed = index === 6
      return {
        start: start.toISOString(),
        end: new Date(start.getTime() + 60 * 60 * 1000).toISOString(),
        complete: index < 7,
        run_count: idle ? 0 : 1,
        succeeded: idle || failed ? 0 : 1,
        failed: failed ? 1 : 0,
        items_discovered: idle || failed ? 0 : 8 + index,
        new_candidates: idle || failed ? 0 : 4,
        new_jobs_created: idle || failed ? 0 : 1,
        failed_items: failed ? 1 : 0,
        first_discovered_count: idle || failed ? 0 : 4,
      }
    }),
  }
}

function qualityFixture(): DashboardQualitySummaryData {
  return {
    as_of: '2026-08-25T05:00:00Z',
    rubric_version: 'jd_comprehensive_rubric_v3.0',
    score_policy_version: 'jd-overall-policy-v2',
    population_definition: 'current_published_panorama_job_versions',
    population: {
      current_job_versions: 136,
      missing_evaluation: 2,
      scored: 66,
      partial: 1,
      not_assessed: 0,
      expired: 67,
    },
    evaluation_coverage: { value: 0.985294, numerator: 134, denominator: 136 },
    overall_score: { mean: 77.8636, sum: 5139, denominator: 66 },
    dimensions: [
      {
        key: 'data_record',
        mean: 88.9104,
        sum: 5957,
        denominator: 67,
        population_denominator: 136,
        finding_count: 133,
        by_severity: { info: 67, minor: 66 },
      },
      {
        key: 'temporal',
        mean: 31.2,
        sum: 2090,
        denominator: 67,
        population_denominator: 136,
        finding_count: 3,
        by_severity: { minor: 3 },
      },
      {
        key: 'content_quality',
        mean: 80.0896,
        sum: 5366,
        denominator: 67,
        population_denominator: 136,
        finding_count: 130,
        by_severity: { minor: 93, major: 37 },
      },
    ],
  }
}

function growthFixture(
  overrides: Partial<DashboardRoleGrowthData> = {},
): DashboardRoleGrowthData {
  return {
    as_of: '2026-08-25T05:00:00Z',
    baseline_window: {
      from: '2026-06-26T00:00:00Z',
      to: '2026-07-26T00:00:00Z',
    },
    current_window: {
      from: '2026-07-26T00:00:00Z',
      to: '2026-08-25T00:00:00Z',
    },
    baseline_total: 0,
    current_total: 0,
    minimum_window_sample: 30,
    items: [],
    page: 1,
    page_size: 6,
    total: 0,
    has_next: false,
    ...overrides,
  }
}

/**
 * 一条增长项。必填字段一个都不能省：这个类型是被
 * `contracts/api/examples/dashboard-role-growth.json` 钉住的运行时形状，
 * 用 Partial 拼夹具会让「读了服务端根本不发的键」这类 bug 重新变得测不出来。
 */
function growthItem(
  overrides: Partial<DashboardRoleGrowthItem> &
    Pick<DashboardRoleGrowthItem, 'job_id' | 'job_name' | 'field'>,
): DashboardRoleGrowthItem {
  return {
    level: 'intermediate',
    baseline_count: 0,
    current_count: 0,
    baseline_share: 0,
    current_share: 0,
    delta_pp: 0,
    growth_rate: 0,
    trend: 'stable',
    change_p_value: null,
    change_significant: false,
    support_source_count: 1,
    support_company_count: 1,
    ...overrides,
  }
}

function cleaningMetric(
  overrides: Partial<DashboardCleaningMetric> = {},
): DashboardCleaningMetric {
  return {
    status: 'available',
    value: 0.96,
    numerator: 96,
    denominator: 100,
    definition_version: 'internal-definition-v1',
    source_run_id: 'run_internal',
    ...overrides,
  }
}

function cleaningFixture(): DashboardCleaningValidationData {
  return {
    as_of: '2026-08-25T05:00:00Z',
    window: {
      from: '2026-07-26T00:00:00Z',
      to: '2026-08-25T00:00:00Z',
    },
    source_id: 'source_internal',
    raw_record_count: 100,
    cleaning_coverage: cleaningMetric(),
    schema_evidence_valid_rate: cleaningMetric({
      value: 0.93,
      numerator: 93,
    }),
    duplicate_record_rate: cleaningMetric({
      value: 0.05,
      numerator: 5,
    }),
    duplicate_segment_rate: cleaningMetric({
      value: 0.02,
      numerator: 2,
    }),
    cross_source_coverage: cleaningMetric({
      value: 0.76,
      numerator: 76,
    }),
    cross_source_field_agreement: cleaningMetric({
      value: 0.82,
      numerator: 82,
    }),
    repeat_extraction_consistency: cleaningMetric({
      value: 0.88,
      numerator: 88,
    }),
  }
}

/**
 * 一条技术热点。字段形状被 `/ecosystem-trends/latest` 的响应钉住，必填键
 * 不能省，否则面板读到 undefined 会静默退化，测试测不出来。
 */
function trendTopic(
  overrides: Partial<EcosystemTrendSnapshot['topics'][number]> &
    Pick<EcosystemTrendSnapshot['topics'][number], 'topic_id' | 'topic_name'>,
): EcosystemTrendSnapshot['topics'][number] {
  return {
    capability_id: 'cap_internal',
    capability_name: '通用工程能力',
    lifecycle_state: 'rising',
    weekly_score: 0.5,
    monthly_score: 0.4,
    quarterly_score: 0.3,
    momentum: 0.2,
    confidence: 0.8,
    independent_event_count: 4,
    source_count: 3,
    source_role_count: 2,
    practice_source_count: 2,
    entity_count: 5,
    evidence_ids: [],
    event_ids: [],
    source_types: [],
    source_roles: [],
    entities: [],
    first_seen_at: '2026-08-01T00:00:00Z',
    last_seen_at: '2026-08-25T00:00:00Z',
    reason_codes: [],
    robust_cross_source: true,
    canonical_name: '',
    description: '',
    topic_type: 'technology',
    parent_topic_id: null,
    aliases: [],
    ecosystems: [],
    categories: [],
    concepts: [],
    use_cases: [],
    discovery_method: 'seed',
    created_by: 'seed',
    score_breakdown: null,
    job_relevance: null,
    ...overrides,
  }
}

function trendsFixture(
  overrides: Partial<EcosystemTrendSnapshot> = {},
): EcosystemTrendSnapshot {
  return {
    scan_run_id: 'scan_internal',
    status: 'succeeded',
    previous_scan_run_id: null,
    taxonomy_version: 'taxonomy_internal',
    source_policy_version: 'policy_internal',
    requested_sources: [],
    source_results: [],
    evidence_count: 120,
    matched_evidence_count: 96,
    novel_evidence_count: 6,
    ambiguous_evidence_count: 4,
    noise_evidence_count: 14,
    discovered_topic_count: 1,
    topic_count: 2,
    fetch_request_count: 10,
    web_request_count: 8,
    cache_hit_count: 2,
    llm_request_count: 5,
    llm_tokens: 12000,
    topic_modeling_error: null,
    duration_ms: 45000,
    stage_timings_ms: {},
    started_at: '2026-08-25T04:00:00Z',
    finished_at: '2026-08-25T04:45:00Z',
    topics: [
      trendTopic({
        topic_id: 'topic_internal_1',
        topic_name: 'Agentic Workflows',
        lifecycle_state: 'rising',
        weekly_score: 0.86,
        monthly_score: 0.71,
        quarterly_score: 0.52,
        source_count: 5,
      }),
      trendTopic({
        topic_id: 'topic_internal_2',
        topic_name: 'Vector Databases',
        lifecycle_state: 'stable',
        weekly_score: 0.61,
        monthly_score: 0.64,
        quarterly_score: 0.58,
        source_count: 3,
      }),
    ],
    ...overrides,
  }
}

function renderPage(
  props: Partial<Parameters<typeof DashboardPanoramaPage>[0]> = {},
) {
  return render(
    <DashboardPanoramaPage
      role="owner"
      canRunAgent
      onNavigate={() => {}}
      {...props}
    />,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  mocked.getPanoramaOverview.mockResolvedValue(overviewFixture())
  mocked.getPanoramaJobs.mockResolvedValue(jobsFixture())
  mocked.getDashboardDynamics.mockImplementation((options) =>
    Promise.resolve(
      options.bucket === 'hour'
        ? hourlyDynamicsFixture()
        : dynamicsFixture(),
    ),
  )
  mocked.getDashboardQualitySummary.mockResolvedValue(qualityFixture())
  mocked.getDashboardRoleGrowth.mockResolvedValue(growthFixture())
  mocked.getDashboardCleaningValidation.mockResolvedValue(cleaningFixture())
  mocked.getLatestGenerationTrends.mockResolvedValue(trendsFixture())
})

describe('Dashboard 信息架构', () => {
  test('渲染四个用户任务区域，并停止读取图谱与待关注接口', async () => {
    renderPage()

    expect(await screen.findByText('工作区概览')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '运行概况' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '数据流动' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '数据质量' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '岗位洞察' })).toBeInTheDocument()

    await screen.findByText('89.66%')
    expect(mocked.getDashboardGraph).not.toHaveBeenCalled()
    expect(mocked.getDashboardAttentionItems).not.toHaveBeenCalled()
    expect(mocked.getDashboardEvaluationSummary).not.toHaveBeenCalled()
    expect(screen.queryByText(/图谱/)).toBeNull()
    expect(screen.queryByText(/待关注事项/)).toBeNull()
    expect(screen.queryByText(/核心评测/)).toBeNull()
    expect(screen.queryByText(/岗位解析|简历抽取|人岗匹配/)).toBeNull()
  })

  test('页面不展示内部编号、版本或接口实现文案', async () => {
    renderPage()
    await screen.findByText('数据平台工程师')

    for (const internalText of [
      'job_internal_1',
      'skill_internal_1',
      'source_internal',
      'run_internal',
      'model_internal',
      'internal-definition-v1',
      'jd_comprehensive_rubric_v3.0',
      'GET /',
    ]) {
      expect(screen.queryByText(internalText)).toBeNull()
    }
  })
})

describe('运行概况', () => {
  test('可用度展示真实成功比例、四小时状态与运行计数', async () => {
    renderPage()

    const panel = await screen.findByRole('region', {
      name: '采集服务可用度',
    })
    expect(await within(panel).findByText('89.66%')).toBeInTheDocument()
    expect(within(panel).getByText('成功运行 26 / 29')).toBeInTheDocument()
    expect(within(panel).getByText('数据源可用度')).toBeInTheDocument()
    expect(within(panel).getByText('89%')).toBeInTheDocument()
    expect(panel.querySelectorAll('.insight-board__availability-strip .is-success')).toHaveLength(1)
    expect(panel.querySelectorAll('.insight-board__availability-strip .is-incomplete')).toHaveLength(1)
    expect(within(panel).getByText('成功')).toBeInTheDocument()
    expect(within(panel).getByText('失败')).toBeInTheDocument()
  })

  test('四小时可用度移除翻页按钮并保留键盘逐段查看', async () => {
    const user = userEvent.setup()
    renderPage()

    const chart = await screen.findByRole('group', {
      name: /四小时运行情况/,
    })
    expect(within(chart).getByText('每格 4 小时')).toBeInTheDocument()
    expect(within(chart).queryByRole('button', { name: '查看更早时段' }))
      .toBeNull()
    expect(within(chart).queryByRole('button', { name: '查看更晚时段' }))
      .toBeNull()
    expect(
      chart.querySelectorAll('.insight-board__availability-strip > li'),
    ).toHaveLength(2)
    const detail = chart.querySelector('output')
    expect(detail).not.toBeNull()
    expect(within(detail as HTMLOutputElement).getByText(
      '08/25 04:00 – 08/25 08:00',
    ))
      .toBeInTheDocument()
    expect(within(detail as HTMLOutputElement).getByText(
      '2 次成功，1 次失败，当前时段数据仍在更新',
    ))
      .toBeInTheDocument()

    chart.focus()
    await user.keyboard('{ArrowLeft}')

    expect(within(detail as HTMLOutputElement).getByText(
      '08/25 00:00 – 08/25 04:00',
    ))
      .toBeInTheDocument()
    expect(within(detail as HTMLOutputElement).getByText('4 次成功，0 次失败'))
      .toBeInTheDocument()
  })

  test('鼠标仅在两侧百分之二十触发非线性自动滑动', async () => {
    const frames: FrameRequestCallback[] = []
    const requestFrame = vi
      .spyOn(window, 'requestAnimationFrame')
      .mockImplementation((callback) => {
        frames.push(callback)
        return frames.length
      })
    const cancelFrame = vi
      .spyOn(window, 'cancelAnimationFrame')
      .mockImplementation(() => {})

    try {
      renderPage()
      const chart = await screen.findByRole('group', {
        name: /四小时运行情况/,
      })
      const strip = chart.querySelector(
        '.insight-board__availability-strip',
      ) as HTMLOListElement
      vi.spyOn(strip, 'getBoundingClientRect').mockReturnValue({
        x: 0,
        y: 0,
        left: 0,
        top: 0,
        right: 100,
        bottom: 56,
        width: 100,
        height: 56,
        toJSON: () => ({}),
      })

      strip.scrollLeft = 200
      fireEvent.pointerMove(strip, {
        clientX: 10,
        pointerId: 1,
        pointerType: 'mouse',
      })
      expect(strip).toHaveClass('is-edge-scrolling-left')
      frames.shift()?.(0)
      frames.shift()?.(16)
      const slowerDistance = 200 - strip.scrollLeft

      fireEvent.pointerMove(strip, {
        clientX: 50,
        pointerId: 1,
        pointerType: 'mouse',
      })
      expect(strip).not.toHaveClass('is-edge-scrolling-left')
      expect(strip).not.toHaveClass('is-edge-scrolling-right')
      frames.length = 0

      strip.scrollLeft = 200
      fireEvent.pointerMove(strip, {
        clientX: 2,
        pointerId: 1,
        pointerType: 'mouse',
      })
      frames.shift()?.(0)
      frames.shift()?.(16)
      expect(200 - strip.scrollLeft).toBeGreaterThan(slowerDistance)

      fireEvent.pointerMove(strip, {
        clientX: 90,
        pointerId: 1,
        pointerType: 'mouse',
      })
      expect(strip).toHaveClass('is-edge-scrolling-right')
      fireEvent.pointerLeave(strip, { pointerId: 1, pointerType: 'mouse' })
      expect(strip).not.toHaveClass('is-edge-scrolling-right')
    } finally {
      requestFrame.mockRestore()
      cancelFrame.mockRestore()
    }
  })

  test('数据源环形图显示就绪度并对异常计数做安全收敛', async () => {
    const drifted = dynamicsFixture()
    drifted.source_snapshot = {
      ...drifted.source_snapshot,
      registered_count: 9,
      crawl_enabled_count: 8,
      collection_ready_count: 12,
    }
    mocked.getDashboardDynamics.mockResolvedValue(drifted)

    renderPage()

    const availability = await screen.findByRole('region', {
      name: '采集服务可用度',
    })
    expect(await within(availability).findByText('100%')).toBeInTheDocument()
    expect(within(availability).getByText(/就绪 9 \/ 9/)).toBeInTheDocument()

    const sources = screen.getByRole('region', { name: '数据源状态' })
    expect(within(sources).getByText('已就绪')).toBeInTheDocument()
    expect(within(sources).queryByText('已启用未就绪')).toBeNull()
    expect(within(sources).getByText('抓取页数')).toBeInTheDocument()
    expect(within(sources).getByText('发现条目')).toBeInTheDocument()
    expect(within(sources).getByText('新增岗位')).toBeInTheDocument()
  })
})

describe('图表与指标', () => {
  test('采集趋势使用面积折线并保留可访问的数据表', async () => {
    renderPage()

    const panel = await screen.findByRole('region', { name: '采集趋势' })
    await within(panel).findByText('发现条目')
    expect(panel.querySelector('.insight-board__trend-area')).not.toBeNull()
    expect(panel.querySelectorAll('.insight-board__trend-line')).toHaveLength(2)
    expect(within(panel).getByText('查看每日明细')).toBeInTheDocument()
  })

  test('采集趋势支持键盘查看每日数据', async () => {
    const user = userEvent.setup()
    renderPage()

    const chart = await screen.findByRole('group', {
      name: /每日发现条目趋势/,
    })
    expect(within(chart).getByText('发现 12 条')).toBeInTheDocument()

    chart.focus()
    await user.keyboard('{ArrowLeft}')

    expect(within(chart).getByText('发现 70 条')).toBeInTheDocument()
    expect(within(chart).getByText('新增岗位 7 个')).toBeInTheDocument()
  })

  test('转化率按真实上一级计算', async () => {
    renderPage()

    const panel = await screen.findByRole('region', { name: '转化路径' })
    expect(await within(panel).findByText('占发现条目 37.3%')).toBeInTheDocument()
    expect(within(panel).getByText('占发现条目 62.7%')).toBeInTheDocument()
    expect(within(panel).getByText('占新候选 12.4%')).toBeInTheDocument()
    expect(within(panel).getByText('待处理 11,152')).toBeInTheDocument()
  })

  test('数据处理质量只展示四项用户指标', async () => {
    renderPage()

    const panel = await screen.findByRole('region', { name: '数据处理质量' })
    expect(await within(panel).findByText('清洗覆盖')).toBeInTheDocument()
    expect(within(panel).getByText('抽取成功')).toBeInTheDocument()
    expect(within(panel).getByText('重复记录')).toBeInTheDocument()
    expect(within(panel).getByText('重复片段')).toBeInTheDocument()
    expect(within(panel).getByText('96%')).toBeInTheDocument()
    expect(within(panel).queryByText('跨源覆盖率')).toBeNull()
    expect(within(panel).queryByText('跨源字段一致率')).toBeNull()
    expect(within(panel).queryByText('重复抽取一致率')).toBeNull()
    expect(within(panel).queryByText('internal-definition-v1')).toBeNull()
    expect(within(panel).queryByText('越高越好')).toBeNull()
    expect(within(panel).queryByText('越低越好')).toBeNull()
  })

  test('交叉验证面板透出后端已算出的三个指标', async () => {
    renderPage()

    const panel = await screen.findByRole('region', { name: '交叉验证' })
    expect(await within(panel).findByText('多源覆盖')).toBeInTheDocument()
    expect(within(panel).getByText('多源领域一致')).toBeInTheDocument()
    expect(within(panel).getByText('重复抽取一致')).toBeInTheDocument()
    expect(within(panel).getByText('76.0%')).toBeInTheDocument()
    expect(within(panel).getByText('82.0%')).toBeInTheDocument()
    expect(within(panel).getByText('88.0%')).toBeInTheDocument()
    expect(within(panel).queryByText('internal-definition-v1')).toBeNull()
  })

  test('没有可用样本时交叉验证说暂无而不是渲染 0%', async () => {
    mocked.getDashboardCleaningValidation.mockResolvedValue({
      ...cleaningFixture(),
      cross_source_coverage: cleaningMetric({
        status: 'unavailable',
        value: null,
        numerator: 0,
        denominator: 0,
      }),
    })
    renderPage()

    const panel = await screen.findByRole('region', { name: '交叉验证' })
    expect(await within(panel).findByText('多源覆盖')).toBeInTheDocument()
    expect(within(panel).getByText(/暂无可用样本/)).toBeInTheDocument()
    expect(within(panel).queryByText('0.0%')).toBeNull()
  })

  test('岗位质量用点线图突出最低维度', async () => {
    renderPage()

    const summary = screen.getByRole('region', { name: '关键概览' })
    expect(await within(summary).findByText('岗位质量')).toBeInTheDocument()
    const averageLabel = within(summary).getByText('平均')
    expect(averageLabel.nextElementSibling).toHaveTextContent('77.9')
    expect(within(summary).getByText('77.9')).toBeInTheDocument()
    expect(within(summary).queryByText(/已评估/)).toBeNull()

    const panel = await screen.findByRole('region', { name: '岗位质量' })
    expect(within(panel).queryByText(/平均/)).toBeNull()
    expect(await within(panel).findByText('时效性')).toBeInTheDocument()
    expect(within(panel).getByText('31.2')).toBeInTheDocument()
    expect(within(panel).queryByText(/已评估|覆盖率/)).toBeNull()
    const lowTrack = panel.querySelector('.insight-board__rank-track.is-low')
    expect(lowTrack).not.toBeNull()
    expect(lowTrack?.closest('li')?.textContent).toContain('31.2')
  })
})

describe('筛选、刷新与入口', () => {
  test('筛选变化取消旧的岗位请求，并按新范围重新读取', async () => {
    const user = userEvent.setup()
    const signals: AbortSignal[] = []
    mocked.getPanoramaJobs.mockImplementation((options = {}) => {
      if (options.signal) signals.push(options.signal)
      return Promise.resolve(jobsFixture())
    })

    renderPage()
    await screen.findByText('数据平台工程师')
    expect(signals).toHaveLength(1)

    await user.click(screen.getByLabelText('领域'))
    await user.click(screen.getByRole('option', { name: '人工智能' }))

    await waitFor(() => {
      expect(signals).toHaveLength(2)
    })
    expect(signals[0].aborted).toBe(true)
    expect(mocked.getPanoramaJobs).toHaveBeenLastCalledWith(
      expect.objectContaining({
        field: 'artificial_intelligence',
        pageSize: 6,
      }),
    )
  })

  test('刷新重新读取全部可见区域，但不会恢复已删除请求', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('89.66%')

    await user.click(screen.getByRole('button', { name: /刷新/ }))

    await waitFor(() => {
      expect(mocked.getDashboardDynamics).toHaveBeenCalledTimes(4)
    })
    expect(mocked.getDashboardEvaluationSummary).not.toHaveBeenCalled()
    expect(mocked.getPanoramaJobs).toHaveBeenCalledTimes(2)
    expect(mocked.getDashboardGraph).not.toHaveBeenCalled()
    expect(mocked.getDashboardAttentionItems).not.toHaveBeenCalled()
  })

  test('时间范围只刷新窗口相关区域', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('89.66%')
    const dailyCalls = () =>
      mocked.getDashboardDynamics.mock.calls.filter(
        ([options]) => options.bucket !== 'hour',
      )
    const firstWindow = dailyCalls()[0][0].window

    await user.click(screen.getByRole('button', { name: '7 天' }))

    await waitFor(() => {
      expect(dailyCalls()).toHaveLength(2)
    })
    const secondWindow = dailyCalls()[1][0].window
    expect(
      new Date(secondWindow.to).getTime() -
        new Date(secondWindow.from).getTime(),
    ).toBe(7 * 24 * 60 * 60 * 1000)
    expect(secondWindow.from).not.toBe(firstWindow.from)
    expect(mocked.getDashboardCleaningValidation).toHaveBeenCalledTimes(2)
    expect(mocked.getDashboardRoleGrowth).toHaveBeenCalledTimes(2)
    expect(
      mocked.getDashboardDynamics.mock.calls.filter(
        ([options]) => options.bucket === 'hour',
      ),
    ).toHaveLength(1)
    expect(mocked.getPanoramaJobs).toHaveBeenCalledTimes(1)
  })

  test('没有时间对比样本时改为展示当前领域分布', async () => {
    const user = userEvent.setup()
    renderPage()

    const panel = await screen.findByRole('region', { name: '领域分布' })
    expect(within(panel).queryByText(/暂无可比较的领域变化/)).toBeNull()
    expect(within(panel).getByText('19 个领域 · 136 个岗位'))
      .toBeInTheDocument()
    expect(within(panel).getAllByRole('button')).toHaveLength(4)
    expect(within(panel).queryByRole('button', { name: /市场与品牌/ })).toBeNull()
    const ai = within(panel).getByRole('button', { name: /人工智能/ })
    const detail = panel.querySelector('output')
    expect(detail).not.toBeNull()
    expect(within(detail as HTMLOutputElement).getByText('35 个岗位'))
      .toBeInTheDocument()
    expect(within(detail as HTMLOutputElement).getByText('占当前岗位 25.7%'))
      .toBeInTheDocument()

    await user.click(within(panel).getByRole('button', { name: /软件开发/ }))
    expect(ai).toHaveAttribute('aria-pressed', 'false')
    expect(within(detail as HTMLOutputElement).getByText('占当前岗位 16.9%'))
      .toBeInTheDocument()
  })

  test('岗位增长按领域聚合并支持交互查看', async () => {
    const user = userEvent.setup()
    mocked.getDashboardRoleGrowth.mockResolvedValue(
      growthFixture({
        baseline_total: 14,
        current_total: 30,
        total: 3,
        // 键名按 contracts/api/examples/dashboard-role-growth.json，不是猜的。
        items: [
          growthItem({
            job_id: 'job_algo',
            job_name: '算法工程师',
            field: 'artificial_intelligence',
            level: 'senior',
            trend: 'growing',
            current_count: 12,
            baseline_count: 0,
            growth_rate: null,
          }),
          growthItem({
            job_id: 'job_ml',
            job_name: '机器学习工程师',
            field: 'artificial_intelligence',
            level: 'intermediate',
            trend: 'growing',
            current_count: 8,
            baseline_count: 4,
          }),
          growthItem({
            job_id: 'job_backend',
            job_name: '后端工程师',
            field: 'software_development',
            level: 'intermediate',
            trend: 'stable',
            current_count: 10,
            baseline_count: 10,
            support_source_count: 3,
            support_company_count: 5,
          }),
        ],
      }),
    )

    renderPage()

    const panel = await screen.findByRole('region', { name: '领域增长' })
    const ai = await within(panel).findByRole('button', { name: /人工智能/ })
    expect(mocked.getDashboardRoleGrowth).toHaveBeenCalledWith(
      expect.objectContaining({ page: 1, pageSize: 100 }),
    )
    const detail = panel.querySelector('output')
    expect(detail).not.toBeNull()
    expect(within(detail as HTMLOutputElement).getByText('本期 20'))
      .toBeInTheDocument()
    expect(within(detail as HTMLOutputElement).getByText('基期 4'))
      .toBeInTheDocument()
    expect(within(detail as HTMLOutputElement).getByText('变化 +400.0%'))
      .toBeInTheDocument()
    expect(within(detail as HTMLOutputElement).getByText('包含 2 类岗位'))
      .toBeInTheDocument()
    expect(within(panel).queryByText(/role_private/)).toBeNull()

    await user.click(
      within(panel).getByRole('button', { name: /软件开发/ }),
    )
    expect(ai).toHaveAttribute('aria-pressed', 'false')
    expect(within(detail as HTMLOutputElement).getByText('变化 0.0%'))
      .toBeInTheDocument()
  })

  test('真实入口把导航意图交给宿主', async () => {
    const user = userEvent.setup()
    const onNavigate = vi.fn()
    renderPage({ onNavigate })
    await screen.findByText('数据平台工程师')

    await user.click(screen.getByRole('button', { name: /开始新任务/ }))
    await user.click(screen.getByRole('button', { name: /查看岗位库/ }))

    expect(onNavigate).toHaveBeenNthCalledWith(1, 'agent')
    expect(onNavigate).toHaveBeenNthCalledWith(2, 'jobs')
  })
})

describe('技术热点趋势', () => {
  test('按本周热度排序展示热点，并支持交互查看三窗趋势', async () => {
    const user = userEvent.setup()
    renderPage()

    const panel = await screen.findByRole('region', { name: '技术热点趋势' })
    expect(within(panel).getByText(/快照/)).toBeInTheDocument()
    expect(within(panel).getByText('本周')).toBeInTheDocument()
    expect(within(panel).getByText('近30天')).toBeInTheDocument()
    expect(within(panel).getByText('近90天')).toBeInTheDocument()

    const rows = within(panel).getAllByRole('button')
    expect(rows).toHaveLength(2)
    expect(rows[0].textContent).toContain('Agentic Workflows')
    expect(rows[1].textContent).toContain('Vector Databases')

    const detail = panel.querySelector('output')
    expect(detail).not.toBeNull()
    expect(within(detail as HTMLOutputElement).getByText('阶段 上升'))
      .toBeInTheDocument()
    expect(within(detail as HTMLOutputElement).getByText('本周 86%'))
      .toBeInTheDocument()
    expect(within(detail as HTMLOutputElement).getByText('近30天 71%'))
      .toBeInTheDocument()
    expect(within(detail as HTMLOutputElement).getByText('近90天 52%'))
      .toBeInTheDocument()
    expect(within(detail as HTMLOutputElement).getByText('来源 5'))
      .toBeInTheDocument()

    await user.click(within(panel).getByRole('button', { name: /Vector Databases/ }))
    expect(rows[0]).toHaveAttribute('aria-pressed', 'false')
    expect(within(detail as HTMLOutputElement).getByText('阶段 稳定'))
      .toBeInTheDocument()
    expect(within(detail as HTMLOutputElement).getByText('本周 61%'))
      .toBeInTheDocument()
  })

  test('三个窗口都为零的热点不进入榜单', async () => {
    mocked.getLatestGenerationTrends.mockResolvedValue(
      trendsFixture({
        topics: [
          trendTopic({
            topic_id: 'topic_internal_1',
            topic_name: 'Agentic Workflows',
            weekly_score: 0.4,
            monthly_score: 0.3,
            quarterly_score: 0.2,
          }),
          trendTopic({
            topic_id: 'topic_internal_3',
            topic_name: 'Legacy SOAP',
            lifecycle_state: 'obsolete',
            weekly_score: 0,
            monthly_score: 0,
            quarterly_score: 0,
          }),
        ],
      }),
    )

    renderPage()

    const panel = await screen.findByRole('region', { name: '技术热点趋势' })
    await within(panel).findByRole('button', { name: /Agentic Workflows/ })
    expect(within(panel).queryByRole('button', { name: /Legacy SOAP/ })).toBeNull()
    expect(within(panel).getAllByRole('button')).toHaveLength(1)
  })

  test('尚无生态趋势快照时展示空态而不是报错', async () => {
    mocked.getLatestGenerationTrends.mockRejectedValue(
      new ApiRequestError(404, 'ECOSYSTEM_TREND_SNAPSHOT_NOT_FOUND', '尚无可用的开发者生态趋势快照'),
    )

    renderPage()

    const panel = await screen.findByRole('region', { name: '技术热点趋势' })
    expect(await within(panel).findByText(/尚未生成技术热点快照/)).toBeInTheDocument()
    expect(within(panel).queryByText(/数据暂时不可用/)).toBeNull()
  })
})
