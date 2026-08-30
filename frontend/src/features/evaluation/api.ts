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
