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

export type CandidateProfile = {
  schema_version: string
  education: Array<Record<string, unknown>>
  work_experience_years: number
  work_experiences: Array<Record<string, unknown>>
  project_experiences: Array<Record<string, unknown>>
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
}

export type MatchPage = {
  items: MatchListItem[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type RecommendationPriority = 'high' | 'medium' | 'low'

export type RecommendationItem = {
  item_id: string
  skill_id: string | null
  title: string
  priority: RecommendationPriority
  reason: string
  evidence_ids: string[]
  suggested_actions: string[]
}

export type Recommendation = {
  recommendation_id: string
  match_id: string
  target_job_id: string
  overall_score: number
  summary: string
  items: RecommendationItem[]
  created_at: string
}

export type LearningPathStep = {
  order: number
  title: string
  target_skills: string[]
  estimated_weeks: number
  weekly_hours: number
  deliverable: string
  resources: string[]
}

export type LearningPath = {
  learning_path_id: string
  match_id: string
  target_job_id: string
  requested_time_budget_weeks: number | null
  weekly_hours: number
  total_weeks: number
  total_hours: number
  expected_duration: string
  steps: LearningPathStep[]
  created_at: string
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

export type CreateLearningPathInput = {
  match_id: string
  target_job_id?: string | null
  time_budget_weeks?: number | null
  weekly_hours?: number | null
}

export type ArtifactView = 'recommendations' | 'learning-path'
