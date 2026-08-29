/**
 * 把 `GET /graphs/jobs/{job_id}` 的响应转成 `GraphCanvas` 需要的
 * `GraphSnapshotExport`。
 *
 * 这是一次纯形状转换：节点与关系全部来自服务端已经返回的投影，不补边、不推断
 * 权重、不合并同名节点，也不发明服务端没有返回的关系。缺少业务标识的节点无法
 * 稳定成键，直接丢弃并计入 `droppedNodeCount`，由界面显示这个事实——画一张看
 * 起来正常但缺节点的图比空图更糟。
 *
 * 关系类型与 `database/neo4j/queries/replace_job_projection.cypher` 写入的
 * 一致：BELONGS_TO_FIELD / REQUIRES / PREFERS / SUPPORTED_BY / FROM_SOURCE。
 */

import type {
  GraphSnapshotEdge,
  GraphSnapshotExport,
  GraphSnapshotNode,
  JobGraphData,
  JsonObject,
} from '../graphs/types'

/** 本地拼装的快照标识；带前缀是为了不被误读成后端生成的快照编号。 */
export const JOB_GRAPH_SNAPSHOT_ID = 'agent-run-job-graph'

export type JobGraphSnapshot = {
  snapshot: GraphSnapshotExport
  /** 缺少业务标识、无法稳定成键而被丢弃的节点数。 */
  droppedNodeCount: number
}

function readString(source: JsonObject | null, key: string): string | null {
  if (!source) return null
  const value = source[key]
  return typeof value === 'string' && value.trim() ? value : null
}

function node(
  elementId: string,
  label: string,
  properties: JsonObject,
): GraphSnapshotNode {
  return { element_id: elementId, labels: [label], properties }
}

function edge(
  relationshipId: string,
  relType: string,
  source: string,
  target: string,
  properties: JsonObject = {},
): GraphSnapshotEdge {
  return {
    relationship_id: relationshipId,
    rel_type: relType,
    source_element_id: source,
    target_element_id: target,
    properties,
  }
}

export function adaptJobGraph(
  data: JobGraphData,
  producedAt: string,
): JobGraphSnapshot {
  const nodes: GraphSnapshotNode[] = []
  const edges: GraphSnapshotEdge[] = []
  const seenNodes = new Set<string>()
  const seenEdges = new Set<string>()
  let droppedNodeCount = 0

  function addNode(
    elementId: string,
    label: string,
    properties: JsonObject,
  ): void {
    if (seenNodes.has(elementId)) return
    seenNodes.add(elementId)
    nodes.push(node(elementId, label, properties))
  }

  /*
   * `read_job_evidences.cypher` returns one row per SUPPORTED_BY relationship,
   * and the projection writes one per (skill edge, evidence) pair — so the same
   * evidence arrives several times for a job that cites it for several skills.
   * The graph model keys edges by relationship_id and has no multi-edge
   * concept, so the pair is collapsed here rather than emitted twice.
   */
  function addEdge(
    relationshipId: string,
    relType: string,
    source: string,
    target: string,
    properties: JsonObject = {},
  ): void {
    if (seenEdges.has(relationshipId)) return
    seenEdges.add(relationshipId)
    edges.push(edge(relationshipId, relType, source, target, properties))
  }

  const jobId = readString(data.job, 'job_id')
  if (jobId === null) {
    // Without the job there is nothing to hang the graph on; every edge in the
    // projection starts at it.
    return {
      snapshot: {
        snapshot_id: JOB_GRAPH_SNAPSHOT_ID,
        label: null,
        created_at: producedAt,
        nodes: [],
        edges: [],
        stats: {
          job_count: 0,
          skill_count: 0,
          field_count: 0,
          evidence_count: 0,
          source_count: 0,
          edge_count: 0,
        },
      },
      droppedNodeCount: 1,
    }
  }

  const jobKey = `job:${jobId}`
  addNode(jobKey, 'Job', data.job)

  let fieldCount = 0
  const fieldCode = readString(data.field, 'code')
  if (data.field && fieldCode !== null) {
    const fieldKey = `field:${fieldCode}`
    addNode(fieldKey, 'Field', data.field)
    fieldCount = 1
    addEdge(`${jobKey}->${fieldKey}`, 'BELONGS_TO_FIELD', jobKey, fieldKey)
  } else if (data.field) {
    droppedNodeCount += 1
  }

  let skillCount = 0
  data.skills.forEach((entry, index) => {
    const skillId = readString(entry.skill, 'skill_id')
    if (skillId === null) {
      droppedNodeCount += 1
      return
    }
    const skillKey = `skill:${skillId}`
    if (!seenNodes.has(skillKey)) skillCount += 1
    addNode(skillKey, 'Skill', entry.skill)
    // 需求类型编码在关系类型上（REQUIRES / PREFERS），由 storage/neo4j/graph.py
    // 作为 `type` 写进 relationship。未知取值不改写成 REQUIRES：图例会把它归入
    // 「其他关系」，而不是谎报成必备技能。
    const relType = readString(entry.relationship, 'type') ?? 'RELATED_TO'
    const edgeId = readString(entry.relationship, 'edge_id') ?? `skill#${index}`
    addEdge(edgeId, relType, jobKey, skillKey, entry.relationship)
  })

  let evidenceCount = 0
  let sourceCount = 0
  data.evidences.forEach((entry) => {
    const evidenceId = readString(entry.evidence, 'evidence_id')
    if (evidenceId === null) {
      droppedNodeCount += 1
      return
    }
    const evidenceKey = `evidence:${evidenceId}`
    if (!seenNodes.has(evidenceKey)) evidenceCount += 1
    addNode(evidenceKey, 'Evidence', entry.evidence)
    addEdge(`${jobKey}->${evidenceKey}`, 'SUPPORTED_BY', jobKey, evidenceKey)

    const sourceId = readString(entry.source, 'source_id')
    if (entry.source && sourceId !== null) {
      const sourceKey = `source:${sourceId}`
      if (!seenNodes.has(sourceKey)) sourceCount += 1
      addNode(sourceKey, 'Source', entry.source)
      addEdge(
        `${evidenceKey}->${sourceKey}`,
        'FROM_SOURCE',
        evidenceKey,
        sourceKey,
      )
    } else if (entry.source) {
      droppedNodeCount += 1
    }
  })

  return {
    snapshot: {
      snapshot_id: JOB_GRAPH_SNAPSHOT_ID,
      label: null,
      created_at: producedAt,
      nodes,
      edges,
      stats: {
        job_count: 1,
        skill_count: skillCount,
        field_count: fieldCount,
        evidence_count: evidenceCount,
        source_count: sourceCount,
        edge_count: edges.length,
      },
    },
    droppedNodeCount,
  }
}
