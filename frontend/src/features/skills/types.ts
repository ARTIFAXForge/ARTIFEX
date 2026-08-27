/**
 * Mirrors `SkillCategory` in backend/src/artifex/models/enums.py and the
 * `SkillCategory` schema in contracts/api/openapi.yaml. The taxonomy is
 * occupation-wide, not software-specific; sending a value outside this set is
 * rejected by the server.
 */
export type SkillCategory =
  | 'software_development'
  | 'data_ai'
  | 'digital_tools'
  | 'infrastructure_network'
  | 'cybersecurity_privacy'
  | 'hardware_automation'
  | 'science_engineering'
  | 'quantitative_methods'
  | 'business_finance'
  | 'sales_marketing'
  | 'operations_supply_chain'
  | 'service_customer'
  | 'law_policy_compliance'
  | 'quality_safety'
  | 'domain_knowledge'
  | 'design_creative'
  | 'education_training'
  | 'language_communication'
  | 'interpersonal'
  | 'management_leadership'
  | 'physical_practical'

export type SkillReviewStatus =
  | 'draft'
  | 'needs_review'
  | 'approved'
  | 'rejected'
  | 'published'
  | 'archived'

export type SkillLibraryStatus = Extract<
  SkillReviewStatus,
  'published' | 'archived'
>

export type SkillItem = {
  skill_id: string
  skill_name: string
  normalized_name: string
  category: SkillCategory
  description: string | null
  aliases: string[]
  status: SkillReviewStatus
  merged_into_skill_id: string | null
}

export type SkillPage = {
  items: SkillItem[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type GetSkillsOptions = {
  page?: number
  pageSize?: number
  keyword?: string
  category?: SkillCategory
  status?: SkillReviewStatus
  signal?: AbortSignal
}

export type CreateSkillInput = {
  skill_name: string
  category: SkillCategory
  description?: string
  aliases?: string[]
}

export type SkillMutationResult = {
  skill_id: string
  status: SkillReviewStatus
}

export type MergeSkillsInput = {
  target_skill_id: string
  merged_skill_ids: string[]
  reason: string
}

export type MergeSkillsResult = {
  target_skill_id: string
  merged_skill_ids: string[]
  status: 'succeeded'
  migrated_alias_count: number
  migrated_relation_count: number
  migrated_evidence_count: number
  collapsed_relation_count: number
}

export type SkillRequestOperation =
  | 'list'
  | 'create'
  | 'merge'
  | 'archive'
  | 'unarchive'

export type SkillRequestErrorHandler = (
  error: unknown,
  operation: SkillRequestOperation,
) => void
