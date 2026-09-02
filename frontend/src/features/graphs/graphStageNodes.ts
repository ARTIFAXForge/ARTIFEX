/**
 * 视图节点 → 舞台节点。
 *
 * 这里是修复「视觉编码撒谎」的数据侧：`degree` 被真正算出来并交给渲染内核，
 * 于是 renderer/nodeRadius.ts 的度中心度增益终于作用在**用户看得见的那层**上。
 * 旧实现里度数只喂给了被 CSS 压成 1px 的 SVG，可见 canvas 用的是
 * `graphNodeRadius(kind)` 这张只查类型的固定表 —— 尺寸和颜色双双只编码类型。
 *
 * `axisTokenIndex` 也在这里一次性算好：`graphAxisTokenIndex` 内部是 indexOf，
 * 放进每帧的绘制循环就是 O(n·k)。
 */

import { graphAxisTokenIndex, graphAxisValue } from './graphAxis'
import { initializeSimulationNodes, warmGraphSimulation } from './graphSimulation'
import type { GraphPoint, GraphViewEdge, GraphViewNode } from './graphModel'
import type { GraphExplorerView } from './graphAxis'
import type { StageNode } from '../../components/graph/ui'

export type StageNodeOptions = {
  nodes: readonly GraphViewNode[]
  edges: readonly GraphViewEdge[]
  positions: ReadonlyMap<string, GraphPoint>
  width: number
  height: number
  colorMode: GraphExplorerView | 'kind'
  axisValues: readonly string[]
  /** 预热迭代数：让第一帧就是稳定后的形状，而不是从种子位置开始抖。 */
  warmIterations?: number
}

export function degreeByNodeId(
  nodes: readonly GraphViewNode[],
  edges: readonly GraphViewEdge[],
): Map<string, number> {
  const degrees = new Map(nodes.map((node) => [node.id, 0]))
  for (const edge of edges) {
    if (degrees.has(edge.source)) {
      degrees.set(edge.source, (degrees.get(edge.source) ?? 0) + 1)
    }
    if (degrees.has(edge.target)) {
      degrees.set(edge.target, (degrees.get(edge.target) ?? 0) + 1)
    }
  }
  return degrees
}

export function buildStageNodes(options: StageNodeOptions): StageNode[] {
  const degrees = degreeByNodeId(options.nodes, options.edges)
  const seeded = initializeSimulationNodes(
    options.nodes,
    options.positions,
    options.width,
    options.height,
  )
  // 原来的固定 42 轮会在 React 的 useMemo 中同步执行：250 节点的本地基线因此
  // 产生 163ms 长任务。确定性布局已经给出了可读首帧，动态模拟会在首帧之后继续
  // 松弛；默认不再用同步预热阻塞首次交互。测试或离线计算仍可显式传入迭代数。
  const warmIterations = options.warmIterations ?? 0
  warmGraphSimulation(seeded, options.edges, warmIterations)
  const seedById = new Map(seeded.map((node) => [node.id, node]))
  const axisValues = [...options.axisValues]

  return options.nodes.map((node) => {
    const seed = seedById.get(node.id)
    const axisValue = options.colorMode === 'kind'
      ? null
      : graphAxisValue(node, options.colorMode)
    return {
      id: node.id,
      kind: node.kind,
      label: node.label,
      x: seed?.x ?? 0,
      y: seed?.y ?? 0,
      vx: 0,
      vy: 0,
      radius: seed?.radius ?? 6,
      degree: degrees.get(node.id) ?? 0,
      axisTokenIndex: axisValue === null
        ? 0
        : graphAxisTokenIndex(axisValue, axisValues),
    }
  })
}
