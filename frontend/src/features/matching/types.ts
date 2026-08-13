export type MatchStatus = 'pending' | 'running' | 'succeeded' | 'failed'

export type MatchLevel = 'excellent' | 'good' | 'fair' | 'poor'

export type SkillMatchType =
  | 'exact'
  | 'equivalent'
  | 'narrower'
  | 'broader'
  | 'related'

export type RecommendationPriority = 'high' | 'medium' | 'low'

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

export type MatchOptions = {
  include_recommendations: boolean
  include_learning_path: boolean
}

export type CreateMatchInput = {
  target_job_id: string
  resume_id?: string | null
  candidate_name?: string | null
  candidate_skills?: CandidateSkillInput[]
  options: MatchOptions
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
  recommendation_id: string | null
  learning_path_id: string | null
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
  recovery_mode?: 'exact_id_fallback'
}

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
  generation: number | null
  overall_score: number
  summary: string
  items: RecommendationItem[]
  created_at: string
}

export type CreateRecommendationInput = {
  match_id: string
  target_job_id?: string | null
  max_items?: number
}

export type LearningPathStep = {
  order: number
  title: string
  target_skills: string[]
  estimated_weeks: number
  weekly_hours: number | null
  deliverable: string
  resources: string[]
}

export type LearningPath = {
  learning_path_id: string
  match_id: string
  target_job_id: string
  generation: number | null
  requested_time_budget_weeks: number | null
  weekly_hours: number | null
  total_weeks: number
  total_hours: number
  expected_duration: string
  steps: LearningPathStep[]
  created_at: string
}

export type CreateLearningPathInput = {
  match_id: string
  target_job_id?: string | null
  time_budget_weeks?: number | null
  weekly_hours?: number | null
}

export type DevelopmentPlanView = 'recommendations' | 'learning-path'
