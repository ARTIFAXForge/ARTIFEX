import { ApiRequestError } from '../../api/client.ts'
import type {
  CandidateSkillInput,
  CandidateSkillEvidenceSource,
  MatchLevel,
  MatchStatus,
  RecommendationPriority,
  SkillMatchType,
} from './types.ts'

export type CandidateSource = 'resume' | 'manual'

export type CandidateSkillDraft = {
  rowId: string
  skillId: string
  skillName: string
  source: CandidateSkillEvidenceSource
  proficiencyLevel: string
  yearsExperience: string
  evidence: string
}

export const candidateSkillEvidenceSourceLabels: Record<
  CandidateSkillEvidenceSource,
  string
> = {
  skills: '技能清单',
  project_experience: '项目经历',
  work_experience: '任职经历',
}

export const matchStatusLabels: Record<MatchStatus, string> = {
  pending: '等待计算',
  running: '正在计算',
  succeeded: '诊断完成',
  failed: '诊断失败',
}

export const matchLevelLabels: Record<MatchLevel, string> = {
  excellent: '高度匹配',
  good: '较好匹配',
  fair: '部分匹配',
  poor: '差距较大',
}

export const skillMatchTypeLabels: Record<SkillMatchType, string> = {
  exact: '精确匹配',
  equivalent: '等价能力',
  narrower: '候选能力更聚焦',
  broader: '候选能力更宽泛',
  related: '相关能力',
}

export const recommendationPriorityLabels: Record<
  RecommendationPriority,
  string
> = {
  high: '优先补齐',
  medium: '重点提升',
  low: '后续拓展',
}

export function formatScore(value: number): string {
  const normalized = Math.max(0, Math.min(1, value))
  return `${Math.round(normalized * 100)}%`
}

export function formatDateTime(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat('zh-CN', {
        dateStyle: 'medium',
        timeStyle: 'short',
      }).format(date)
}

export function formatGenerationLabel(generation: number | null): string {
  return generation === null ? '当前结果' : `第 ${generation} 版`
}

export function formatWeeklyHours(value: number | null): string {
  return value === null ? '后端未返回' : `${value} 小时`
}

export function getMatchStatusTone(
  status: MatchStatus,
): 'success' | 'warning' | 'danger' | 'info' {
  if (status === 'succeeded') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'pending') return 'warning'
  return 'info'
}

export function isDerivedResultMissing(error: unknown): boolean {
  return error instanceof ApiRequestError && error.status === 404
}

export function getMatchingErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    const knownMessages: Partial<Record<string, string>> = {
      JOB_NOT_FOUND: '目标岗位不存在或已不可用。',
      RESUME_NOT_FOUND: '简历不存在、已删除或尚未完成解析。',
      MATCH_NOT_FOUND: '匹配记录不存在或尚未完成。',
      RECOMMENDATION_NOT_FOUND: '改进建议不存在或当前工作区不可见。',
      LEARNING_PATH_NOT_FOUND: '学习路径不存在或当前工作区不可见。',
      TARGET_JOB_MISMATCH: '目标岗位与这次匹配诊断不一致，请刷新诊断后重试。',
      VALIDATION_ERROR: '提交内容不符合接口要求，请检查后重试。',
      HTTP_403: '当前角色没有运行人岗匹配的权限。',
    }
    return knownMessages[error.code] ?? `${error.message}（${error.code}）`
  }
  if (error instanceof TypeError) {
    return '无法连接匹配服务，请确认后端服务已启动。'
  }
  if (error instanceof Error) return error.message
  return '匹配服务发生未知错误。'
}

export function normalizeCandidateSkills(
  drafts: CandidateSkillDraft[],
): CandidateSkillInput[] {
  return drafts
    .map((draft) => ({
      skill_id: draft.skillId.trim() || undefined,
      skill_name: draft.skillName.trim() || undefined,
      proficiency_level: draft.proficiencyLevel.trim() || undefined,
      years_experience: draft.yearsExperience.trim()
        ? Number(draft.yearsExperience)
        : undefined,
      evidence: draft.evidence.trim() || undefined,
      source: draft.source,
    }))
    .filter((skill) => (
      skill.skill_id
      || skill.skill_name
      || skill.proficiency_level
      || skill.years_experience !== undefined
      || skill.evidence
    ))
}

export function validateCandidateSkills(
  drafts: CandidateSkillDraft[],
): string | null {
  const skills = normalizeCandidateSkills(drafts)
  if (skills.length === 0) return '请至少添加一项候选人技能。'
  if (skills.some((skill) => !skill.skill_id && !skill.skill_name)) {
    return '每项技能至少填写技能 ID 或技能名称。'
  }
  if (skills.some((skill) => (
    typeof skill.years_experience === 'number'
    && (!Number.isFinite(skill.years_experience) || skill.years_experience < 0)
  ))) {
    return '技能经验年限必须是大于或等于 0 的数字。'
  }
  return null
}
