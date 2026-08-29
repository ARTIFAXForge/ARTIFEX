/**
 * 单节点检查器的展示模型：按节点类型给出可读事实与可点链接。
 */

import {
  getGraphFieldHref,
  getGraphJobHref,
} from '../../navigation/workspaceLocation.ts'
import {
  readCount,
  readNumber,
  readString,
  readStringList,
} from './records.ts'
import {
  getGraphDetailLabel,
  getJobLevelLabel,
  getSkillCategoryLabel,
  graphDetailMissingValue,
  type GraphDetailLabelKey,
} from './strings.zh.ts'
import type {
  EvidenceGraphNodeDetail,
  FieldGraphNodeDetail,
  GraphNodeDetail,
  GraphNodeDetailEntry,
  JobGraphNodeDetail,
  OtherGraphNodeDetail,
  SkillGraphNodeDetail,
} from './detailTypes.ts'
import type {
  GraphModel,
  GraphNodeKind,
  GraphViewEdge,
  GraphViewNode,
  JsonValue,
} from './graphTypes.ts'

const jobSkillRelationTypes = new Set(['REQUIRES', 'PREFERS'])

function nodeTitle(node: GraphViewNode): string {
  return node.label.trim() || graphDetailMissingValue
}

/**
 * 展示键与文案键分开：领域节点的 `name` 条目显示为「显示名」、`jobCount` 显示为
 * 「岗位数」，而技能节点的 `jobCount` 显示为「关联岗位数」。键是契约，文案不是。
 */
function entry(
  key: string,
  labelKey: GraphDetailLabelKey,
  value: string | null,
  rawValue: JsonValue | null = null,
): GraphNodeDetailEntry {
  return {
    key,
    label: getGraphDetailLabel(labelKey),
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

/** SUPPORTED_BY 直接连到本技能节点时，另一端的证据。 */
function directlySupportingEvidence(
  edge: GraphViewEdge,
  node: GraphViewNode,
  nodeById: ReadonlyMap<string, GraphViewNode>,
): GraphViewNode | null {
  if (edge.relType !== 'SUPPORTED_BY') return null
  const linkedId = edge.source === node.id
    ? edge.target
    : edge.target === node.id
      ? edge.source
      : null
  if (!linkedId) return null
  const evidence = nodeById.get(linkedId)
  return evidence?.kind === 'Evidence' ? evidence : null
}

/**
 * SUPPORTED_BY 挂在岗位上、只用 properties.skill_id 标注归属时的证据。
 * 领域全景图走的就是这条路径，边的两端都不是技能节点。
 */
function skillTaggedEvidence(
  edge: GraphViewEdge,
  skillId: string | null,
  nodeById: ReadonlyMap<string, GraphViewNode>,
): GraphViewNode | null {
  if (edge.relType !== 'SUPPORTED_BY' || !skillId) return null
  if (readString(edge.properties, ['skill_id']) !== skillId) return null
  const source = nodeById.get(edge.source)
  if (source?.kind === 'Evidence') return source
  const target = nodeById.get(edge.target)
  return target?.kind === 'Evidence' ? target : null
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

    for (const evidence of [
      directlySupportingEvidence(edge, node, nodeById),
      skillTaggedEvidence(edge, skillId, nodeById),
    ]) {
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
      entry('name', 'name', name, name),
      entry('field', 'field', field.name, field.code ?? field.name),
      entry('level', 'level', level ? getJobLevelLabel(level) : null, level),
      entry('confidence', 'confidence', confidenceLabel(confidence), confidence),
      entry(
        'requiredSkillCount',
        'requiredSkillCount',
        String(requiredSkillCount),
        requiredSkillCount,
      ),
      entry(
        'preferredSkillCount',
        'preferredSkillCount',
        String(preferredSkillCount),
        preferredSkillCount,
      ),
    ],
  }
}

function skillDetail(node: GraphViewNode, model: GraphModel): SkillGraphNodeDetail {
  const name = readString(node.properties, ['name', 'skill_name']) ?? nodeTitle(node)
  const skillId = readString(node.properties, ['skill_id', 'id'])
  const category = node.skillCategory ?? readString(node.properties, ['category'])
  const jobCount = linkedNodeIds(node, model, jobSkillRelationTypes, 'Job').size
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
      entry('name', 'name', name, name),
      entry(
        'category',
        'category',
        category ? getSkillCategoryLabel(category) : null,
        category,
      ),
      entry('jobCount', 'jobCount', String(jobCount), jobCount),
      entry('evidenceCount', 'evidenceCount', String(evidenceCount), evidenceCount),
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
      entry('name', 'displayName', name, name),
      entry('fieldCode', 'fieldCode', fieldCode, fieldCode),
      entry('jobCount', 'fieldJobCount', String(jobCount), jobCount),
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
      entry('source', 'source', sourceName, sourceName ?? sourceId),
    ],
  }
}

function otherDetail(node: GraphViewNode): OtherGraphNodeDetail {
  if (node.kind === 'Source') {
    const name = readString(node.properties, ['name', 'display_name']) ?? nodeTitle(node)
    return {
      kind: 'Source',
      title: name,
      entries: [entry('name', 'name', name, name)],
    }
  }

  return {
    kind: 'Unknown',
    title: nodeTitle(node),
    entries: [],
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

/** 在构建检查器模型的调用点上刻意保留的可读别名。 */
export const buildGraphNodeDetail = getGraphNodeDetail
