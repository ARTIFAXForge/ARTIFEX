import { apiRequest } from '../../api/client.ts'
import { collectPaginatedItems } from '../../api/pagination.ts'
import { getJob, getJobs } from '../jobs/api.ts'
import type { JobDetail, JobPage, JobSummary } from '../jobs/api.ts'
import { rememberArtifact } from './artifactStore.ts'
import type {
  CreateMatchInput,
  CreateRecommendationInput,
  MatchArchiveResult,
  MatchDetail,
  MatchPage,
  MatchStatus,
  MatchUnarchiveResult,
  Recommendation,
  ResumeAccepted,
  ResumeArchiveResult,
  ResumeDetail,
  ResumePage,
  ResumeParseStatus,
  ResumeUnarchiveResult,
  ResumeVersionSummary,
} from './types.ts'

export type { JobDetail, JobPage }

export type GetResumesOptions = {
  page?: number
  pageSize?: number
  keyword?: string
  status?: ResumeParseStatus
  /** 只看已归档记录。归档是软删除，两侧互斥。 */
  archived?: boolean
  signal?: AbortSignal
}

export function getResumes(options: GetResumesOptions = {}): Promise<ResumePage> {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })
  if (options.keyword?.trim()) query.set('keyword', options.keyword.trim())
  if (options.status) query.set('status', options.status)
  if (options.archived) query.set('archived', 'true')
  return apiRequest<ResumePage>(`/resumes?${query.toString()}`, {
    signal: options.signal,
  })
}

/**
 * 一份简历的全部解析版本。归档后仍可读——历史版本是档案的核心内容。
 */
export function getResumeVersions(
  resumeId: string,
  signal?: AbortSignal,
): Promise<{ items: ResumeVersionSummary[] }> {
  return apiRequest<{ items: ResumeVersionSummary[] }>(
    `/resumes/${encodeURIComponent(resumeId)}/versions`,
    { signal },
  )
}

export function parseResume(file: File, signal?: AbortSignal): Promise<ResumeAccepted> {
  const body = new FormData()
  body.append('file', file, file.name)
  return apiRequest<ResumeAccepted>('/resumes/parse', {
    method: 'POST',
    body,
    signal,
  })
}

export function getResume(resumeId: string, signal?: AbortSignal): Promise<ResumeDetail> {
  return apiRequest<ResumeDetail>(
    `/resumes/${encodeURIComponent(resumeId)}`,
    { signal },
  )
}

export function deleteResume(resumeId: string, signal?: AbortSignal): Promise<void> {
  return apiRequest(`/resumes/${encodeURIComponent(resumeId)}`, {
    method: 'DELETE',
    responseType: 'empty',
    signal,
  })
}

export function archiveResume(
  resumeId: string,
  signal?: AbortSignal,
): Promise<ResumeArchiveResult> {
  return apiRequest<ResumeArchiveResult>(
    `/resumes/${encodeURIComponent(resumeId)}/archive`,
    { method: 'POST', signal },
  )
}

export function unarchiveResume(
  resumeId: string,
  signal?: AbortSignal,
): Promise<ResumeUnarchiveResult> {
  return apiRequest<ResumeUnarchiveResult>(
    `/resumes/${encodeURIComponent(resumeId)}/unarchive`,
    { method: 'POST', signal },
  )
}

export type GetMatchesOptions = {
  page?: number
  pageSize?: number
  jobId?: string
  resumeId?: string
  status?: MatchStatus
  archived?: boolean
  signal?: AbortSignal
}

export function getMatches(options: GetMatchesOptions = {}): Promise<MatchPage> {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })
  if (options.jobId?.trim()) query.set('job_id', options.jobId.trim())
  if (options.resumeId?.trim()) query.set('resume_id', options.resumeId.trim())
  if (options.status) query.set('status', options.status)
  if (options.archived) query.set('archived', 'true')
  return apiRequest<MatchPage>(`/matches?${query.toString()}`, {
    signal: options.signal,
  })
}

type BackendMatchDetail = Omit<MatchDetail, 'missing_skills'> & {
  missing_skills: Array<Omit<MatchDetail['missing_skills'][number], 'job_evidence_ids'> & {
    job_evidence_ids?: string[]
  }>
}

function normalizeMatchDetail(payload: BackendMatchDetail): MatchDetail {
  return {
    ...payload,
    error_message: payload.error_message ?? null,
    missing_skills: payload.missing_skills.map((skill) => ({
      ...skill,
      job_evidence_ids: skill.job_evidence_ids ?? [],
    })),
  }
}

export async function createMatch(
  input: CreateMatchInput,
  signal?: AbortSignal,
): Promise<MatchDetail> {
  const payload = await apiRequest<BackendMatchDetail>('/matches', {
    method: 'POST',
    body: JSON.stringify({
      ...input,
      options: {
        include_recommendations: false,
        include_learning_path: false,
      },
    }),
    signal,
  })
  return normalizeMatchDetail(payload)
}

export async function getMatch(
  matchId: string,
  signal?: AbortSignal,
): Promise<MatchDetail> {
  const payload = await apiRequest<BackendMatchDetail>(
    `/matches/${encodeURIComponent(matchId)}`,
    { signal },
  )
  return normalizeMatchDetail(payload)
}

export function archiveMatch(
  matchId: string,
  signal?: AbortSignal,
): Promise<MatchArchiveResult> {
  return apiRequest<MatchArchiveResult>(
    `/matches/${encodeURIComponent(matchId)}/archive`,
    { method: 'POST', signal },
  )
}

export function unarchiveMatch(
  matchId: string,
  signal?: AbortSignal,
): Promise<MatchUnarchiveResult> {
  return apiRequest<MatchUnarchiveResult>(
    `/matches/${encodeURIComponent(matchId)}/unarchive`,
    { method: 'POST', signal },
  )
}

export type GetPublishedJobsOptions = {
  page?: number
  pageSize?: number
  keyword?: string
  signal?: AbortSignal
}

export function getPublishedJobs(options: GetPublishedJobsOptions = {}): Promise<JobPage> {
  return getJobs({
    status: 'published',
    page: options.page ?? 1,
    pageSize: options.pageSize ?? 100,
    ...(options.keyword?.trim() ? { keyword: options.keyword.trim() } : {}),
    signal: options.signal,
  })
}

export function getAllPublishedJobs(
  options: Omit<GetPublishedJobsOptions, 'page'> = {},
): Promise<JobSummary[]> {
  const controller = options.signal ?? new AbortController().signal
  return collectPaginatedItems({
    signal: controller,
    loadPage: (page, signal) => getPublishedJobs({
      ...options,
      page,
      pageSize: options.pageSize ?? 100,
      signal,
    }),
  })
}

export { getJob }

export async function createRecommendation(
  input: CreateRecommendationInput,
  signal?: AbortSignal,
): Promise<Recommendation> {
  const result = await apiRequest<Recommendation>('/recommendations', {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  })
  rememberArtifact(input.match_id, result.recommendation_id)
  return result
}

export async function getRecommendation(
  recommendationId: string,
  signal?: AbortSignal,
): Promise<Recommendation> {
  return apiRequest<Recommendation>(
    `/recommendations/${encodeURIComponent(recommendationId)}`,
    { signal },
  )
}

export async function getMatchRecommendation(
  matchId: string,
  signal?: AbortSignal,
): Promise<Recommendation> {
  const result = await apiRequest<Recommendation>(
    `/matches/${encodeURIComponent(matchId)}/recommendation`,
    { signal },
  )
  rememberArtifact(matchId, result.recommendation_id)
  return result
}
