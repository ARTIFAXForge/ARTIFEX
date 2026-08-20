import { buildJobsPath } from '../jobs/jobQuery.ts'
import type { OccupationField } from '../fields/api.ts'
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
  level: string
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

export function buildGraphJobsPath(
  filters: GraphExplorerJobFilters,
): string {
  return buildJobsPath({
    page: 1,
    pageSize: 100,
    keyword: filters.keyword.trim() || undefined,
    field: filters.field || undefined,
    level: filters.level || undefined,
  })
}
