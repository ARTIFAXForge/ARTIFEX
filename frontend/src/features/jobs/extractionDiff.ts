import type {
  ExtractionChange,
  ExtractionDiff,
  ExtractionRevisionSource,
  ExtractionSkill,
  ExtractionSkillUpdate,
} from './extractionApi.ts'

export const extractionSourceLabels: Record<ExtractionRevisionSource, string> = {
  ai: 'AI 抽取',
  human: '人工优化',
  import: '导入',
  restore: '版本恢复',
}

export const extractionPathLabels: Record<string, string> = {
  '/title': '岗位名称',
  '/field': '岗位领域',
  '/level': '岗位等级',
  '/definition': '岗位定义',
  '/responsibilities': '岗位职责',
  '/application_scenarios': '应用场景',
  '/overall_confidence': '总体置信度',
  '/warnings': '警告',
  '/skill_id': '能力编号',
  '/name': '能力名称',
  '/required': '必备属性',
  '/weight': '能力权重',
  '/confidence': '能力置信度',
  '/evidence_ids': '证据引用',
  '/category': '能力分类',
}

export const extractionChangeGroupLabels = {
  added: '新增能力项',
  removed: '删除能力项',
  updated: '修改能力项',
} as const

export function getExtractionPathLabel(path: string): string {
  return extractionPathLabels[path] ?? path
}

export function getExtractionDiff(
  revision: { diff_from_previous: ExtractionDiff | null } | null,
): ExtractionDiff | null {
  return revision?.diff_from_previous ?? null
}

export function getScalarChanges(
  diff: ExtractionDiff | null,
): ExtractionChange[] {
  return diff?.changes ?? []
}

export function getSkillChanges(diff: ExtractionDiff | null): {
  added: ExtractionSkill[]
  removed: ExtractionSkill[]
  updated: ExtractionSkillUpdate[]
} {
  return diff?.skills ?? { added: [], removed: [], updated: [] }
}

export function hasExtractionDiffChanges(diff: ExtractionDiff | null): boolean {
  const skills = getSkillChanges(diff)
  return Boolean(
    getScalarChanges(diff).length ||
      skills.added.length ||
      skills.removed.length ||
      skills.updated.length,
  )
}

export function formatExtractionDiffValue(value: unknown): string {
  if (value === undefined) return '—'
  if (value === null) return '空'
  if (typeof value === 'string') return value
  if (typeof value === 'number') {
    return value >= 0 && value <= 1 ? `${Math.round(value * 100)}%` : String(value)
  }
  if (typeof value === 'boolean') return value ? '是' : '否'

  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return String(value)
  }
}

export function createIdempotencyKey(): string {
  if (typeof globalThis.crypto?.randomUUID === 'function') {
    return globalThis.crypto.randomUUID()
  }

  return `artifex-${Date.now()}-${Math.random().toString(36).slice(2)}`
}
