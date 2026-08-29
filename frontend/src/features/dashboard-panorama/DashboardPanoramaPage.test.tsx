import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, test, vi } from 'vitest'
import { ApiRequestError } from '../../api/client.ts'
import type {
  PanoramaJobListData,
  PanoramaOverviewData,
} from '../workspace-overview/api.ts'
import { DashboardPanoramaPage } from './DashboardPanoramaPage.tsx'
import type {
  DashboardAttentionData,
  DashboardCleaningMetric,
  DashboardCleaningValidationData,
  DashboardDynamicsData,
  DashboardEvaluationSummaryData,
  DashboardGraphData,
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
}))

// 画布本身由 graphs feature 的测试覆盖；这里只关心页面传进去的快照。
vi.mock('../graphs/GraphCanvas.tsx', () => ({
  GraphCanvas: ({ snapshot }: { snapshot: { nodes: unknown[] } }) => (
    <div data-testid="graph-canvas">{`节点 ${snapshot.nodes.length}`}</div>
  ),
}))

import * as api from './api.ts'

const mocked = vi.mocked(api)

/* ------------------------------------------------------------ 测试数据 --- */

function overviewFixture(): PanoramaOverviewData {
  return {
    total_jobs: 136,
    total_skills: 1189,
    total_fields: 19,
    total_levels: 5,
    by_field: [
      { field: 'artificial_intelligence', name: '人工智能', job_count: 35 },
      { field: 'software_development', name: '软件开发', job_count: 23 },
    ],
    by_level: [{ level: 'senior', job_count: 48 }],
    by_category: [
      { category: 'data_ai', name: '数据与人工智能', job_count: 91 },
    ],
    top_skills: [
      {
        skill_id: 'skill_1',
        name: 'Python',
        category: 'software_development',
        demand_jobs: 40,
        avg_weight: 0.7888,
      },
    ],
  }
}

function jobsFixture(): PanoramaJobListData {
  return {
    items: [
      {
        job_id: 'job_1',
        name: 'abap研发工程师',
        field: 'software_development',
        field_name: '软件开发',
        level: 'intermediate',
        skill_count: 18,
        top_skills: [
          {
            skill_id: 'skill_1',
            name: 'ABAP开发',
            weight: 0.95,
            required: true,
          },
        ],
      },
    ],
    page: 1,
    page_size: 8,
    total: 136,
    has_next: true,
  }
}

function graphFixture(
  overrides: Partial<DashboardGraphData> = {},
): DashboardGraphData {
  return {
    as_of: '2026-08-25T05:00:00Z',
    field: null,
    level: null,
    category: null,
    job_limit: 80,
    edge_limit: 400,
    truncated: true,
    nodes: [
      {
        node_id: 'job:job_1',
        node_type: 'job',
        label: '算法工程师',
        field: 'artificial_intelligence',
        level: 'senior',
        category: null,
        properties: {},
      },
    ],
    edges: [],
    stats: {
      returned_job_count: 80,
      returned_field_count: 12,
      returned_skill_count: 240,
      returned_edge_count: 400,
      total_job_count: 255,
      total_skill_count: 1938,
      total_edge_count: 3635,
    },
    ...overrides,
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
      total: 13327,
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
      // 最低分刻意放中间，用来证明高亮是按数值挑的，不是按顺序。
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

function attentionFixture(
  overrides: Partial<DashboardAttentionData> = {},
): DashboardAttentionData {
  return {
    as_of: '2026-08-25T05:00:00Z',
    summary: {
      total: 1,
      by_kind: { import_review: 1 },
      by_severity: { info: 0, minor: 1, major: 0, critical: 0 },
    },
    items: [
      {
        item_id: 'attn_1',
        kind: 'import_review',
        rule_code: 'DISCOVERY_IMPORT_REVIEW_PENDING',
        policy_version: 'dashboard-attention-v1',
        severity: 'minor',
        resource_type: 'import_task',
        resource_id: 'task_import_1',
        source_id: 'src_1',
        run_id: 'run_1',
        job_id: null,
        evaluation_id: null,
        dimension: null,
        title: '采集导入等待审核',
        summary: '采集候选已形成导入批次，尚未完成审核。',
        remediation: '进入导入审核页确认接受或拒绝的岗位。',
        observed_at: '2026-08-24T09:00:00Z',
        affected_count: 16,
      },
    ],
    page: 1,
    page_size: 6,
    total: 1,
    has_next: false,
    ...overrides,
  }
}

function unavailableEvaluationFixture(): DashboardEvaluationSummaryData {
  return {
    as_of: '2026-08-25T05:00:00Z',
    items: (['jd_parsing', 'resume_extraction', 'matching'] as const).map(
      (evaluation_type) => ({
        evaluation_type,
        status: 'unavailable' as const,
        primary_metric: 'f1',
        value: null,
        numerator: 0,
        denominator: 0,
        metrics: {},
        thresholds: {},
        sample_count: 0,
        dataset_id: null,
        run_id: null,
        model_version: null,
        metric_policy_version: null,
        evaluated_at: null,
      }),
    ),
  }
}

/**
 * 键名以后端 `DashboardRoleGrowthItem` 为准。这个工厂存在的意义就是：任何人再想
 * 按猜测的键名（role_key / name / share_delta / source_count / significant）写
 * 断言，都会先在这里被类型系统拦住。
 */
function growthItem(
  overrides: Partial<DashboardRoleGrowthItem> = {},
): DashboardRoleGrowthItem {
  return {
    job_id: 'job_1',
    job_name: '大模型应用工程师',
    field: 'artificial_intelligence',
    level: 'senior',
    baseline_count: 0,
    current_count: 12,
    baseline_share: 0,
    current_share: 0.0231,
    delta_pp: 0.0231,
    growth_rate: null,
    trend: 'new',
    change_p_value: 0.0123,
    change_significant: true,
    support_source_count: 3,
    support_company_count: 5,
    ...overrides,
  }
}

function growthFixture(
  overrides: Partial<DashboardRoleGrowthData> = {},
): DashboardRoleGrowthData {
  return {
    as_of: '2026-08-25T05:00:00Z',
    baseline_window: { from: '2026-06-26T00:00:00Z', to: '2026-07-26T00:00:00Z' },
    current_window: { from: '2026-07-26T00:00:00Z', to: '2026-08-25T00:00:00Z' },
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

function cleaningMetric(
  overrides: Partial<DashboardCleaningMetric> = {},
): DashboardCleaningMetric {
  return {
    status: 'unavailable',
    value: null,
    numerator: 0,
    denominator: 0,
    definition_version: 'v1',
    source_run_id: null,
    ...overrides,
  }
}

function cleaningFixture(
  overrides: Partial<DashboardCleaningValidationData> = {},
): DashboardCleaningValidationData {
  return {
    as_of: '2026-08-25T05:00:00Z',
    window: { from: '2026-07-26T00:00:00Z', to: '2026-08-25T00:00:00Z' },
    source_id: null,
    raw_record_count: 0,
    cleaning_coverage: cleaningMetric({
      definition_version: 'cleaning_coverage_v1',
    }),
    duplicate_record_rate: cleaningMetric({
      definition_version: 'duplicate_record_rate_v1',
    }),
    duplicate_segment_rate: cleaningMetric({
      definition_version: 'duplicate_segment_rate_v1',
    }),
    schema_evidence_valid_rate: cleaningMetric({
      definition_version: 'schema_evidence_valid_rate_v1',
    }),
    cross_source_coverage: cleaningMetric({
      definition_version: 'cross_source_coverage_v1',
    }),
    cross_source_field_agreement: cleaningMetric({
      definition_version: 'cross_source_field_agreement_v1',
    }),
    repeat_extraction_consistency: cleaningMetric({
      definition_version: 'repeat_extraction_consistency_v1',
    }),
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
  mocked.getPanoramaOverview.mockResolvedValue(overviewFixture())
  mocked.getPanoramaJobs.mockResolvedValue(jobsFixture())
  mocked.getDashboardGraph.mockResolvedValue(graphFixture())
  mocked.getDashboardDynamics.mockResolvedValue(dynamicsFixture())
  mocked.getDashboardQualitySummary.mockResolvedValue(qualityFixture())
  mocked.getDashboardAttentionItems.mockResolvedValue(attentionFixture())
  mocked.getDashboardEvaluationSummary.mockResolvedValue(
    unavailableEvaluationFixture(),
  )
  mocked.getDashboardRoleGrowth.mockResolvedValue(growthFixture())
  mocked.getDashboardCleaningValidation.mockResolvedValue(cleaningFixture())
})

/* ---------------------------------------------------------------- 用例 --- */

describe('评测面板', () => {
  test('unavailable 显示「尚无可复算评测」而不是 0%', async () => {
    renderPage()

    const panel = await screen.findByRole('region', { name: '三类真实评测' })

    await waitFor(() => {
      expect(
        within(panel).getAllByText('尚无可复算评测').length,
      ).toBeGreaterThanOrEqual(3)
    })
    // 分母为 0 时任何百分比都是伪造的。
    expect(within(panel).queryByText(/%/)).toBeNull()
    expect(within(panel).getByText('岗位解析')).toBeInTheDocument()
    expect(within(panel).getByText('简历抽取')).toBeInTheDocument()
    expect(within(panel).getByText('人岗匹配')).toBeInTheDocument()
  })

  test('有分母时才渲染百分比与样本溯源信息', async () => {
    mocked.getDashboardEvaluationSummary.mockResolvedValue({
      as_of: '2026-08-25T05:00:00Z',
      items: [
        {
          evaluation_type: 'jd_parsing',
          status: 'certified',
          primary_metric: 'f1',
          value: 0.934,
          numerator: 187,
          denominator: 200,
          metrics: { f1: 0.934 },
          thresholds: { f1: 0.9 },
          sample_count: 200,
          dataset_id: 'ds_jd_v1',
          run_id: 'run_jd_001',
          model_version: 'jd-parser-2026.08',
          metric_policy_version: 'metric-v1',
          evaluated_at: '2026-08-24T10:00:00Z',
        },
      ],
    })

    renderPage()

    const panel = await screen.findByRole('region', { name: '三类真实评测' })
    expect(await within(panel).findByText('93.4%')).toBeInTheDocument()
    expect(within(panel).getByText('187 / 200')).toBeInTheDocument()
    expect(within(panel).getByText('jd-parser-2026.08')).toBeInTheDocument()
    expect(within(panel).queryByText('ds_jd_v1')).not.toBeInTheDocument()
    expect(within(panel).queryByText('run_jd_001')).not.toBeInTheDocument()
    expect(within(panel).getByText('已达阈值')).toBeInTheDocument()
  })
})

describe('清洗与交叉验证面板', () => {
  test('分母为 0 时显示不可用，不折算成 0%', async () => {
    renderPage()

    const panel = await screen.findByRole('region', { name: '清洗与交叉验证' })
    await waitFor(() => {
      expect(within(panel).getAllByText('不可用')).toHaveLength(7)
    })
    expect(within(panel).queryByText(/%/)).toBeNull()
    expect(within(panel).getByText('重复记录率')).toBeInTheDocument()
    expect(within(panel).getAllByText('越低越好')).toHaveLength(2)
  })

  test('status 为 available 但分母为 0 时仍然不可用', async () => {
    mocked.getDashboardCleaningValidation.mockResolvedValue(
      cleaningFixture({
        cleaning_coverage: cleaningMetric({
          status: 'available',
          value: 0,
          numerator: 0,
          denominator: 0,
          definition_version: 'cleaning_coverage_v1',
        }),
      }),
    )

    renderPage()

    const panel = await screen.findByRole('region', { name: '清洗与交叉验证' })
    await waitFor(() => {
      expect(within(panel).getAllByText('不可用')).toHaveLength(7)
    })
  })
})

describe('三行口径摘要', () => {
  /*
   * 概览只保留每种口径的一行摘要。明细分别在岗位动态页与采集运行状况页。
   * 这些用例证明摘要用的是服务端全量汇总，而不是拿分页结果反推。
   */
  test('市场行用服务端全量汇总，只取一行排行', async () => {
    mocked.getDashboardRoleGrowth.mockResolvedValue(
      growthFixture({
        baseline_total: 400,
        current_total: 520,
        total: 137,
        items: [
          growthItem({
            job_id: 'job_top',
            job_name: '推荐算法工程师',
            delta_pp: 0.0173,
            trend: 'growing',
          }),
        ],
      }),
    )

    renderPage()

    const row = await screen.findByRole('region', { name: '市场口径摘要' })
    // total 是服务端算完全量后给的，不是 items.length
    expect(await within(row).findByText('137 个')).toBeInTheDocument()
    expect(within(row).getByText('520')).toBeInTheDocument()
    expect(
      within(row).getByText('推荐算法工程师 +1.73 pp'),
    ).toBeInTheDocument()
    expect(mocked.getDashboardRoleGrowth).toHaveBeenLastCalledWith(
      expect.objectContaining({ page: 1, pageSize: 1 }),
    )
  })

  test('没有可比较数据时不编造榜首', async () => {
    renderPage()

    const row = await screen.findByRole('region', { name: '市场口径摘要' })
    expect(
      await within(row).findByText('窗口内没有可比较的变化'),
    ).toBeInTheDocument()
  })

  test('运维行给出运行次数、成功率与积压，并标明积压是快照', async () => {
    renderPage()

    const row = await screen.findByRole('region', { name: '运维口径摘要' })
    expect(await within(row).findByText('29 次')).toBeInTheDocument()
    expect(within(row).getByText('89.7%（26 / 29）')).toBeInTheDocument()
    expect(within(row).getByText('13,327 条')).toBeInTheDocument()
    expect(within(row).getByText(/截至当前/)).toBeInTheDocument()
  })

  test('质量行不把内容质量评分说成解析准确率', async () => {
    renderPage()

    const row = await screen.findByRole('region', { name: '质量口径摘要' })
    expect(
      await within(row).findByText('内容质量评分，不是解析准确率'),
    ).toBeInTheDocument()
  })

  test('三行各自写出自己回答的问题，防止横向比较', async () => {
    renderPage()

    expect(
      await screen.findByText('外部招聘市场在发生什么'),
    ).toBeInTheDocument()
    expect(screen.getByText('我们的采集管线自己好不好')).toBeInTheDocument()
    expect(screen.getByText('我们产出的数据可不可信')).toBeInTheDocument()
  })

  test('入口把当前时间窗带到各自的专页', async () => {
    const user = userEvent.setup()
    const onNavigate = vi.fn()
    renderPage({ onNavigate })

    await user.click(screen.getByRole('button', { name: '90 天' }))

    await user.click(
      await screen.findByRole('button', { name: /查看岗位动态/ }),
    )
    expect(onNavigate).toHaveBeenCalledWith({
      section: 'job-dynamics',
      dynamicsWindowDays: 90,
    })

    await user.click(
      screen.getByRole('button', { name: /查看采集运行状况/ }),
    )
    expect(onNavigate).toHaveBeenCalledWith({
      section: 'discovery-records',
      discoveryWindowDays: 90,
    })
  })

  test('明细区块已经全部搬离概览', async () => {
    renderPage()

    await screen.findByRole('region', { name: '市场口径摘要' })
    expect(screen.queryByText('按日发现条目')).toBeNull()
    expect(screen.queryByText('按日数据表')).toBeNull()
    expect(screen.queryByRole('region', { name: '岗位增长排行' })).toBeNull()
    expect(
      screen.queryByRole('region', { name: '采集动态与去重漏斗' }),
    ).toBeNull()
    expect(screen.queryByRole('region', { name: '采集与去重漏斗' })).toBeNull()
  })
})

describe('图谱面板', () => {
  test('truncated 时提示当前是截断子图', async () => {
    renderPage()

    const panel = await screen.findByRole('region', {
      name: '岗位—领域—技能图谱',
    })
    expect(await within(panel).findByText(/截断/)).toBeInTheDocument()
    expect(within(panel).getByText(/不代表全量图谱/)).toBeInTheDocument()
    // returned 与 total 必须同时可见。
    expect(within(panel).getByText(/岗位 80 \/ 255/)).toBeInTheDocument()
    expect(within(panel).getByTestId('graph-canvas')).toBeInTheDocument()
  })

  test('未截断时明确说明关系已全部返回', async () => {
    mocked.getDashboardGraph.mockResolvedValue(
      graphFixture({ truncated: false }),
    )

    renderPage()

    const panel = await screen.findByRole('region', {
      name: '岗位—领域—技能图谱',
    })
    expect(await within(panel).findByText(/未发生截断/)).toBeInTheDocument()
  })

  test('没有节点时显示空状态而不是空白画布', async () => {
    mocked.getDashboardGraph.mockResolvedValue(
      graphFixture({
        truncated: false,
        nodes: [],
        edges: [],
        stats: {
          returned_job_count: 0,
          returned_field_count: 0,
          returned_skill_count: 0,
          returned_edge_count: 0,
          total_job_count: 255,
          total_skill_count: 1938,
          total_edge_count: 3635,
        },
      }),
    )

    renderPage()

    const panel = await screen.findByRole('region', {
      name: '岗位—领域—技能图谱',
    })
    expect(
      await within(panel).findByText(/没有可展示的图谱节点/),
    ).toBeInTheDocument()
    expect(within(panel).queryByTestId('graph-canvas')).toBeNull()
  })
})

describe('面板隔离', () => {
  test('单个接口失败时其他面板继续展示', async () => {
    mocked.getDashboardEvaluationSummary.mockRejectedValue(
      new ApiRequestError(500, 'INTERNAL_ERROR', '服务器内部错误，请稍后重试'),
    )
    mocked.getDashboardCleaningValidation.mockRejectedValue(
      new ApiRequestError(500, 'INTERNAL_ERROR', '服务器内部错误，请稍后重试'),
    )

    renderPage()

    const evaluationPanel = await screen.findByRole('region', {
      name: '三类真实评测',
    })
    // 读取失败走 polite 的 status，不是 assertive 的 alert：两个面板同时挂掉时
    // 不该给读屏用户连打两次断言式播报。
    expect(
      await within(evaluationPanel).findByText(/服务器内部错误/),
    ).toBeInTheDocument()
    expect(within(evaluationPanel).getByText('读取失败')).toBeInTheDocument()
    expect(within(evaluationPanel).queryByRole('alert')).toBeNull()

    // 其余面板不受影响。
    const opsRow = screen.getByRole('region', { name: '运维口径摘要' })
    expect(
      await within(opsRow).findAllByText(/89\.7%/),
    ).not.toHaveLength(0)
    expect(
      await screen.findByRole('region', { name: '岗位—领域—技能图谱' }),
    ).toBeInTheDocument()
    expect(await screen.findByText('136')).toBeInTheDocument()
  })

  test('接口失败时仍然列出评测类别与清洗指标，但不给出任何数值', async () => {
    mocked.getDashboardEvaluationSummary.mockRejectedValue(
      new ApiRequestError(500, 'INTERNAL_ERROR', '服务器内部错误，请稍后重试'),
    )
    mocked.getDashboardCleaningValidation.mockRejectedValue(
      new ApiRequestError(500, 'INTERNAL_ERROR', '服务器内部错误，请稍后重试'),
    )

    renderPage()

    // 「有哪三类评测」是结构信息，读不到数值不等于该把它一起抹掉。
    const evaluationPanel = await screen.findByRole('region', {
      name: '三类真实评测',
    })
    expect(
      await within(evaluationPanel).findByText('岗位解析'),
    ).toBeInTheDocument()
    expect(within(evaluationPanel).getByText('简历抽取')).toBeInTheDocument()
    expect(within(evaluationPanel).getByText('人岗匹配')).toBeInTheDocument()
    expect(
      within(evaluationPanel).getAllByText('暂不可用'),
    ).toHaveLength(3)
    // 读取失败时保留结构，不展示任何伪造数值。
    expect(within(evaluationPanel).queryByText('尚无可复算评测')).toBeNull()
    expect(within(evaluationPanel).queryByText(/%/)).toBeNull()

    const cleaningPanel = screen.getByRole('region', { name: '清洗与交叉验证' })
    expect(within(cleaningPanel).getByText('清洗覆盖率')).toBeInTheDocument()
    expect(within(cleaningPanel).getByText('重复记录率')).toBeInTheDocument()
    expect(within(cleaningPanel).getAllByText('—')).toHaveLength(7)
    expect(within(cleaningPanel).queryByText(/%/)).toBeNull()
  })

  test('失败面板可以单独重试而不重新拉取其他面板', async () => {
    const user = userEvent.setup()
    mocked.getDashboardEvaluationSummary.mockRejectedValueOnce(
      new ApiRequestError(500, 'INTERNAL_ERROR', '服务器内部错误，请稍后重试'),
    )

    renderPage()

    const panel = await screen.findByRole('region', { name: '三类真实评测' })
    const retry = await within(panel).findByRole('button', { name: '重试' })
    const graphCallsBeforeRetry = mocked.getDashboardGraph.mock.calls.length

    await user.click(retry)

    expect(
      await within(panel).findAllByText('尚无可复算评测'),
    ).not.toHaveLength(0)
    expect(mocked.getDashboardEvaluationSummary).toHaveBeenCalledTimes(2)
    expect(mocked.getDashboardGraph.mock.calls.length).toBe(
      graphCallsBeforeRetry,
    )
  })
})

describe('口径披露', () => {
  test('每块面板都标出自己的接口来源', async () => {
    renderPage()

    const marketRow = await screen.findByRole('region', {
      name: '市场口径摘要',
    })
    expect(
      within(marketRow).getByText('GET /dashboard/role-growth'),
    ).toBeInTheDocument()

    const attentionPanel = screen.getByRole('region', { name: '待关注事项' })
    expect(
      within(attentionPanel).getByText(
        'GET /dashboard/attention-items（min_severity=minor）',
      ),
    ).toBeInTheDocument()

    const evaluationPanel = screen.getByRole('region', { name: '三类真实评测' })
    expect(
      within(evaluationPanel).getByText('GET /dashboard/evaluation-summary'),
    ).toBeInTheDocument()
  })

  test('时间窗只声称作用于三个受影响的面板', async () => {
    renderPage()

    expect(
      await screen.findByText(/仅作用于采集动态、岗位增长与清洗验证/),
    ).toBeInTheDocument()
    expect(screen.getByText(/不受时间窗限制/)).toBeInTheDocument()
  })

  test('分桶时区从服务端 scope 读回来，不是前端常量', async () => {
    mocked.getDashboardDynamics.mockResolvedValue({
      ...dynamicsFixture(),
      scope: { ...dynamicsFixture().scope, timezone: 'UTC' },
    })

    renderPage()

    expect(await screen.findByText('分桶时区 UTC（服务端）')).toBeInTheDocument()
  })

  test('按领域筛选后提示待关注事项只剩三类', async () => {
    const user = userEvent.setup()
    renderPage()

    const panel = await screen.findByRole('region', { name: '待关注事项' })
    expect(within(panel).queryByText(/已按岗位维度筛选/)).toBeNull()

    await user.selectOptions(
      screen.getByLabelText('领域'),
      'artificial_intelligence',
    )

    await waitFor(() => {
      expect(within(panel).getByText(/已按岗位维度筛选/)).toBeInTheDocument()
    })
    expect(
      within(panel).getByText(/只统计抽取失败、质量评估与质量问题三类/),
    ).toBeInTheDocument()
  })
})

describe('筛选与刷新', () => {
  test('筛选变化会取消上一轮请求并按新参数重取', async () => {
    const user = userEvent.setup()
    const signals: AbortSignal[] = []
    mocked.getDashboardGraph.mockImplementation((options = {}) => {
      if (options.signal) signals.push(options.signal)
      return Promise.resolve(graphFixture())
    })

    renderPage()

    await screen.findByTestId('graph-canvas')
    expect(signals).toHaveLength(1)
    expect(signals[0].aborted).toBe(false)

    await user.selectOptions(
      screen.getByLabelText('领域'),
      'artificial_intelligence',
    )

    await waitFor(() => {
      expect(signals).toHaveLength(2)
    })
    expect(signals[0].aborted).toBe(true)
    expect(mocked.getDashboardGraph).toHaveBeenLastCalledWith(
      expect.objectContaining({
        field: 'artificial_intelligence',
        jobLimit: 80,
        edgeLimit: 400,
      }),
    )
  })

  test('卸载时取消进行中的请求', async () => {
    const signals: AbortSignal[] = []
    mocked.getDashboardGraph.mockImplementation((options = {}) => {
      if (options.signal) signals.push(options.signal)
      return Promise.resolve(graphFixture())
    })

    const { unmount } = renderPage()
    await screen.findByTestId('graph-canvas')

    unmount()

    expect(signals[0].aborted).toBe(true)
  })

  test('刷新按钮重新拉取所有面板', async () => {
    const user = userEvent.setup()
    renderPage()

    await screen.findByTestId('graph-canvas')
    expect(mocked.getDashboardGraph).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: /刷新/ }))

    await waitFor(() => {
      expect(mocked.getDashboardGraph).toHaveBeenCalledTimes(2)
    })
    expect(mocked.getDashboardDynamics).toHaveBeenCalledTimes(2)
    expect(mocked.getDashboardEvaluationSummary).toHaveBeenCalledTimes(2)
  })

  test('同一分钟内重新进入页面复用稳定的统计窗口', async () => {
    const firstTimestamp = Date.parse('2026-08-26T05:10:05.000Z')
    const now = vi.spyOn(Date, 'now').mockReturnValue(firstTimestamp)
    const firstPage = renderPage()

    await screen.findByTestId('graph-canvas')
    const firstWindow = mocked.getDashboardDynamics.mock.calls[0][0].window
    firstPage.unmount()

    now.mockReturnValue(firstTimestamp + 20_000)
    renderPage()

    await waitFor(() => {
      expect(mocked.getDashboardDynamics).toHaveBeenCalledTimes(2)
    })
    const secondWindow = mocked.getDashboardDynamics.mock.calls[1][0].window
    expect(secondWindow).toEqual(firstWindow)
    expect(secondWindow.to).toBe('2026-08-26T05:11:00.000Z')
  })

  test('切换时间窗会按新的半开区间重取窗口类面板', async () => {
    const user = userEvent.setup()
    renderPage()

    await screen.findByTestId('graph-canvas')
    const firstCall = mocked.getDashboardDynamics.mock.calls[0][0]

    await user.click(screen.getByRole('button', { name: '7 天' }))

    await waitFor(() => {
      expect(mocked.getDashboardDynamics).toHaveBeenCalledTimes(2)
    })
    const secondCall = mocked.getDashboardDynamics.mock.calls[1][0]
    expect(secondCall.window.from).not.toBe(firstCall.window.from)
    expect(
      new Date(secondCall.window.to).getTime() -
        new Date(secondCall.window.from).getTime(),
    ).toBe(7 * 24 * 60 * 60 * 1000)
    // 图谱不吃时间窗，不应该被时间切换连带重取。
    expect(mocked.getDashboardGraph).toHaveBeenCalledTimes(1)
  })
})

describe('排行条的高亮', () => {
  test('技能排行只给第一名上色，其余保持中性', async () => {
    renderPage()
    const panel = await screen.findByRole('region', { name: '高需求技能' })

    await waitFor(() => {
      expect(
        panel.querySelectorAll('.insight-board__bar').length,
      ).toBeGreaterThan(0)
    })
    // 一组里有且只有一根被挑出来。
    expect(panel.querySelectorAll('.insight-board__bar--lead')).toHaveLength(1)
    expect(within(panel).getByText(/需求最高/)).toBeInTheDocument()
    // 高亮的是第一根，不是随便哪一根。
    const bars = [...panel.querySelectorAll('.insight-board__bar')]
    expect(bars[0].className).toContain('insight-board__bar--lead')
  })

  test('质量维度按数值挑出最低的一项，而不是按返回顺序', async () => {
    renderPage()
    const panel = await screen.findByRole('region', { name: '岗位质量维度' })

    expect(await within(panel).findByText('时效性')).toBeInTheDocument()
    expect(panel.querySelectorAll('.insight-board__bar--low')).toHaveLength(1)

    // 最低分 31.2 在 fixture 里排第二位，高亮必须落在它身上。
    const rows = [...panel.querySelectorAll('.insight-board__bar-row')]
    const lowRow = rows.find((row) =>
      row.querySelector('.insight-board__bar--low'),
    )
    expect(lowRow?.textContent).toContain('时效性')
    expect(lowRow?.textContent).toContain('31.2')

    // 说明文字不进 caption：右侧读数要和其余四行等长才对得齐，
    // 「最低」本来就能从 31.2 与另外四个分数的对比里读出来。
    expect(within(panel).queryByText(/五项中最低/)).toBeNull()
    for (const row of rows) {
      const caption =
        row.querySelector('.insight-board__bar-value')?.textContent ?? ''
      if (caption === '不可用') continue
      expect(caption).toMatch(/^[\d.]+ · \d+ 份 · \d+ 项问题$/)
    }
    // 排行第一那种「lead」高亮不该出现在非排序的维度列表里。
    expect(panel.querySelectorAll('.insight-board__bar--lead')).toHaveLength(0)
  })

  test('维度不可用时不参与最低值比较', async () => {
    const withGap = qualityFixture()
    withGap.dimensions = [
      {
        key: 'temporal',
        mean: null,
        sum: 0,
        denominator: 0,
        population_denominator: 136,
        finding_count: 0,
        by_severity: {},
      },
      {
        key: 'content_quality',
        mean: 80.0896,
        sum: 5366,
        denominator: 67,
        population_denominator: 136,
        finding_count: 130,
        by_severity: {},
      },
    ]
    mocked.getDashboardQualitySummary.mockResolvedValue(withGap)

    renderPage()
    const panel = await screen.findByRole('region', { name: '岗位质量维度' })

    expect(await within(panel).findByText('不可用')).toBeInTheDocument()
    const rows = [...panel.querySelectorAll('.insight-board__bar-row')]
    const lowRow = rows.find((row) =>
      row.querySelector('.insight-board__bar--low'),
    )
    // 分母为 0 的维度没有分数，不能被当成「最低」。
    expect(lowRow?.textContent).toContain('内容质量')
  })
})

describe('空状态与真实入口', () => {
  test('待关注事项为空数组时显示空状态', async () => {
    mocked.getDashboardAttentionItems.mockResolvedValue(
      attentionFixture({
        items: [],
        total: 0,
        summary: {
          total: 0,
          by_kind: {},
          by_severity: { info: 0, minor: 0, major: 0, critical: 0 },
        },
      }),
    )

    renderPage()

    const panel = await screen.findByRole('region', { name: '待关注事项' })
    expect(
      await within(panel).findByText(/没有达到「轻微」及以上级别/),
    ).toBeInTheDocument()
  })

  test('导入审核事项把真实 resource_id 交给宿主打开', async () => {
    const user = userEvent.setup()
    const onOpenImportTask = vi.fn()
    renderPage({ onOpenImportTask })

    const panel = await screen.findByRole('region', { name: '待关注事项' })
    await user.click(
      await within(panel).findByRole('button', { name: /打开导入批次/ }),
    )

    expect(onOpenImportTask).toHaveBeenCalledWith('task_import_1')
  })
})
