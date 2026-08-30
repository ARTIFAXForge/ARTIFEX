import { buildJobsPath } from '../jobs/jobQuery.ts'
import type { OccupationField } from '../fields/api.ts'
import type { JobLevel } from '../jobs/api.ts'
import type {
  FieldGraphData,
  GraphSnapshotEdge,
  GraphSnapshotExport,
  GraphSnapshotNode,
  JobGraphData,
  JsonObject,
  JsonValue,
} from './types.ts'

export type GraphExplorerQueryKind = 'job' | 'field'

export type GraphExplorerJobFilters = {
  keyword: string
  field: string
  level: JobLevel | ''
  page?: number
  pageSize?: number
}

/**
 * 侧栏岗位面板的每页条数。
 *
 * 以前这里取 100 并在内存里做 substring 过滤，于是「共 N 项」写的是服务端总数、
 * 列表渲染的却是当前页过滤后的子集：输入关键词计数纹丝不动，真正匹配的岗位
 * 落在第二页时还会弹出「没有匹配岗位」。改成服务端筛选之后每页只需要够铺满
 * 一屏，50 条既能减少一次下钻的传输量，也让分页条真正有意义。
 */
export const graphExplorerJobPageSize = 50

/** 地址栏里承载侧栏岗位关键词的查询参数。 */
export const graphExplorerJobQueryParam = 'jobq'

export type GraphExplorerJobQuery = {
  page: number
  pageSize: number
  keyword?: string | undefined
  field?: string | undefined
  level?: JobLevel | undefined
}

function readValue(
  record: JsonObject | null | undefined,
  key: string,
): JsonValue | undefined {
  return record?.[key]
}

function readString(
  record: JsonObject | null | undefined,
  keys: string[],
): string | null {
  for (const key of keys) {
    const value = readValue(record, key)
    if (typeof value === 'string' && value.trim()) return value.trim()
  }
  return null
}

function readNumber(
  record: JsonObject | null | undefined,
  keys: string[],
): number | null {
  for (const key of keys) {
    const value = readValue(record, key)
    if (typeof value === 'number' && Number.isFinite(value)) return value
  }
  return null
}

function readStringArray(
  record: JsonObject | null | undefined,
  keys: string[],
): string[] {
  for (const key of keys) {
    const value = readValue(record, key)
    if (!Array.isArray(value)) continue
    return value.filter((item): item is string => typeof item === 'string')
  }
  return []
}

function nodeIdentifier(
  record: JsonObject | null | undefined,
  keys: string[],
): string | null {
  return readString(record, keys)
}

function normalizeRelationshipType(
  relationship: JsonObject,
): string {
  const value = readString(relationship, ['rel_type', 'type', 'relationship'])
  return value?.toUpperCase() ?? 'RELATED_TO'
}

function relationRequirement(relType: string): string {
  if (relType === 'REQUIRES') return '必备'
  if (relType === 'PREFERS') return '加分'
  return relType
}

function addNode(
  nodes: Map<string, GraphSnapshotNode>,
  id: string,
  labels: string[],
  properties: JsonObject,
): void {
  if (!nodes.has(id)) {
    nodes.set(id, { element_id: id, labels, properties })
  }
}

function addEdge(
  edges: GraphSnapshotEdge[],
  source: string,
  target: string,
  relType: string,
  properties: JsonObject,
  index: number,
): void {
  edges.push({
    source_element_id: source,
    target_element_id: target,
    relationship_id: readString(properties, ['relationship_id', 'id', 'edge_id'])
      ?? `${relType}:${source}:${target}:${index}`,
    rel_type: relType,
    properties,
  })
}

function addSkillRelation(
  nodes: Map<string, GraphSnapshotNode>,
  edges: GraphSnapshotEdge[],
  sourceId: string,
  skill: JsonObject,
  relationship: JsonObject,
  idSuffix: string,
  edgeIndex: number,
): string | null {
  const skillId = nodeIdentifier(skill, ['skill_id', 'id', 'code'])
  if (!skillId) return null

  const relType = normalizeRelationshipType(relationship)
  const relationshipEvidenceIds = readStringArray(relationship, ['evidence_ids'])
  const evidenceIds = relationshipEvidenceIds.length > 0
    ? relationshipEvidenceIds
    : readStringArray(skill, ['evidence_ids'])
  const weight = readNumber(relationship, ['weight'])
  const confidence = readNumber(relationship, ['confidence'])
  const skillNodeId = `skill:${skillId}:${idSuffix}`
  const skillProperties: JsonObject = {
    ...skill,
    required: relationRequirement(relType),
    weight,
    confidence,
    evidence_ids: evidenceIds,
    evidence_count: evidenceIds.length,
  }
  addNode(nodes, skillNodeId, ['Skill'], skillProperties)
  addEdge(edges, sourceId, skillNodeId, relType, {
    ...relationship,
    weight,
    confidence,
    evidence_ids: evidenceIds,
  }, edgeIndex)
  return skillNodeId
}

function addEvidenceEdges(
  nodes: Map<string, GraphSnapshotNode>,
  edges: GraphSnapshotEdge[],
  sourceId: string,
  evidenceEdges: { evidence: JsonObject; source: JsonObject | null }[],
  edgeIndexStart: number,
): number {
  let edgeIndex = edgeIndexStart
  const supportedEdgeKeys = new Set<string>()
  const sourceEdgeKeys = new Set<string>()
  for (const evidenceEdge of evidenceEdges) {
    const evidenceId = nodeIdentifier(evidenceEdge.evidence, [
      'evidence_id',
      'id',
    ])
    if (!evidenceId) continue
    const evidenceNodeId = `evidence:${evidenceId}`
    addNode(nodes, evidenceNodeId, ['Evidence'], evidenceEdge.evidence)
    const supportedEdgeKey = `${sourceId}:${evidenceNodeId}`
    if (!supportedEdgeKeys.has(supportedEdgeKey)) {
      addEdge(edges, sourceId, evidenceNodeId, 'SUPPORTED_BY', {}, edgeIndex)
      supportedEdgeKeys.add(supportedEdgeKey)
      edgeIndex += 1
    }

    const sourceIdValue = nodeIdentifier(evidenceEdge.source, [
      'source_id',
      'id',
    ])
    if (!sourceIdValue || !evidenceEdge.source) continue
    const sourceNodeId = `source:${sourceIdValue}`
    addNode(nodes, sourceNodeId, ['Source'], evidenceEdge.source)
    const sourceEdgeKey = `${evidenceNodeId}:${sourceNodeId}`
    if (sourceEdgeKeys.has(sourceEdgeKey)) continue
    addEdge(edges, evidenceNodeId, sourceNodeId, 'FROM_SOURCE', {}, edgeIndex)
    sourceEdgeKeys.add(sourceEdgeKey)
    edgeIndex += 1
  }
  return edgeIndex
}

function createSnapshot(
  identifier: string,
  label: string,
  nodes: Map<string, GraphSnapshotNode>,
  edges: GraphSnapshotEdge[],
): GraphSnapshotExport {
  const nodeList = [...nodes.values()]
  const count = (kind: string) => nodeList.filter((node) => node.labels.includes(kind)).length
  return {
    snapshot_id: `explore:${identifier}`,
    label,
    created_at: '',
    nodes: nodeList,
    edges,
    stats: {
      job_count: count('Job'),
      skill_count: count('Skill'),
      field_count: count('Field'),
      evidence_count: count('Evidence'),
      source_count: count('Source'),
      edge_count: edges.length,
    },
  }
}

export function buildFieldGraphSnapshot(
  data: FieldGraphData,
  identifier: string,
): GraphSnapshotExport {
  const nodes = new Map<string, GraphSnapshotNode>()
  const edges: GraphSnapshotEdge[] = []
  const fieldCode = nodeIdentifier(data.field, ['code', 'field_code']) ?? identifier
  const fieldNodeId = `field:${fieldCode}`
  addNode(nodes, fieldNodeId, ['Field'], data.field)

  for (const [jobIndex, job] of data.jobs.entries()) {
    const jobId = nodeIdentifier(job, ['job_id', 'id']) ?? `row-${jobIndex}`
    const jobNodeId = `job:${jobId}`
    addNode(nodes, jobNodeId, ['Job'], job)
    addEdge(edges, jobNodeId, fieldNodeId, 'BELONGS_TO_FIELD', {}, jobIndex)
  }

  let edgeIndex = edges.length
  for (const [skillIndex, skillEdge] of data.skill_edges.entries()) {
    const jobId = nodeIdentifier(skillEdge.relationship, [
      'job_id',
      'source_job_id',
    ]) ?? nodeIdentifier(skillEdge.skill, ['job_id'])
    const sourceId = jobId && nodes.has(`job:${jobId}`)
      ? `job:${jobId}`
      : fieldNodeId
    addSkillRelation(
      nodes,
      edges,
      sourceId,
      skillEdge.skill,
      skillEdge.relationship,
      jobId ?? `field-${skillIndex}`,
      edgeIndex,
    )
    edgeIndex += 1
  }

  for (const [jobId, evidenceEdges] of Object.entries(data.evidences_by_job)) {
    const sourceId = nodes.has(`job:${jobId}`) ? `job:${jobId}` : fieldNodeId
    edgeIndex = addEvidenceEdges(nodes, edges, sourceId, evidenceEdges, edgeIndex)
  }

  return createSnapshot(identifier, '领域全景图', nodes, edges)
}

export function buildJobGraphSnapshot(
  data: JobGraphData,
  identifier: string,
): GraphSnapshotExport {
  const nodes = new Map<string, GraphSnapshotNode>()
  const edges: GraphSnapshotEdge[] = []
  const jobId = nodeIdentifier(data.job, ['job_id', 'id']) ?? identifier
  const jobNodeId = `job:${jobId}`
  addNode(nodes, jobNodeId, ['Job'], data.job)

  let edgeIndex = 0
  if (data.field) {
    const fieldCode = nodeIdentifier(data.field, ['code', 'field_code']) ?? 'unknown'
    const fieldNodeId = `field:${fieldCode}`
    addNode(nodes, fieldNodeId, ['Field'], data.field)
    addEdge(edges, jobNodeId, fieldNodeId, 'BELONGS_TO_FIELD', {}, edgeIndex)
    edgeIndex += 1
  }

  for (const [skillIndex, skillEdge] of data.skills.entries()) {
    addSkillRelation(
      nodes,
      edges,
      jobNodeId,
      skillEdge.skill,
      skillEdge.relationship,
      `job-${jobId}-${skillIndex}`,
      edgeIndex,
    )
    edgeIndex += 1
  }

  addEvidenceEdges(nodes, edges, jobNodeId, data.evidences, edgeIndex)
  return createSnapshot(identifier, '岗位技能图谱', nodes, edges)
}

export function buildGraphSnapshotFromData(
  kind: GraphExplorerQueryKind,
  data: FieldGraphData | JobGraphData,
  identifier: string,
): GraphSnapshotExport {
  return kind === 'field'
    ? buildFieldGraphSnapshot(data as FieldGraphData, identifier)
    : buildJobGraphSnapshot(data as JobGraphData, identifier)
}

export function selectDefaultField(
  fields: OccupationField[],
  preferredCode = 'artificial_intelligence',
): OccupationField | null {
  return fields.find((field) => field.code === preferredCode) ?? fields[0] ?? null
}

/**
 * 侧栏岗位面板的请求参数。组件把它直接摊进 `getJobs`，`buildGraphJobsPath`
 * 也由它生成 —— 两者共用一份归一化逻辑，测试里断言的 URL 就是线上真实发出的
 * 那一条，不会再出现「测试写的是服务端筛选、生产做的是内存过滤」的分叉。
 *
 * 不传 page/pageSize 时保留「一次取回整个领域」的旧口径（1 / 100）；组件按页
 * 取数，会显式传入 `graphExplorerJobPageSize`。
 */
export function buildGraphJobsQuery(
  filters: GraphExplorerJobFilters,
): GraphExplorerJobQuery {
  return {
    page: filters.page ?? 1,
    pageSize: filters.pageSize ?? 100,
    keyword: filters.keyword.trim() || undefined,
    field: filters.field || undefined,
    level: filters.level || undefined,
  }
}

export function buildGraphJobsPath(
  filters: GraphExplorerJobFilters,
): string {
  return buildJobsPath(buildGraphJobsQuery(filters))
}

/** 从 `location.search` 读回侧栏岗位关键词，坏输入一律当作「没有关键词」。 */
export function readGraphJobQuery(search: string): string {
  try {
    return new URLSearchParams(search).get(graphExplorerJobQueryParam)?.trim() ?? ''
  } catch {
    return ''
  }
}

/**
 * 只改写 `jobq` 一个参数，其余查询串与 hash 原样保留 —— 地址栏是全站共享的，
 * 整段重写会把别的页面刚写进去的筛选状态静默抹掉。
 *
 * 返回相对地址（path + search + hash），可直接交给 `history.replaceState`。
 */
export function applyGraphJobQuery(href: string, keyword: string): string {
  let url: URL
  try {
    url = new URL(href, 'http://graph-explorer.invalid')
  } catch {
    return href
  }
  const trimmed = keyword.trim()
  if (trimmed) url.searchParams.set(graphExplorerJobQueryParam, trimmed)
  else url.searchParams.delete(graphExplorerJobQueryParam)
  return `${url.pathname}${url.search}${url.hash}`
}
