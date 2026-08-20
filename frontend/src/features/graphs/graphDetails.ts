import {
  getGraphFieldHref,
  getGraphJobHref,
} from '../../components/navigation/workspaceLocation.ts'
import {
  jobLevelLabels,
  skillCategoryLabels,
} from './graphAxis.ts'
import type {
  GraphModel,
  GraphNodeKind,
  GraphViewNode,
} from './graphModel.ts'
import type { JsonObject, JsonValue } from './types.ts'

/** A visible fallback is preferable to a made-up business value in the inspector. */
export const graphDetailMissingValue = '未提供'
/** 图谱投影没有复制岗位库编号时，必须把缺失层级说清楚。 */
export const graphProjectionMissingValue = '该字段不在图谱投影中'

export type GraphNodeDetailEntry = {
  /** Stable presentation key; the Chinese label is intentionally kept separate. */
  key: string
  label: string
  value: string
  /** Canonical value behind the display string, useful for links and tests. */
  rawValue: JsonValue | null
}

type GraphNodeDetailBase = {
  kind: GraphNodeKind
  title: string
  entries: GraphNodeDetailEntry[]
}

export type JobGraphNodeDetail = GraphNodeDetailBase & {
  kind: 'Job'
  name: string
  jobId: string | null
  jobNumber: string | null
  fieldName: string | null
  fieldCode: string | null
  level: string | null
  confidence: number | null
  requiredSkillCount: number
  preferredSkillCount: number
  jobHref: string | null
}

export type SkillGraphNodeDetail = GraphNodeDetailBase & {
  kind: 'Skill'
  name: string
  skillId: string | null
  category: string | null
  jobCount: number
  evidenceCount: number
}

export type FieldGraphNodeDetail = GraphNodeDetailBase & {
  kind: 'Field'
  name: string
  fieldCode: string | null
  jobCount: number
  fieldHref: string | null
}

export type EvidenceGraphNodeDetail = GraphNodeDetailBase & {
  kind: 'Evidence'
  evidenceId: string | null
  /** The original `text_span`, without the canvas label truncation. */
  text: string
  sourceName: string | null
  sourceId: string | null
}

export type OtherGraphNodeDetail = GraphNodeDetailBase & {
  kind: 'Source' | 'Unknown'
}

/**
 * A type-specific, display-ready representation for the inline graph inspector.
 *
 * Counts deliberately use the complete model rather than a filtered view so a
 * temporary visual filter never changes a node's semantic summary.
 */
export type GraphNodeDetail =
  | JobGraphNodeDetail
  | SkillGraphNodeDetail
  | FieldGraphNodeDetail
  | EvidenceGraphNodeDetail
  | OtherGraphNodeDetail

const jobSkillRelationTypes = new Set(['REQUIRES', 'PREFERS'])

function readString(
  properties: JsonObject,
  keys: readonly string[],
): string | null {
  for (const key of keys) {
    const value = properties[key]
    if (typeof value === 'string' && value.trim()) return value.trim()
  }
  return null
}

function readNumber(
  properties: JsonObject,
  keys: readonly string[],
): number | null {
  for (const key of keys) {
    const value = properties[key]
    if (typeof value === 'number' && Number.isFinite(value)) return value
    if (typeof value === 'string' && value.trim()) {
      const parsed = Number(value)
      if (Number.isFinite(parsed)) return parsed
    }
  }
  return null
}

function readCount(
  properties: JsonObject,
  keys: readonly string[],
): number | null {
  const value = readNumber(properties, keys)
  return value === null || value < 0 ? null : Math.floor(value)
}

function readStringList(
  properties: JsonObject,
  keys: readonly string[],
): string[] {
  const values = new Set<string>()
  for (const key of keys) {
    const value = properties[key]
    if (!Array.isArray(value)) continue
    for (const item of value) {
      if (typeof item === 'string' && item.trim()) values.add(item.trim())
    }
  }
  return [...values]
}

function nodeTitle(node: GraphViewNode): string {
  return node.label.trim() || graphDetailMissingValue
}

function entry(
  key: string,
  label: string,
  value: string | null,
  rawValue: JsonValue | null = null,
): GraphNodeDetailEntry {
  return {
    key,
    label,
    value: value ?? graphDetailMissingValue,
    rawValue,
  }
}

function linkedNodes(
  node: GraphViewNode,
  model: GraphModel,
  relationTypes: ReadonlySet<string>,
): GraphViewNode[] {
  const linkedIds = new Set<string>()
  for (const edge of model.edges) {
    if (!relationTypes.has(edge.relType)) continue
    if (edge.source === node.id) linkedIds.add(edge.target)
    if (edge.target === node.id) linkedIds.add(edge.source)
  }
  return model.nodes.filter((candidate) => linkedIds.has(candidate.id))
}

function linkedNodeIds(
  node: GraphViewNode,
  model: GraphModel,
  relationTypes: ReadonlySet<string>,
  expectedKind: GraphNodeKind,
): Set<string> {
  return new Set(
    linkedNodes(node, model, relationTypes)
      .filter((candidate) => candidate.kind === expectedKind)
      .map((candidate) => candidate.id),
  )
}

function nodeIdentifier(
  node: GraphViewNode,
  keys: readonly string[],
): string {
  return readString(node.properties, keys) ?? node.id
}

function confidenceLabel(confidence: number | null): string | null {
  if (confidence === null) return null
  if (confidence < 0 || confidence > 1) return String(confidence)
  const percentage = confidence * 100
  return `${Number.isInteger(percentage) ? percentage : Number(percentage.toFixed(1))}%`
}

function fieldForJob(
  node: GraphViewNode,
  model: GraphModel,
): { name: string | null; code: string | null } {
  const field = linkedNodes(node, model, new Set(['BELONGS_TO_FIELD']))
    .find((candidate) => candidate.kind === 'Field')
  const propertyCode = readString(node.properties, ['field_code', 'field'])
  if (!field) {
    const propertyName = readString(node.properties, [
      'field_display_name',
      'field_name',
    ])
    return {
      name: propertyName ?? propertyCode,
      code: propertyCode,
    }
  }
  return {
    name: readString(field.properties, ['display_name', 'name']) ?? nodeTitle(field),
    code: readString(field.properties, ['code', 'field_code']) ?? propertyCode,
  }
}

function evidenceCountForSkill(node: GraphViewNode, model: GraphModel): number {
  const evidenceIds = new Set(
    readStringList(node.properties, ['evidence_ids']),
  )
  const skillId = readString(node.properties, ['skill_id', 'id'])
  const nodeById = new Map(model.nodes.map((candidate) => [candidate.id, candidate]))

  for (const edge of model.edges) {
    const touchesSkill = edge.source === node.id || edge.target === node.id
    if (touchesSkill && jobSkillRelationTypes.has(edge.relType)) {
      for (const evidenceId of readStringList(edge.properties, ['evidence_ids'])) {
        evidenceIds.add(evidenceId)
      }
    }

    const linkedEvidenceId = edge.source === node.id
      ? edge.target
      : edge.target === node.id
        ? edge.source
        : null
    if (edge.relType === 'SUPPORTED_BY' && linkedEvidenceId) {
      const evidence = nodeById.get(linkedEvidenceId)
      if (evidence?.kind === 'Evidence') {
        evidenceIds.add(nodeIdentifier(evidence, ['evidence_id', 'id']))
      }
    }

    const supportSkillId = readString(edge.properties, ['skill_id'])
    if (edge.relType === 'SUPPORTED_BY' && skillId && supportSkillId === skillId) {
      const source = nodeById.get(edge.source)
      const target = nodeById.get(edge.target)
      const evidence = source?.kind === 'Evidence'
        ? source
        : target?.kind === 'Evidence'
          ? target
          : null
      if (evidence) evidenceIds.add(nodeIdentifier(evidence, ['evidence_id', 'id']))
    }
  }

  return Math.max(
    evidenceIds.size,
    readCount(node.properties, ['evidence_count']) ?? 0,
  )
}

function jobDetail(node: GraphViewNode, model: GraphModel): JobGraphNodeDetail {
  const name = readString(node.properties, [
    'name',
    'job_name',
    'normalized_name',
  ]) ?? nodeTitle(node)
  const jobId = readString(node.properties, ['job_id', 'id'])
  const jobNumber = readString(node.properties, ['job_number', 'number'])
  const field = fieldForJob(node, model)
  const level = readString(node.properties, ['level']) ?? node.jobLevel
  const confidence = readNumber(node.properties, ['confidence', 'overall_confidence'])
  const requiredSkillCount = linkedNodeIds(
    node,
    model,
    new Set(['REQUIRES']),
    'Skill',
  ).size
  const preferredSkillCount = linkedNodeIds(
    node,
    model,
    new Set(['PREFERS']),
    'Skill',
  ).size

  return {
    kind: 'Job',
    title: name,
    name,
    jobId,
    jobNumber,
    fieldName: field.name,
    fieldCode: field.code,
    level,
    confidence,
    requiredSkillCount,
    preferredSkillCount,
    jobHref: jobId ? getGraphJobHref(jobId) : null,
    entries: [
      entry('name', '名称', name, name),
      entry(
        'jobNumber',
        '岗位编号',
        jobNumber ?? graphProjectionMissingValue,
        jobNumber,
      ),
      entry('field', '领域', field.name, field.code ?? field.name),
      entry('level', '层级', level ? jobLevelLabels[level] ?? level : null, level),
      entry('confidence', '置信度', confidenceLabel(confidence), confidence),
      entry('requiredSkillCount', '必备技能数', String(requiredSkillCount), requiredSkillCount),
      entry('preferredSkillCount', '加分技能数', String(preferredSkillCount), preferredSkillCount),
    ],
  }
}

function skillDetail(node: GraphViewNode, model: GraphModel): SkillGraphNodeDetail {
  const name = readString(node.properties, ['name', 'skill_name']) ?? nodeTitle(node)
  const skillId = readString(node.properties, ['skill_id', 'id'])
  const category = node.skillCategory ?? readString(node.properties, ['category'])
  const jobCount = linkedNodeIds(
    node,
    model,
    jobSkillRelationTypes,
    'Job',
  ).size
  const evidenceCount = evidenceCountForSkill(node, model)

  return {
    kind: 'Skill',
    title: name,
    name,
    skillId,
    category,
    jobCount,
    evidenceCount,
    entries: [
      entry('name', '名称', name, name),
      entry(
        'category',
        '技术栈',
        category ? skillCategoryLabels[category] ?? category : null,
        category,
      ),
      entry('jobCount', '关联岗位数', String(jobCount), jobCount),
      entry('evidenceCount', '证据数', String(evidenceCount), evidenceCount),
    ],
  }
}

function fieldDetail(node: GraphViewNode, model: GraphModel): FieldGraphNodeDetail {
  const name = readString(node.properties, ['display_name', 'name']) ?? nodeTitle(node)
  const fieldCode = readString(node.properties, ['code', 'field_code'])
  const connectedJobCount = linkedNodeIds(
    node,
    model,
    new Set(['BELONGS_TO_FIELD']),
    'Job',
  ).size
  const jobCount = Math.max(
    connectedJobCount,
    readCount(node.properties, ['job_count']) ?? 0,
  )

  return {
    kind: 'Field',
    title: name,
    name,
    fieldCode,
    jobCount,
    fieldHref: fieldCode ? getGraphFieldHref(fieldCode) : null,
    entries: [
      entry('name', '显示名', name, name),
      entry('fieldCode', '领域代码', fieldCode, fieldCode),
      entry('jobCount', '岗位数', String(jobCount), jobCount),
    ],
  }
}

function evidenceDetail(
  node: GraphViewNode,
  model: GraphModel,
): EvidenceGraphNodeDetail {
  const text = readString(node.properties, [
    'text_span',
    'text',
    'source_text',
  ]) ?? nodeTitle(node)
  const source = linkedNodes(node, model, new Set(['FROM_SOURCE']))
    .find((candidate) => candidate.kind === 'Source')
  const sourceId = source
    ? readString(source.properties, ['source_id', 'id'])
    : readString(node.properties, ['source_id'])
  const sourceName = source
    ? readString(source.properties, ['name', 'display_name']) ?? nodeTitle(source)
    : readString(node.properties, ['source_name', 'source']) ?? sourceId
  const evidenceId = readString(node.properties, ['evidence_id', 'id'])

  return {
    kind: 'Evidence',
    title: text,
    evidenceId,
    text,
    sourceName,
    sourceId,
    entries: [
      entry('source', '来源', sourceName, sourceName ?? sourceId),
    ],
  }
}

function otherDetail(node: GraphViewNode): OtherGraphNodeDetail {
  if (node.kind === 'Source') {
    const name = readString(node.properties, ['name', 'display_name']) ?? nodeTitle(node)
    const sourceId = readString(node.properties, ['source_id', 'id'])
    return {
      kind: 'Source',
      title: name,
      entries: [
        entry('name', '名称', name, name),
        entry('sourceId', '来源编号', sourceId, sourceId),
      ],
    }
  }

  return {
    kind: 'Unknown',
    title: nodeTitle(node),
    entries: [entry('nodeId', '节点标识', node.id, node.id)],
  }
}

export function getGraphNodeDetail(
  node: GraphViewNode,
  model: GraphModel,
): GraphNodeDetail {
  switch (node.kind) {
    case 'Job':
      return jobDetail(node, model)
    case 'Skill':
      return skillDetail(node, model)
    case 'Field':
      return fieldDetail(node, model)
    case 'Evidence':
      return evidenceDetail(node, model)
    case 'Source':
    case 'Unknown':
      return otherDetail(node)
  }
}

/** Alias kept intentionally readable at call sites that build an inspector model. */
export const buildGraphNodeDetail = getGraphNodeDetail
