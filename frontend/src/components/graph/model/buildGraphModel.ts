/**
 * 快照导出 -> 视图模型。这是内核里唯一读取 GraphSnapshotExport 的地方。
 */

import {
  readScalarText,
  readString,
  nodeIdentifierKeysByKind,
} from './records.ts'
import { getGraphNodeFallbackLabel } from './strings.zh.ts'
import {
  graphNodeKinds,
  type GraphModel,
  type GraphNodeKind,
  type GraphSnapshotExport,
  type GraphViewEdge,
  type GraphViewNode,
  type JsonObject,
} from './graphTypes.ts'

function nodeKindOf(labels: string[]): GraphNodeKind {
  for (const kind of graphNodeKinds) {
    if (labels.includes(kind)) return kind
  }
  return 'Unknown'
}

/** 每类节点的展示名取自业务属性；取不到时不暴露内部标识。 */
function nodeLabelOf(kind: GraphNodeKind, properties: JsonObject): string {
  const fallback = getGraphNodeFallbackLabel(kind)
  switch (kind) {
    case 'Job':
      return readString(properties, ['name']) ?? fallback
    case 'Field':
      return readString(properties, ['display_name', 'code']) ?? fallback
    case 'Skill':
      return readString(properties, ['name']) ?? fallback
    case 'Evidence':
      return readString(properties, ['text_span']) ?? fallback
    case 'Source':
      return readString(properties, ['name']) ?? fallback
    default:
      return fallback
  }
}

/**
 * 缺 element_id 时用业务标识兜底，仍然缺失才退回数组下标。
 * 业务标识的键序由 nodeIdentifierKeysByKind 提供，与下钻路由取的是同一个值。
 */
function stableNodeId(
  elementId: string | undefined,
  kind: GraphNodeKind,
  properties: JsonObject,
  index: number,
): string {
  if (typeof elementId === 'string' && elementId) return elementId
  const fallbackKey = readScalarText(properties, nodeIdentifierKeysByKind[kind])
  return fallbackKey ? `${kind}:${fallbackKey}` : `${kind}:#${index}`
}

export function buildGraphModel(snapshot: GraphSnapshotExport): GraphModel {
  const nodes: GraphViewNode[] = snapshot.nodes.map((node, index) => {
    const kind = nodeKindOf(node.labels)
    const properties = node.properties ?? {}
    const label = nodeLabelOf(kind, properties)
    const skillCategory = kind === 'Skill'
      ? readString(properties, ['category'])
      : null
    const jobLevel = kind === 'Job' ? readString(properties, ['level']) : null
    return {
      id: stableNodeId(node.element_id, kind, properties, index),
      kind,
      label,
      properties,
      skillCategory,
      jobLevel,
      searchText: [label, ...Object.values(properties)
        .filter((value): value is string => typeof value === 'string')]
        .join(' ')
        .toLowerCase(),
    }
  })

  const byId = new Set(nodes.map((node) => node.id))
  const edges: GraphViewEdge[] = []
  let danglingEdgeCount = 0
  for (const edge of snapshot.edges) {
    if (!byId.has(edge.source_element_id) || !byId.has(edge.target_element_id)) {
      danglingEdgeCount += 1
      continue
    }
    edges.push({
      id: edge.relationship_id,
      source: edge.source_element_id,
      target: edge.target_element_id,
      relType: edge.rel_type,
      properties: edge.properties ?? {},
    })
  }

  return { nodes, edges, danglingEdgeCount }
}

/** 图谱概览统计，用于在画布旁给出可核对的数量。 */
export function summariseGraph(model: GraphModel): {
  kinds: { kind: GraphNodeKind; count: number }[]
  relTypes: { relType: string; count: number }[]
} {
  const kindCounts = new Map<GraphNodeKind, number>()
  for (const node of model.nodes) {
    kindCounts.set(node.kind, (kindCounts.get(node.kind) ?? 0) + 1)
  }
  const relCounts = new Map<string, number>()
  for (const edge of model.edges) {
    relCounts.set(edge.relType, (relCounts.get(edge.relType) ?? 0) + 1)
  }
  return {
    kinds: [...kindCounts.entries()]
      .map(([kind, count]) => ({ kind, count }))
      .sort((a, b) => b.count - a.count),
    relTypes: [...relCounts.entries()]
      .map(([relType, count]) => ({ relType, count }))
      .sort((a, b) => b.count - a.count),
  }
}
