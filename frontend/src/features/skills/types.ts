export type SkillCategory =
  | 'programming_language'
  | 'framework'
  | 'database'
  | 'cloud_native'
  | 'ai_foundation'
  | 'ai_application'
  | 'data_engineering'
  | 'iot'
  | 'engineering_practice'
  | 'soft_skill'

export type SkillReviewStatus =
  | 'draft'
  | 'needs_review'
  | 'approved'
  | 'rejected'
  | 'published'
  | 'archived'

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

export type SkillRequestOperation = 'list' | 'create' | 'merge'

export type SkillRequestErrorHandler = (
  error: unknown,
  operation: SkillRequestOperation,
) => void
