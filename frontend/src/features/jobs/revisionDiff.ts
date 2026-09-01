import type { JobLevel } from './api.ts'
import type { ExtractionPayload } from './extractionApi.ts'

/**
 * 把服务端的 `diff_from_previous` 翻译成"这一版改了哪些能力项"。
 *
 * 后端 build_diff 返回的是 {changes, skills:{added,removed,updated}}，但契约把它
 * 声明成 additionalProperties: true 的自由对象——所以这里每一层都得自己校验，
 * 不能假设字段存在或类型正确。解析不出结构时返回 null，调用方回退到 diff_summary。
 */

export type RevisionDiffOperation = 'add' | 'remove' | 'replace'

/** 技能之外的字段变更（岗位名称、核心职责、典型行业应用场景……）。 */
export type RevisionFieldChange = {
  path: string
  label: string
  operation: RevisionDiffOperation
  description: string
}

/** 一条能力项的变更。updated 的 details 逐条说明改了什么。 */
export type RevisionSkillChange = {
  skillId: string
  name: string
  /** 必备 / 加分；服务端没给 required 时为 null，此时不渲染徽标。 */
  requirement: 'required' | 'preferred' | null
  details: string[]
}

export type RevisionCapabilityDiff = {
  added: RevisionSkillChange[]
  removed: RevisionSkillChange[]
  updated: RevisionSkillChange[]
  fieldChanges: RevisionFieldChange[]
  /** 三类技能变更 + 字段变更的总条数，为 0 时说明这一版没有实质变化。 */
  totalCount: number
}

const levelLabels: Record<JobLevel, string> = {
  intern: '实习',
  junior: '初级',
  intermediate: '中级',
  senior: '高级',
  expert: '专家',
}

/**
 * 字段标签沿用赛题原文的措辞（"核心职责""典型行业应用场景"），评审对照文档
 * 逐条打勾时不需要在心里做一次翻译。
 */
const fieldLabels: Record<string, string> = {
  '/title': '岗位名称',
  '/field': '岗位领域',
  '/level': '岗位层级',
  '/definition': '岗位定义',
  '/responsibilities': '核心职责',
  '/application_scenarios': '典型行业应用场景',
  '/overall_confidence': '总体置信度',
  '/warnings': '校验警告',
}

const skillFieldLabels: Record<string, string> = {
  '/name': '技能名称',
  '/required': '技能类别',
  '/weight': '权重',
  '/confidence': '置信度',
  '/category': '技术栈分类',
  '/evidence_ids': '证据',
  '/evidence_texts': '证据原文',
}

/** 这些路径上的数值是 0..1 的比例，按百分比读起来才有意义。 */
const ratioPaths = new Set([
  '/overall_confidence',
  '/weight',
  '/confidence',
])

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function readOperation(value: unknown): RevisionDiffOperation | null {
  return value === 'add' || value === 'remove' || value === 'replace'
    ? value
    : null
}

function formatRatio(value: number): string {
  return `${Math.round(value * 100)}%`
}

/** 数组型字段（职责、应用场景）里每一项的文本。 */
function textItems(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  const texts: string[] = []
  for (const item of value) {
    if (isRecord(item) && typeof item.text === 'string' && item.text.trim()) {
      texts.push(item.text.trim())
    } else if (typeof item === 'string' && item.trim()) {
      texts.push(item.trim())
    }
  }
  return texts
}

function quoteList(items: string[], limit = 3): string {
  const shown = items.slice(0, limit).map((item) => `「${item}」`).join('、')
  return items.length > limit ? `${shown} 等 ${items.length} 项` : shown
}

/** 标量值 → 可读文本；拿不准时返回 null，让调用方降级成"已更新"。 */
function scalarLabel(path: string, value: unknown): string | null {
  if (value === null || value === undefined) return null
  if (typeof value === 'number') {
    return ratioPaths.has(path) ? formatRatio(value) : String(value)
  }
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (typeof value === 'string') {
    if (path === '/level') return levelLabels[value as JobLevel] ?? value
    return value
  }
  if (isRecord(value) && typeof value.text === 'string') return value.text
  return null
}

/**
 * 数组字段的增删对比。服务端只给整段 before/after，这里算出差集，
 * 让"核心职责新增了哪一条"直接可读，而不是让人自己比对两段列表。
 */
function describeListChange(before: unknown, after: unknown): string | null {
  const beforeTexts = textItems(before)
  const afterTexts = textItems(after)
  if (beforeTexts.length === 0 && afterTexts.length === 0) return null

  const beforeSet = new Set(beforeTexts)
  const afterSet = new Set(afterTexts)
  const addedTexts = afterTexts.filter((text) => !beforeSet.has(text))
  const removedTexts = beforeTexts.filter((text) => !afterSet.has(text))

  const parts: string[] = []
  if (addedTexts.length) parts.push(`新增 ${quoteList(addedTexts)}`)
  if (removedTexts.length) parts.push(`移除 ${quoteList(removedTexts)}`)
  if (parts.length === 0) {
    // 文本没变但对象变了：只可能是证据引用这类附加信息更新。
    return '证据或附加信息已更新'
  }
  return parts.join('；')
}

function describeFieldChange(
  path: string,
  operation: RevisionDiffOperation,
  before: unknown,
  after: unknown,
): string {
  if (Array.isArray(before) || Array.isArray(after)) {
    return describeListChange(before, after) ?? '内容已更新'
  }

  const beforeLabel = scalarLabel(path, before)
  const afterLabel = scalarLabel(path, after)
  if (operation === 'add') {
    return afterLabel ? `设为「${afterLabel}」` : '已新增'
  }
  if (operation === 'remove') {
    return beforeLabel ? `移除「${beforeLabel}」` : '已移除'
  }
  if (beforeLabel && afterLabel) return `「${beforeLabel}」→「${afterLabel}」`
  return '内容已更新'
}

function parseSkillEntry(value: unknown): RevisionSkillChange | null {
  if (!isRecord(value)) return null
  const skillId = typeof value.skill_id === 'string' ? value.skill_id : null
  if (!skillId) return null
  const name = typeof value.name === 'string' && value.name.trim()
    ? value.name.trim()
    : skillId
  const requirement = typeof value.required === 'boolean'
    ? (value.required ? 'required' : 'preferred')
    : null
  return { skillId, name, requirement, details: [] }
}

function parseSkillList(value: unknown): RevisionSkillChange[] {
  if (!Array.isArray(value)) return []
  const entries: RevisionSkillChange[] = []
  for (const item of value) {
    const entry = parseSkillEntry(item)
    if (entry) entries.push(entry)
  }
  return entries
}

/** 单个技能内部的字段变更 → 一句人话。 */
function describeSkillChange(
  path: string,
  operation: RevisionDiffOperation,
  before: unknown,
  after: unknown,
): string | null {
  if (path === '/required') {
    if (typeof after !== 'boolean') return null
    return after ? '由加分技能调整为必备技能' : '由必备技能调整为加分技能'
  }
  if (path === '/evidence_ids' || path === '/evidence_texts') {
    const beforeCount = Array.isArray(before) ? before.length : 0
    const afterCount = Array.isArray(after) ? after.length : 0
    if (beforeCount === afterCount) return '证据引用已更新'
    return `证据 ${beforeCount} 条 → ${afterCount} 条`
  }

  const label = skillFieldLabels[path] ?? path
  const beforeLabel = scalarLabel(path, before)
  const afterLabel = scalarLabel(path, after)
  if (operation === 'add') {
    return afterLabel ? `${label}设为「${afterLabel}」` : `${label}已新增`
  }
  if (operation === 'remove') {
    return beforeLabel ? `${label}「${beforeLabel}」已移除` : `${label}已移除`
  }
  if (beforeLabel && afterLabel) {
    return `${label} ${beforeLabel} → ${afterLabel}`
  }
  return `${label}已更新`
}

/**
 * updated 条目只带 skill_id + changes，名称要回到当前预览版本的 payload 里取；
 * 取不到时退回 skill_id，至少不会渲染出一个空标题。
 */
function parseUpdatedSkills(
  value: unknown,
  payload: ExtractionPayload | null | undefined,
): RevisionSkillChange[] {
  if (!Array.isArray(value)) return []
  const byId = new Map(
    (payload?.skills ?? []).map((skill) => [skill.skill_id, skill]),
  )

  const entries: RevisionSkillChange[] = []
  for (const item of value) {
    if (!isRecord(item)) continue
    const skillId = typeof item.skill_id === 'string' ? item.skill_id : null
    if (!skillId) continue

    const details: string[] = []
    if (Array.isArray(item.changes)) {
      for (const change of item.changes) {
        if (!isRecord(change)) continue
        const path = typeof change.path === 'string' ? change.path : null
        const operation = readOperation(change.operation)
        if (!path || !operation) continue
        const detail = describeSkillChange(
          path,
          operation,
          change.before,
          change.after,
        )
        if (detail) details.push(detail)
      }
    }
    if (details.length === 0) continue

    const known = byId.get(skillId)
    entries.push({
      skillId,
      name: known?.name ?? skillId,
      requirement: known
        ? (known.required ? 'required' : 'preferred')
        : null,
      details,
    })
  }
  return entries
}

export function summarizeRevisionDiff(
  diff: Record<string, unknown> | null | undefined,
  payload: ExtractionPayload | null | undefined,
): RevisionCapabilityDiff | null {
  if (!isRecord(diff)) return null
  const skills = isRecord(diff.skills) ? diff.skills : null
  if (!skills && !Array.isArray(diff.changes)) return null

  const added = parseSkillList(skills?.added)
  const removed = parseSkillList(skills?.removed)
  const updated = parseUpdatedSkills(skills?.updated, payload)

  const fieldChanges: RevisionFieldChange[] = []
  if (Array.isArray(diff.changes)) {
    for (const change of diff.changes) {
      if (!isRecord(change)) continue
      const path = typeof change.path === 'string' ? change.path : null
      const operation = readOperation(change.operation)
      if (!path || !operation) continue
      fieldChanges.push({
        path,
        label: fieldLabels[path] ?? path,
        operation,
        description: describeFieldChange(
          path,
          operation,
          change.before,
          change.after,
        ),
      })
    }
  }

  return {
    added,
    removed,
    updated,
    fieldChanges,
    totalCount:
      added.length + removed.length + updated.length + fieldChanges.length,
  }
}
