import { apiRequest } from '../../api/client'
import { buildJobsQuery, getJobPath } from './jobQuery'

export type JobLevel =
  | 'intern'
  | 'junior'
  | 'intermediate'
  | 'senior'
  | 'expert'

export type JobReviewStatus =
  | 'draft'
  | 'needs_review'
  | 'approved'
  | 'rejected'
  | 'published'
  | 'archived'

export type JobSummary = {
  job_id: string
  job_name: string
  normalized_name: string
  field: string
  level: JobLevel
  status: JobReviewStatus
  confidence: number
  updated_at?: string | null
}

export type JobPage = {
  items: JobSummary[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type JobSkill = {
  skill_id: string
  skill_name: string
  weight: number
  confidence: number
  evidence_ids: string[]
}

export type JobDetail = {
  job_id: string
  job_version_id: string
  job_name: string
  normalized_name: string
  field: string
  level: JobLevel
  status: JobReviewStatus
  version: number
  definition: string
  confidence: number
  review_status?: JobReviewStatus
  change_reason?: string | null
  core_responsibilities: string[]
  application_scenarios: string[]
  required_skills: JobSkill[]
  preferred_skills: JobSkill[]
  created_at?: string
  updated_at?: string
}

export type GetJobsOptions = {
  page?: number
  pageSize?: number
  keyword?: string
  level?: JobLevel
  status?: JobReviewStatus
  signal?: AbortSignal
}

export function getJobs(
  options: GetJobsOptions = {},
): Promise<JobPage> {
  return apiRequest<JobPage>(`/jobs?${buildJobsQuery(options)}`, {
    signal: options.signal,
  })
}

export function getJob(
  jobId: string,
  signal?: AbortSignal,
): Promise<JobDetail> {
  return apiRequest<JobDetail>(
    getJobPath(jobId),
    { signal },
  )
}
