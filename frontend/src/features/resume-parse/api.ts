import { apiRequest } from '../../api/client.ts'
import { deleteResume, getResume } from '../candidate-workflow/api.ts'
import type { ResumeDetail } from '../candidate-workflow/types.ts'
import { toReviewResume } from './adapters.ts'
import { resolveBrowserTimeZone } from './format.ts'
import type {
  AddReviewSkillInput,
  AddReviewSkillResult,
  AddReviewProfileItemInput,
  ConfirmResumeResult,
  CreateMatchReportResult,
  GraphJobPage,
  LearningPlanResult,
  MatchReport,
  ParseQueuePage,
  ParseQueueStatus,
  ParseSettings,
  ReparseResumeResult,
  ResumeEditInput,
  ResumeVersionMutation,
  ReviewPatchInput,
  ReviewPatchResult,
  ReviewResume,
  TalentPage,
  TalentProfile,
  TalentVersion,
  TodayStats,
  UploadReceipt,
} from './types.ts'

export type GetParseQueueOptions = {
  status?: ParseQueueStatus | 'all'
  keyword?: string
  page?: number
  pageSize?: number
  signal?: AbortSignal
}

export async function getParseQueue(
  options: GetParseQueueOptions = {},
): Promise<ParseQueuePage> {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })
  if (options.status && options.status !== 'all') {
    query.set('status', options.status)
  }
  if (options.keyword?.trim()) query.set('keyword', options.keyword.trim())
  return apiRequest<ParseQueuePage>(
    `/resume-workbench/queue?${query.toString()}`,
    { signal: options.signal },
  )
}

/**
 * 今日概览。必须带上浏览器时区：服务端用它划自然日，而队列时间是按浏览器本地
 * 时区渲染的，不传就等于让两个口径各走各的（见 resolveBrowserTimeZone）。
 */
export async function getTodayStats(signal?: AbortSignal): Promise<TodayStats> {
  const timezone = resolveBrowserTimeZone()
  const query = timezone
    ? `?${new URLSearchParams({ timezone }).toString()}`
    : ''
  return apiRequest<TodayStats>(
    `/resume-workbench/stats/today${query}`,
    { signal },
  )
}

type BackendUploadReceipt = {
  accepted?: number | Array<{
    id?: string
    resume_id: string
    file_name: string
    parse_status?: 'pending' | 'running'
    status?: 'waiting' | 'parsing' | 'pending' | 'running'
  }>
  items?: Array<{
    id?: string
    resume_id?: string
    file_name: string
    parse_status?: 'pending' | 'running'
    status?: 'waiting' | 'parsing' | 'pending' | 'running'
  }>
  rejected?: Array<{ file_name: string; reason: string }>
  resume_id?: string
  file_name?: string
}

/** 批量上传与本次解析设置同一个 multipart 请求提交。 */
export async function uploadParseFiles(
  files: File[],
  settings: ParseSettings,
  signal?: AbortSignal,
): Promise<UploadReceipt> {
  const body = new FormData()
  for (const file of files) body.append('files', file, file.name)
  body.append('settings', JSON.stringify({
    normalize_skills: settings.normalize_skills,
    hallucination_guard: settings.hallucination_guard,
  }))
  const result = await apiRequest<BackendUploadReceipt>('/resumes/parse', {
    method: 'POST',
    body,
    signal,
  })
  const accepted = Array.isArray(result.accepted)
    ? result.accepted.length
    : typeof result.accepted === 'number'
      ? result.accepted
      : result.resume_id
        ? 1
        : files.length
  const rawItems = Array.isArray(result.accepted)
    ? result.accepted
    : result.items ?? (result.resume_id
      ? [{ resume_id: result.resume_id, file_name: result.file_name ?? files[0]?.name ?? '', parse_status: 'pending' as const }]
      : [])
  return {
    accepted,
    items: rawItems.flatMap((item) => {
      const resumeId = item.resume_id ?? item.id
      if (!resumeId) return []
      return [{
      resume_id: resumeId,
      file_name: item.file_name,
      parse_status:
        item.parse_status === 'running' || item.status === 'running' || item.status === 'parsing'
          ? 'running'
          : 'pending',
    }]
    }),
    rejected: result.rejected ?? [],
  }
}

export type ReviewNeighbours = { prev_id: string | null; next_id: string | null }

/** @deprecated 旧校对页已从产品流程移除，仅供历史链接的只读兼容层调用。 */
export async function getReviewNeighbours(
  resumeId: string,
  signal?: AbortSignal,
): Promise<ReviewNeighbours> {
  void resumeId
  void signal
  return { prev_id: null, next_id: null }
}

export async function getReviewResume(
  resumeId: string,
  signal?: AbortSignal,
): Promise<ReviewResume> {
  const [detail, neighbours] = await Promise.all([
    getResume(resumeId, signal),
    getReviewNeighbours(resumeId, signal),
  ])
  return toReviewResume(
    detail,
    0,
    neighbours.prev_id,
    neighbours.next_id,
  )
}

/**
 * 只有当调用方明确给出版本号时才发送 expected_revision。省略该键等于放弃冲突
 * 检测，发送 null 会被后端的严格请求模型拒收，两者都不能当成默认行为。
 */
function withExpectedRevision<T extends { expected_revision?: number | null }>(
  input: T,
): Omit<T, 'expected_revision'> & { expected_revision?: number } {
  const { expected_revision: revision, ...rest } = input
  return typeof revision === 'number'
    ? { ...rest, expected_revision: revision }
    : rest
}

/**
 * 取一页简历预览底图。
 *
 * 必须走 fetch 而不是 `<img src>`：图片端点受工作区隔离保护，需要
 * X-Workspace-ID 头，而 img 标签带不上自定义头。调用方负责在卸载时
 * revokeObjectURL。
 */
export async function fetchResumePageImage(
  resumeId: string,
  pageNo: number,
  signal?: AbortSignal,
): Promise<Blob> {
  // 不要写 apiRequest<Blob>：显式类型参数会把重载解析钉到 json 那一个。
  return apiRequest(
    `/resumes/${encodeURIComponent(resumeId)}/pages/${pageNo}/image`,
    { responseType: 'blob', signal },
  )
}

export async function patchReviewItem(
  resumeId: string,
  input: ReviewPatchInput,
  signal?: AbortSignal,
): Promise<ReviewPatchResult> {
  const result = await apiRequest<ReviewPatchResult>(
    `/resumes/${encodeURIComponent(resumeId)}/fields`,
    {
      method: 'PATCH',
      body: JSON.stringify(withExpectedRevision(input)),
      signal,
    },
  )
  return result
}

export async function addReviewProfileItem(
  resumeId: string,
  input: AddReviewProfileItemInput,
  signal?: AbortSignal,
): Promise<ReviewPatchResult> {
  return apiRequest<ReviewPatchResult>(
    `/resumes/${encodeURIComponent(resumeId)}/profile-items`,
    {
      method: 'POST',
      body: JSON.stringify(withExpectedRevision(input)),
      signal,
    },
  )
}

export async function addReviewSkill(
  resumeId: string,
  input: AddReviewSkillInput,
  signal?: AbortSignal,
): Promise<AddReviewSkillResult> {
  const result = await apiRequest<AddReviewSkillResult>(
    `/resumes/${encodeURIComponent(resumeId)}/skills`,
    {
      method: 'POST',
      body: JSON.stringify(withExpectedRevision(input)),
      signal,
    },
  )
  return result
}

export async function confirmResume(
  resumeId: string,
  expectedRevision?: number | null,
  signal?: AbortSignal,
): Promise<ConfirmResumeResult> {
  // confirm 同样参与乐观并发：期间有人改过校对内容就必须失败，而不是把
  // 一份已经变化的简历直接入库。
  const query =
    typeof expectedRevision === 'number'
      ? `?expected_revision=${encodeURIComponent(String(expectedRevision))}`
      : ''
  const result = await apiRequest<ConfirmResumeResult>(
    `/resumes/${encodeURIComponent(resumeId)}/confirm${query}`,
    { method: 'POST', signal },
  )
  return result
}

export async function retryParseItem(
  resumeId: string,
  signal?: AbortSignal,
): Promise<void> {
  await apiRequest(`/resumes/${encodeURIComponent(resumeId)}/retry`, {
    method: 'POST',
    responseType: 'empty',
    signal,
  })
}

export async function cancelParseItem(
  resumeId: string,
  signal?: AbortSignal,
): Promise<void> {
  await apiRequest(`/resumes/${encodeURIComponent(resumeId)}/cancel`, {
    method: 'POST',
    responseType: 'empty',
    signal,
  })
}

export async function ignoreParseItem(
  resumeId: string,
  signal?: AbortSignal,
): Promise<void> {
  await apiRequest(`/resumes/${encodeURIComponent(resumeId)}/ignore`, {
    method: 'POST',
    responseType: 'empty',
    signal,
  })
}

export async function createManualEntry(
  resumeId: string,
  signal?: AbortSignal,
): Promise<{ talent_id: string | null; resume_id: string; status: string | null }> {
  const result = await apiRequest<{
    talent_id?: string
    resume_id?: string
    status?: string
  }>(
    `/resumes/${encodeURIComponent(resumeId)}/manual-entry`,
    { method: 'POST', signal },
  )
  return {
    talent_id: result.talent_id ?? null,
    resume_id: result.resume_id ?? resumeId,
    status: result.status ?? null,
  }
}

/** Explicit deletion remains available for the queue's delete action. */
export async function deleteParseItem(
  resumeId: string,
  signal?: AbortSignal,
): Promise<void> {
  await deleteResume(resumeId, signal)
}

export type GetTalentsOptions = {
  keyword?: string
  skill?: string
  job?: string
  page?: number
  pageSize?: number
  signal?: AbortSignal
}

export async function getTalents(
  options: GetTalentsOptions = {},
): Promise<TalentPage> {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })
  if (options.keyword?.trim()) query.set('keyword', options.keyword.trim())
  if (options.skill?.trim()) query.set('skill', options.skill.trim())
  if (options.job?.trim()) query.set('job', options.job.trim())
  return apiRequest<TalentPage>(
    `/resume-workbench/talents?${query.toString()}`,
    { signal: options.signal },
  )
}

export async function getTalentProfile(
  talentId: string,
  signal?: AbortSignal,
): Promise<TalentProfile> {
  return apiRequest<TalentProfile>(
    `/resume-workbench/talents/${encodeURIComponent(talentId)}`,
    { signal },
  )
}

type BackendResumeVersion = {
  parse_run_id?: string
  run_no?: number
  version?: string
  date?: string
  created_at?: string
  finished_at?: string | null
  confidence?: number | null
  overall_confidence?: number | null
  current?: boolean
  status?: string
  parse_status?: string
  trigger?: 'upload' | 'retry' | 'reparse' | 'edit' | 'restore'
  change_reason?: string | null
}

type BackendVersionPage =
  | BackendResumeVersion[]
  | { items: BackendResumeVersion[] }

export async function getResumeVersions(
  resumeId: string,
  signal?: AbortSignal,
): Promise<TalentVersion[]> {
  const result = await apiRequest<BackendVersionPage>(
    `/resumes/${encodeURIComponent(resumeId)}/versions`,
    { signal },
  )
  const items = Array.isArray(result) ? result : result.items
  return items.map((item, index) => ({
    ...(item.parse_run_id ? { parse_run_id: item.parse_run_id } : {}),
    ...(typeof item.run_no === 'number' ? { run_no: item.run_no } : {}),
    version: item.version ?? `v${item.run_no ?? index + 1}`,
    date: item.date ?? item.finished_at ?? item.created_at ?? '',
    // 解析没产出置信度时保持 null，不要落成 0 再渲染出「0.0%」。
    confidence: item.confidence ?? item.overall_confidence ?? null,
    current: item.current ?? index === 0,
    ...(item.status || item.parse_status
      ? { status: item.status ?? item.parse_status }
      : {}),
    ...(item.trigger ? { trigger: item.trigger } : {}),
    ...(item.change_reason !== undefined ? { change_reason: item.change_reason } : {}),
  }))
}

export function createResumeEditVersion(
  resumeId: string,
  input: ResumeEditInput,
  signal?: AbortSignal,
): Promise<ResumeVersionMutation> {
  return apiRequest<ResumeVersionMutation>(
    `/resumes/${encodeURIComponent(resumeId)}/versions`,
    { method: 'POST', body: JSON.stringify(input), signal },
  )
}

export function getResumeVersion(
  resumeId: string,
  runNo: number,
  signal?: AbortSignal,
): Promise<ResumeDetail> {
  return apiRequest<ResumeDetail>(
    `/resumes/${encodeURIComponent(resumeId)}/versions/${runNo}`,
    { signal },
  )
}

export function restoreResumeVersion(
  resumeId: string,
  runNo: number,
  changeReason: string,
  signal?: AbortSignal,
): Promise<ResumeVersionMutation> {
  return apiRequest<ResumeVersionMutation>(
    `/resumes/${encodeURIComponent(resumeId)}/versions/${runNo}/restore`,
    { method: 'POST', body: JSON.stringify({ change_reason: changeReason }), signal },
  )
}

export async function reparseResume(
  resumeId: string,
  file?: File,
  settings?: ParseSettings,
  signal?: AbortSignal,
): Promise<ReparseResumeResult> {
  const body = new FormData()
  if (file) body.append('file', file, file.name)
  if (settings) {
    body.append('settings', JSON.stringify({
      normalize_skills: settings.normalize_skills,
      hallucination_guard: settings.hallucination_guard,
    }))
  }
  const result = await apiRequest<{
    resume_id: string
    parse_run_id?: string
    parse_status?: 'pending' | 'running'
    status?: string
    run_no?: number
    version?: string
  }>(
    `/resumes/${encodeURIComponent(resumeId)}/reparse`,
    { method: 'POST', body, signal },
  )
  return {
    resume_id: result.resume_id,
    ...(result.parse_run_id ? { parse_run_id: result.parse_run_id } : {}),
    parse_status:
      result.parse_status === 'running' || result.status === 'running'
        ? 'running'
        : 'pending',
    ...(result.version || result.run_no
      ? { version: result.version ?? `v${result.run_no}` }
      : {}),
  }
}

export type SearchGraphJobsOptions = {
  page?: number
  pageSize?: number
  signal?: AbortSignal
}

/**
 * 岗位查询是分页的。调用方拿到的是一页结果加上真实的 total/has_next，
 * 不能把默认的前 N 条当成「全部已发布岗位」。
 */
export async function searchGraphJobs(
  query: string,
  options: SearchGraphJobsOptions = {},
): Promise<GraphJobPage> {
  const params = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })
  if (query.trim()) params.set('query', query.trim())
  return apiRequest<GraphJobPage>(
    `/resume-workbench/jobs?${params.toString()}`,
    { signal: options.signal },
  )
}

export async function createMatchReport(
  talentId: string,
  jobId: string,
  signal?: AbortSignal,
): Promise<CreateMatchReportResult> {
  return apiRequest<CreateMatchReportResult>('/resume-workbench/match', {
    method: 'POST',
    body: JSON.stringify({ talent_id: talentId, job_id: jobId }),
    signal,
  })
}

export async function getMatchReport(
  reportId: string,
  signal?: AbortSignal,
): Promise<MatchReport> {
  return apiRequest<MatchReport>(
    `/resume-workbench/match/reports/${encodeURIComponent(reportId)}`,
    { signal },
  )
}

export async function generateLearningPlan(
  reportId: string,
  signal?: AbortSignal,
): Promise<LearningPlanResult> {
  return apiRequest<LearningPlanResult>('/resume-workbench/learning-paths', {
    method: 'POST',
    body: JSON.stringify({ report_id: reportId }),
    signal,
  })
}

/** Kept for backwards-compatible tests; this facade no longer owns a cache. */
export function resetResumeParseApiCache(): void {
  // Intentionally empty. Server responses are always fetched from the real backend.
}
