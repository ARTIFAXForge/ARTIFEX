/**
 * 岗位动态页专属的响应类型。
 *
 * 键名以 `backend/src/artifex/api/schemas/dashboard.py` 为准，并由
 * `contracts/api/examples/dashboard-role-growth-by-source.json` 与
 * `dashboard-posting-trend.json` 两个示例在后端契约测试里逐字段钉住——那两个用例
 * 是特意补的：`DashboardRoleGrowthItem` 曾经按猜测的键名声明了很久，就是因为
 * 没有任何测试把示例和运行时模型对起来。
 */

import type { MetricRatio, RoleGrowthTrend } from '../dashboard-panorama/types.ts'

/* --------------------------------------------------------- 按来源的增长 ---- */

export type DashboardSourceCoverage = {
  source_id: string
  source_name: string
  /** 该来源在基期窗口内的去重帖数；发帖趋势接口不使用基期，恒为 0。 */
  baseline_total: number
  /** 该来源在本期窗口内的去重帖数，也是该来源份额的分母。 */
  current_total: number
  published_at_coverage: MetricRatio
}

export type DashboardRoleGrowthSourceCell = {
  source_id: string
  job_id: string
  job_name: string
  field: string
  level: string
  baseline_count: number
  current_count: number
  /** 分母是该来源自己的帖数，不是全体来源合计——这是跨来源比较能成立的前提。 */
  baseline_share: number
  current_share: number
  delta_pp: number
  growth_rate: number | null
  trend: RoleGrowthTrend
  change_p_value: number | null
  change_significant: boolean
}

export type DashboardRoleGrowthBySourceData = {
  as_of: string
  baseline_window: { from: string, to: string }
  current_window: { from: string, to: string }
  /**
   * `per_source_posting`。与 `/dashboard/role-growth` 的跨来源 canonical 去重是
   * 两个口径，两边的数字不能相加，也不能互相校验。页面必须把它显示出来。
   */
  dedupe_basis: string
  minimum_window_sample: number
  job_limit: number
  total_jobs: number
  truncated: boolean
  sources: DashboardSourceCoverage[]
  cells: DashboardRoleGrowthSourceCell[]
}

/* ----------------------------------------------------------- 发帖趋势 ------ */

/** `published` = 站点发布时间；`collected` = 我们的采集时间。两条轴不可混用。 */
export type PostingTimeBasis = 'published' | 'collected'

export type DashboardPostingTrendScope = {
  from: string
  to: string
  bucket: string
  timezone: string
  field: string | null
  level: string | null
  time_basis: PostingTimeBasis
  dedupe_basis: string
}

export type DashboardPostingTrendSource = {
  source_id: string
  source_name: string
  total: number
}

export type DashboardPostingTrendBucket = {
  start: string
  end: string
  /** 结束边界晚于 as_of 时为 false；进行中的桶不能和走完的桶直接比大小。 */
  complete: boolean
  total: number
  by_source: Record<string, number>
}

export type DashboardPostingTrendData = {
  as_of: string
  scope: DashboardPostingTrendScope
  sources: DashboardPostingTrendSource[]
  buckets: DashboardPostingTrendBucket[]
  published_at_coverage: MetricRatio
  published_at_coverage_by_source: DashboardSourceCoverage[]
}
