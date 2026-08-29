/**
 * 节点与连线的呈现尺度。纯数值函数，渲染内核换实现也不用改这里。
 */

import { clamp } from './layout.ts'
import type { GraphEdgePresentation, GraphNodeKind } from './graphTypes.ts'

const baseNodeRadius: Record<GraphNodeKind, number> = {
  Job: 5.4,
  Field: 5.8,
  Skill: 4.1,
  Evidence: 3.35,
  Source: 4.4,
  Unknown: 3.7,
}

/**
 * 节点半径只与可解释的节点类型、连接度和当前密度有关。
 * 高连接度节点获得明显的尺寸增益；高密度总览仍保持至少 3px 的可辨识半径。
 */
export function getGraphNodeRadius({
  kind,
  degree,
  maxDegree,
  nodeCount,
}: {
  kind: GraphNodeKind
  degree: number
  maxDegree: number
  nodeCount: number
}): number {
  const safeDegree = Math.max(0, degree)
  const safeMaxDegree = Math.max(1, maxDegree)
  const prominence = 1 + Math.sqrt(safeDegree / safeMaxDegree) * 0.92
  const densityScale = nodeCount > 180
    ? Math.max(0.92, Math.sqrt(180 / Math.max(1, nodeCount)))
    : 1
  const radius = baseNodeRadius[kind] * densityScale * prominence
  return nodeCount > 180 ? Math.max(3, radius) : radius
}

/**
 * 连线默认退后，只有悬停、选中或支点关系才承担结构解释职责。宽度以当前缩放
 * 参与计算，即使 SVG 使用 non-scaling-stroke 也不会固定为同一像素宽度。
 */
export function getGraphEdgePresentation({
  nodeCount,
  zoom,
  isFocused,
  isMuted,
  isSpoke,
}: {
  nodeCount: number
  zoom: number
  isFocused: boolean
  isMuted: boolean
  isSpoke: boolean
}): GraphEdgePresentation {
  const safeZoom = Math.max(0.01, zoom)
  const zoomWidthScale = clamp(Math.pow(safeZoom, -0.22), 0.62, 1.28)
  const densityOpacity = nodeCount > 180
    ? Math.max(0.12, 0.2 * Math.sqrt(180 / Math.max(1, nodeCount)))
    : 0.22
  const baseStrokeWidth = isFocused ? 1.85 : isSpoke ? 1.35 : isMuted ? 0.6 : 0.72
  const strokeOpacity = isFocused
    ? 0.94
    : isSpoke ? 0.76 : isMuted ? 0.055 : densityOpacity

  return {
    strokeWidth: baseStrokeWidth * zoomWidthScale,
    strokeOpacity,
  }
}
