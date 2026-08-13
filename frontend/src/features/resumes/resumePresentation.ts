import { ApiRequestError } from '../../api/client.ts'
import type {
  CandidateResumeSkill,
  ResumeDetail,
  ResumeParseStatus,
  ResumeSkillResolutionMethod,
  ResumeSkillResolutionStatus,
  ResumeSkillReviewMode,
} from './api.ts'

const resumeSkillResolutionPriority: Record<
  ResumeSkillResolutionStatus,
  number
> = {
  needs_review: 0,
  ambiguous: 1,
  unresolved: 2,
  resolved: 3,
}

export const resumeParseStatusLabels: Record<ResumeParseStatus, string> = {
  pending: '等待处理',
  running: '解析中',
  succeeded: '解析完成',
  failed: '解析失败',
  cancelled: '已取消',
}

export const resumeSkillReviewModeLabels: Record<ResumeSkillReviewMode, string> = {
  manual: '人工复核',
  skip: '仅解析',
}

export const resumeSkillResolutionStatusLabels: Record<
  ResumeSkillResolutionStatus,
  string
> = {
  resolved: '技能库已识别',
  needs_review: '待审核',
  unresolved: '未映射',
  ambiguous: '存在歧义',
}

export const resumeSkillResolutionMethodLabels: Record<
  ResumeSkillResolutionMethod,
  string
> = {
  exact_name: '名称精确匹配',
  alias: '别名匹配',
  normalized_name: '规范名匹配',
  fuzzy: '相似度匹配',
  manual_review: '人工确认',
}

export const resumeMappingTypeLabels = {
  exact: '完全一致',
  equivalent: '等价',
  narrower: '更具体',
  broader: '更宽泛',
  related: '相关',
} as const

export function isResumeTerminalStatus(status: ResumeParseStatus): boolean {
  return status === 'succeeded' || status === 'failed' || status === 'cancelled'
}

export function formatConfidence(value: number): string {
  return `${Math.round(value * 100)}%`
}

export function formatExperienceMonths(value: number | null): string {
  if (value === null) return '未提取'
  if (value < 12) return `${value} 个月`

  const years = Math.floor(value / 12)
  const months = value % 12
  return months === 0 ? `${years} 年` : `${years} 年 ${months} 个月`
}

export function collectResumeWarnings(detail: ResumeDetail): string[] {
  return [
    ...new Set([
      ...detail.warnings,
      ...(detail.candidate_profile?.warnings ?? []),
    ].map((warning) => warning.trim()).filter(Boolean)),
  ]
}

export function sortResumeSkillsForReview(
  skills: readonly CandidateResumeSkill[],
): CandidateResumeSkill[] {
  return skills
    .map((skill, index) => ({ skill, index }))
    .sort((left, right) => (
      resumeSkillResolutionPriority[left.skill.resolution_status]
      - resumeSkillResolutionPriority[right.skill.resolution_status]
      || left.index - right.index
    ))
    .map(({ skill }) => skill)
}

const resumeErrorMessages: Record<string, string> = {
  FILE_TOO_LARGE: '文件超过当前服务允许的大小，请压缩后重新上传',
  UNSUPPORTED_FILE_TYPE: '仅支持 PDF、DOCX、TXT 和 Markdown 简历',
  INVALID_RESUME_FILE: '文件为空、已损坏、扩展名不匹配，或文本编码不是 UTF-8',
  RESUME_CONFLICT: '解析任务创建冲突，请重新选择文件后再试',
  RESUME_NOT_FOUND: '该简历解析结果不存在，可能已被删除',
  HTTP_403: '当前工作区角色没有管理简历的权限',
  NETWORK_ERROR: '无法连接简历服务，请检查服务状态后重试',
  INVALID_RESPONSE: '简历服务返回了无法识别的数据，请稍后重试',
}

export function getResumeErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return resumeErrorMessages[error.code] ?? `${error.message}（${error.code}）`
  }

  if (error instanceof Error) return error.message
  return '简历请求失败，请稍后重试'
}
