import type {
  CreateSkillInput,
  GetSkillsOptions,
  MergeSkillsInput,
  SkillCategory,
} from './types.ts'
import type { LanguagePreference } from '../settings/settingsPreferences.ts'

export type CreateSkillFormValues = {
  skillName: string
  category: SkillCategory
  description: string
  aliasesText: string
}

export type CreateSkillFormErrors = Partial<
  Record<'skillName' | 'category' | 'description' | 'aliases', string>
>

export type CreateSkillValidationResult =
  | { valid: true; input: CreateSkillInput }
  | { valid: false; errors: CreateSkillFormErrors }

export type MergeSkillsFormValues = {
  targetSkillId: string
  mergedSkillIdsText: string
  reason: string
}

export type MergeSkillsFormErrors = Partial<
  Record<'targetSkillId' | 'mergedSkillIds' | 'reason', string>
>

export type MergeSkillsValidationResult =
  | { valid: true; input: MergeSkillsInput }
  | { valid: false; errors: MergeSkillsFormErrors }

export function buildSkillsListPath(
  options: Omit<GetSkillsOptions, 'signal'> = {},
): string {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })
  const keyword = options.keyword?.trim()

  if (keyword) {
    query.set('keyword', keyword)
  }

  if (options.category) {
    query.set('category', options.category)
  }

  if (options.status) {
    query.set('status', options.status)
  }

  return `/skills?${query.toString()}`
}

export function parseSkillAliases(value: string): string[] {
  return value
    .split(/[\n,，]/)
    .map((alias) => alias.trim())
    .filter(Boolean)
}

export function parseMergedSkillIds(value: string): string[] {
  return value
    .split(/[\s,，]+/)
    .map((skillId) => skillId.trim())
    .filter(Boolean)
}

export function validateCreateSkillForm(
  values: CreateSkillFormValues,
  language: LanguagePreference = 'zh-CN',
): CreateSkillValidationResult {
  const english = language === 'en-US'
  const errors: CreateSkillFormErrors = {}
  const skillName = values.skillName.trim()
  const description = values.description.trim()
  const aliases = parseSkillAliases(values.aliasesText)

  if (!skillName) {
    errors.skillName = english ? 'Enter a skill name' : '请输入技能名称'
  } else if (skillName.length > 200) {
    errors.skillName = english ? 'Skill name cannot exceed 200 characters' : '技能名称不能超过 200 个字符'
  }

  if (!values.category) {
    errors.category = english ? 'Select a skill category' : '请选择技能分类'
  }

  const oversizedAlias = aliases.find((alias) => alias.length > 200)

  if (oversizedAlias) {
    errors.aliases = english ? `Alias “${oversizedAlias}” exceeds 200 characters` : `别名“${oversizedAlias}”超过 200 个字符`
  } else if (new Set(aliases).size !== aliases.length) {
    errors.aliases = english ? 'Skill aliases cannot be duplicated' : '技能别名不能重复'
  }

  if (Object.keys(errors).length > 0) {
    return { valid: false, errors }
  }

  return {
    valid: true,
    input: {
      skill_name: skillName,
      category: values.category,
      ...(description ? { description } : {}),
      ...(aliases.length > 0 ? { aliases } : {}),
    },
  }
}

export function validateMergeSkillsForm(
  values: MergeSkillsFormValues,
  language: LanguagePreference = 'zh-CN',
): MergeSkillsValidationResult {
  const english = language === 'en-US'
  const errors: MergeSkillsFormErrors = {}
  const targetSkillId = values.targetSkillId.trim()
  const mergedSkillIds = parseMergedSkillIds(values.mergedSkillIdsText)
  const reason = values.reason.trim()

  if (!targetSkillId) {
    errors.targetSkillId = english ? 'Select the retained skill' : '请选择保留技能'
  }

  if (mergedSkillIds.length === 0) {
    errors.mergedSkillIds = english ? 'Select at least one skill to merge' : '至少选择一个待合并技能'
  } else if (new Set(mergedSkillIds).size !== mergedSkillIds.length) {
    errors.mergedSkillIds = english ? 'Skills to merge cannot be duplicated' : '待合并技能不能重复'
  } else if (mergedSkillIds.includes(targetSkillId)) {
    errors.mergedSkillIds = english ? 'The retained skill cannot also be in the merge list' : '保留技能不能同时出现在待合并列表中'
  }

  if (!reason) {
    errors.reason = english ? 'Explain why these skills should be merged' : '请说明本次技能合并原因'
  }

  if (Object.keys(errors).length > 0) {
    return { valid: false, errors }
  }

  return {
    valid: true,
    input: {
      target_skill_id: targetSkillId,
      merged_skill_ids: mergedSkillIds,
      reason,
    },
  }
}
