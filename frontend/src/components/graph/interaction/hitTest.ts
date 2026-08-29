/**
 * 命中检测。
 *
 * 两条硬规则：
 *
 * 1. **命中阈值与绘制半径同源**。都取自 renderer/nodeRadius.ts，都在屏幕空间。
 *    旧实现的阈值是世界坐标的 `node.radius + 8/scale`，而绘制半径是屏幕坐标的
 *    `max(3.5, node.radius * sqrt(scale))`；scale=8 时前者约为后者的三倍，
 *    用户点在明显的空白处却选中了远处的节点。
 * 2. **节点走四叉树、边走屏幕网格**，不再对全量做线性扫描。
 */

import { getNodeHitRadius } from '../renderer/nodeRadius.ts'
import { createQuadtree, type Quadtree } from './quadtree.ts'
import {
  distanceToSegment,
  safeScale,
  segmentIntersectsRect,
  toScreen,
  toWorld,
  viewportRect,
  type Viewport,
  type ViewportSize,
} from './viewport.ts'
import type { GraphNodeKind, GraphPoint } from '../model/graphTypes.ts'

export type HitTestNode = {
  id: string
  kind: GraphNodeKind
  /** 世界坐标。 */
  x: number
  y: number
  degree: number
}

export type HitTestEdge = {
  id: string
  source: string
  target: string
}

export type HitTestContext = {
  maxDegree: number
  nodeCount: number
}

export type NodeHitIndex = {
  tree: Quadtree
  nodeById: Map<string, HitTestNode>
  context: HitTestContext
}

export function createNodeHitIndex(
  nodes: readonly HitTestNode[],
  context?: Partial<HitTestContext>,
): NodeHitIndex {
  let maxDegree = 1
  const nodeById = new Map<string, HitTestNode>()
  for (const node of nodes) {
    nodeById.set(node.id, node)
    if (node.degree > maxDegree) maxDegree = node.degree
  }
  return {
    tree: createQuadtree(nodes.map((node) => ({
      id: node.id,
      x: node.x,
      y: node.y,
    }))),
    nodeById,
    context: {
      maxDegree: context?.maxDegree ?? maxDegree,
      nodeCount: context?.nodeCount ?? nodes.length,
    },
  }
}

/** 单个节点的命中半径（屏幕像素），与它的绘制半径严格同源。 */
export function nodeHitRadius(
  node: HitTestNode,
  context: HitTestContext,
  scale: number,
): number {
  return getNodeHitRadius({
    kind: node.kind,
    degree: node.degree,
    maxDegree: context.maxDegree,
    nodeCount: context.nodeCount,
    scale,
  })
}

/**
 * 屏幕坐标命中最近的节点。
 *
 * 先用「度数最大的节点」的命中半径换算出世界坐标的查询半径，取回候选，
 * 再逐个按各自的屏幕命中半径判定 —— 于是小圆点不会因为邻居大就被抢走点击。
 */
export function hitTestNode(
  index: NodeHitIndex,
  screenPoint: GraphPoint,
  viewport: Viewport,
  size: ViewportSize,
): HitTestNode | null {
  const scale = safeScale(viewport.scale)
  const world = toWorld(screenPoint, viewport, size)
  const widestScreenRadius = getNodeHitRadius({
    kind: 'Field',
    degree: index.context.maxDegree,
    maxDegree: index.context.maxDegree,
    nodeCount: index.context.nodeCount,
    scale,
  })
  const candidates = index.tree.query(world, widestScreenRadius / scale)

  let best: HitTestNode | null = null
  let bestDistance = Number.POSITIVE_INFINITY
  for (const candidate of candidates) {
    const node = index.nodeById.get(candidate.id)
    if (node === undefined) continue
    const screen = toScreen(node, viewport, size)
    const distance = Math.hypot(screen.x - screenPoint.x, screen.y - screenPoint.y)
    if (distance > nodeHitRadius(node, index.context, scale)) continue
    if (distance < bestDistance) {
      best = node
      bestDistance = distance
    }
  }
  return best
}

export const defaultEdgeHitThreshold = 7
const defaultEdgeCellSize = 64

type EdgeSegment = {
  id: string
  start: GraphPoint
  end: GraphPoint
}

export type EdgeHitIndex = {
  /** 建立索引时的视口；视口变化后必须重建。 */
  viewport: Viewport
  cellSize: number
  segmentCount: number
  cellCount: number
  query(screenPoint: GraphPoint, threshold: number): string | null
}

export type EdgeHitIndexOptions = {
  cellSize?: number
  /** 视口外扩多少像素仍参与索引。 */
  margin?: number
}

function cellKey(col: number, row: number): string {
  return `${col}:${row}`
}

/**
 * 屏幕空间网格索引。只索引与视口相交的边 —— 画面外的边既不画也不该能点中。
 */
export function createEdgeHitIndex(
  edges: readonly HitTestEdge[],
  positionById: ReadonlyMap<string, GraphPoint>,
  viewport: Viewport,
  size: ViewportSize,
  options: EdgeHitIndexOptions = {},
): EdgeHitIndex {
  const cellSize = Math.max(8, options.cellSize ?? defaultEdgeCellSize)
  const rect = viewportRect(size, options.margin ?? defaultEdgeHitThreshold * 2)
  const segments: EdgeSegment[] = []
  const buckets = new Map<string, number[]>()

  const addToCell = (col: number, row: number, segmentIndex: number): void => {
    const key = cellKey(col, row)
    const bucket = buckets.get(key)
    if (bucket === undefined) buckets.set(key, [segmentIndex])
    else if (bucket[bucket.length - 1] !== segmentIndex) bucket.push(segmentIndex)
  }

  for (const edge of edges) {
    const source = positionById.get(edge.source)
    const target = positionById.get(edge.target)
    if (source === undefined || target === undefined) continue
    const start = toScreen(source, viewport, size)
    const end = toScreen(target, viewport, size)
    if (!segmentIntersectsRect(start, end, rect)) continue

    const segmentIndex = segments.length
    segments.push({ id: edge.id, start, end })

    // 沿线段以半个格子为步长打点，把经过的格子都登记上。
    const length = Math.hypot(end.x - start.x, end.y - start.y)
    const steps = Math.max(1, Math.ceil((length * 2) / cellSize))
    let lastKey = ''
    for (let step = 0; step <= steps; step += 1) {
      const t = step / steps
      const x = start.x + (end.x - start.x) * t
      const y = start.y + (end.y - start.y) * t
      const col = Math.floor(x / cellSize)
      const row = Math.floor(y / cellSize)
      const key = cellKey(col, row)
      if (key === lastKey) continue
      lastKey = key
      addToCell(col, row, segmentIndex)
    }
  }

  return {
    viewport,
    cellSize,
    segmentCount: segments.length,
    cellCount: buckets.size,
    query(screenPoint: GraphPoint, threshold: number): string | null {
      const reach = Math.max(1, Math.ceil(threshold / cellSize))
      const centerCol = Math.floor(screenPoint.x / cellSize)
      const centerRow = Math.floor(screenPoint.y / cellSize)
      let best: string | null = null
      let bestDistance = threshold
      const seen = new Set<number>()

      for (let col = centerCol - reach; col <= centerCol + reach; col += 1) {
        for (let row = centerRow - reach; row <= centerRow + reach; row += 1) {
          const bucket = buckets.get(cellKey(col, row))
          if (bucket === undefined) continue
          for (const segmentIndex of bucket) {
            if (seen.has(segmentIndex)) continue
            seen.add(segmentIndex)
            const segment = segments[segmentIndex]
            if (segment === undefined) continue
            const distance = distanceToSegment(
              screenPoint,
              segment.start,
              segment.end,
            )
            if (distance < bestDistance) {
              best = segment.id
              bestDistance = distance
            }
          }
        }
      }
      return best
    },
  }
}

export type HitTarget =
  | { type: 'node'; id: string }
  | { type: 'edge'; id: string }
  | { type: 'background' }

export const backgroundTarget: HitTarget = { type: 'background' }

/**
 * 完整命中顺序：节点优先于边，边优先于背景。
 * 节点在视觉上覆盖边，命中顺序必须与之一致。
 */
export function hitTest(
  screenPoint: GraphPoint,
  nodeIndex: NodeHitIndex,
  edgeIndex: EdgeHitIndex | null,
  viewport: Viewport,
  size: ViewportSize,
  edgeThreshold: number = defaultEdgeHitThreshold,
): HitTarget {
  const node = hitTestNode(nodeIndex, screenPoint, viewport, size)
  if (node !== null) return { type: 'node', id: node.id }
  const edgeId = edgeIndex?.query(screenPoint, edgeThreshold) ?? null
  if (edgeId !== null) return { type: 'edge', id: edgeId }
  return backgroundTarget
}
