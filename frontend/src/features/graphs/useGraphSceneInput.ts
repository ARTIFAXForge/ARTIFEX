/**
 * React 状态 → 渲染内核输入。
 *
 * buildScene 要的是「强调集合、搜索命中集合、选中项」这类已经算好的集合，
 * 而不是一堆布尔开关；这里做那次翻译，并把每一项都 memo 住 ——
 * 它们每帧都会被读，放进绘制循环重算就是 O(n) 的白工。
 */

import { useCallback, useMemo } from 'react'

import { graphNodeKindLabels, type EgoLayout, type GraphViewNode } from './graphModel'
import { jobLevelLabels, skillCategoryLabels, type GraphExplorerView } from './graphAxis'
import type {
  SceneEmphasis,
  SceneFilters,
  SceneSelection,
} from '../../components/graph/renderer'
import type { StageNode } from '../../components/graph/ui'

/** 超过这个节点数就只给枢纽节点保留标签预算。 */
const hubLabelThreshold = 180
const hubLabelLimit = 24

export type GraphSceneInputOptions = {
  stageNodes: readonly StageNode[]
  filteredNodes: readonly GraphViewNode[]
  nodeById: ReadonlyMap<string, GraphViewNode>
  search: string
  selectedNodeId: string | null
  selectedEdgeId: string | null
  keyboardNodeId: string | null
  activePivotId: string | null
  expandableNodeIds: ReadonlySet<string>
  expandedNodeIds: ReadonlySet<string>
  ego: EgoLayout | null
  colorMode: GraphExplorerView | 'kind'
  isProgressive: boolean
}

export type GraphSceneInput = {
  emphasis: SceneEmphasis
  selection: SceneSelection
  filters: SceneFilters
  /**
   * 真实的键盘焦点，没有就是 null——不做「兜底到第一个节点」。
   * 方向键的起点由 GraphStage.moveFocus 自己兜底。
   */
  keyboardFocusId: string | null
  describeNode: (nodeId: string) => string
}

function axisDescription(
  node: GraphViewNode,
  colorMode: GraphExplorerView | 'kind',
): string {
  if (colorMode === 'technology' && node.skillCategory !== null) {
    return `，技术栈：${skillCategoryLabels[node.skillCategory] ?? node.skillCategory}`
  }
  if (colorMode === 'level' && node.jobLevel !== null) {
    return `，岗位级别：${jobLevelLabels[node.jobLevel] ?? node.jobLevel}`
  }
  return ''
}

export function useGraphSceneInput(
  options: GraphSceneInputOptions,
): GraphSceneInput {
  const {
    stageNodes,
    filteredNodes,
    nodeById,
    search,
    selectedNodeId,
    selectedEdgeId,
    keyboardNodeId,
    activePivotId,
    expandableNodeIds,
    expandedNodeIds,
    ego,
    colorMode,
    isProgressive,
  } = options

  const searchMatchIds = useMemo(() => {
    const query = search.trim().toLocaleLowerCase('zh-CN')
    if (query === '') return new Set<string>()
    return new Set(filteredNodes
      .filter((node) => node.searchText.includes(query))
      .map((node) => node.id))
  }, [filteredNodes, search])

  /** 高度数枢纽在稠密图里优先拿到标签预算，其余节点让位。 */
  const hubNodeIds = useMemo(() => {
    if (stageNodes.length <= hubLabelThreshold) return new Set<string>()
    return new Set([...stageNodes]
      .sort((left, right) => (
        right.degree - left.degree || left.id.localeCompare(right.id)
      ))
      .slice(0, hubLabelLimit)
      .map((node) => node.id))
  }, [stageNodes])

  const degreeById = useMemo(
    () => new Map(stageNodes.map((node) => [node.id, node.degree])),
    [stageNodes],
  )

  const describeNode = useCallback((nodeId: string): string => {
    const node = nodeById.get(nodeId)
    if (node === undefined) return ''
    const hop = ego?.hops.get(nodeId)
    return `${graphNodeKindLabels[node.kind]}：${node.label}`
      + `${axisDescription(node, colorMode)}`
      + `，${degreeById.get(nodeId) ?? 0} 条关系`
      + `${hop === undefined ? '' : `，距支点 ${hop} 跳`}`
      + `。方向键在相邻节点间移动，回车查看详情，`
      + `空格${isProgressive ? '展开或折叠下一层' : '设为支点'}。`
  }, [colorMode, degreeById, ego, isProgressive, nodeById])

  const emphasis = useMemo(() => ({
    pivotId: activePivotId,
    expandableNodeIds,
    expandedNodeIds,
    hubNodeIds,
  }), [activePivotId, expandableNodeIds, expandedNodeIds, hubNodeIds])

  const selection = useMemo(
    () => ({ nodeId: selectedNodeId, edgeId: selectedEdgeId }),
    [selectedEdgeId, selectedNodeId],
  )

  const filters = useMemo(
    () => ({ search, searchMatchIds }),
    [search, searchMatchIds],
  )

  return {
    emphasis,
    selection,
    filters,
    // 没有键盘焦点就是没有，**不要**兜底到 stageNodes[0]。
    // 那个兜底会让图一渲染出来就凭空多一个焦点环，落在列表里的第一个节点上：
    // 与用户的任何操作无关、不随选中变化、里面的节点还常常是暗的，
    // 看上去就是一个悬空的空心圈。
    // 方向键的起点由 GraphStage.moveFocus 自己兜底（当前选中 → 最近节点），
    // 不需要在这里预先占一个。
    keyboardFocusId: keyboardNodeId !== null
      && stageNodes.some((node) => node.id === keyboardNodeId)
      ? keyboardNodeId
      : null,
    describeNode,
  }
}
