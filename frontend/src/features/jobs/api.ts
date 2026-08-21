import { apiRequest } from '../../api/client.ts'
import type { SkillCategory } from '../skills/types.ts'
import { buildJobsPath } from './jobQuery.ts'
import type { JobSkillInput } from './jobForm.ts'

const jobsPath = '/jobs'

export type JobLevel =
  | 'intern'
  | 'junior'
  | 'intermediate'
  | 'senior'
  | 'expert'

export type ReviewStatus =
  | 'draft'
  | 'needs_review'
  | 'approved'
  | 'rejected'
  | 'published'
  | 'archived'

export type JobSummary = {
  job_id: string
  job_number: string
  note: string | null
  job_name: string
  normalized_name: string
  field: string
  level: JobLevel
  status: ReviewStatus
  confidence: number
  updated_at: string | null
}

export type JobSkill = {
  skill_id: string
  skill_name: string
  category: SkillCategory
  category_name: string
  weight: number
  confidence: number
  evidence_ids: string[]
}

export type JobDetail = JobSummary & {
  job_version_id: string
  field_name: string
  version: number
  definition: string
  review_status: ReviewStatus
  change_reason: string | null
  core_responsibilities: string[]
  application_scenarios: string[]
  required_skills: JobSkill[]
  preferred_skills: JobSkill[]
  created_at: string
  updated_at: string
}

export type JobPage = {
  items: JobSummary[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type JobMutationResult = {
  job_id: string
  job_number: string
  status: ReviewStatus
  version: number
  change_log_id: string
  note: string | null
}

export type UnarchiveStatus = 'published' | 'active'

export type JobNoteMutationResult = {
  job_id: string
  job_number: string
  note: string | null
}

export type JobArchiveResult = {
  resource_type: 'job'
  resource_id: string
  status: 'archived'
}

export type JobUnarchiveResult = {
  resource_type: 'job'
  resource_id: string
  status: UnarchiveStatus
}

export type GetJobsOptions = {
  page?: number
  pageSize?: number
  keyword?: string
  field?: string
  level?: JobLevel
  status?: ReviewStatus
  signal?: AbortSignal
}

export type CreateJobInput = {
  job_name: string
  field: string
  level?: JobLevel | null
  definition: string
  note?: string | null
  core_responsibilities?: string[]
  application_scenarios?: string[]
  required_skills?: JobSkillInput[]
  preferred_skills?: JobSkillInput[]
}

export type UpdateJobInput = {
  note: string | null
}

export function getJobs(options: GetJobsOptions = {}): Promise<JobPage> {
  return apiRequest<JobPage>(buildJobsPath(options), {
    signal: options.signal,
  })
}

export function getJob(jobId: string, signal?: AbortSignal): Promise<JobDetail> {
  return apiRequest<JobDetail>(`${jobsPath}/${encodeURIComponent(jobId)}`, {
    signal,
  })
}

export function createJob(
  input: CreateJobInput,
  signal?: AbortSignal,
): Promise<JobMutationResult> {
  return apiRequest<JobMutationResult>(jobsPath, {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  })
}

export function updateJob(
  jobId: string,
  input: UpdateJobInput,
  signal?: AbortSignal,
): Promise<JobNoteMutationResult> {
  return apiRequest<JobNoteMutationResult>(`${jobsPath}/${encodeURIComponent(jobId)}`, {
    method: 'PATCH',
    body: JSON.stringify(input),
    signal,
  })
}

export function archiveJob(
  jobId: string,
  signal?: AbortSignal,
): Promise<JobArchiveResult> {
  return apiRequest<JobArchiveResult>(
    `${jobsPath}/${encodeURIComponent(jobId)}/archive`,
    { method: 'POST', signal },
  )
}

export function unarchiveJob(
  jobId: string,
  signal?: AbortSignal,
): Promise<JobUnarchiveResult> {
  return apiRequest<JobUnarchiveResult>(
    `${jobsPath}/${encodeURIComponent(jobId)}/unarchive`,
    { method: 'POST', signal },
  )
}
