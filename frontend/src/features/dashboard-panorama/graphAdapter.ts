/**
 * 把 `GET /graphs/dashboard` 的响应转成 `GraphCanvas` 需要的 `GraphSnapshotExport`。
 *
 * 这是一次纯形状转换：不合并、不补边、不引入 Evidence / Source 节点，也不发明
 * 服务端没有返回的关系。快照统计只记本次 returned 的规模——全量 total 由页面在
 * 图谱标题区单独展示，混进快照会让被截断的子图看起来像全量图谱。
 */

import type {
  GraphSnapshotEdge,
  GraphSnapshotExport,
  GraphSnapshotNode,
  JsonObject,
} from '../graphs/types.ts'
import type {
  DashboardGraphData,
  DashboardGraphEdge,
  DashboardGraphEdgeType,
  DashboardGraphNode,
  DashboardGraphNodeType,
} from './types.ts'

/** 本地拼装的快照标识；带前缀是为了不被误读成后端生成的快照编号。 */
export const DASHBOARD_GRAPH_SNAPSHOT_ID = 'dashboard-graph'

const NODE_LABEL_BY_TYPE: Record<DashboardGraphNodeType, string> = {
  job: 'Job',
  field: 'Field',
  skill: 'Skill',
}

const RELATIONSHIP_TYPE_BY_EDGE_TYPE: Record<DashboardGraphEdgeType, string> = {
  belongs_to_field: 'BELONGS_TO_FIELD',
  requires: 'REQUIRES',
  prefers: 'PREFERS',
}

/**
 * 图模型按 `labels` 与属性键读节点，所以三类节点各自需要补齐命名键；其余属性
 * 原样透传服务端返回的 `properties`。
 */
function buildNodeProperties(node: DashboardGraphNode): JsonObject {
  const base: JsonObject = { ...node.properties }

  if (node.node_type === 'job') {
    base.name = node.label
    base.field = node.field
    base.level = node.level
    return base
  }

  if (node.node_type === 'field') {
    base.display_name = node.label
    base.code = node.field
    return base
  }

  base.name = node.label
  base.category = node.category
  return base
}

function adaptNode(node: DashboardGraphNode): GraphSnapshotNode {
  return {
    element_id: node.node_id,
    labels: [NODE_LABEL_BY_TYPE[node.node_type]],
    properties: buildNodeProperties(node),
  }
}

function adaptEdge(edge: DashboardGraphEdge): GraphSnapshotEdge {
  const properties: JsonObject = { ...edge.properties }

  // 权重与置信度是服务端返回的真实值，只在存在时透传，缺失不补默认值。
  if (edge.weight !== null) properties.weight = edge.weight
  if (edge.confidence !== null) properties.confidence = edge.confidence

  return {
    relationship_id: edge.edge_id,
    source_element_id: edge.source_node_id,
    target_element_id: edge.target_node_id,
    rel_type: RELATIONSHIP_TYPE_BY_EDGE_TYPE[edge.edge_type],
    properties,
  }
}

export function adaptDashboardGraph(
  data: DashboardGraphData,
): GraphSnapshotExport {
  return {
    snapshot_id: DASHBOARD_GRAPH_SNAPSHOT_ID,
    label: null,
    created_at: data.as_of,
    nodes: data.nodes.map(adaptNode),
    edges: data.edges.map(adaptEdge),
    stats: {
      job_count: data.stats.returned_job_count,
      skill_count: data.stats.returned_skill_count,
      field_count: data.stats.returned_field_count,
      // Dashboard 图谱不含证据与来源节点，这里必须是 0 而不是「未知」。
      evidence_count: 0,
      source_count: 0,
      edge_count: data.stats.returned_edge_count,
    },
  }
}
