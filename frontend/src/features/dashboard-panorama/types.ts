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
 * 条目字段未经运行时确认：契约示例与本地真实服务当前都返回 `items: []`，
 * 无法从证据判断具体键名，因此全部按可选 + 可空声明，渲染层缺什么显示 `—`。
 * 后端产出真实条目后应按实际响应收紧本类型，不要反过来让页面迁就猜测。
 */
export type DashboardRoleGrowthItem = {
  role_key?: string | null
  name?: string | null
  field?: string | null
  field_name?: string | null
  level?: string | null
  trend?: RoleGrowthTrend | null
  current_count?: number | null
  baseline_count?: number | null
  current_share?: number | null
  baseline_share?: number | null
  share_delta?: number | null
  /** `null` + `trend: 'new'` 表示基期为零的新出现岗位，不计算无穷增长率。 */
  growth_rate?: number | null
  source_count?: number | null
  company_count?: number | null
  significant?: boolean | null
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
