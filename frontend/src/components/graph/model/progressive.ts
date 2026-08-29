/**
 * 渐进披露：从完整模型派生一个可逐层展开的子图。
 * 只负责「谁可见、谁是谁的排布父节点」，坐标由 layeredLayout.ts 负责。
 */

import { readString, readStringList } from './records.ts'
import type {
  GraphModel,
  GraphNodeKind,
  GraphViewNode,
  ProgressiveGraph,
  ProgressiveGraphOptions,
} from './graphTypes.ts'

/** 分层深度即语义层级，layeredLayout 直接复用它作为横轴层序。 */
export const progressiveDepthByKind: Record<GraphNodeKind, number> = {
  Field: 0,
  Job: 1,
  Skill: 2,
  Evidence: 3,
  Source: 4,
  Unknown: 5,
}

export function compareGraphNodes(
  left: GraphViewNode,
  right: GraphViewNode,
): number {
  const byLabel = left.label.localeCompare(right.label, 'zh-CN')
  return byLabel || left.id.localeCompare(right.id)
}

type ProgressiveHierarchy = {
  childrenByNodeId: Map<string, Set<string>>
  parentIdsByNodeId: Map<string, Set<string>>
}

/** 把「谁是谁的排布父节点」这件事收在一个对象里，扫描边时只依赖它。 */
type HierarchyLinker = {
  connect(parent: GraphViewNode, child: GraphViewNode): void
  connectKinds(
    left: GraphViewNode,
    right: GraphViewNode,
    parentKind: GraphNodeKind,
    childKind: GraphNodeKind,
  ): void
}

/** REQUIRES / PREFERS 边上「岗位—技能」这一对里的技能端。 */
function skillEndpoint(
  source: GraphViewNode,
  target: GraphViewNode,
): GraphViewNode | null {
  if (source.kind === 'Skill' && target.kind === 'Job') return source
  if (target.kind === 'Skill' && source.kind === 'Job') return target
  return null
}

/**
 * 扫描一遍边，建立 Field->Job / Job->Skill / Evidence->Source 的排布父子关系，
 * 并顺带收集每个技能在关系属性上声明的 evidence_ids。
 */
function linkHierarchyEdges(
  model: GraphModel,
  nodeById: ReadonlyMap<string, GraphViewNode>,
  linker: HierarchyLinker,
): Map<string, Set<string>> {
  const evidenceIdsBySkillId = new Map<string, Set<string>>()
  for (const edge of model.edges) {
    const source = nodeById.get(edge.source)
    const target = nodeById.get(edge.target)
    if (!source || !target) continue

    if (edge.relType === 'BELONGS_TO_FIELD') {
      linker.connectKinds(source, target, 'Field', 'Job')
      continue
    }
    if (edge.relType === 'FROM_SOURCE') {
      linker.connectKinds(source, target, 'Evidence', 'Source')
      continue
    }
    if (edge.relType !== 'REQUIRES' && edge.relType !== 'PREFERS') continue

    linker.connectKinds(source, target, 'Job', 'Skill')
    const skill = skillEndpoint(source, target)
    if (!skill) continue
    const evidenceIds = evidenceIdsBySkillId.get(skill.id) ?? new Set<string>()
    for (const evidenceId of readStringList(edge.properties, ['evidence_ids'])) {
      evidenceIds.add(evidenceId)
    }
    evidenceIdsBySkillId.set(skill.id, evidenceIds)
  }
  return evidenceIdsBySkillId
}

function buildProgressiveHierarchy(model: GraphModel): ProgressiveHierarchy {
  const nodeById = new Map(model.nodes.map((node) => [node.id, node]))
  const childrenByNodeId = new Map<string, Set<string>>()
  const parentIdsByNodeId = new Map<string, Set<string>>()
  for (const node of model.nodes) {
    childrenByNodeId.set(node.id, new Set())
    parentIdsByNodeId.set(node.id, new Set())
  }

  function connect(parent: GraphViewNode, child: GraphViewNode) {
    if (parent.id === child.id) return
    childrenByNodeId.get(parent.id)?.add(child.id)
    parentIdsByNodeId.get(child.id)?.add(parent.id)
  }

  const linker: HierarchyLinker = {
    connect,
    connectKinds(left, right, parentKind, childKind) {
      if (left.kind === parentKind && right.kind === childKind) {
        connect(left, right)
      } else if (right.kind === parentKind && left.kind === childKind) {
        connect(right, left)
      }
    },
  }

  const evidenceIdsBySkillId = linkHierarchyEdges(model, nodeById, linker)

  // 实时领域/岗位查询把 evidence_ids 放在 Job -> Skill 的关系属性上。兼容已有
  // Skill 展示属性中的同名字段，但只按显式业务 ID 相等建立排布父子关系；实际
  // 绘制边仍使用服务端返回的 SUPPORTED_BY 原始端点。
  const evidenceByBusinessId = new Map<string, GraphViewNode[]>()
  for (const evidence of model.nodes.filter((node) => node.kind === 'Evidence')) {
    const evidenceId = readString(evidence.properties, ['evidence_id'])
    if (!evidenceId) continue
    const matches = evidenceByBusinessId.get(evidenceId) ?? []
    matches.push(evidence)
    evidenceByBusinessId.set(evidenceId, matches)
  }
  for (const skill of model.nodes.filter((node) => node.kind === 'Skill')) {
    const evidenceIds = new Set([
      ...(evidenceIdsBySkillId.get(skill.id) ?? []),
      ...readStringList(skill.properties, ['evidence_ids']),
    ])
    for (const evidenceId of evidenceIds) {
      for (const evidence of evidenceByBusinessId.get(evidenceId) ?? []) {
        connect(skill, evidence)
      }
    }
  }

  return { childrenByNodeId, parentIdsByNodeId }
}

/**
 * 默认领域视图只显示一个 Field 根及其直接 Job 子节点，并把初始节点数限制为
 * 15。把 Field 放入 expandedNodeIds 会显示其余岗位；展开 Job、Skill、Evidence
 * 则依次显示 Skill、Evidence、Source。只有祖先已经可见且展开时，后代才会出现，
 * 因此从 expandedNodeIds 移除一个岗位即可折叠整条派生分支。
 */
export function buildProgressiveGraph(
  model: GraphModel,
  expandedNodeIds: ReadonlySet<string>,
  { maxInitialNodes = 15 }: ProgressiveGraphOptions = {},
): ProgressiveGraph {
  const emptyMetadata = {
    rootIds: [] as string[],
    depthByNodeId: new Map<string, number>(),
    parentIdsByNodeId: new Map<string, string[]>(),
    hiddenChildCountByNodeId: new Map<string, number>(),
    hiddenNodeCount: 0,
    hiddenEdgeCount: 0,
    initialNodeLimitReached: false,
  }
  if (model.nodes.length === 0) {
    return { ...model, ...emptyMetadata }
  }

  const hierarchy = buildProgressiveHierarchy(model)
  const nodeById = new Map(model.nodes.map((node) => [node.id, node]))
  const orderedChildren = (nodeId: string): string[] => (
    [...(hierarchy.childrenByNodeId.get(nodeId) ?? [])]
      .sort((leftId, rightId) => compareGraphNodes(
        nodeById.get(leftId)!,
        nodeById.get(rightId)!,
      ))
  )
  const orderedFields = model.nodes
    .filter((node) => node.kind === 'Field')
    .sort((left, right) => {
      const childDifference = orderedChildren(right.id).length
        - orderedChildren(left.id).length
      return childDifference || compareGraphNodes(left, right)
    })
  const orderedJobs = model.nodes
    .filter((node) => node.kind === 'Job')
    .sort(compareGraphNodes)
  const orderedNodes = [...model.nodes].sort((left, right) => (
    progressiveDepthByKind[left.kind] - progressiveDepthByKind[right.kind]
    || compareGraphNodes(left, right)
  ))
  const root = orderedFields[0] ?? orderedJobs[0] ?? orderedNodes[0]!

  const normalizedInitialLimit = Number.isFinite(maxInitialNodes)
    ? Math.max(1, Math.floor(maxInitialNodes))
    : 15
  const rootChildren = root.kind === 'Field' ? orderedChildren(root.id) : []
  const initialChildren = rootChildren.slice(0, normalizedInitialLimit - 1)
  const visibleIds = new Set<string>([root.id, ...initialChildren])

  // 显式展开了一个被初始上限截断的岗位时，仍让它进入视图；这是用户动作，
  // 因而可以有意识地突破仅约束首次进入的 maxInitialNodes。
  for (const childId of rootChildren) {
    if (expandedNodeIds.has(childId)) visibleIds.add(childId)
  }

  const revealing = new Set<string>()
  function revealExpandedChildren(nodeId: string) {
    if (!visibleIds.has(nodeId) || !expandedNodeIds.has(nodeId)) return
    if (revealing.has(nodeId)) return
    revealing.add(nodeId)
    for (const childId of orderedChildren(nodeId)) {
      visibleIds.add(childId)
      revealExpandedChildren(childId)
    }
    revealing.delete(nodeId)
  }
  for (const nodeId of [...visibleIds]) revealExpandedChildren(nodeId)

  const depthByNodeId = new Map<string, number>()
  const visibleNodes = orderedNodes.filter((node) => {
    if (!visibleIds.has(node.id)) return false
    depthByNodeId.set(node.id, progressiveDepthByKind[node.kind])
    return true
  })
  const visibleEdges = model.edges.filter((edge) => (
    visibleIds.has(edge.source) && visibleIds.has(edge.target)
  ))
  const visibleParentIds = new Map<string, string[]>()
  const hiddenChildCountByNodeId = new Map<string, number>()
  for (const node of visibleNodes) {
    visibleParentIds.set(
      node.id,
      [...(hierarchy.parentIdsByNodeId.get(node.id) ?? [])]
        .filter((parentId) => visibleIds.has(parentId))
        .sort(),
    )
    hiddenChildCountByNodeId.set(
      node.id,
      orderedChildren(node.id).filter((childId) => !visibleIds.has(childId)).length,
    )
  }

  return {
    nodes: visibleNodes,
    edges: visibleEdges,
    danglingEdgeCount: model.danglingEdgeCount,
    rootIds: [root.id],
    depthByNodeId,
    parentIdsByNodeId: visibleParentIds,
    hiddenChildCountByNodeId,
    hiddenNodeCount: model.nodes.length - visibleNodes.length,
    hiddenEdgeCount: model.edges.length - visibleEdges.length,
    initialNodeLimitReached: rootChildren.length > initialChildren.length,
  }
}
