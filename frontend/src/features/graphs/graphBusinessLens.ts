import { getGraphNodeNeighbors } from './api'
import type {
  GraphNeighborNode,
  GraphNeighborsResult,
  GraphNodeKindName,
  GraphNodeTypeName,
  GraphSnapshotExport,
  GraphSnapshotNode,
  JsonObject,
} from './types'

const kindByType: Record<GraphNodeTypeName, GraphNodeKindName> = {
  job: 'Job',
  field: 'Field',
  skill: 'Skill',
  evidence: 'Evidence',
  source: 'Source',
}

function identifierProperties(
  type: GraphNodeTypeName,
  businessId: string,
  label: string,
): JsonObject {
  switch (type) {
    case 'job': return { job_id: businessId, name: label }
    case 'field': return { code: businessId, display_name: label }
    case 'skill': return { skill_id: businessId, name: label }
    case 'evidence': return { evidence_id: businessId, text_span: label }
    case 'source': return { source_id: businessId, name: label }
  }
}

function snapshotNode(node: GraphNeighborNode): GraphSnapshotNode {
  return {
    element_id: node.node_id,
    labels: [kindByType[node.node_type]],
    properties: {
      ...identifierProperties(node.node_type, node.business_id, node.label),
      ...node.properties,
      field: node.field,
      level: node.level,
      category: node.category,
    },
  }
}

function centerNode(
  kind: GraphNodeKindName,
  businessId: string,
  center: GraphNeighborsResult['center'],
): GraphSnapshotNode {
  return {
    element_id: center.node_id,
    labels: [kind],
    properties: {
      ...identifierProperties(center.node_type, businessId, center.label),
    },
  }
}

function composeNodeId(kind: GraphNodeKindName, businessId: string): string {
  return `${kind.toLowerCase()}:${businessId}`
}

/**
 * 按后端公开的 `<node_type>:<business_id>` 复合节点 ID 直接定位中心，并消费
 * 邻域接口的全部游标页。`/graphs/nodes?q=` 是名称/别名/正文搜索，不是业务
 * ID 解析器；把 skill_id 塞给 q 会让合法的技能路由误报不存在。
 */
export async function loadGraphBusinessLens(
  kind: GraphNodeKindName,
  businessId: string,
  signal: AbortSignal,
  hops = 1,
  dependencies: {
    neighbors?: (
      nodeId: string,
      params: Parameters<typeof getGraphNodeNeighbors>[1],
      signal: AbortSignal,
    ) => Promise<GraphNeighborsResult>
  } = {},
): Promise<GraphSnapshotExport> {
  const neighbors = dependencies.neighbors ?? getGraphNodeNeighbors
  const centerId = composeNodeId(kind, businessId)
  const nodes = new Map<string, GraphSnapshotNode>()
  const edges = new Map<string, GraphSnapshotExport['edges'][number]>()
  const seenCursors = new Set<string>()
  let cursor: string | undefined
  let lensLabel: string | null = null

  while (true) {
    const result = await neighbors(centerId, {
      hops,
      limit: 500,
      ...(cursor ? { cursor } : {}),
    }, signal)
    if (nodes.size === 0) {
      lensLabel = result.center.label
      nodes.set(result.center.node_id, centerNode(kind, businessId, result.center))
    }
    for (const node of result.nodes) nodes.set(node.node_id, snapshotNode(node))
    for (const edge of result.edges) {
      edges.set(edge.edge_id, {
        relationship_id: edge.edge_id,
        source_element_id: edge.source_node_id,
        target_element_id: edge.target_node_id,
        rel_type: edge.edge_type.toUpperCase(),
        properties: {
          weight: edge.weight,
          confidence: edge.confidence,
          evidence_count: edge.evidence_count,
        },
      })
    }
    const next = result.truncation.next_cursor
    if (!result.truncation.truncated) break
    if (!next) throw new Error('图谱邻域仍有未返回数据，但服务端未提供下一页游标')
    if (seenCursors.has(next)) throw new Error('图谱邻域分页游标重复，无法安全拼接完整数据')
    seenCursors.add(next)
    cursor = next
  }

  const nodeList = [...nodes.values()]
  const count = (nodeKind: GraphNodeKindName) => nodeList
    .filter((node) => node.labels.includes(nodeKind)).length
  return {
    snapshot_id: `live:${kind.toLowerCase()}:${businessId}`,
    label: lensLabel,
    created_at: '',
    nodes: nodeList,
    edges: [...edges.values()],
    stats: {
      job_count: count('Job'),
      field_count: count('Field'),
      skill_count: count('Skill'),
      evidence_count: count('Evidence'),
      source_count: count('Source'),
      edge_count: edges.size,
    },
  }
}
