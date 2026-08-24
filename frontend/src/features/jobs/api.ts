import { apiRequest } from '../../api/client.ts'
import type { SkillCategory } from '../skills/types.ts'
import { buildJobsPath } from './jobQuery.ts'
import type { ExtractionPayload } from './extractionApi.ts'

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
  published_at: string | null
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

export type JobQualityScoreStatus =
  | 'scored'
  | 'partial'
  | 'not_assessed'
  | 'expired'

export type JobQualityMissingDimension =
  | 'data_record'
  | 'content_quality'
  | 'extraction_evidence'
  | 'temporal'
  | 'content_independence'

export type JobQualityScores = {
  snapshot_evaluation_id: string
  rubric_version: 'jd_comprehensive_rubric_v3.0'
  schema_version: '2.0.0'
  score_scope: 'as_of_comprehensive'
  score_status: JobQualityScoreStatus
  data_record_score: number | null
  content_quality_score: number | null
  extraction_evidence_score: number | null
  temporal_score: number | null
  content_independence_score: number | null
  jd_snapshot_quality_score: number | null
  jd_overall_score: number | null
  score_as_of: string
  valid_until: string | null
  status_observation_id: string | null
  observed_status: 'active' | 'inactive' | 'closed' | 'unknown'
  status_observed_at: string | null
  status_confidence: number | null
  market_freshness_score: number | null
  temporal_basis:
    | 'observed_status'
    | 'stale_observed_status'
    | 'published_at_estimate'
    | 'collected_at_proxy'
    | 'not_assessed'
  current_active_count_eligible: boolean
  missing_dimensions: JobQualityMissingDimension[]
  corpus_scope: string | null
  corpus_snapshot_id: string | null
  corpus_record_count: number
  candidate_recall_mode: 'lexical_only' | 'lexical_and_embedding'
  embedding_model: string | null
  embedding_dimension: number | null
  score_policy_version: string
  temporal_policy_version: string
  provenance_detector_version: string
  projection_version: string
  embedding_model_version: string | null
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
  quality_scores: JobQualityScores | null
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
  required_skills?: Array<{
    skill_id: string
    weight: number
    confidence: number
    evidence_ids?: string[]
  }>
  preferred_skills?: Array<{
    skill_id: string
    weight: number
    confidence: number
    evidence_ids?: string[]
  }>
  extraction: ExtractionPayload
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
