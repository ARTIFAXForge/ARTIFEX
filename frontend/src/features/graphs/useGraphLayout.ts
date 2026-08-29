/**
 * 图谱布局链：筛选 → 渐进披露 → 支点/分层/总览布局 → 可见集合。
 *
 * 从 GraphCanvas 拆出来的纯派生逻辑，只有 useMemo，没有 effect、没有 ref。
 * 布局用固定的世界坐标画幅而不是画布实际尺寸：位置随后会被
 * initializeSimulationNodes 平移到以原点为中心，缩放交给视口，
 * 于是拖动窗口边框不会把整张图重新排一遍。
 */

import { useMemo } from 'react'

import {
  applyGraphFilters,
  buildProgressiveGraph,
  layoutEgoGraph,
  layoutGraph,
  layoutLayeredGraph,
  type EgoLayout,
  type GraphFilters,
  type GraphModel,
  type GraphPoint,
  type GraphViewEdge,
  type GraphViewNode,
  type ProgressiveGraph,
} from './graphModel'

export const layoutCanvasWidth = 1100
export const layoutCanvasHeight = 700

export type GraphLayoutOptions = {
  model: GraphModel
  filters: GraphFilters
  pivotId: string | null
  expandedNodeIds: ReadonlySet<string>
  maxHops: number
  isProgressive: boolean
}

export type GraphLayoutResult = {
  filtered: GraphModel
  nodeById: Map<string, GraphViewNode>
  progressiveGraph: ProgressiveGraph | null
  /** 筛选或折叠后仍然存在于图中的支点；否则为 null。 */
  activePivotId: string | null
  ego: EgoLayout | null
  basePositions: Map<string, GraphPoint>
  visibleNodes: GraphViewNode[]
  visibleEdges: GraphViewEdge[]
  expandableNodeIds: Set<string>
}

export function useGraphLayout(options: GraphLayoutOptions): GraphLayoutResult {
  const { model, filters, pivotId, expandedNodeIds, maxHops, isProgressive } = options

  const filtered = useMemo(
    () => applyGraphFilters(model, filters),
    [model, filters],
  )
  const nodeById = useMemo(
    () => new Map(filtered.nodes.map((node) => [node.id, node])),
    [filtered],
  )
  const progressiveGraph = useMemo(
    () => (isProgressive ? buildProgressiveGraph(filtered, expandedNodeIds) : null),
    [expandedNodeIds, filtered, isProgressive],
  )

  /* 筛选变化后原支点可能已不在图内；读取时派生，不用 effect 反向清 state。 */
  const activePivotId = pivotId !== null
    && nodeById.has(pivotId)
    && (progressiveGraph === null
      || progressiveGraph.nodes.some((node) => node.id === pivotId))
    ? pivotId
    : null

  const ego = useMemo(
    () => (!isProgressive && activePivotId !== null
      ? layoutEgoGraph(filtered, {
        pivotId: activePivotId,
        width: layoutCanvasWidth,
        height: layoutCanvasHeight,
        maxHops,
      })
      : null),
    [filtered, activePivotId, maxHops, isProgressive],
  )
  const overview = useMemo(
    () => (isProgressive || activePivotId !== null
      ? null
      : layoutGraph(filtered, {
        width: layoutCanvasWidth,
        height: layoutCanvasHeight,
      })),
    [filtered, activePivotId, isProgressive],
  )
  const layered = useMemo(
    () => (progressiveGraph === null
      ? null
      : layoutLayeredGraph(progressiveGraph, {
        width: layoutCanvasWidth,
        height: layoutCanvasHeight,
      })),
    [progressiveGraph],
  )

  const basePositions = useMemo(
    () => layered ?? ego?.positions ?? overview ?? new Map<string, GraphPoint>(),
    [ego, layered, overview],
  )

  /** 渐进/支点视图只画进入布局的节点，其余如实计数，不画在角落充数。 */
  const visibleNodes = useMemo(
    () => progressiveGraph?.nodes
      ?? (ego !== null
        ? filtered.nodes.filter((node) => basePositions.has(node.id))
        : filtered.nodes),
    [ego, filtered.nodes, basePositions, progressiveGraph],
  )
  const visibleEdges = useMemo(
    () => (progressiveGraph?.edges ?? filtered.edges).filter(
      (edge) => basePositions.has(edge.source) && basePositions.has(edge.target),
    ),
    [filtered.edges, basePositions, progressiveGraph],
  )
  const expandableNodeIds = useMemo(
    () => new Set(
      progressiveGraph === null
        ? []
        : [...progressiveGraph.hiddenChildCountByNodeId.entries()]
          .filter(([, count]) => count > 0)
          .map(([nodeId]) => nodeId),
    ),
    [progressiveGraph],
  )

  return {
    filtered,
    nodeById,
    progressiveGraph,
    activePivotId,
    ego,
    basePositions,
    visibleNodes,
    visibleEdges,
    expandableNodeIds,
  }
}
