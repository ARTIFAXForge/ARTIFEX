import { apiRequest } from '../../api/client.ts'
import type { SkillCategory } from '../skills/types.ts'
import type { SourceType } from '../data-sources/api.ts'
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
  ecosystem_evidence_ids?: string[]
  ecosystem_skill_candidate_ids?: string[]
}

export type JobSource = {
  source_id: string
  source_name: string
  source_type: SourceType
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

export type GeneratedJobQualityWeights = {
  content_detail: number
  skill_profile: number
  direction_alignment: number
}

export type GeneratedJobQualityMetrics = {
  definition_char_count: number
  responsibility_count: number
  responsibility_average_char_count: number
  scenario_count: number
  scenario_average_char_count: number
  skill_count: number
  required_skill_count: number
  preferred_skill_count: number
  skill_category_count: number
  direction_term_count: number
  covered_direction_term_count: number
  direction_term_coverage: number
  title_direction_aligned: boolean
  direction_aligned_skill_ratio: number
}

export type GeneratedJobSkillRationale = {
  name: string
  requirement_type: 'required' | 'preferred'
  reason: string
}

export type GeneratedJobGenerationBasis = {
  direction: string
  summary: string
  reference_job_names: string[]
  skill_rationales: GeneratedJobSkillRationale[]
}

export type GeneratedJobQualityScores = {
  evaluation_id: string
  rubric_version: 'generated_role_quality_v1.0'
  schema_version: '1.0.0'
  evaluator_version: 'generated-role-quality/1.0.0' | 'generated-role-quality/1.0.1'
  score_scope: 'generated_role'
  score_status: 'scored'
  overall_score: number
  content_detail_score: number
  skill_profile_score: number
  direction_alignment_score: number
  scored_at: string
  excluded_dimensions: Array<'temporal' | 'extraction_evidence'>
  weights: GeneratedJobQualityWeights
  metrics: GeneratedJobQualityMetrics
  findings: string[]
  generation_basis?: GeneratedJobGenerationBasis | null
  limitations: string[]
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
  sources: JobSource[]
  required_skills: JobSkill[]
  preferred_skills: JobSkill[]
  quality_scores: JobQualityScores | null
  generated_quality: GeneratedJobQualityScores | null
  created_at: string
  updated_at: string
}

type JobDetailResponse = Omit<JobDetail, 'sources'> & {
  sources?: JobSource[] | null
}

export type JobOptimizationSkill = {
  skill_id: string
  name: string
  category: SkillCategory
  requirement_type: 'required' | 'preferred'
  weight: number
  confidence: number
  action: 'retain' | 'add'
  reason: string
  ecosystem_evidence_ids?: string[]
  ecosystem_skill_candidate_ids?: string[]
}

export type JobOptimizationRemovedSkill = {
  skill_id: string
  name: string
  reason: string
}

export type JobOptimizationResult = {
  job_id: string
  job_name: string
  changed: boolean
  status: 'published' | 'unchanged'
  previous_job_version_id: string
  previous_version: number
  job_version_id: string
  version: number
  extraction_revision_id: string | null
  extraction_revision_no: number | null
  direction: string
  definition: string
  responsibilities: string[]
  application_scenarios: string[]
  skills: JobOptimizationSkill[]
  removed_skills: JobOptimizationRemovedSkill[]
  change_summary: string
  model_name: string
  prompt_version: string
  llm_requests: number
  input_tokens: number
  output_tokens: number
  latency_ms: number
  human_review_required?: false
}

export type GenerateEmergingJobInput = {
  direction: string
  field?: string | null
  level?: JobLevel | null
  allow_web_search?: boolean
}

export type GeneratedJobSkill = {
  skill_id: string
  name: string
  category: SkillCategory
  requirement_type: 'required' | 'preferred'
  weight: number
  confidence: number
  evidence_ids: string[]
  ecosystem_evidence_ids?: string[]
  source_job_version_ids: string[]
  source_skill_candidate_ids?: string[]
  source_topic_ids: string[]
  reason: string
}

export type GeneratedJobResult = {
  job_id: string
  job_number: string
  job_name: string
  field: string
  level: JobLevel
  status: 'published'
  source_id: string
  source_name: string
  job_version_id: string
  version: number
  extraction_revision_id: string
  extraction_revision_no: number
  definition: string
  responsibilities: string[]
  application_scenarios: string[]
  skills: GeneratedJobSkill[]
  direction: string
  generation_summary: string
  generated_quality: GeneratedJobQualityScores | null
  reference_jobs: Array<{
    job_id: string
    job_version_id: string
    name: string
    field: string
  }>
  matched_topics: Array<{
    topic_id: string
    topic_name: string
    capability_name: string
    robust_cross_source: boolean
    evidence_count: number
  }>
  web_sources: Array<{
    title: string
    url: string
    snippet: string
    source: string
  }>
  discovery_candidate_count: number
  model_name: string
  prompt_version: string
  llm_requests: number
  input_tokens: number
  output_tokens: number
  latency_ms: number
  estimated_cost_cny: number | null
  idempotent_replay: boolean
}

export type EcosystemTrendScoreBreakdown = {
  volume_score: number
  velocity_score: number
  acceleration_score: number
  source_diversity_score: number
  engagement_score: number
  novelty_score: number
  persistence_score: number
  source_quality_score: number
  total_score: number
}

export type EcosystemTrendTopic = {
  topic_id: string
  topic_name: string
  capability_id: string
  capability_name: string
  lifecycle_state:
    | 'discovered'
    | 'emerging'
    | 'rising'
    | 'established'
    | 'stable'
    | 'declining'
    | 'dormant'
    | 'obsolete'
  weekly_score: number
  monthly_score: number
  quarterly_score: number
  momentum: number
  confidence: number
  independent_event_count: number
  source_count: number
  source_role_count: number
  practice_source_count: number
  entity_count: number
  evidence_ids: string[]
  event_ids: string[]
  source_types: string[]
  source_roles: string[]
  entities: string[]
  first_seen_at: string
  last_seen_at: string
  reason_codes: string[]
  robust_cross_source: boolean
  canonical_name: string
  description: string
  topic_type: string
  parent_topic_id: string | null
  aliases: string[]
  ecosystems: string[]
  categories: string[]
  concepts: string[]
  use_cases: string[]
  discovery_method: string
  created_by: string
  score_breakdown: EcosystemTrendScoreBreakdown | null
  job_relevance?: {
    role_family: string
    capability_id: string
    capability_name: string
    role_relation: 'DIRECT' | 'ADJACENT' | 'INFRASTRUCTURE' | 'TOOL' | 'DOMAIN_DEPENDENCY'
    usage_scenario: string
    responsibility: string
    relevance_score: number
    matched_skills: string[]
    matched_responsibilities: string[]
    matched_scenarios: string[]
    matches_definition: boolean
    evidence: Array<{
      evidence_id: string
      source_type: string
      source_role: string
      title: string
      raw_text: string
      url: string
      published_at: string | null
    }>
  } | null
}

export type EcosystemTrendSnapshot = {
  scan_run_id: string
  status: 'succeeded' | 'partial'
  previous_scan_run_id: string | null
  taxonomy_version: string
  source_policy_version: string
  requested_sources: string[]
  source_results: Array<Record<string, unknown>>
  evidence_count: number
  matched_evidence_count: number
  novel_evidence_count: number
  ambiguous_evidence_count: number
  noise_evidence_count: number
  discovered_topic_count: number
  topic_count: number
  fetch_request_count: number
  web_request_count: number
  cache_hit_count: number
  llm_request_count: number
  llm_tokens: number
  topic_modeling_error: string | null
  duration_ms: number
  stage_timings_ms: Record<string, number>
  started_at: string
  finished_at: string
  topics: EcosystemTrendTopic[]
  job_match?: {
    status: 'matched' | 'no_relevant_topics' | 'unsupported_role'
    role_family: string | null
    matched_topic_count: number
  } | null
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
  page?: number | undefined
  pageSize?: number | undefined
  keyword?: string | undefined
  field?: string | undefined
  level?: JobLevel | undefined
  status?: ReviewStatus | undefined
  signal?: AbortSignal | undefined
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

export async function getJob(
  jobId: string,
  signal?: AbortSignal,
): Promise<JobDetail> {
  const detail = await apiRequest<JobDetailResponse>(
    `${jobsPath}/${encodeURIComponent(jobId)}`,
    {
      signal,
    },
  )

  return {
    ...detail,
    sources: Array.isArray(detail.sources) ? detail.sources : [],
  }
}

export function getLatestEcosystemTrends(
  jobId: string,
  signal?: AbortSignal,
): Promise<EcosystemTrendSnapshot> {
  const query = new URLSearchParams({ job_id: jobId })
  return apiRequest<EcosystemTrendSnapshot>(`/ecosystem-trends/latest?${query}`, { signal })
}

export function getLatestGenerationTrends(
  signal?: AbortSignal,
): Promise<EcosystemTrendSnapshot> {
  return apiRequest<EcosystemTrendSnapshot>('/ecosystem-trends/latest', { signal })
}

/**
 * 一条生态证据的原文与来源元数据。
 *
 * 热点主题只带 `evidence_ids`，没有原文；不能下钻的话「这个技术在涨」就是一句
 * 无法核对的断言。证据可追溯是幻觉防控的最后一公里，必须能点开看到出处。
 */
export type EcosystemTrendEvidence = {
  evidence_id: string
  source_type: string
  source_role: string
  source_item_id: string
  url: string
  canonical_url: string
  title: string
  raw_text: string
  published_at: string | null
  collected_at: string
  time_window: string
  rank: number | null
  metrics: Record<string, unknown>
  canonical_entity: string | null
  entity_type: string | null
  tags: string[]
  language: string | null
  source_weight: number
  content_digest: string
}

export function getEcosystemTrendEvidence(
  evidenceId: string,
  signal?: AbortSignal,
): Promise<EcosystemTrendEvidence> {
  return apiRequest<EcosystemTrendEvidence>(
    `/ecosystem-trends/evidence/${encodeURIComponent(evidenceId)}`,
    { signal },
  )
}

/** 岗位当前已发布的能力画像条目。 */
export type CapabilityProfileItem = {
  item_type: string
  item_id: string
  name: string
  requirement_level: string
  trend_state: string
  scope: string
  confidence: number
  details: Record<string, unknown>
}

export type CapabilityProfile = {
  job_id: string
  profile_version_id: string | null
  version: number | null
  profile_hash: string | null
  algorithm_version: string | null
  source_evolution_id: string | null
  previous_profile_version_id: string | null
  published_by: string | null
  publish_note: string | null
  published_at: string | null
  items: CapabilityProfileItem[]
}

/**
 * 当前已发布的能力画像。发起「更新岗位能力」之前先读它，界面上才有 Before 可比，
 * 否则用户只能看到一份优化结果，无从判断到底动了什么。
 */
export function getJobEvolutionProfile(
  jobId: string,
  signal?: AbortSignal,
): Promise<CapabilityProfile> {
  return apiRequest<CapabilityProfile>(
    `${jobsPath}/${encodeURIComponent(jobId)}/evolution/profile`,
    { signal },
  )
}

export function generateEmergingJob(
  input: GenerateEmergingJobInput,
  options: { idempotencyKey: string; signal?: AbortSignal },
): Promise<GeneratedJobResult> {
  return apiRequest<GeneratedJobResult>('/emerging-jobs/generate', {
    method: 'POST',
    body: JSON.stringify(input),
    headers: { 'Idempotency-Key': options.idempotencyKey },
    signal: options.signal,
  })
}

export function optimizeJob(
  jobId: string,
  options: { idempotencyKey: string; signal?: AbortSignal },
): Promise<JobOptimizationResult> {
  return apiRequest<JobOptimizationResult>(
    `${jobsPath}/${encodeURIComponent(jobId)}/evolution/optimize`,
    {
      method: 'POST',
      body: JSON.stringify({}),
      headers: { 'Idempotency-Key': options.idempotencyKey },
      signal: options.signal,
    },
  )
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
