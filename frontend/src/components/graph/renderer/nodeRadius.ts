/**
 * 节点半径的唯一定义处。
 *
 * 这是本次重构最关键的一个文件，因为旧实现有两套互相矛盾的半径：
 *
 * - SVG 分支用 `getGraphNodeRadius`（含度中心度增益），但那层 SVG 被 CSS 压成 1px
 *   且 `pointer-events: none`，用户根本看不见；
 * - Canvas 分支用 `max(3.5, 类型固定半径 × sqrt(scale))`，完全不含度中心度。
 *
 * 结果是：圆点大小只编码「类型」，而颜色**也**在编码类型 —— 一个视觉通道被浪费，
 * 并且用户会把大圆误读为「更重要」。这里把绘制半径统一到度中心度版本。
 *
 * 命中半径同样从这里取（绘制半径 + 固定 6px），所以命中区与视觉半径在任何缩放下
 * 都同源。旧实现的命中阈值是世界坐标的 `radius + 8/scale`、绘制半径是屏幕坐标的
 * `radius*sqrt(scale)`，scale=8 时两者相差约 3 倍，点空白处会选中远处的节点。
 */

import { getGraphNodeRadius } from '../model/presentation.ts'
import type { GraphNodeKind } from '../model/graphTypes.ts'

/** 再密也要保证圆点可辨识。 */
export const minScreenNodeRadius = 3
/** 命中区在视觉半径之外多给的屏幕像素，覆盖手指与鼠标的抖动。 */
export const nodeHitPadding = 6

export type NodeRadiusInput = {
  kind: GraphNodeKind
  degree: number
  maxDegree: number
  nodeCount: number
  scale: number
}

/** 与度中心度无关的世界半径基准，供布局与聚合点复用。 */
export function getNodeWorldRadius(
  input: Omit<NodeRadiusInput, 'scale'>,
): number {
  return getGraphNodeRadius({
    kind: input.kind,
    degree: input.degree,
    maxDegree: input.maxDegree,
    nodeCount: input.nodeCount,
  })
}

/**
 * 屏幕像素半径。缩放用 sqrt 而非线性，是为了让放大时圆点变大但不至于糊成色块。
 */
export function getNodeScreenRadius(input: NodeRadiusInput): number {
  const world = getNodeWorldRadius(input)
  const scale = Number.isFinite(input.scale) && input.scale > 0 ? input.scale : 0.01
  return Math.max(minScreenNodeRadius, world * Math.sqrt(scale))
}

/** 命中半径永远等于绘制半径加固定内边距，两者不可能再漂移。 */
export function getNodeHitRadius(input: NodeRadiusInput): number {
  return getNodeScreenRadius(input) + nodeHitPadding
}
