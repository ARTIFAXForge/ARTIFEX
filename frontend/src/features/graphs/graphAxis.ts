import {
  buildGraphModel,
  graphNodeKindLabels,
  graphNodeKinds,
  graphRelationLabels,
  type GraphModel,
  type GraphNodeKind,
  type GraphViewNode,
} from './graphModel.ts'
import type { GraphSnapshotExport } from './types.ts'

export type GraphExplorerView = 'technology' | 'level'

/** 技术栈标签与后端 SkillCategory 枚举一一对应，未知值原样显示。 */
export const skillCategoryLabels: Record<string, string> = {
  software_development: '软件开发',
  data_ai: '数据与人工智能',
  digital_tools: '数字化工具',
  infrastructure_network: '基础设施与网络',
  cybersecurity_privacy: '安全与隐私',
  hardware_automation: '硬件与自动化',
  science_engineering: '科学与工程',
  quantitative_methods: '量化方法',
  business_finance: '业务与财务',
  sales_marketing: '销售与市场',
  operations_supply_chain: '运营与供应链',
  service_customer: '服务与客户',
  law_policy_compliance: '法务与合规',
  quality_safety: '质量与安全',
  domain_knowledge: '行业知识',
  design_creative: '设计与创意',
  education_training: '教育与培训',
  language_communication: '语言与沟通',
  interpersonal: '人际协作',
  management_leadership: '管理与领导',
  physical_practical: '体能与实务',
}

/** 级别标签与后端 JobLevel 枚举一一对应。 */
export const jobLevelLabels: Record<string, string> = {
  intern: '实习',
  junior: '初级',
  intermediate: '中级',
  senior: '高级',
  expert: '专家',
}

const axisTokenCount = 8
const skillCategoryOrder = Object.keys(skillCategoryLabels)
const jobLevelOrder = Object.keys(jobLevelLabels)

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
  return mode === 'technology'
    ? skillCategoryLabels[value] ?? value
    : jobLevelLabels[value] ?? value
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

/**
 * 从快照导出数组本身计算落地页构成，不依赖 stats 或额外接口。
 * 四组分布都保留未知值，并保证可见项之和分别等于对应的节点、技能、岗位和关系总数。
 */
export function buildSnapshotComposition(
  snapshot: GraphSnapshotExport,
  options: SnapshotCompositionOptions = {},
): SnapshotComposition {
  const model = buildGraphModel(snapshot)
  const technologyLimit = Math.max(
    1,
    Number.isFinite(options.technologyLimit)
      ? Math.floor(options.technologyLimit ?? snapshotTechnologyLimit)
      : snapshotTechnologyLimit,
  )

  const nodeKindOrder: GraphNodeKind[] = [...graphNodeKinds, 'Unknown']
  const nodeTypeLegends = nodeKindOrder.flatMap((kind, index) => {
    const count = model.nodes.filter((node) => node.kind === kind).length
    return count > 0
      ? [{
          key: kind,
          label: graphNodeKindLabels[kind],
          count,
          tokenIndex: (index % 8) + 1,
        }]
      : []
  })
  const nodeTotal = snapshot.nodes.length

  const technologyLegends = buildGraphAxisLegend(model, 'technology')
  const rankedTechnologies = [...technologyLegends].sort((left, right) => (
    right.count - left.count
  ))
  const visibleTechnologies = rankedTechnologies.slice(0, technologyLimit)
  const otherTechnologyCount = rankedTechnologies
    .slice(technologyLimit)
    .reduce((total, item) => total + item.count, 0)
  const uncategorizedSkillCount = countUnknownAxisNodes(
    model,
    'Skill',
    'technology',
  )
  const skillTotal = model.nodes.filter((node) => node.kind === 'Skill').length
  const technologyItems: GraphAxisLegendItem[] = [
    ...visibleTechnologies,
    ...(otherTechnologyCount > 0
      ? [{
          key: otherTechnologyKey,
          label: '其他技术栈',
          count: otherTechnologyCount,
          tokenIndex: 8,
        }]
      : []),
    ...(uncategorizedSkillCount > 0
      ? [{
          key: unknownDistributionKey,
          label: '未分类',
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
          label: '未分级',
          count: unclassifiedJobCount,
          tokenIndex: 7,
        }]
      : []),
  ]

  const relationCounts = new Map<string, number>()
  for (const edge of snapshot.edges) {
    const relationType = edge.rel_type.trim() || unknownDistributionKey
    relationCounts.set(
      relationType,
      (relationCounts.get(relationType) ?? 0) + 1,
    )
  }
  const relationLegends = [...relationCounts.entries()]
    .map(([key, count]) => ({
      key,
      label: key === unknownDistributionKey
        ? '未知关系'
        : graphRelationLabels[key] ?? key,
      count,
      tokenIndex: 1,
    }))
    .sort((left, right) => (
      right.count - left.count || left.label.localeCompare(right.label, 'zh-CN')
    ))
    .map((item, index) => ({
      ...item,
      tokenIndex: (index % 8) + 1,
    }))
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
