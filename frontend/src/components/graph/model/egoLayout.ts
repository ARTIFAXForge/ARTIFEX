/**
 * 星状（ego）布局：支点居中，其余节点按跳数分环。
 */

import { getGraphLayoutPadding } from './layout.ts'
import type { EgoLayout, GraphModel, GraphPoint } from './graphTypes.ts'

/**
 * 依据 ego-network 可视化的通行做法：中心是 ego，alters 按与中心的距离分层，
 * 距离同时映射到半径与视觉强度。环内角度按「父节点角度」排序后均匀分配，
 * 这是径向树减少连线交叉的标准手法（PLANET 一类算法的核心规则）。
 *
 * 与力导向不同，这里的结果完全由 BFS 顺序决定，因此同一支点必得同一张图。
 */
export function layoutEgoGraph(
  model: GraphModel,
  {
    pivotId,
    width,
    height,
    maxHops = 2,
  }: { pivotId: string; width: number; height: number; maxHops?: number },
): EgoLayout {
  const positions = new Map<string, GraphPoint>()
  const hops = new Map<string, number>()
  const empty: EgoLayout = {
    positions,
    hops,
    unreachableCount: model.nodes.length,
    maxHop: 0,
  }
  if (!model.nodes.some((node) => node.id === pivotId)) return empty

  const adjacency = new Map<string, Set<string>>()
  for (const node of model.nodes) adjacency.set(node.id, new Set())
  for (const edge of model.edges) {
    adjacency.get(edge.source)?.add(edge.target)
    adjacency.get(edge.target)?.add(edge.source)
  }

  // BFS 同时记录跳数和「第一个发现者」，后者决定环内排序的父角度。
  const parent = new Map<string, string>()
  const order: string[][] = [[pivotId]]
  hops.set(pivotId, 0)
  let frontier = [pivotId]
  for (let hop = 1; hop <= maxHops; hop += 1) {
    const next: string[] = []
    for (const current of frontier) {
      for (const neighbour of adjacency.get(current) ?? []) {
        if (hops.has(neighbour)) continue
        hops.set(neighbour, hop)
        parent.set(neighbour, current)
        next.push(neighbour)
      }
    }
    if (next.length === 0) break
    order.push(next)
    frontier = next
  }

  const centerX = width / 2
  const centerY = height / 2
  positions.set(pivotId, { x: centerX, y: centerY })

  const maxHop = order.length - 1
  const padding = getGraphLayoutPadding(width, height)
  const safeRadius = Math.max(1, Math.min(width, height) / 2 - padding)
  const ringGap = safeRadius / (maxHop + 0.65)
  const angles = new Map<string, number>([[pivotId, -Math.PI / 2]])

  for (let hop = 1; hop <= maxHop; hop += 1) {
    const ring = order[hop] ?? []
    const byId = new Map(model.nodes.map((node) => [node.id, node]))
    // 先按父角度排，父节点相邻的子节点在环上也相邻，连线因此不易交叉。
    const sorted = [...ring].sort((a, b) => {
      const pa = angles.get(parent.get(a) ?? '') ?? 0
      const pb = angles.get(parent.get(b) ?? '') ?? 0
      if (pa !== pb) return pa - pb
      const na = byId.get(a)
      const nb = byId.get(b)
      if (na && nb && na.kind !== nb.kind) return na.kind.localeCompare(nb.kind)
      return a.localeCompare(b)
    })

    const radius = ringGap * hop
    sorted.forEach((id, index) => {
      // 从正上方起算，顺时针铺开；外环整体偏半格，避免与内环节点共线。
      const angle = -Math.PI / 2
        + (2 * Math.PI * index) / sorted.length
        + (hop % 2 === 0 ? Math.PI / sorted.length : 0)
      angles.set(id, angle)
      positions.set(id, {
        x: centerX + radius * Math.cos(angle),
        y: centerY + radius * Math.sin(angle),
      })
    })
  }

  return {
    positions,
    hops,
    unreachableCount: model.nodes.length - positions.size,
    maxHop,
  }
}
