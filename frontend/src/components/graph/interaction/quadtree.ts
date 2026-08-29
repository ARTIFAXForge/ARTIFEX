/**
 * 世界坐标下的点四叉树，供节点命中检测使用。
 *
 * 旧实现的命中检测是对全部节点做线性扫描（每次 pointermove 一遍），
 * 5000 节点时单次 hit-test 远超 PERFORMANCE_BUDGET.md 的 2ms 预算。
 * 四叉树把候选集缩到查询半径覆盖的那几个象限。
 */

import type { GraphPoint } from '../model/graphTypes.ts'

export type QuadtreePoint = GraphPoint & { id: string }

export type QuadtreeBounds = {
  minX: number
  minY: number
  maxX: number
  maxY: number
}

type QuadtreeNode = {
  bounds: QuadtreeBounds
  points: QuadtreePoint[]
  children: QuadtreeNode[] | null
}

const nodeCapacity = 8
const maxDepth = 12

function createNode(bounds: QuadtreeBounds): QuadtreeNode {
  return { bounds, points: [], children: null }
}

function containsPoint(bounds: QuadtreeBounds, point: GraphPoint): boolean {
  return point.x >= bounds.minX
    && point.x <= bounds.maxX
    && point.y >= bounds.minY
    && point.y <= bounds.maxY
}

/** 圆与轴对齐矩形是否相交：把圆心夹到矩形上再比距离。 */
function circleIntersectsBounds(
  bounds: QuadtreeBounds,
  center: GraphPoint,
  radius: number,
): boolean {
  const closestX = Math.max(bounds.minX, Math.min(center.x, bounds.maxX))
  const closestY = Math.max(bounds.minY, Math.min(center.y, bounds.maxY))
  const dx = center.x - closestX
  const dy = center.y - closestY
  return dx * dx + dy * dy <= radius * radius
}

/**
 * `depth` 必须一路透传：重新分发已有的点时若把深度重置为 0，
 * 完全重合的点会让 `depth < maxDepth` 永远成立，细分变成无限递归。
 */
function subdivide(node: QuadtreeNode, depth: number): void {
  const { minX, minY, maxX, maxY } = node.bounds
  const midX = (minX + maxX) / 2
  const midY = (minY + maxY) / 2
  node.children = [
    createNode({ minX, minY, maxX: midX, maxY: midY }),
    createNode({ minX: midX, minY, maxX, maxY: midY }),
    createNode({ minX, minY: midY, maxX: midX, maxY }),
    createNode({ minX: midX, minY: midY, maxX, maxY }),
  ]
  const pending = node.points
  node.points = []
  for (const point of pending) insertInto(node, point, depth)
}

function insertInto(
  node: QuadtreeNode,
  point: QuadtreePoint,
  depth: number,
): void {
  if (node.children === null) {
    node.points.push(point)
    if (node.points.length > nodeCapacity && depth < maxDepth) {
      subdivide(node, depth)
    }
    return
  }
  for (const child of node.children) {
    if (containsPoint(child.bounds, point)) {
      insertInto(child, point, depth + 1)
      return
    }
  }
  // 落在所有子象限之外（浮点边界）时留在本层，宁可多扫也不能丢点。
  node.points.push(point)
}

export type Quadtree = {
  size: number
  bounds: QuadtreeBounds
  /** 返回落在以 center 为心、radius 为半径的圆内的全部点。 */
  query(center: GraphPoint, radius: number): QuadtreePoint[]
}

function paddedBounds(points: readonly QuadtreePoint[]): QuadtreeBounds {
  let bounds: QuadtreeBounds | null = null
  for (const point of points) {
    if (!Number.isFinite(point.x) || !Number.isFinite(point.y)) continue
    if (bounds === null) {
      bounds = { minX: point.x, minY: point.y, maxX: point.x, maxY: point.y }
      continue
    }
    if (point.x < bounds.minX) bounds.minX = point.x
    if (point.x > bounds.maxX) bounds.maxX = point.x
    if (point.y < bounds.minY) bounds.minY = point.y
    if (point.y > bounds.maxY) bounds.maxY = point.y
  }
  if (bounds === null) return { minX: -1, minY: -1, maxX: 1, maxY: 1 }
  // 全部点共线或重合时给一个非零的初始跨度，否则细分会退化成死循环。
  const padX = Math.max(1, (bounds.maxX - bounds.minX) * 0.01)
  const padY = Math.max(1, (bounds.maxY - bounds.minY) * 0.01)
  return {
    minX: bounds.minX - padX,
    minY: bounds.minY - padY,
    maxX: bounds.maxX + padX,
    maxY: bounds.maxY + padY,
  }
}

export function createQuadtree(points: readonly QuadtreePoint[]): Quadtree {
  const usable = points.filter(
    (point) => Number.isFinite(point.x) && Number.isFinite(point.y),
  )
  const bounds = paddedBounds(usable)
  const root = createNode(bounds)
  for (const point of usable) insertInto(root, point, 0)

  return {
    size: usable.length,
    bounds,
    query(center: GraphPoint, radius: number): QuadtreePoint[] {
      const safeRadius = Math.max(0, radius)
      const found: QuadtreePoint[] = []
      const stack: QuadtreeNode[] = [root]
      while (stack.length > 0) {
        const node = stack.pop()
        if (node === undefined) break
        if (!circleIntersectsBounds(node.bounds, center, safeRadius)) continue
        for (const point of node.points) {
          const dx = point.x - center.x
          const dy = point.y - center.y
          if (dx * dx + dy * dy <= safeRadius * safeRadius) found.push(point)
        }
        if (node.children !== null) {
          for (const child of node.children) stack.push(child)
        }
      }
      return found
    },
  }
}
