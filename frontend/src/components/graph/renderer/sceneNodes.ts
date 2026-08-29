/**
 * 节点、聚合点与装饰环的绘制清单。
 *
 * 半径一律来自 nodeRadius.ts（含度中心度增益），不在这里另起炉灶 ——
 * 这正是「圆点大小只编码类型」这个缺陷的修复点。
 */

import { getNodeScreenRadius } from './nodeRadius.ts'
import { axisColor, type GraphPalette } from './palette.ts'
import { viewportRect } from '../interaction/viewport.ts'
import {
  aggregateCellSize,
  nodeCullMargin,
  type BuildSceneInput,
  type NodeVisual,
  type SceneContext,
  type ScenePositionedNode,
} from './sceneTypes.ts'
import type { GraphPoint } from '../model/graphTypes.ts'
import type {
  FocusDrawCommand,
  NodeDrawCommand,
  RingDrawCommand,
} from './types.ts'

function describeNode(
  node: ScenePositionedNode,
  screen: GraphPoint,
  input: BuildSceneInput,
  context: SceneContext,
): NodeVisual {
  const isSelected = input.selection.nodeId === node.id
  const isConnected = context.connectedIds.has(node.id)
  const isSearchMatch = context.search.length > 0
    && input.filters.searchMatchIds.has(node.id)
  const isDimmed = (context.hasSelection && !isConnected)
    || (context.search.length > 0 && !isSearchMatch)

  return {
    node,
    screen,
    radius: getNodeScreenRadius({
      kind: node.kind,
      degree: node.degree,
      maxDegree: context.maxDegree,
      nodeCount: context.nodeCount,
      scale: context.scale,
    }),
    isSelected,
    isConnected,
    isSearchMatch,
    isDimmed,
    isEmphasised: isSelected
      || isSearchMatch
      || node.id === input.hoverNodeId
      || node.id === input.keyboardFocusId
      || input.emphasis.hubNodeIds.has(node.id),
  }
}

export type VisibleNodesResult = {
  visuals: NodeVisual[]
  culled: number
}

export function collectVisibleNodes(
  input: BuildSceneInput,
  context: SceneContext,
): VisibleNodesResult {
  const rect = viewportRect(input.size, nodeCullMargin)
  const visuals: NodeVisual[] = []
  let culled = 0

  for (const node of input.nodes) {
    const screen = context.screenById.get(node.id)
    if (screen === undefined) continue
    if (
      screen.x < rect.left || screen.x > rect.right
      || screen.y < rect.top || screen.y > rect.bottom
    ) {
      culled += 1
      continue
    }
    visuals.push(describeNode(node, screen, input, context))
  }

  return { visuals, culled }
}

export function nodeCommand(
  visual: NodeVisual,
  palette: GraphPalette,
): NodeDrawCommand {
  const fill = visual.isSelected
    ? palette.selected
    : visual.isDimmed
      ? palette.muted
      : axisColor(
          palette,
          visual.node.axisTokenIndex,
          palette.nodeByKind[visual.node.kind],
        )

  return {
    kind: 'node',
    id: visual.node.id,
    x: visual.screen.x,
    y: visual.screen.y,
    radius: visual.radius,
    fill,
    strokeColor: visual.isSelected || visual.isConnected
      ? palette.highlight
      : palette.surfaceDock,
    strokeWidth: visual.isSelected
      ? 2.6
      : visual.isSearchMatch ? 2.4 : visual.isConnected ? 1.9 : 0.9,
    opacity: visual.isDimmed ? 0.22 : 1,
    aggregateCount: 1,
    nodeKind: visual.node.kind,
  }
}

/**
 * 低倍率聚合：屏幕上同一个格子里的节点合成一个带计数的点。
 * 5000 个节点在 0.3 倍率下于是画成几百个可辨识的点，而不是一坨互相覆盖的糊。
 */
export function aggregateNodes(
  visuals: readonly NodeVisual[],
  palette: GraphPalette,
): NodeDrawCommand[] {
  const cells = new Map<string, NodeVisual[]>()
  for (const visual of visuals) {
    const col = Math.floor(visual.screen.x / aggregateCellSize)
    const row = Math.floor(visual.screen.y / aggregateCellSize)
    const key = `${col}:${row}`
    const bucket = cells.get(key)
    if (bucket === undefined) cells.set(key, [visual])
    else bucket.push(visual)
  }

  const commands: NodeDrawCommand[] = []
  for (const bucket of cells.values()) {
    // 用格子里度数最高的节点代表整格的颜色与类型。
    const lead = bucket.reduce(
      (best, visual) => (visual.node.degree > best.node.degree ? visual : best),
    )
    if (bucket.length === 1) {
      commands.push(nodeCommand(lead, palette))
      continue
    }
    let sumX = 0
    let sumY = 0
    for (const visual of bucket) {
      sumX += visual.screen.x
      sumY += visual.screen.y
    }
    const base = nodeCommand(lead, palette)
    commands.push({
      ...base,
      id: `aggregate:${base.id}`,
      x: sumX / bucket.length,
      y: sumY / bucket.length,
      radius: lead.radius + Math.min(4, Math.sqrt(bucket.length)),
      aggregateCount: bucket.length,
    })
  }
  return commands
}

export type DecorationResult = {
  rings: RingDrawCommand[]
  focus: FocusDrawCommand[]
}

export function buildDecorations(
  visuals: readonly NodeVisual[],
  input: BuildSceneInput,
): DecorationResult {
  const rings: RingDrawCommand[] = []
  const focus: FocusDrawCommand[] = []

  for (const visual of visuals) {
    const id = visual.node.id
    if (input.emphasis.expandableNodeIds.has(id)) {
      const expanded = input.emphasis.expandedNodeIds.has(id)
      rings.push({
        kind: 'ring',
        id,
        x: visual.screen.x,
        y: visual.screen.y,
        radius: visual.radius + 2.5,
        color: expanded ? input.palette.highlight : input.palette.edge,
        dashed: !expanded,
        opacity: visual.isDimmed ? 0.18 : 0.8,
      })
    }
    if (id === input.keyboardFocusId) {
      focus.push({
        kind: 'focus',
        id,
        x: visual.screen.x,
        y: visual.screen.y,
        // 贴着节点画。焦点环下面还垫一圈背景色做对比度保底，两层叠起来
        // 视觉厚度是描边宽的两倍；偏移再给大就会变成一个悬空的大光圈，
        // 看上去不像「焦点在这里」，而像这个节点被套了个圈。
        radius: visual.radius + 5,
        color: input.palette.highlight,
        strokeWidth: 1.75,
        opacity: visual.isDimmed ? 0.22 : 1,
      })
    }
  }

  return { rings, focus }
}
