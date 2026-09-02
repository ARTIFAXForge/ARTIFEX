export type ResumeParseStatus =
  | 'pending'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled'

export type ResumeSkillResolutionStatus =
  | 'resolved'
  | 'needs_review'
  | 'unresolved'
  | 'ambiguous'

export type ResumeSkillResolutionMethod =
  | 'exact_name'
  | 'alias'
  | 'normalized_name'
  | 'fuzzy'
  | 'manual_review'
  | 'auto_created'

export type ResumeJobSkillMapping = {
  skill_id: string
  mapping_type: 'exact' | 'equivalent' | 'narrower' | 'broader' | 'related'
  confidence: number
}

export type CandidateResumeSkill = {
  /** 当前解析版本中的稳定技能条目 id，校对写操作优先使用它。 */
  resume_run_skill_id?: string | null
  resume_skill_id: string | null
  skill_name: string
  category: string | null
  level: string | null
  experience_months: number | null
  confidence: number
  evidence_segment_ids: string[]
  evidence_text: string
  resolution_status: ResumeSkillResolutionStatus
  resolution_method: ResumeSkillResolutionMethod | null
  mapped_job_skills: ResumeJobSkillMapping[]
  /** 校对工作台元数据（当前 run）。 */
  review_status?: 'unreviewed' | 'pending' | 'confirmed' | 'removed'
  manually_confirmed?: boolean
  is_manual?: boolean
  display_name?: string | null
  block_id?: string | null
}

export type CandidateExperienceEpisode = {
  episode_id: string
  episode_key: string
  episode_type:
    | 'work'
    | 'internship'
    | 'project'
    | 'research'
    | 'competition'
    | 'open_source'
    | 'freelance'
    | 'academic_course'
  title: string
  organization: string | null
  role: string | null
  ownership: string
  actions: string[]
  objects: string[]
  contexts: string[]
  unknowns: string[]
  evidence_segment_ids: string[]
  technology_usage: Array<{
    technology: string
    usage_mode: string
    evidence_segment_ids: string[]
  }>
}

export type CandidateCapabilityClaim = {
  claim_id: string
  episode_id: string
  capability: string
  ownership: string
  depth: number
  inference_state: string
  evidence_segment_ids: string[]
}

export type CandidateEvidenceProfile = {
  schema_version: string
  builder_version: string
  episodes: CandidateExperienceEpisode[]
  capability_claims: CandidateCapabilityClaim[]
  warnings: string[]
}

export type CandidateProfile = {
  schema_version: string
  education: Array<Record<string, unknown>>
  work_experience_years: number
  work_experiences: Array<Record<string, unknown>>
  project_experiences: Array<Record<string, unknown>>
  evidence_profile?: CandidateEvidenceProfile | null
  skills: CandidateResumeSkill[]
  overall_confidence: number
  warnings: string[]
}

export type ResumeFailure = {
  code: string
  message: string
}

/** 最新解析运行元数据；列表与详情可共用。 */
export type ResumeRunMetadata = {
  parse_run_id: string
  run_no: number
  /** 新契约使用 parse_status；status 兼容聚合接口的同义字段。 */
  parse_status?: ResumeParseStatus
  status?: ResumeParseStatus
  stage: string
  stage_label?: string | null
  progress: number
  queue_position?: number | null
  attempt_count: number
  retry_count?: number
  max_attempts?: number | null
  max_retries?: number | null
  retryable?: boolean
  completed_stages?: string[]
  stage_updated_at?: string
  state_version?: number
  review_status?: 'pending' | 'confirmed'
  review_revision?: number
  normalize_skills?: boolean
  hallucination_guard?: boolean
  latency_ms?: number | null
  started_at?: string | null
  finished_at?: string | null
  created_at?: string
  updated_at?: string
  trigger?: 'upload' | 'retry' | 'reparse' | 'edit' | 'restore'
}

export type ResumeAccepted = {
  resume_id: string
  file_name: string
  parse_status: 'pending'
}

export type ResumeArchiveResult = {
  resource_type: 'resume'
  resource_id: string
  status: 'archived'
}

export type ResumeUnarchiveResult = {
  resource_type: 'resume'
  resource_id: string
  status: 'active'
}

export type MatchArchiveResult = {
  resource_type: 'match'
  resource_id: string
  status: 'archived'
}

export type MatchUnarchiveResult = {
  resource_type: 'match'
  resource_id: string
  status: 'active'
}

export type ResumeDetail = {
  resume_id: string
  file_name: string
  parse_status: ResumeParseStatus
  candidate_profile: CandidateProfile | null
  warnings: string[]
  failure: ResumeFailure | null
  pending_count?: number | null
  latest_run?: ResumeRunMetadata | null
  /** 兼容后端将最新 run 命名为 run。 */
  run?: ResumeRunMetadata | null
  review_status?: 'pending' | 'confirmed'
  /**
   * 校对乐观并发版本号。每次校对写操作后自增；所有 mutation 都要带上它，
   * 服务端不匹配时返回 409，避免默默覆盖别人的校对结果。
   */
  review_revision?: number
  candidate_name?: string | null
  /** 基本信息字段（confidence 恒为 null；confirmed 反映是否真的有人确认过）。 */
  basic_fields?: Array<Record<string, unknown>>
  experiences?: Array<Record<string, unknown>>
  educations?: Array<Record<string, unknown>>
  projects?: Array<Record<string, unknown>>
  /** 尚未逐项确认的履历项数量；仅提示，不阻塞确认入库。 */
  unreviewed_count?: number | null
  review?: Record<string, unknown> | null
  /**
   * 可预览的简历页面。DOCX / 纯文本，或 OCR 未给出文本框时为空数组——
   * 此时没有底图可叠加，视图必须退回纯文本证据。
   */
  pages?: ResumePreviewPage[]
  /** 证据片段在页面上的位置，通过 segment_id 与技能证据关联。 */
  evidence_boxes?: ResumeEvidenceBox[]
  /**
   * 坐标来源。digital_pdf 取自 PDF 自带文本层，精确；ocr 是识别模型的推断，
   * 界面需要如实标注，不能把两者当作同等可信。
   */
  layout_source?: 'digital_pdf' | 'ocr' | null
  /**
   * 归档时间；未归档为 null。非空表示这是只读档案：详情与历史版本仍可读，
   * 但所有校对与工作流写操作都会被服务端拒绝。
   */
  archived_at?: string | null
}

export type ResumePreviewPage = {
  /** 1 起。 */
  page_no: number
  /** 源单位，仅用于还原宽高比。 */
  width: number
  height: number
  /** 为 false 时不要请求图片端点：坐标仍可用，但没有底图。 */
  image_available: boolean
}

/** 归一化到 0–1 的页面区域，左上为原点。 */
export type ResumeEvidenceBox = {
  segment_id: string
  page_no: number
  left: number
  top: number
  width: number
  height: number
}

export type ResumeSummary = {
  resume_id: string
  file_name: string
  parse_status: ResumeParseStatus
  created_at: string
  updated_at: string
  overall_confidence?: number | null
  skill_count?: number | null
  pending_count?: number | null
  latest_run?: ResumeRunMetadata | null
  run?: ResumeRunMetadata | null
  review_status?: 'pending' | 'confirmed'
  candidate_name?: string | null
  /** 归档时间；未归档为 null/缺省。归档采用软删除语义。 */
  archived_at?: string | null
}

/** 一次解析运行，用于解析记录里的历史版本列表。 */
export type ResumeVersionSummary = {
  parse_run_id: string
  run_no: number
  parse_status: ResumeParseStatus
  created_at: string
  finished_at?: string | null
  overall_confidence?: number | null
  review_status?: 'pending' | 'confirmed' | null
  trigger?: 'upload' | 'retry' | 'reparse' | 'edit' | 'restore'
  change_reason?: string | null
}

export type ResumePage = {
  items: ResumeSummary[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type MatchStatus = 'pending' | 'running' | 'succeeded' | 'failed'

export type MatchLevel = 'excellent' | 'good' | 'fair' | 'poor'

export type SkillMatchType =
  | 'exact'
  | 'equivalent'
  | 'narrower'
  | 'broader'
  | 'related'

export type CandidateSkillEvidenceSource =
  | 'skills'
  | 'project_experience'
  | 'work_experience'

export type CandidateSkillInput = {
  skill_id?: string | null
  skill_name?: string | null
  proficiency_level?: string | null
  years_experience?: number | null
  source: CandidateSkillEvidenceSource
  evidence?: string | null
}

export type DimensionScores = {
  required_skills: number
  preferred_skills: number
  project_experience: number
  domain_experience: number
}

export type MatchedSkill = {
  skill_id: string
  skill_name: string
  candidate_evidence: string
  job_evidence_ids: string[]
  score: number
  match_type: SkillMatchType
}

export type MissingSkill = {
  skill_id: string
  skill_name: string
  importance: number
  reason: string
  job_evidence_ids: string[]
}

export type AdvantageSkill = {
  skill_id: string
  skill_name: string
  reason: string
}

export type RequirementVerdict =
  | 'direct'
  | 'equivalent'
  | 'transferable'
  | 'potential'
  | 'mention_only'
  | 'no_evidence'
  | 'contradicted'

export type InterviewRecommendation =
  | 'strong_interview_recommendation'
  | 'interview_recommendation'
  | 'conditional_review'
  | 'insufficient_evidence'
  | 'not_recommended'
  | 'ineligible'

export type RequirementAssessment = {
  requirement_id: string
  category:
    | 'mission'
    | 'responsibility'
    | 'scenario'
    | 'capability'
    | 'skill'
    | 'eligibility'
  necessity: 'hard_gate' | 'core' | 'required' | 'preferred' | 'informational'
  statement: string
  verdict: RequirementVerdict
  confidence: number
  evidence_segment_ids: string[]
  episode_ids: string[]
  claim_ids: string[]
  proven_facts: string[]
  transfer_reason: string | null
  unknowns: string[]
  missing_aspects: string[]
  interview_questions: string[]
  advocate_findings: string[]
  skeptic_concerns: string[]
}

export type JobEvidenceExcerpt = {
  evidence_id: string
  text: string
}

export type JobSkillGroup = {
  skill_group_id: string
  necessity: RequirementAssessment['necessity']
  minimum_required: number
  member_requirement_ids: string[]
  member_skill_ids: string[]
  member_skill_names: string[]
  statement: string
  source_logic: string
  job_evidence_ids: string[]
}

export type SkillGroupAssessment = {
  skill_group_id: string
  necessity: RequirementAssessment['necessity']
  minimum_required: number
  matched_skill_count: number
  satisfied: boolean
  supported_requirement_ids: string[]
  direct_requirement_ids: string[]
  supported_skill_ids: string[]
  job_evidence_ids: string[]
}

export type SkillCoverageSummary = {
  required_skill_count: number
  required_skill_target_count: number
  required_skill_matched_count: number
  required_skill_effective_matched_count: number
  preferred_skill_count: number
  preferred_skill_target_count: number
  preferred_skill_matched_count: number
  preferred_skill_effective_matched_count: number
}

export type EvidenceMatchReport = {
  algorithm_version: string
  prompt_version: string | null
  evaluator: string
  model_name: string | null
  job_profile: {
    builder_version: string
    job_profile_run_id: string
    job_id: string
    job_version_id: string
    job_title: string
    mission: string | null
    core_responsibilities: string[]
    application_scenarios: string[]
    job_evidence_catalog?: JobEvidenceExcerpt[]
    skill_groups?: JobSkillGroup[]
    skill_group_prompt_version?: string | null
    skill_group_model_name?: string | null
    requirements: Array<{
      requirement_id: string
      category: RequirementAssessment['category']
      necessity: RequirementAssessment['necessity']
      priority: number
      statement: string
      canonical_skill_id: string | null
      canonical_skill_name: string | null
      job_evidence_ids: string[]
      mechanisms: string[]
    }>
  }
  recommendation: InterviewRecommendation
  eligibility: 'pass' | 'fail' | 'unknown'
  assessments: RequirementAssessment[]
  skill_group_assessments?: SkillGroupAssessment[]
  skill_coverage?: SkillCoverageSummary | null
  strongest_episode_ids: string[]
  critical_gaps: string[]
  unknowns: string[]
  interview_questions: string[]
  decision_reasons: string[]
  warnings: string[]
}

export type MatchDetail = {
  match_id: string
  target_job_id: string
  resume_id: string | null
  candidate_name: string | null
  overall_score: number
  match_level: MatchLevel
  dimension_scores: DimensionScores
  matched_skills: MatchedSkill[]
  missing_skills: MissingSkill[]
  advantage_skills: AdvantageSkill[]
  status: MatchStatus
  error_message: string | null
  created_at: string
  updated_at: string
  archived_at?: string | null
  evidence_report?: EvidenceMatchReport | null
  interview_recommendation?: InterviewRecommendation | null
  eligibility_status?: 'pass' | 'fail' | 'unknown' | null
}

export type MatchListItem = {
  match_id: string
  target_job_id: string
  target_job_title: string | null
  resume_id: string | null
  candidate_name: string | null
  overall_score: number
  match_level: MatchLevel
  status: MatchStatus
  created_at: string
  archived_at?: string | null
  error_message?: string | null
  interview_recommendation?: InterviewRecommendation | null
}

export type MatchPage = {
  items: MatchListItem[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type RecommendationPriority = 'high' | 'medium' | 'low'

export type GrowthDimension =
  | 'technical_foundation'
  | 'hands_on_delivery'
  | 'domain_context'
  | 'evidence_strength'
  | 'interview_readiness'
  | 'career_positioning'

export type GrowthGenerator = 'structured_llm' | 'evidence_fallback'

export type RecommendationItem = {
  item_id: string
  skill_id: string | null
  title: string
  priority: RecommendationPriority
  reason: string
  evidence_ids: string[]
  dimension: GrowthDimension
  current_state: string
  target_state: string
  learning_topics: string[]
  practice_tasks: string[]
  deliverable: string
  success_criteria: string[]
  evidence_to_collect: string[]
  related_requirement_ids: string[]
}

export type Recommendation = {
  recommendation_id: string
  match_id: string
  target_job_id: string
  overall_score: number
  summary: string
  items: RecommendationItem[]
  created_at: string
  target_job_title: string | null
  positioning_summary: string
  strengths: string[]
  risk_flags: string[]
  interview_focus: string[]
  generator: GrowthGenerator
  model_name: string | null
  generation_warning: string | null
}

export type CreateMatchInput = {
  target_job_id: string
  resume_id?: string | null
  candidate_name?: string | null
  candidate_skills?: CandidateSkillInput[]
}

export type CreateRecommendationInput = {
  match_id: string
  target_job_id?: string | null
  max_items?: number
}
