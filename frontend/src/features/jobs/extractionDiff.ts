/**
 * 岗位内容修订的结构化差异。
 *
 * 后端每条修订都算好了 `diff_from_previous`（见 `artifex/extraction/revisions.py`
 * 的 `build_diff`），里面就是赛题要求的「新增 / 删除 / 修改的能力项」。之前前端把它
 * 声明成 `Record<string, unknown>` 然后整份丢掉，页面上只剩一行 `diff_summary`，
 * 于是「这一版到底改了什么」只能靠人肉比对两份全量快照。
 *
 * 这里做两件事：把那份不透明载荷**运行时校验**成可渲染的形状，以及把机器路径
 * （`/title`、`/weight`）翻译成中文字段名。校验是必须的——它跨了网络边界，
 * schema 里是 `additionalProperties: true`，类型断言在这里不算证据。
 */

/** `build_diff` 写死的版本号；对不上的载荷不渲染，避免把旧结构讲错。 */
export const extractionDiffVersion = 'extraction-diff/1.0'

export type ExtractionDiffOperation = 'add' | 'remove' | 'replace'

export type ExtractionDiffChange = {
  path: string
  operation: ExtractionDiffOperation
  /** `add` 没有 before，`remove` 没有 after。 */
  before?: unknown
  after?: unknown
}

export type ExtractionDiffSkillRef = {
  skill_id: string
  name: string
  required: boolean
  weight: number
  confidence: number
}

export type ExtractionDiffSkillUpdate = {
  skill_id: string
  /** 修改后的名字取自当前修订的 payload；diff 里只带 skill_id。 */
  changes: ExtractionDiffChange[]
}

export type ExtractionDiff = {
  version: string
  changes: ExtractionDiffChange[]
  skills: {
    added: ExtractionDiffSkillRef[]
    removed: ExtractionDiffSkillRef[]
    updated: ExtractionDiffSkillUpdate[]
  }
}

const fieldLabels: Record<string, string> = {
  '/title': '岗位名称',
  '/field': '岗位领域',
  '/level': '岗位级别',
  '/definition': '岗位定义',
  '/responsibilities': '核心职责',
  '/application_scenarios': '应用场景',
  '/overall_confidence': '整体置信度',
  '/warnings': '质量警告',
}

const skillFieldLabels: Record<string, string> = {
  '/name': '技能名称',
  '/required': '必备/加分',
  '/weight': '权重',
  '/confidence': '置信度',
  '/category': '技能类别',
  '/evidence_ids': '证据条数',
  '/evidence_texts': '证据原文',
}

const operationLabels: Record<ExtractionDiffOperation, string> = {
  add: '新增',
  remove: '删除',
  replace: '修改',
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function parseChange(value: unknown): ExtractionDiffChange | null {
  if (!isRecord(value)) return null
  const { path, operation } = value
  if (typeof path !== 'string' || path.length === 0) return null
  if (operation !== 'add' && operation !== 'remove' && operation !== 'replace') {
    return null
  }
  const change: ExtractionDiffChange = { path, operation }
  if ('before' in value) change.before = value.before
  if ('after' in value) change.after = value.after
  return change
}

function parseSkillRef(value: unknown): ExtractionDiffSkillRef | null {
  if (!isRecord(value)) return null
  const { skill_id: skillId, name, required, weight, confidence } = value
  if (typeof skillId !== 'string' || skillId.length === 0) return null
  return {
    skill_id: skillId,
    name: typeof name === 'string' && name ? name : skillId,
    required: required === true,
    weight: typeof weight === 'number' ? weight : 0,
    confidence: typeof confidence === 'number' ? confidence : 0,
  }
}

function parseSkillUpdate(value: unknown): ExtractionDiffSkillUpdate | null {
  if (!isRecord(value)) return null
  const skillId = value.skill_id
  if (typeof skillId !== 'string' || skillId.length === 0) return null
  const rawChanges = Array.isArray(value.changes) ? value.changes : []
  const changes = rawChanges
    .map(parseChange)
    .filter((change): change is ExtractionDiffChange => change !== null)
  // 一条「改了但没有任何可展示字段」的记录只会让读者困惑，直接丢掉。
  if (changes.length === 0) return null
  return { skill_id: skillId, changes }
}

/**
 * 把服务端那份不透明的 `diff_from_previous` 解析成可渲染结构。
 *
 * 返回 `null` 的三种情况都表示「不要渲染变更区」：字段本身是 null（首个修订）、
 * 载荷不是对象，或者 diff 版本不是当前前端认识的那个。
 */
export function parseExtractionDiff(value: unknown): ExtractionDiff | null {
  if (!isRecord(value)) return null
  if (value.version !== extractionDiffVersion) return null

  const rawChanges = Array.isArray(value.changes) ? value.changes : []
  const skills = isRecord(value.skills) ? value.skills : {}
  const readSkills = (key: 'added' | 'removed'): ExtractionDiffSkillRef[] => {
    const raw = Array.isArray(skills[key]) ? (skills[key] as unknown[]) : []
    return raw
      .map(parseSkillRef)
      .filter((skill): skill is ExtractionDiffSkillRef => skill !== null)
  }
  const rawUpdated = Array.isArray(skills.updated)
    ? (skills.updated as unknown[])
    : []

  return {
    version: extractionDiffVersion,
    changes: rawChanges
      .map(parseChange)
      .filter((change): change is ExtractionDiffChange => change !== null),
    skills: {
      added: readSkills('added'),
      removed: readSkills('removed'),
      updated: rawUpdated
        .map(parseSkillUpdate)
        .filter((item): item is ExtractionDiffSkillUpdate => item !== null),
    },
  }
}

/** 变更区是否有内容。空 diff 也是合法结果——恢复到同一份内容就什么都没改。 */
export function isEmptyExtractionDiff(diff: ExtractionDiff): boolean {
  return (
    diff.changes.length === 0 &&
    diff.skills.added.length === 0 &&
    diff.skills.removed.length === 0 &&
    diff.skills.updated.length === 0
  )
}

export function getExtractionDiffFieldLabel(path: string): string {
  return fieldLabels[path] ?? path.replace(/^\//, '')
}

export function getExtractionDiffSkillFieldLabel(path: string): string {
  return skillFieldLabels[path] ?? path.replace(/^\//, '')
}

export function getExtractionDiffOperationLabel(
  operation: ExtractionDiffOperation,
): string {
  return operationLabels[operation]
}

/**
 * 把任意 diff 值渲染成一行可读文本。
 *
 * 长文本（岗位定义、职责条目）截断到 80 字，因为变更区是概览：要看全文，右边
 * 就是这份修订的完整快照。数组只报条数，逐条比对不是这一层该干的事。
 */
export function formatExtractionDiffValue(value: unknown): string {
  if (value === null || value === undefined) return '（空）'
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (typeof value === 'number') {
    return Number.isInteger(value) ? String(value) : value.toFixed(2)
  }
  if (Array.isArray(value)) {
    return value.length === 0 ? '（空）' : `${value.length} 项`
  }
  if (typeof value === 'object') {
    const record = value as Record<string, unknown>
    if (typeof record.text === 'string') return truncate(record.text)
    return '（结构化内容）'
  }
  return truncate(String(value))
}

function truncate(text: string, limit = 80): string {
  const normalized = text.trim()
  if (normalized.length === 0) return '（空）'
  return normalized.length > limit
    ? `${normalized.slice(0, limit)}…`
    : normalized
}

export type ExtractionDiffCounts = {
  addedSkills: number
  removedSkills: number
  updatedSkills: number
  changedFields: number
}

export function countExtractionDiff(diff: ExtractionDiff): ExtractionDiffCounts {
  return {
    addedSkills: diff.skills.added.length,
    removedSkills: diff.skills.removed.length,
    updatedSkills: diff.skills.updated.length,
    changedFields: diff.changes.length,
  }
}

/**
 * 时间线上那一行的紧凑标注，例如「技能 +2 -1 ~3 · 字段 2 处」。
 *
 * 与 `diff_summary` 并存而不是替换它：摘要讲的是「改了什么」，这里讲的是
 * 「改了多少」，两者在扫一列修订时解决的是不同问题。
 */
export function describeExtractionDiffCounts(
  counts: ExtractionDiffCounts,
): string {
  const skillParts: string[] = []
  if (counts.addedSkills > 0) skillParts.push(`+${counts.addedSkills}`)
  if (counts.removedSkills > 0) skillParts.push(`-${counts.removedSkills}`)
  if (counts.updatedSkills > 0) skillParts.push(`~${counts.updatedSkills}`)

  const parts: string[] = []
  if (skillParts.length > 0) parts.push(`技能 ${skillParts.join(' ')}`)
  if (counts.changedFields > 0) parts.push(`字段 ${counts.changedFields} 处`)
  return parts.join(' · ')
}
