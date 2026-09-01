import type {
  JobLevel,
  JobQualityScoreStatus,
  JobQualityScores,
  ReviewStatus,
} from '../jobs/api.ts'

export type EvidenceQualityStatus =
  | 'reliable'
  | 'review_required'
  | 'insufficient_evidence'

export type EvidenceAssessmentStatus =
  | EvidenceQualityStatus
  | 'not_assessed'

export type EvidenceFreshness = 'fresh' | 'aging' | 'stale' | 'future' | 'unknown'
export type CitationStatus = 'complete' | 'partial' | 'missing'
export type FindingSeverity = 'info' | 'warning' | 'critical'
// Occupation fields are workspace-managed codes, not a closed frontend enum.
export type EvidenceJobField = string
export type EvidenceJobLevel =
  | 'intern'
  | 'junior'
  | 'intermediate'
  | 'senior'
  | 'expert'
export type EvidenceRequirementType = 'required' | 'preferred'
export type EvidenceSourceType =
  | 'job_board'
  | 'company_site'
  | 'public_dataset'
  | 'industry_report'
  | 'technical_community'
  | 'manual'
  | 'resume_sample'
export type EvidenceTrustLevel = 'low' | 'medium' | 'high'
export type ClaimType =
  | 'title'
  | 'field'
  | 'level'
  | 'definition'
  | 'responsibility'
  | 'skill'
  | 'scenario'

export type DuplicateClassification =
  | 'unique'
  | 'same_origin'
  | 'exact_duplicate'
  | 'near_duplicate'

export type EvidenceQualitySummary = {
  headline: string
  source_statement: string
  grounding_statement: string
}

export type EvidenceQualityScope = {
  normalized_name: string
  field: EvidenceJobField
  level: EvidenceJobLevel
  peer_job_count: number
  document_count: number
  evaluated_document_count: number
  source_count: number
  evaluated_source_count: number
  independent_source_count: number
}

export type CrossSourceDimension = {
  target_skill_count: number
  corroborated_skill_count: number
  single_source_skill_count: number
  unsupported_skill_count: number
  requirement_conflict_count: number
  trusted_independent_source_count: number
  low_trust_only: boolean
  missing_is_negative_evidence: false
}

export type NoiseDimension = {
  segment_count: number
  removed_duplicate_count: number
  warning_count: number
  penalized_warning_count: number
  noisy_document_count: number
  missing_result_document_count: number
  warning_counts: Record<string, number>
  score: number | null
}

export type FreshnessDimension = {
  fresh_document_count: number
  aging_document_count: number
  stale_document_count: number
  future_document_count: number
  unknown_document_count: number
  latest_published_at: string | null
  basis: 'published_at_only'
}

export type DuplicationDimension = {
  exact_duplicate_document_count: number
  near_duplicate_document_count: number
  same_origin_document_count: number
  collapsed_document_count: number
  statement: string
}

export type GroundingDimension = {
  assessment: 'complete' | 'partial' | 'missing' | 'not_available'
  total_claim_count: number
  complete_claim_count: number
  partial_claim_count: number
  missing_claim_count: number
  citation_coverage: number | null
  semantic_verification: 'not_assessed'
  statement: string
}

export type EvidenceQualityDimensions = {
  cross_source: CrossSourceDimension
  noise: NoiseDimension
  freshness: FreshnessDimension
  duplication: DuplicationDimension
  grounding: GroundingDimension
}

export type EvidenceClaimSupport = {
  claim_id: string
  claim_type: ClaimType
  text: string
  requirement_type: EvidenceRequirementType | null
  citation_status: CitationStatus
  referenced_segment_ids: string[]
  valid_segment_ids: string[]
  referenced_evidence_count: number
  valid_evidence_count: number
  independent_support_count: number
  required_support_count: number
  preferred_support_count: number
  supporting_source_groups: string[]
  required_source_groups: string[]
  preferred_source_groups: string[]
  requirement_conflict: boolean
}

export type EvidenceQualityEvidenceExcerpt = {
  evidence_id: string
  segment_id: string
  raw_posting_id: string
  text_span: string
  source_text?: string
  source_id?: string
  source_name?: string
  source_type?: EvidenceSourceType
}

export type EvidenceQualitySource = {
  job_id: string
  job_version_id: string
  raw_posting_id: string
  source_id: string
  source_name: string
  source_type: EvidenceSourceType
  trust_level: EvidenceTrustLevel
  source_base_url: string | null
  external_id: string
  company: string | null
  source_url: string | null
  published_at: string | null
  collected_at: string
  content_hash: string | null
  freshness: EvidenceFreshness
  dedup_status: string | null
  independent_source_group: string
  duplicate_classification: DuplicateClassification
}

export type EvidenceQualityFinding = {
  code: string
  severity: FindingSeverity
  title: string
  detail: string
  claim_ids: string[]
  raw_posting_ids: string[]
}

export type EvidenceQualityPolicy = {
  policy_version: string
  near_duplicate_threshold: number
  shingle_size: number
  max_documents: number
  max_comparison_characters: number
  comparison_text_truncated_document_count: number
  comparison_truncated: boolean
  freshness_fresh_days: number
  freshness_stale_days: number
  reliable_min_independent_sources: number
  reliable_trust_levels: EvidenceTrustLevel[]
  non_penalized_cleaning_warnings: string[]
  score_interpretation: string
  noise_interpretation: string
  trust_level_interpretation: string
  missing_cleaning_result_interpretation: string
  duplication_interpretation: string
  threshold_interpretation: string
}

export type EvidenceQualityJobContext = {
  field: string
  field_name: string | null
  level: JobLevel
  status: ReviewStatus
  published_at: string | null
  updated_at: string | null
}

export type EvidenceQualityReport = {
  report_mode?: 'server_audit' | 'job_detail_fallback'
  jd_quality?: JobQualityScores | null
  job_context?: EvidenceQualityJobContext
  job_id: string
  job_version_id: string
  job_name: string
  generated_at: string
  status: EvidenceQualityStatus
  overall_score: number | null
  summary: EvidenceQualitySummary
  scope: EvidenceQualityScope
  dimensions: EvidenceQualityDimensions
  claim_support: EvidenceClaimSupport[]
  evidence_excerpts: EvidenceQualityEvidenceExcerpt[]
  sources: EvidenceQualitySource[]
  findings: EvidenceQualityFinding[]
  policy: EvidenceQualityPolicy
}

export type JobQualityReasonDimensionKey =
  | 'data_record'
  | 'content_quality'
  | 'extraction_evidence'
  | 'temporal'
  | 'content_independence'

export type JobQualityReasonSeverity = 'info' | 'minor' | 'major' | 'critical'
export type JobQualityReasonSource = 'rule' | 'llm' | 'status_classifier' | 'human'

export type JobQualityReasonEvidence = {
  text: string
}

export type JobQualityReasonFinding = {
  finding_id: string
  severity: JobQualityReasonSeverity
  detail: string
  remediation: string | null
  source: JobQualityReasonSource
  evidence_count: number
  evidence_available: boolean
  evidence: JobQualityReasonEvidence[]
}

export type JobQualityReasonSubscore = {
  key: string
  label: string
  score: number | null
  weight: number
}

export type JobQualityContentRelationType =
  | 'UNIQUE_WITHIN_CORPUS'
  | 'EXACT_CONTENT_DUPLICATE'
  | 'SAME_POSTING_REPOST'
  | 'REVISION_OF'
  | 'TEMPLATE_SIMILAR_TO'
  | 'CONTENT_DERIVED_FROM_CANDIDATE'
  | 'UNRELATED'
  | 'INCONCLUSIVE'

export type JobQualityContentRelationPosting = {
  title: string
  company: string | null
  source_name: string
  source_type: EvidenceSourceType
  source_url: string | null
  published_at: string | null
  collected_at: string
}

export type JobQualityContentRelation = {
  relation_type: JobQualityContentRelationType
  status: 'candidate' | 'auto_supported'
  direction: 'current_is_source' | 'current_is_derived' | 'undirected'
  explanation: string
  current: JobQualityContentRelationPosting
  counterpart: JobQualityContentRelationPosting
  exact_content_match: boolean
  copied_span_ratio: number
  ngram_jaccard: number
  semantic_similarity: number | null
  template_overlap_ratio: number
  chronology_confidence: number
  directional_derivation_risk_score: number | null
  current_evidence: JobQualityReasonEvidence[]
  counterpart_evidence: JobQualityReasonEvidence[]
}

export type JobQualityReasonDimensionSummary = {
  key: JobQualityReasonDimensionKey
  label: string
  score: number | null
  weight: number
  summary: string
  finding_count: number
  highest_severity: JobQualityReasonSeverity | null
}

export type JobQualityReasonDimensionDetail = {
  key: JobQualityReasonDimensionKey
  label: string
  score: number | null
  weight: number
  summary: string
  subscores: JobQualityReasonSubscore[]
  findings: JobQualityReasonFinding[]
  relations: JobQualityContentRelation[]
  relation_total: number
  relation_has_more: boolean
  offset: number
  limit: number
  has_more: boolean
}

export type JobQualityReasons = {
  available: boolean
  evaluation_id: string | null
  job_version_id: string
  rubric_version: 'jd_comprehensive_rubric_v3.0' | null
  score_as_of: string | null
  score_status: JobQualityScoreStatus
  dimensions: JobQualityReasonDimensionSummary[]
  selected_dimension: JobQualityReasonDimensionKey | null
  detail: JobQualityReasonDimensionDetail | null
}
