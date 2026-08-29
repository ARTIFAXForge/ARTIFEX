/**
 * 方向键的空间导航。
 *
 * 旧实现的方向键是 `(index + offset) % visibleNodes.length` —— 在数组顺序里循环。
 * 数组顺序来自快照的返回顺序，与屏幕上的位置毫无关系，于是屏幕阅读器用户按
 * 「向右」时焦点可能跳到画面另一头，图的空间结构对他们完全不可用。
 *
 * 这里改成真正的空间相邻：在指针方向 ±45° 的锥形里找最近的节点，
 * 候选集由四叉树按逐步放大的半径取回，不做全量线性扫描。
 */

import { createQuadtree, type Quadtree } from './quadtree.ts'
import type { GraphPoint } from '../model/graphTypes.ts'

export type NavigationDirection = 'left' | 'right' | 'up' | 'down'

export type SpatialNavigationNode = GraphPoint & { id: string }

export type SpatialNavigator = {
  size: number
  /** 方向锥内最近的节点；该方向没有节点时返回 null（焦点原地不动）。 */
  next(fromId: string, direction: NavigationDirection): string | null
  /** 离给定坐标最近的节点，用于首次进入画布时选定焦点。 */
  nearest(point: GraphPoint): string | null
  positionOf(id: string): GraphPoint | null
}

/** 方向锥的半角取 45°：四个方向恰好铺满平面，不留任何按不到的死角。 */
function inCone(dx: number, dy: number, direction: NavigationDirection): boolean {
  switch (direction) {
    case 'right':
      return dx > 0 && Math.abs(dy) <= dx
    case 'left':
      return dx < 0 && Math.abs(dy) <= -dx
    case 'down':
      return dy > 0 && Math.abs(dx) <= dy
    case 'up':
      return dy < 0 && Math.abs(dx) <= -dy
  }
}

function diagonalOf(tree: Quadtree): number {
  const { minX, minY, maxX, maxY } = tree.bounds
  return Math.max(1, Math.hypot(maxX - minX, maxY - minY))
}

/**
 * 逐步放大查询半径。
 *
 * 起步半径取包围盒对角线的 1/16：稠密图一次就命中，稀疏图最多翻五次倍就覆盖全图，
 * 而不是每次按键都对全部节点算一遍距离。
 */
function searchRadii(tree: Quadtree): number[] {
  const diagonal = diagonalOf(tree)
  const radii: number[] = []
  let radius = diagonal / 16
  while (radius < diagonal * 2) {
    radii.push(radius)
    radius *= 2
  }
  radii.push(diagonal * 2)
  return radii
}

export function createSpatialNavigator(
  nodes: readonly SpatialNavigationNode[],
): SpatialNavigator {
  const positionById = new Map<string, GraphPoint>()
  for (const node of nodes) {
    if (!Number.isFinite(node.x) || !Number.isFinite(node.y)) continue
    positionById.set(node.id, { x: node.x, y: node.y })
  }
  const tree = createQuadtree(
    [...positionById].map(([id, point]) => ({ id, x: point.x, y: point.y })),
  )
  const radii = searchRadii(tree)

  function pickClosest(
    origin: GraphPoint,
    radius: number,
    accept: (dx: number, dy: number) => boolean,
    excludeId: string | null,
  ): string | null {
    let bestId: string | null = null
    let bestDistance = Number.POSITIVE_INFINITY
    for (const candidate of tree.query(origin, radius)) {
      if (candidate.id === excludeId) continue
      const dx = candidate.x - origin.x
      const dy = candidate.y - origin.y
      if (!accept(dx, dy)) continue
      const distance = Math.hypot(dx, dy)
      // 距离相同时按 id 定序，保证同一份数据的导航路径可复现。
      if (
        distance < bestDistance
        || (distance === bestDistance && bestId !== null && candidate.id < bestId)
      ) {
        bestId = candidate.id
        bestDistance = distance
      }
    }
    return bestId
  }

  function search(
    origin: GraphPoint,
    accept: (dx: number, dy: number) => boolean,
    excludeId: string | null,
  ): string | null {
    for (const radius of radii) {
      const found = pickClosest(origin, radius, accept, excludeId)
      if (found !== null) return found
    }
    return null
  }

  return {
    size: positionById.size,

    next(fromId: string, direction: NavigationDirection): string | null {
      const origin = positionById.get(fromId)
      if (origin === undefined) return null
      return search(origin, (dx, dy) => inCone(dx, dy, direction), fromId)
    },

    nearest(point: GraphPoint): string | null {
      return search(point, () => true, null)
    },

    positionOf(id: string): GraphPoint | null {
      return positionById.get(id) ?? null
    },
  }
}
