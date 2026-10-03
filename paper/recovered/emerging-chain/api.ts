/**
 * 新兴岗位发现（赛题核心功能①：识别市场上正在萌芽、尚未被标准化的新岗位）。
 *
 * 后端三条路由此前前端一条都没接：`POST /emerging-jobs/analyze` 跑一轮聚类发现，
 * `GET /emerging-jobs/candidates` 读候选池，`PATCH /emerging-jobs/candidates/{id}`
 * 记录人工复核结论。界面上唯一存在的入口是 `POST /emerging-jobs/generate`
 * ——那是「用自然语言描述生成一个岗位」，属于人工输入，不是数据驱动的发现。
 *
 * 两者的边界要一直守住：generate 直接发布进岗位库，analyze 只产出待复核候选。
 */
import { apiRequest } from '../../api/client.ts'

const analyzePath = '/emerging-jobs/analyze'
const candidatesPath = '/emerging-jobs/candidates'

/** 后端 enum：draft/needs_review/approved/rejected/published。 */
export type EmergingRoleStatus =
  | 'draft'
  | 'needs_review'
  | 'approved'
  | 'rejected'
  | 'published'

export type EmergingRoleAnalyzeInput = {
  noveltyThreshold?: number | undefined
  minClusterMembers?: number | undefined
}

export type EmergingRoleAnalyzeData = {
  discovery_run_id: string
  analysis_version: string
  novelty_threshold: number
  min_cluster_members: number
  /** 参与本轮分析的已发布岗位数。 */
  listed_count: number
  /** 其中被判为「新颖」的岗位数。 */
  novel_count: number
  cluster_count: number
  candidate_count: number
}

export type EmergingRoleSkill = {
  skill_id: string
  name: string
  requirement_type: string
  weight: number
  member_count: number
}

export type EmergingRoleMember = {
  job_id: string
  name: string
  field: string
  novelty: number
  weight: number
}

export type EmergingRoleCandidateSummary = {
  candidate_id: string
  discovery_run_id: string
  name: string
  field_hint: string | null
  summary: string
  novelty: number
  coherence: number
  member_count: number
  status: EmergingRoleStatus
  growing_share: number
  dynamic_evaluated_skills: number
  dynamic_sample_available: boolean
}

export type EmergingRoleCandidateDetail = EmergingRoleCandidateSummary & {
  /** 岗位五要素之「核心职责」：由成员岗位版本聚合，最多 8 条，可能为空数组。 */
  core_responsibilities: string[]
  /** 岗位五要素之「典型行业应用场景」：最多 5 条，可能为空数组。 */
  application_scenarios: string[]
  members: EmergingRoleMember[]
  skills: EmergingRoleSkill[]
}

export type EmergingRolePage = {
  items: EmergingRoleCandidateSummary[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type ListEmergingRoleCandidatesOptions = {
  page?: number | undefined
  pageSize?: number | undefined
  signal?: AbortSignal | undefined
}

export type EmergingRoleCandidateEditInput = {
  name?: string | undefined
  summary?: string | undefined
  status?: EmergingRoleStatus | undefined
}

export function buildCandidatesPath(
  options: ListEmergingRoleCandidatesOptions = {},
): string {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })
  return `${candidatesPath}?${query.toString()}`
}

export function buildCandidatePath(candidateId: string): string {
  return `${candidatesPath}/${encodeURIComponent(candidateId)}`
}

/**
 * 跑一轮发现分析。后端是**同步**返回运行摘要的（不是排队任务），所以调用方
 * 拿到结果就可以直接刷新候选列表，不需要轮询。
 */
export function analyzeEmergingRoles(
  input: EmergingRoleAnalyzeInput = {},
  signal?: AbortSignal,
): Promise<EmergingRoleAnalyzeData> {
  const body: Record<string, number> = {}
  if (input.noveltyThreshold !== undefined) {
    body.novelty_threshold = input.noveltyThreshold
  }
  if (input.minClusterMembers !== undefined) {
    body.min_cluster_members = input.minClusterMembers
  }

  return apiRequest<EmergingRoleAnalyzeData>(analyzePath, {
    method: 'POST',
    body: JSON.stringify(body),
    signal,
  })
}

export function listEmergingRoleCandidates(
  options: ListEmergingRoleCandidatesOptions = {},
): Promise<EmergingRolePage> {
  return apiRequest<EmergingRolePage>(buildCandidatesPath(options), {
    signal: options.signal,
  })
}

export function getEmergingRoleCandidate(
  candidateId: string,
  signal?: AbortSignal,
): Promise<EmergingRoleCandidateDetail> {
  return apiRequest<EmergingRoleCandidateDetail>(buildCandidatePath(candidateId), {
    signal,
  })
}

/**
 * 记录人工复核。只发送真正改动的字段：后端把三个字段都当作可选的部分更新，
 * 把未改动的原值回传会让审计记录里出现假的「修改」。
 */
export function editEmergingRoleCandidate(
  candidateId: string,
  input: EmergingRoleCandidateEditInput,
  signal?: AbortSignal,
): Promise<EmergingRoleCandidateDetail> {
  const body: Record<string, string> = {}
  if (input.name !== undefined) body.name = input.name
  if (input.summary !== undefined) body.summary = input.summary
  if (input.status !== undefined) body.status = input.status

  return apiRequest<EmergingRoleCandidateDetail>(buildCandidatePath(candidateId), {
    method: 'PATCH',
    body: JSON.stringify(body),
    signal,
  })
}
