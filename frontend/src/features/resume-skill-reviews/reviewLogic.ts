import type { SkillCategory } from '../skills/types.ts'
import type {
  ApproveResumeSkillCandidateInput,
  RejectResumeSkillCandidateInput,
  ResumeSkillReviewCandidate,
  ResumeSkillReviewStatus,
} from './types.ts'

export const resumeSkillReviewStatusOrder: ResumeSkillReviewStatus[] = [
  'pending',
  'approved',
  'rejected',
]

const statusLabels: Record<ResumeSkillReviewStatus, string> = {
  pending: '待复核',
  approved: '已通过',
  rejected: '已驳回',
}

export function getResumeSkillReviewStatusLabel(status: string): string {
  return (
    statusLabels[status as ResumeSkillReviewStatus] ??
    `未知状态（${status || '空值'}）`
  )
}

export function getResumeSkillReviewStatusClassName(status: string): string {
  return resumeSkillReviewStatusOrder.includes(
    status as ResumeSkillReviewStatus,
  )
    ? status
    : 'unknown'
}

/** Only pending candidates accept a decision; the server enforces this too. */
export function isResumeSkillCandidateActionable(
  candidate: ResumeSkillReviewCandidate,
): boolean {
  return candidate.status === 'pending'
}

export function formatConfidence(confidence: number): string {
  return `${Math.round(confidence * 100)}%`
}

export type ApproveFormValues = {
  canonicalName: string
  category: SkillCategory | ''
  description: string
  aliasesText: string
  note: string
}

export type ValidationResult<T> =
  | { ok: true; value: T }
  | { ok: false; errors: Record<string, string> }

function splitAliases(aliasesText: string): string[] {
  return aliasesText
    .split(/[\n,，、]/)
    .map((alias) => alias.trim())
    .filter(Boolean)
}

/**
 * Mirrors ApproveResumeSkillCandidateRequest: canonical_name and category are
 * required, aliases must be unique case-insensitively, and optional fields are
 * omitted rather than sent as empty strings (the server forbids extra keys and
 * rejects blank NonEmptyString values).
 */
export function validateApproveForm(
  values: ApproveFormValues,
): ValidationResult<ApproveResumeSkillCandidateInput> {
  const errors: Record<string, string> = {}
  const canonicalName = values.canonicalName.trim()
  const description = values.description.trim()
  const note = values.note.trim()
  const aliases = splitAliases(values.aliasesText)

  if (!canonicalName) {
    errors.canonicalName = '请填写规范技能名称'
  } else if (canonicalName.length > 200) {
    errors.canonicalName = '规范名称不能超过 200 个字符'
  }

  if (!values.category) {
    errors.category = '请选择技能分类'
  }

  if (aliases.some((alias) => alias.length > 200)) {
    errors.aliasesText = '单个别名不能超过 200 个字符'
  }

  const normalizedAliases = aliases.map((alias) => alias.toLowerCase())
  if (new Set(normalizedAliases).size !== normalizedAliases.length) {
    errors.aliasesText = '别名不能重复'
  }

  if (Object.keys(errors).length > 0) {
    return { ok: false, errors }
  }

  return {
    ok: true,
    value: {
      canonical_name: canonicalName,
      category: values.category as SkillCategory,
      ...(aliases.length > 0 ? { aliases } : {}),
      ...(description ? { description } : {}),
      ...(note ? { note } : {}),
    },
  }
}

/** Mirrors RejectResumeSkillCandidateRequest: note is required. */
export function validateRejectForm(
  note: string,
): ValidationResult<RejectResumeSkillCandidateInput> {
  const trimmed = note.trim()
  if (!trimmed) {
    return { ok: false, errors: { note: '驳回必须填写理由' } }
  }
  return { ok: true, value: { note: trimmed } }
}

export function buildApproveFormDefaults(
  candidate: ResumeSkillReviewCandidate,
): ApproveFormValues {
  return {
    canonicalName: candidate.proposed_name,
    category: candidate.proposed_category ?? '',
    description: '',
    aliasesText: '',
    note: '',
  }
}
