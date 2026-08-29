/**
 * Dashboard 面板的响应类型。
 *
 * 字段以 `contracts/api/examples/dashboard-*.json` 的结构和本地真实服务的运行时
 * 响应为准；示例里的数值只用于确认结构，不进入运行时代码。可空字段一律保留
 * `| null`，让页面在渲染层做诚实降级，而不是在类型层假装数据一定存在。
 */

import type { JsonObject } from '../graphs/types.ts'

/** 服务端统一的「比率 + 分子/分母」形状。分母为 0 时 value 为 null。 */
export type MetricRatio = {
  value: number | null
  numerator: number
  denominator: number
}

/* ---------------------------------------------------------------- 图谱 ---- */

export type DashboardGraphNodeType = 'job' | 'field' | 'skill'

export type DashboardGraphNode = {
  node_id: string
  node_type: DashboardGraphNodeType
  label: string
  field: string | null
  level: string | null
  category: string | null
  properties: JsonObject
}

export type DashboardGraphEdgeType = 'belongs_to_field' | 'requires' | 'prefers'

export type DashboardGraphEdge = {
  edge_id: string
  source_node_id: string
  target_node_id: string
  edge_type: DashboardGraphEdgeType
  weight: number | null
  confidence: number | null
  properties: JsonObject
}

/**
 * `returned_*` 是本次请求实际返回的规模，`total_*` 是库内全量规模。两者必须分开
 * 展示，否则被 job_limit / edge_limit 截断的子图会被误读成全量图谱。
 */
export type DashboardGraphStats = {
  returned_job_count: number
  returned_field_count: number
  returned_skill_count: number
  returned_edge_count: number
  total_job_count: number
  total_skill_count: number
  total_edge_count: number
}

export type DashboardGraphData = {
  as_of: string
  field: string | null
  level: string | null
  category: string | null
  job_limit: number
  edge_limit: number
  truncated: boolean
  nodes: DashboardGraphNode[]
  edges: DashboardGraphEdge[]
  stats: DashboardGraphStats
}

/* ------------------------------------------------------------ 采集动态 ---- */

export type DashboardDynamicsBucket = {
  start: string
  end: string
  /** 末尾桶通常尚未走完，图表和表格都要标出来。 */
  complete: boolean
  run_count: number
  succeeded: number
  failed: number
  items_discovered: number
  new_candidates: number
  new_jobs_created: number
  failed_items: number
  first_discovered_count: number
}

export type DashboardDynamicsData = {
  as_of: string
  scope: {
    from: string
    to: string
    bucket: string
    timezone: string
    source_id: string | null
    include_maintenance: boolean
    included_run_types: string[]
  }
  source_snapshot: {
    registered_count: number
    crawl_enabled_count: number
    collection_ready_count: number
    collection_ready_definition_version: string
    latest_discovery_at: string | null
  }
  runs: {
    total: number
    by_status: Record<string, number>
    pages_fetched: number
    items_discovered: number
    known_items: number
    new_candidates: number
    new_jobs_created: number
    failed_items: number
    success_rate: MetricRatio
  }
  records: {
    first_discovered_count: number
    linked_job_count: number
    status_counts: Record<string, number>
    link_rate: MetricRatio
  }
  backlog: {
    total: number
    status_counts: Record<string, number>
  }
  buckets: DashboardDynamicsBucket[]
}

/* ------------------------------------------------------------ 岗位质量 ---- */

export type DashboardQualityDimension = {
  key: string
  mean: number | null
  sum: number
  denominator: number
  population_denominator: number
  finding_count: number
  by_severity: Record<string, number>
}

export type DashboardQualitySummaryData = {
  as_of: string
  rubric_version: string
  score_policy_version: string
  population_definition: string
  population: {
    current_job_versions: number
    missing_evaluation: number
    scored: number
    partial: number
    not_assessed: number
    expired: number
  }
  evaluation_coverage: MetricRatio
  /** 岗位质量评分，不是解析准确率；denominator 是被打分的岗位版本数。 */
  overall_score: {
    mean: number | null
    sum: number
    denominator: number
  }
  dimensions: DashboardQualityDimension[]
}

/* ------------------------------------------------------------ 待关注项 ---- */

export type AttentionSeverity = 'info' | 'minor' | 'major' | 'critical'

export type AttentionKind =
  | 'source_health'
  | 'discovery_run_failure'
  | 'import_review'
  | 'candidate_failure'
  | 'extraction_failure'
  | 'quality_evaluation'
  | 'quality_finding'

export type DashboardAttentionItem = {
  item_id: string
  kind: AttentionKind
  rule_code: string
  policy_version: string
  severity: AttentionSeverity
  resource_type: string
  resource_id: string
  source_id: string | null
  run_id: string | null
  job_id: string | null
  evaluation_id: string | null
  dimension: string | null
  title: string
  summary: string
  remediation: string
  observed_at: string
  affected_count: number
}

export type DashboardAttentionData = {
  as_of: string
  summary: {
    total: number
    by_kind: Record<string, number>
    by_severity: Record<string, number>
  }
  items: DashboardAttentionItem[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

/* -------------------------------------------------------------- 评测 ------ */

export type EvaluationType = 'jd_parsing' | 'resume_extraction' | 'matching'

/** `unavailable` 表示尚无可复算评测，不能渲染成 0%。 */
export type EvaluationStatus = 'certified' | 'below_threshold' | 'unavailable'

export type DashboardEvaluationItem = {
  evaluation_type: EvaluationType
  status: EvaluationStatus
  primary_metric: string
  value: number | null
  numerator: number
  denominator: number
  metrics: Record<string, number>
  thresholds: Record<string, number>
  sample_count: number
  dataset_id: string | null
  run_id: string | null
  model_version: string | null
  metric_policy_version: string | null
  evaluated_at: string | null
}

export type DashboardEvaluationSummaryData = {
  as_of: string
  items: DashboardEvaluationItem[]
}

/* ---------------------------------------------------------- 岗位增长 ------ */

export type RoleGrowthTrend = 'new' | 'growing' | 'stable' | 'declining'

/**
 * 键名以 `backend/src/artifex/api/schemas/dashboard.py` 的 `DashboardRoleGrowthItem`
 * 为准，并与 `contracts/api/examples/dashboard-role-growth.json` 里的真实条目逐字段对齐。
 *
 * 后端模型是 `extra="forbid"` 的严格模型，除 `growth_rate` 与 `change_p_value`
 * 明确可空外，其余字段一定存在，因此这里全部按必填声明，不再用可选 + `—` 兜底。
 */
export type DashboardRoleGrowthItem = {
  /** 标准岗位 ID，可用于跳转岗位库详情。 */
  job_id: string
  job_name: string
  field: string
  level: string
  baseline_count: number
  current_count: number
  /** 0..1 的份额，分母是同筛选条件下全体去重帖数。 */
  baseline_share: number
  current_share: number
  /** 份额差，同样是 0..1 的比例；渲染成百分点要乘 100。 */
  delta_pp: number
  /** `null` + `trend: 'new'` 表示基期为零的新出现岗位，不计算无穷增长率。 */
  growth_rate: number | null
  trend: RoleGrowthTrend
  /**
   * 双比例 z 检验的 p 值；两窗口总体样本不足 `minimum_window_sample` 时为 `null`。
   * 服务端没有做多重比较校正，一次返回的岗位越多，假阳性越多——展示显著性时
   * 必须同时把 p 值和最小样本量摆出来。
   */
  change_p_value: number | null
  change_significant: boolean
  /** 支撑该岗位本期计数的去重来源数与公司数。 */
  support_source_count: number
  support_company_count: number
}

export type DashboardRoleGrowthData = {
  as_of: string
  baseline_window: { from: string, to: string }
  current_window: { from: string, to: string }
  baseline_total: number
  current_total: number
  minimum_window_sample: number
  items: DashboardRoleGrowthItem[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

/* -------------------------------------------------------- 清洗与验证 ------ */

export type DashboardCleaningMetric = {
  /** 服务端目前使用 `available` / `unavailable`，保留字符串以免新增状态被吞掉。 */
  status: string
  value: number | null
  numerator: number
  denominator: number
  definition_version: string
  source_run_id: string | null
}

export type DashboardCleaningValidationData = {
  as_of: string
  window: { from: string, to: string }
  source_id: string | null
  raw_record_count: number
  cleaning_coverage: DashboardCleaningMetric
  duplicate_record_rate: DashboardCleaningMetric
  duplicate_segment_rate: DashboardCleaningMetric
  schema_evidence_valid_rate: DashboardCleaningMetric
  cross_source_coverage: DashboardCleaningMetric
  cross_source_field_agreement: DashboardCleaningMetric
  repeat_extraction_consistency: DashboardCleaningMetric
}
