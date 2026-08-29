/**
 * Dashboard 面板的真实 `/api/v1` 调用。
 *
 * `apiRequest()` 已经处理 base path、Cookie、Workspace 头和统一响应信封，这里
 * 只负责把面板参数拼成查询串。全部为只读 GET，没有 Mock 回退：接口失败就让调用
 * 方拿到 `ApiRequestError`，由面板自己降级。
 */

import { apiRequest } from '../../api/client.ts'
import {
  getPanoramaJobs,
  getPanoramaOverview,
  type PanoramaJobItem,
  type PanoramaJobListData,
  type PanoramaOverviewData,
} from '../workspace-overview/api.ts'
import type {
  DashboardPostingTrendData,
  DashboardRoleGrowthBySourceData,
  PostingTimeBasis,
} from '../job-dynamics/types.ts'
import type {
  DashboardAttentionData,
  DashboardCleaningValidationData,
  DashboardDynamicsData,
  DashboardEvaluationSummaryData,
  DashboardGraphData,
  DashboardQualitySummaryData,
  DashboardRoleGrowthData,
} from './types.ts'

export {
  getPanoramaJobs,
  getPanoramaOverview,
}
export type {
  PanoramaJobItem,
  PanoramaJobListData,
  PanoramaOverviewData,
}

/** 领域 / 级别 / 技术栈类别，三者都是可选的服务端筛选维度。 */
export type PanoramaScopeFilters = {
  field?: string
  level?: string
  category?: string
}

/** 半开区间 `[from, to)`，两端都是带时区的 ISO 8601。 */
export type TimeWindow = {
  from: string
  to: string
}

type Signal = { signal?: AbortSignal }

function withScope(
  query: URLSearchParams,
  filters: PanoramaScopeFilters,
): void {
  if (filters.field) query.set('field', filters.field)
  if (filters.level) query.set('level', filters.level)
  if (filters.category) query.set('category', filters.category)
}

function withWindow(query: URLSearchParams, window: TimeWindow): void {
  query.set('from', window.from)
  query.set('to', window.to)
}

export type GetDashboardGraphOptions = PanoramaScopeFilters & Signal & {
  jobLimit?: number
  edgeLimit?: number
}

export function getDashboardGraph(
  options: GetDashboardGraphOptions = {},
): Promise<DashboardGraphData> {
  const query = new URLSearchParams()
  withScope(query, options)
  query.set('job_limit', String(options.jobLimit ?? 80))
  query.set('edge_limit', String(options.edgeLimit ?? 400))

  return apiRequest<DashboardGraphData>(
    `/graphs/dashboard?${query.toString()}`,
    { signal: options.signal },
  )
}

export type GetDashboardDynamicsOptions = Signal & {
  window: TimeWindow
  bucket?: 'day'
  timezone?: string
  /**
   * 单来源筛选。服务端一直支持这个参数，只是过去没有页面用到；单来源时跨来源
   * 指标会变成不可用，调用方必须按 `unavailable` 处理，不能回退到全局值。
   */
  sourceId?: string
  includeMaintenance?: boolean
}

export function getDashboardDynamics(
  options: GetDashboardDynamicsOptions,
): Promise<DashboardDynamicsData> {
  const query = new URLSearchParams()
  withWindow(query, options.window)
  query.set('bucket', options.bucket ?? 'day')
  query.set('timezone', options.timezone ?? 'Asia/Shanghai')
  if (options.sourceId) query.set('source_id', options.sourceId)
  query.set(
    'include_maintenance',
    String(options.includeMaintenance ?? false),
  )

  return apiRequest<DashboardDynamicsData>(
    `/dashboard/dynamics?${query.toString()}`,
    { signal: options.signal },
  )
}

export type GetDashboardQualitySummaryOptions = Signal & {
  field?: string
  level?: string
  jobStatus?: string
  rubricVersion?: string
}

export function getDashboardQualitySummary(
  options: GetDashboardQualitySummaryOptions = {},
): Promise<DashboardQualitySummaryData> {
  const query = new URLSearchParams()
  if (options.field) query.set('field', options.field)
  if (options.level) query.set('level', options.level)
  if (options.jobStatus) query.set('job_status', options.jobStatus)
  if (options.rubricVersion) query.set('rubric_version', options.rubricVersion)

  const suffix = query.toString()
  return apiRequest<DashboardQualitySummaryData>(
    suffix ? `/dashboard/quality-summary?${suffix}` : '/dashboard/quality-summary',
    { signal: options.signal },
  )
}

export type GetDashboardAttentionItemsOptions = Signal & {
  kind?: string
  minSeverity?: string
  field?: string
  level?: string
  page?: number
  pageSize?: number
}

export function getDashboardAttentionItems(
  options: GetDashboardAttentionItemsOptions = {},
): Promise<DashboardAttentionData> {
  const query = new URLSearchParams()
  if (options.kind) query.set('kind', options.kind)
  query.set('min_severity', options.minSeverity ?? 'minor')
  if (options.field) query.set('field', options.field)
  if (options.level) query.set('level', options.level)
  query.set('page', String(options.page ?? 1))
  query.set('page_size', String(options.pageSize ?? 6))

  return apiRequest<DashboardAttentionData>(
    `/dashboard/attention-items?${query.toString()}`,
    { signal: options.signal },
  )
}

export function getDashboardEvaluationSummary(
  options: Signal = {},
): Promise<DashboardEvaluationSummaryData> {
  return apiRequest<DashboardEvaluationSummaryData>(
    '/dashboard/evaluation-summary',
    { signal: options.signal },
  )
}

export type GetDashboardRoleGrowthOptions = Signal & {
  window: TimeWindow
  field?: string
  level?: string
  page?: number
  pageSize?: number
}

export function getDashboardRoleGrowth(
  options: GetDashboardRoleGrowthOptions,
): Promise<DashboardRoleGrowthData> {
  const query = new URLSearchParams()
  withWindow(query, options.window)
  if (options.field) query.set('field', options.field)
  if (options.level) query.set('level', options.level)
  query.set('page', String(options.page ?? 1))
  query.set('page_size', String(options.pageSize ?? 6))

  return apiRequest<DashboardRoleGrowthData>(
    `/dashboard/role-growth?${query.toString()}`,
    { signal: options.signal },
  )
}

export type GetDashboardRoleGrowthBySourceOptions = Signal & {
  window: TimeWindow
  field?: string
  level?: string
  jobLimit?: number
}

/**
 * 按来源拆开的份额变化。
 *
 * 与 `getDashboardRoleGrowth` 的去重口径不同（响应里的 `dedupe_basis` 会说明），
 * 两个接口的数字不能相加，也不能互相校验。这是一张透视表，不分页。
 */
export function getDashboardRoleGrowthBySource(
  options: GetDashboardRoleGrowthBySourceOptions,
): Promise<DashboardRoleGrowthBySourceData> {
  const query = new URLSearchParams()
  withWindow(query, options.window)
  if (options.field) query.set('field', options.field)
  if (options.level) query.set('level', options.level)
  query.set('job_limit', String(options.jobLimit ?? 10))

  return apiRequest<DashboardRoleGrowthBySourceData>(
    `/dashboard/role-growth-by-source?${query.toString()}`,
    { signal: options.signal },
  )
}

export type GetDashboardPostingTrendOptions = Signal & {
  window: TimeWindow
  bucket?: 'day' | 'week' | 'month'
  timezone?: string
  field?: string
  level?: string
  /**
   * 默认 `published`：只统计站点自己给了发布时间的帖子，是唯一能叫「市场发布
   * 节奏」的口径。`collected` 是我们的采集节奏。服务端不提供两者的合成轴。
   */
  timeBasis?: PostingTimeBasis
}

export function getDashboardPostingTrend(
  options: GetDashboardPostingTrendOptions,
): Promise<DashboardPostingTrendData> {
  const query = new URLSearchParams()
  withWindow(query, options.window)
  query.set('bucket', options.bucket ?? 'day')
  query.set('timezone', options.timezone ?? 'Asia/Shanghai')
  if (options.field) query.set('field', options.field)
  if (options.level) query.set('level', options.level)
  query.set('time_basis', options.timeBasis ?? 'published')

  return apiRequest<DashboardPostingTrendData>(
    `/dashboard/posting-trend?${query.toString()}`,
    { signal: options.signal },
  )
}

export type GetDashboardCleaningValidationOptions = Signal & {
  window: TimeWindow
  sourceId?: string
}

export function getDashboardCleaningValidation(
  options: GetDashboardCleaningValidationOptions,
): Promise<DashboardCleaningValidationData> {
  const query = new URLSearchParams()
  withWindow(query, options.window)
  if (options.sourceId) query.set('source_id', options.sourceId)

  return apiRequest<DashboardCleaningValidationData>(
    `/dashboard/cleaning-validation?${query.toString()}`,
    { signal: options.signal },
  )
}
