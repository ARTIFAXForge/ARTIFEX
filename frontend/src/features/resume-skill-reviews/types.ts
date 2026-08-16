import type { SkillCategory } from '../skills/types.ts'

/** Mirrors ResumeSkillReviewStatus in backend/src/artifex/models/resume.py. */
export type ResumeSkillReviewStatus = 'pending' | 'approved' | 'rejected'

export type ResumeSkillCandidateEvidence = {
  resume_id: string
  parse_run_id: string
  skill_name: string
  confidence: number
  evidence_text: string
}

export type ResumeSkillReviewCandidate = {
  candidate_id: string
  proposed_name: string
  normalized_name: string
  proposed_category: SkillCategory | null
  confidence: number
  status: ResumeSkillReviewStatus
  occurrence_count: number
  evidence_examples: ResumeSkillCandidateEvidence[]
  approved_resume_skill_id: string | null
  reviewed_by: string | null
  review_note: string | null
  reviewed_at: string | null
  created_at: string
  updated_at: string
}

export type ResumeSkillCandidatePage = {
  items: ResumeSkillReviewCandidate[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type GetResumeSkillCandidatesOptions = {
  page?: number
  pageSize?: number
  status?: ResumeSkillReviewStatus
  signal?: AbortSignal
}

export type ApproveResumeSkillCandidateInput = {
  canonical_name: string
  category: SkillCategory
  aliases?: string[]
  description?: string
  note?: string
}

export type RejectResumeSkillCandidateInput = {
  note: string
}
