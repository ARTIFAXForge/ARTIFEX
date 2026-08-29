/**
 * 渐进子图的分层布局：Field -> Job -> Skill -> Evidence -> Source 横向铺开。
 */

import { compareGraphNodes, progressiveDepthByKind } from './progressive.ts'
import type {
  GraphLayoutOptions,
  GraphPoint,
  GraphViewNode,
  ProgressiveGraph,
} from './graphTypes.ts'

/**
 * 可见层会均匀占满横轴；同层节点在安全上下边距之间均匀铺开。排序只依赖
 * 父层位置、标签和稳定 id，所以数据数组换序或画布 Resize 后仍可复现。
 */
export function layoutLayeredGraph(
  graph: ProgressiveGraph,
  { width, height }: GraphLayoutOptions,
): Map<string, GraphPoint> {
  const positions = new Map<string, GraphPoint>()
  if (graph.nodes.length === 0) return positions

  const safeWidth = Number.isFinite(width) ? Math.max(1, width) : 1
  const safeHeight = Number.isFinite(height) ? Math.max(1, height) : 1
  const horizontalPadding = Math.min(
    safeWidth / 2,
    Math.max(24, safeWidth * 0.06),
  )
  const verticalPadding = Math.min(
    safeHeight / 2,
    Math.max(24, safeHeight * 0.06),
  )
  const usableWidth = Math.max(0, safeWidth - horizontalPadding * 2)
  const usableHeight = Math.max(0, safeHeight - verticalPadding * 2)

  const nodesByDepth = new Map<number, GraphViewNode[]>()
  for (const node of graph.nodes) {
    const depth = graph.depthByNodeId.get(node.id)
      ?? progressiveDepthByKind[node.kind]
    const layer = nodesByDepth.get(depth) ?? []
    layer.push(node)
    nodesByDepth.set(depth, layer)
  }
  const depths = [...nodesByDepth.keys()].sort((left, right) => left - right)
  const allLayersAreSingletons = depths.length > 1
    && depths.every((depth) => nodesByDepth.get(depth)?.length === 1)

  function parentCenterY(nodeId: string): number | null {
    const parentPositions = (graph.parentIdsByNodeId.get(nodeId) ?? [])
      .flatMap((parentId) => {
        const point = positions.get(parentId)
        return point ? [point.y] : []
      })
    if (parentPositions.length === 0) return null
    return parentPositions.reduce((total, value) => total + value, 0)
      / parentPositions.length
  }

  depths.forEach((depth, layerIndex) => {
    const layer = [...(nodesByDepth.get(depth) ?? [])]
    layer.sort((left, right) => {
      const leftParentY = parentCenterY(left.id)
      const rightParentY = parentCenterY(right.id)
      if (leftParentY !== null && rightParentY !== null && leftParentY !== rightParentY) {
        return leftParentY - rightParentY
      }
      if (leftParentY !== null && rightParentY === null) return -1
      if (leftParentY === null && rightParentY !== null) return 1
      return compareGraphNodes(left, right)
    })

    const x = depths.length === 1
      ? safeWidth / 2
      : horizontalPadding + usableWidth * layerIndex / (depths.length - 1)
    layer.forEach((node, nodeIndex) => {
      const y = layer.length === 1
        ? allLayersAreSingletons
          // 1 Field + 1 Job 也是常见的真实结果；交错单节点列，避免整张图退化成
          // 一条横线，并保证两个轴都能表达关系方向。
          ? safeHeight * (layerIndex % 2 === 0 ? 0.25 : 0.75)
          : safeHeight / 2
        : verticalPadding + usableHeight * nodeIndex / (layer.length - 1)
      positions.set(node.id, { x, y })
    })
  })

  return positions
}
