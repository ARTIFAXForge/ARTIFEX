/**
 * 图谱内核的类型面。
 *
 * 分三层：服务端快照的传输形状（JsonValue / GraphSnapshot*）、视图模型
 * （GraphViewNode / GraphViewEdge / GraphModel）、以及布局与渐进披露的产物类型。
 * 这里只有类型和一个枚举常量，任何模块都可以安全依赖它而不产生环。
 */

export type JsonPrimitive = string | number | boolean | null

export type JsonValue =
  | JsonPrimitive
  | JsonObject
  | JsonValue[]

export type JsonObject = {
  [key: string]: JsonValue
}

export type GraphSnapshotNode = {
  /**
   * 图数据库中的稳定标识，与 GraphSnapshotEdge 的两个端点对应。
   * 服务端在补上该字段前导出的旧快照没有它，因此保持可选并在模型层降级处理。
   */
  element_id?: string
  labels: string[]
  properties: JsonObject
}

export type GraphSnapshotEdge = {
  source_element_id: string
  target_element_id: string
  relationship_id: string
  rel_type: string
  properties: JsonObject
}

export type GraphSnapshotStats = {
  job_count: number
  skill_count: number
  field_count: number
  evidence_count: number
  source_count: number
  edge_count: number | null
}

export type GraphSnapshotExport = {
  snapshot_id: string
  label: string | null
  created_at: string
  nodes: GraphSnapshotNode[]
  edges: GraphSnapshotEdge[]
  stats: GraphSnapshotStats
}

/**
 * 快照里出现的五类节点，与 database/neo4j/queries/read_all_nodes.cypher 的
 * MATCH 条件一一对应。出现未知标签时降级为 unknown，不静默丢弃。
 */
export const graphNodeKinds = [
  'Job',
  'Field',
  'Skill',
  'Evidence',
  'Source',
] as const

export type GraphNodeKind = (typeof graphNodeKinds)[number] | 'Unknown'

export type GraphViewNode = {
  id: string
  kind: GraphNodeKind
  label: string
  properties: JsonObject
  /** 仅 Skill 节点有值，用于「按技术栈切换视图」。 */
  skillCategory: string | null
  /** 仅 Job 节点有值，用于「按级别切换视图」。 */
  jobLevel: string | null
  searchText: string
}

export type GraphViewEdge = {
  id: string
  source: string
  target: string
  relType: string
  properties: JsonObject
}

export type GraphModel = {
  nodes: GraphViewNode[]
  edges: GraphViewEdge[]
  /**
   * 无法关联到节点的边。服务端若没有给节点发 element_id，这里会全量落进来；
   * 界面必须显示这个事实，不能画一张看起来正常但缺关系的图。
   */
  danglingEdgeCount: number
}

export type GraphFilters = {
  kinds: Set<GraphNodeKind>
  relTypes: Set<string>
  /** 空集合表示不按技术栈过滤。 */
  skillCategories: Set<string>
  /** 空集合表示不按级别过滤。 */
  jobLevels: Set<string>
  search: string
}

export type GraphPoint = { x: number; y: number }

export type GraphLayoutOptions = {
  width: number
  height: number
  iterations?: number
}

export type NebulaBounds = {
  centerX: number
  centerY: number
  radiusX: number
  radiusY: number
}

export type GraphFootprint = {
  width: number
  height: number
  aspect: number
  widthUtilization: number
  heightUtilization: number
}

export type GraphEdgePresentation = {
  strokeWidth: number
  strokeOpacity: number
}

export type ProgressiveGraphOptions = {
  /**
   * 初始视图包含根节点在内的节点上限。用户明确展开某个节点后可以超过此上限，
   * 因为此限制只负责避免首次进入领域图时重新形成 hairball。
   */
  maxInitialNodes?: number
}

/**
 * 渐进披露得到的可绘制子图。
 *
 * `edges` 永远只是原始 GraphModel 边的子集。`parentIdsByNodeId` 是用于分层排布的
 * 展示层级，其中 Skill -> Evidence 可以由 Job -> Skill 原始关系上的
 * properties.evidence_ids 与 Evidence.properties.evidence_id 显式匹配得到；
 * 它不会被伪造成一条图谱边。
 */
export type ProgressiveGraph = GraphModel & {
  rootIds: string[]
  depthByNodeId: Map<string, number>
  parentIdsByNodeId: Map<string, string[]>
  hiddenChildCountByNodeId: Map<string, number>
  hiddenNodeCount: number
  hiddenEdgeCount: number
  initialNodeLimitReached: boolean
}

export type EgoLayout = {
  positions: Map<string, GraphPoint>
  /** 每个节点到支点的跳数；支点为 0。 */
  hops: Map<string, number>
  /** 超出 maxHops 或与支点不连通、因此没有参与布局的节点数。 */
  unreachableCount: number
  maxHop: number
}
