/**
 * 场景构建的输入类型面。
 *
 * 单独成文件是为了让 buildScene / sceneEdges / sceneNodes / sceneLabels
 * 共享同一份输入契约而不互相 import 形成环。
 */

import type { GraphNodeKind, GraphPoint } from '../model/graphTypes.ts'
import type { Viewport } from '../interaction/viewport.ts'
import type { GraphPalette } from './palette.ts'
import type { LodPlan } from './lod.ts'

export type ScenePositionedNode = {
  id: string
  kind: GraphNodeKind
  /** 世界坐标，由 features/graphs/graphSimulation.ts 的确定性布局产出。 */
  x: number
  y: number
  label: string
  degree: number
  /**
   * 着色轴令牌序号（1..8），0 表示该节点在当前轴上没有取值、按类型着色。
   * 由调用方一次性算好并缓存：`graphAxisTokenIndex` 内部是 indexOf，
   * 放进绘制循环就是每帧 O(n·k)。
   */
  axisTokenIndex: number
}

export type SceneEdgeInput = {
  id: string
  source: string
  target: string
  relType: string
}

export type SceneSize = {
  width: number
  height: number
  devicePixelRatio?: number
}

export type SceneSelection = {
  nodeId: string | null
  edgeId: string | null
}

export type SceneEmphasis = {
  /** 自我中心视图的支点。 */
  pivotId: string | null
  expandableNodeIds: ReadonlySet<string>
  expandedNodeIds: ReadonlySet<string>
  /** 高度数枢纽，低倍率下优先获得标签。 */
  hubNodeIds: ReadonlySet<string>
}

export type SceneFilters = {
  search: string
  searchMatchIds: ReadonlySet<string>
}

export type BuildSceneInput = {
  nodes: readonly ScenePositionedNode[]
  edges: readonly SceneEdgeInput[]
  viewport: Viewport
  size: SceneSize
  selection: SceneSelection
  hoverNodeId: string | null
  keyboardFocusId: string | null
  emphasis: SceneEmphasis
  filters: SceneFilters
  palette: GraphPalette
  /** 覆盖自动分档，用于用户显式选择「我就要看 XL 图形视图」。 */
  lod?: LodPlan
  /** 真实文本测量（Canvas measureText）；缺省用无 DOM 的估算。 */
  measureLabel?: (text: string) => number
}

/** 一帧内复用的派生量，避免每个子构建器各算一遍。 */
export type SceneContext = {
  plan: LodPlan
  scale: number
  maxDegree: number
  nodeCount: number
  screenById: Map<string, GraphPoint>
  nodeById: Map<string, ScenePositionedNode>
  /** 选中节点自身及其一跳邻居。 */
  connectedIds: Set<string>
  hasSelection: boolean
  /** 已去空白的搜索词。 */
  search: string
}

/** 单个节点在本帧的完整视觉判定，节点、装饰、标签三个构建器共用。 */
export type NodeVisual = {
  node: ScenePositionedNode
  screen: GraphPoint
  radius: number
  isSelected: boolean
  isConnected: boolean
  isSearchMatch: boolean
  isDimmed: boolean
  isEmphasised: boolean
}

export function emptySceneEmphasis(): SceneEmphasis {
  return {
    pivotId: null,
    expandableNodeIds: new Set<string>(),
    expandedNodeIds: new Set<string>(),
    hubNodeIds: new Set<string>(),
  }
}

export function emptySceneFilters(): SceneFilters {
  return { search: '', searchMatchIds: new Set<string>() }
}

/** 节点绘制的视口外扩量；比最大半径大一圈，避免边缘节点被切掉半个圆。 */
export const nodeCullMargin = 60
/** 边裁剪的外扩量；边不需要为标签预留空间，所以比节点小。 */
export const edgeCullMargin = 24
export const labelFontSize = 11
/** 低倍率聚合的屏幕格子边长。 */
export const aggregateCellSize = 18
