/**
 * 确定性评测（赛题「可验证性」：测试方案 + 可量化指标 + 失败样例）。
 *
 * 后端四条路由此前前端一条都没接，评测结论只存在于 CLI 输出和离线产物里，系统内看不到。
 *
 * 契约有一个必须让界面顺着来的形状：**没有 `GET /evaluation/runs` 列表**。
 * 只能按 run_id 单查，所以 run id 必须进 URL——否则刷新一次就再也找不回刚跑的那次评测。
 */
import { apiRequest } from '../../api/client.ts'

const datasetsPath = '/evaluation/datasets'
const runsPath = '/evaluation/runs'

export type EvaluationType =
  | 'jd_parsing'
  | 'resume_extraction'
  | 'matching'
  | 'graph_schema'
  | 'evolution'

export type EvaluationDatasetStatus = 'ready' | 'archived'

export type EvaluationRunStatus =
  | 'pending'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled'

export type EvaluationDataset = {
  dataset_id: string
  dataset_name: string
  evaluation_type: EvaluationType
  dataset_version: string
  prediction_model_version: string
  description: string | null
  sample_count: number
  status: EvaluationDatasetStatus
  /** 数据集不可变的凭据：同一个 sha256 才谈得上「同一份语料」。 */
  content_sha256: string
  created_at: string
}

export type EvaluationDatasetPage = {
  items: EvaluationDataset[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type EvaluationRun = {
  run_id: string
  evaluation_type: EvaluationType
  dataset_id: string
  model_version: string
  status: EvaluationRunStatus
  /** 指标名 → 实测值，键由 metric_policy_version 决定，前端不猜。 */
  metrics: Record<string, number>
  thresholds: Record<string, number>
  primary_metric: string
  metric_policy_version: string
  sample_count: number
  passed: boolean | null
  error_message: string | null
  failed_cases_url: string
  started_at: string | null
  finished_at: string | null
  created_at: string
}

export type EvaluationFailure = {
  failure_id: string
  run_id: string
  case_id: string
  input_summary: string
  expected: Record<string, unknown>
  actual: Record<string, unknown>
  error_type: string
  note: string | null
  created_at: string
}

export type EvaluationFailurePage = {
  items: EvaluationFailure[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type ListEvaluationDatasetsOptions = {
  page?: number | undefined
  pageSize?: number | undefined
  datasetType?: EvaluationType | undefined
  signal?: AbortSignal | undefined
}

export type CreateEvaluationRunInput = {
  datasetId: string
  evaluationType: EvaluationType
  modelVersion: string
  thresholds?: Record<string, number> | undefined
  notes?: string | undefined
}

export function buildDatasetsPath(
  options: ListEvaluationDatasetsOptions = {},
): string {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })
  if (options.datasetType) query.set('dataset_type', options.datasetType)
  return `${datasetsPath}?${query.toString()}`
}

export function buildRunPath(runId: string): string {
  return `${runsPath}/${encodeURIComponent(runId)}`
}

export function buildRunFailuresPath(
  runId: string,
  options: { page?: number | undefined; pageSize?: number | undefined } = {},
): string {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })
  return `${buildRunPath(runId)}/failures?${query.toString()}`
}

export function listEvaluationDatasets(
  options: ListEvaluationDatasetsOptions = {},
): Promise<EvaluationDatasetPage> {
  return apiRequest<EvaluationDatasetPage>(buildDatasetsPath(options), {
    signal: options.signal,
  })
}

/**
 * 发起一次评测。
 *
 * 返回的是 `TaskAcceptedResponse`，但后端把 `task_id` 填的就是 `run_id`
 * （见 routers/evaluation.py 的 `api_success({"task_id": run.run_id, ...})`），
 * 所以拿它直接去查 run。这个等价关系写在这里，免得调用方各自去猜。
 */
export async function createEvaluationRun(
  input: CreateEvaluationRunInput,
  signal?: AbortSignal,
): Promise<{ runId: string; status: EvaluationRunStatus }> {
  const body: Record<string, unknown> = {
    dataset_id: input.datasetId,
    evaluation_type: input.evaluationType,
    model_version: input.modelVersion,
  }
  if (input.thresholds) body.thresholds = input.thresholds
  if (input.notes) body.notes = input.notes

  const accepted = await apiRequest<{
    task_id: string
    status: EvaluationRunStatus
  }>(runsPath, { method: 'POST', body: JSON.stringify(body), signal })

  return { runId: accepted.task_id, status: accepted.status }
}

export function getEvaluationRun(
  runId: string,
  signal?: AbortSignal,
): Promise<EvaluationRun> {
  return apiRequest<EvaluationRun>(buildRunPath(runId), { signal })
}

export function listEvaluationFailures(
  runId: string,
  options: {
    page?: number | undefined
    pageSize?: number | undefined
    signal?: AbortSignal | undefined
  } = {},
): Promise<EvaluationFailurePage> {
  return apiRequest<EvaluationFailurePage>(
    buildRunFailuresPath(runId, options),
    { signal: options.signal },
  )
}

export const evaluationTypeLabels: Record<EvaluationType, string> = {
  jd_parsing: 'JD 解析',
  resume_extraction: '简历提取',
  matching: '人岗匹配',
  graph_schema: '图谱结构',
  evolution: '岗位演化',
}

export const evaluationRunStatusLabels: Record<EvaluationRunStatus, string> = {
  pending: '排队中',
  running: '运行中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

/** 只有非终态才值得继续轮询。 */
export function isEvaluationRunActive(status: EvaluationRunStatus): boolean {
  return status === 'pending' || status === 'running'
}

/*
 * ---------------------------------------------------------------------------
 * 真实验收管线（XH-202621）。评测页现在接的是这一组：三个按钮（JD 解析 / 简历解析 /
 * 人岗匹配）各派一次 worker 运行，真调生产抽取器跑冻结金标，再用冻结语义评分器判分。
 * 上面「对已登记数据集重算分」的旧契约仍然有效，只是页面不再以它为主。
 * ---------------------------------------------------------------------------
 */
const acceptancePath = '/evaluation/acceptance'

export type AcceptancePhase = 'jd' | 'resume' | 'matching'

export type AcceptanceRunStatus = 'pending' | 'running' | 'succeeded' | 'failed'

export type AcceptanceModelOption = {
  id: string
  label: string
}

export type AcceptancePhaseCapability = {
  phase: AcceptancePhase
  label: string
  description: string
  total_cases: number
  metric_name: string
  threshold: number
  profile_scenario: string
  default_model: string | null
  default_concurrency: number
  /** 只包含该场景同一 provider 下已启用的模型；换不了凭据和端点。 */
  available_models: AcceptanceModelOption[]
  active_run_id: string | null
  /** 阶段实际读取的冻结包；未配置阶段级路由时与全局数据集一致。 */
  dataset_id?: string | null
  dataset_version?: string | null
}

export type AcceptanceCapabilities = {
  dataset_available: boolean
  dataset_id: string | null
  dataset_version: string | null
  data_nature: string | null
  policy_version: string
  sample_limits: number[]
  max_concurrency: number
  unavailable_reason: string | null
  phases: AcceptancePhaseCapability[]
}

export type AcceptancePhaseProgress = {
  phase: AcceptancePhase
  finished: number
  total: number
  succeeded: number
  failed: number
}

export type AcceptanceRun = {
  run_id: string
  phase: AcceptancePhase
  status: AcceptanceRunStatus
  sample_limit: number | null
  concurrency: number
  /** 抽样运行的成绩只覆盖前 N 条样本，界面必须明确标注，不能当正式成绩引用。 */
  is_sampled: boolean
  total_cases: number
  completed_cases: number
  failed_cases: number
  progress: AcceptancePhaseProgress[]
  profile_scenario: string
  requested_model: string | null
  effective_model: string | null
  dataset_id: string
  dataset_version: string
  taxonomy_sha256: string
  primary_metric: string
  metric_policy_version: string
  /** 全是 0–1 的比率；计数类字段（sample_count 等）后端不会放进来。 */
  metrics: Record<string, number>
  thresholds: Record<string, number>
  passed: boolean | null
  error_message: string | null
  attempt_count: number
  requested_by: string | null
  started_at: string | null
  finished_at: string | null
  created_at: string
  updated_at: string
}

export type AcceptanceFailureCase = {
  case_id: string
  score: number | null
  components: Record<string, number>
  missing_prediction: boolean
  error_type: string | null
  error: string | null
}

export type AcceptanceRunDetail = AcceptanceRun & {
  report: Record<string, unknown> | null
  failures: AcceptanceFailureCase[]
  unmapped_diagnostics: Record<string, string>[]
  prediction_sha256: Record<string, string>
  llm_profile: Record<string, unknown>
}

export type AcceptanceRunPage = {
  items: AcceptanceRun[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type ListAcceptanceRunsOptions = {
  page?: number | undefined
  pageSize?: number | undefined
  phase?: AcceptancePhase | undefined
  signal?: AbortSignal | undefined
}

export type CreateAcceptanceRunInput = {
  phase: AcceptancePhase
  /** 留空为全量；填了就只取前 N 条并标注为抽样。 */
  sampleLimit?: number | null | undefined
  /** 留空沿用该阶段场景的默认模型；填了必须在 available_models 里。 */
  model?: string | null | undefined
  /** 单次评测内部同时处理的样本数，后端限制为 1–40。 */
  concurrency?: number | null | undefined
}

export function buildAcceptanceRunsPath(
  options: ListAcceptanceRunsOptions = {},
): string {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })
  if (options.phase) query.set('phase', options.phase)
  return `${acceptancePath}/runs?${query.toString()}`
}

export function buildAcceptanceRunPath(runId: string): string {
  return `${acceptancePath}/runs/${encodeURIComponent(runId)}`
}

export function getAcceptanceCapabilities(
  signal?: AbortSignal,
): Promise<AcceptanceCapabilities> {
  return apiRequest<AcceptanceCapabilities>(`${acceptancePath}/capabilities`, { signal })
}

export function createAcceptanceRun(
  input: CreateAcceptanceRunInput,
  signal?: AbortSignal,
): Promise<AcceptanceRun> {
  const body: Record<string, unknown> = { phase: input.phase }
  if (input.sampleLimit != null) body.sample_limit = input.sampleLimit
  if (input.model) body.model = input.model
  if (input.concurrency != null) body.concurrency = input.concurrency
  return apiRequest<AcceptanceRun>(`${acceptancePath}/runs`, {
    method: 'POST',
    body: JSON.stringify(body),
    signal,
  })
}

export function listAcceptanceRuns(
  options: ListAcceptanceRunsOptions = {},
): Promise<AcceptanceRunPage> {
  return apiRequest<AcceptanceRunPage>(buildAcceptanceRunsPath(options), {
    signal: options.signal,
  })
}

export function getAcceptanceRun(
  runId: string,
  signal?: AbortSignal,
): Promise<AcceptanceRunDetail> {
  return apiRequest<AcceptanceRunDetail>(buildAcceptanceRunPath(runId), { signal })
}

export const acceptancePhaseLabels: Record<AcceptancePhase, string> = {
  jd: 'JD 解析',
  resume: '简历解析',
  matching: '人岗匹配',
}

export const acceptancePhaseLabelsEn: Record<AcceptancePhase, string> = {
  jd: 'JD parsing',
  resume: 'Resume parsing',
  matching: 'Job matching',
}

export const acceptanceRunStatusLabels: Record<AcceptanceRunStatus, string> = {
  pending: '排队中',
  running: '运行中',
  succeeded: '已完成',
  failed: '失败',
}

export const acceptanceRunStatusLabelsEn: Record<AcceptanceRunStatus, string> = {
  pending: 'Queued',
  running: 'Running',
  succeeded: 'Completed',
  failed: 'Failed',
}

/** 排队中和运行中都要继续轮询进度。 */
export function isAcceptanceRunActive(status: AcceptanceRunStatus): boolean {
  return status === 'pending' || status === 'running'
}
