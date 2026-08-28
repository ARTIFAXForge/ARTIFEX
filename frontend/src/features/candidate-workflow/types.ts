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
}

export type ResumeSummary = {
  resume_id: string
  file_name: string
  parse_status: ResumeParseStatus
  created_at: string
  updated_at: string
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
