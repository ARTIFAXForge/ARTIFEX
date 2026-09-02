/**
 * 着色轴（技术栈 / 岗位级别）与快照构成聚合。
 */

import { buildGraphModel } from './buildGraphModel.ts'
import {
  findJobLevelLabel,
  findSkillCategoryLabel,
  getGraphNodeKindLabel,
  getGraphRelationLabel,
  graphStrings,
  jobLevelOrder,
  skillCategoryOrder,
} from './strings.zh.ts'
import {
  graphNodeKinds,
  type GraphModel,
  type GraphNodeKind,
  type GraphSnapshotExport,
  type GraphViewNode,
} from './graphTypes.ts'

export type GraphExplorerView = 'technology' | 'level'

// 与 renderer/palette.ts 的 graphAxisTokenCount 及 tokens.css 的 --graph-axis-N 一致。
const axisTokenCount = 12

export type GraphAxisLegendItem = {
  key: string
  label: string
  count: number
  tokenIndex: number
}

export type SnapshotDistributionItem = GraphAxisLegendItem & {
  /** 当前分布组内的占比，范围为 0..1。 */
  share: number
}

export type SnapshotDistribution = {
  total: number
  distinctCount: number
  items: SnapshotDistributionItem[]
}

export type SnapshotComposition = {
  nodeTypes: SnapshotDistribution
  technologies: SnapshotDistribution
  jobLevels: SnapshotDistribution
  relationTypes: SnapshotDistribution
}

export type SnapshotCompositionOptions = {
  technologyLimit?: number
}

export const snapshotTechnologyLimit = 8
const unknownDistributionKey = '__unknown__'
const otherTechnologyKey = '__other_technologies__'

function distributionItem(
  item: GraphAxisLegendItem,
  total: number,
): SnapshotDistributionItem {
  return {
    ...item,
    share: total > 0 ? item.count / total : 0,
  }
}

function countUnknownAxisNodes(
  model: GraphModel,
  kind: GraphNodeKind,
  mode: GraphExplorerView,
): number {
  return model.nodes.filter((node) => (
    node.kind === kind && graphAxisValue(node, mode) === null
  )).length
}

export function graphAxisLabel(
  mode: GraphExplorerView,
  value: string,
): string {
  const fallback = graphStrings.fallbackText
  return mode === 'technology'
    ? findSkillCategoryLabel(value) ?? fallback.unknownSkillCategory
    : findJobLevelLabel(value) ?? fallback.unknownJobLevel
}

export function graphAxisValue(
  node: GraphViewNode,
  mode: GraphExplorerView,
): string | null {
  if (mode === 'technology') {
    return node.kind === 'Skill' ? node.skillCategory : null
  }
  return node.kind === 'Job' ? node.jobLevel : null
}

export function graphAxisValues(
  nodes: GraphViewNode[],
  mode: GraphExplorerView,
): string[] {
  const values = [...new Set(
    nodes.flatMap((node) => {
      const value = graphAxisValue(node, mode)
      return value ? [value] : []
    }),
  )]
  const order = mode === 'technology' ? skillCategoryOrder : jobLevelOrder

  return values.sort((left, right) => {
    const leftIndex = order.indexOf(left)
    const rightIndex = order.indexOf(right)
    if (leftIndex >= 0 && rightIndex >= 0) return leftIndex - rightIndex
    if (leftIndex >= 0) return -1
    if (rightIndex >= 0) return 1
    return left.localeCompare(right, 'zh-CN')
  })
}

export function graphAxisTokenIndex(
  value: string,
  values: string[],
): number {
  const index = values.indexOf(value)
  return index < 0 ? 1 : (index % axisTokenCount) + 1
}

export function buildGraphAxisLegend(
  model: GraphModel,
  mode: GraphExplorerView,
): GraphAxisLegendItem[] {
  const values = graphAxisValues(model.nodes, mode)
  return values.map((key) => ({
    key,
    label: graphAxisLabel(mode, key),
    count: model.nodes.filter((node) => graphAxisValue(node, mode) === key).length,
    tokenIndex: graphAxisTokenIndex(key, values),
  }))
}

function buildNodeTypeLegends(model: GraphModel): GraphAxisLegendItem[] {
  const nodeKindOrder: GraphNodeKind[] = [...graphNodeKinds, 'Unknown']
  return nodeKindOrder.flatMap((kind, index) => {
    const count = model.nodes.filter((node) => node.kind === kind).length
    return count > 0
      ? [{
          key: kind,
          label: getGraphNodeKindLabel(kind),
          count,
          tokenIndex: (index % axisTokenCount) + 1,
        }]
      : []
  })
}

function buildRelationLegends(
  snapshot: GraphSnapshotExport,
): GraphAxisLegendItem[] {
  const relationCounts = new Map<string, number>()
  for (const edge of snapshot.edges) {
    const relationType = edge.rel_type.trim() || unknownDistributionKey
    relationCounts.set(
      relationType,
      (relationCounts.get(relationType) ?? 0) + 1,
    )
  }
  return [...relationCounts.entries()]
    .map(([key, count]) => ({
      key,
      label: key === unknownDistributionKey
        ? graphStrings.fallbackText.unknownRelationType
        : getGraphRelationLabel(key),
      count,
      tokenIndex: 1,
    }))
    .sort((left, right) => (
      right.count - left.count || left.label.localeCompare(right.label, 'zh-CN')
    ))
    .map((item, index) => ({
      ...item,
      tokenIndex: (index % axisTokenCount) + 1,
    }))
}

/**
 * 从快照导出数组本身计算落地页构成，不依赖 stats 或额外接口。
 * 四组分布都保留未知值，并保证可见项之和分别等于对应的节点、技能、岗位和关系总数。
 */
export function buildSnapshotComposition(
  snapshot: GraphSnapshotExport,
  options: SnapshotCompositionOptions = {},
): SnapshotComposition {
  const model = buildGraphModel(snapshot)
  const fallback = graphStrings.fallbackText
  const technologyLimit = Math.max(
    1,
    Number.isFinite(options.technologyLimit)
      ? Math.floor(options.technologyLimit ?? snapshotTechnologyLimit)
      : snapshotTechnologyLimit,
  )

  const nodeTypeLegends = buildNodeTypeLegends(model)
  const nodeTotal = snapshot.nodes.length

  const technologyLegends = buildGraphAxisLegend(model, 'technology')
  const rankedTechnologies = [...technologyLegends].sort((left, right) => (
    right.count - left.count
  ))
  const visibleTechnologies = rankedTechnologies.slice(0, technologyLimit)
  const otherTechnologyCount = rankedTechnologies
    .slice(technologyLimit)
    .reduce((total, item) => total + item.count, 0)
  const uncategorizedSkillCount = countUnknownAxisNodes(model, 'Skill', 'technology')
  const skillTotal = model.nodes.filter((node) => node.kind === 'Skill').length
  const technologyItems: GraphAxisLegendItem[] = [
    ...visibleTechnologies,
    ...(otherTechnologyCount > 0
      ? [{
          key: otherTechnologyKey,
          label: fallback.otherTechnologies,
          count: otherTechnologyCount,
          tokenIndex: 8,
        }]
      : []),
    ...(uncategorizedSkillCount > 0
      ? [{
          key: unknownDistributionKey,
          label: fallback.uncategorizedSkill,
          count: uncategorizedSkillCount,
          tokenIndex: 7,
        }]
      : []),
  ]

  const levelLegends = buildGraphAxisLegend(model, 'level')
  const unclassifiedJobCount = countUnknownAxisNodes(model, 'Job', 'level')
  const jobTotal = model.nodes.filter((node) => node.kind === 'Job').length
  const levelItems: GraphAxisLegendItem[] = [
    ...levelLegends,
    ...(unclassifiedJobCount > 0
      ? [{
          key: unknownDistributionKey,
          label: fallback.unclassifiedJob,
          count: unclassifiedJobCount,
          tokenIndex: 7,
        }]
      : []),
  ]

  const relationLegends = buildRelationLegends(snapshot)
  const relationTotal = snapshot.edges.length

  return {
    nodeTypes: {
      total: nodeTotal,
      distinctCount: nodeTypeLegends.length,
      items: nodeTypeLegends.map((item) => distributionItem(item, nodeTotal)),
    },
    technologies: {
      total: skillTotal,
      distinctCount: technologyLegends.length + (uncategorizedSkillCount > 0 ? 1 : 0),
      items: technologyItems.map((item) => distributionItem(item, skillTotal)),
    },
    jobLevels: {
      total: jobTotal,
      distinctCount: levelLegends.length + (unclassifiedJobCount > 0 ? 1 : 0),
      items: levelItems.map((item) => distributionItem(item, jobTotal)),
    },
    relationTypes: {
      total: relationTotal,
      distinctCount: relationLegends.length,
      items: relationLegends.map((item) => distributionItem(item, relationTotal)),
    },
  }
}
