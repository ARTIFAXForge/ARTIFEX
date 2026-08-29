/**
 * 场景构建的编排层：**全部视觉编码规则的唯一入口**，纯函数、零 DOM。
 *
 * 这是修复「视觉编码撒谎」的地方。旧实现里 `getGraphNodeRadius`（含度中心度增益）
 * 只被那层被 CSS 压成 1px、且 `pointer-events: none` 的 SVG 用到，用户实际看到的
 * Canvas 走的是另一套「按类型固定半径 × sqrt(scale)」，于是尺寸和颜色双双只编码
 * 类型 —— 浪费一个视觉通道，还让人把大圆误读成重要节点。这里统一走
 * model/presentation.ts，半径真正随度中心度变化，颜色留给类型或着色轴。
 *
 * 具体规则分散在同目录的四个文件里（sceneEdges / sceneNodes / sceneLabels / lod），
 * 本文件只负责按顺序把它们串起来并汇总统计。
 */

import { resolveLodPlan } from './lod.ts'
import { buildEdges } from './sceneEdges.ts'
import {
  aggregateNodes,
  buildDecorations,
  collectVisibleNodes,
  nodeCommand,
} from './sceneNodes.ts'
import { buildLabels } from './sceneLabels.ts'
import { safeScale, toScreen } from '../interaction/viewport.ts'
import type { GraphPoint } from '../model/graphTypes.ts'
import type { Scene } from './types.ts'
import type {
  BuildSceneInput,
  ScenePositionedNode,
  SceneContext,
} from './sceneTypes.ts'

export {
  emptySceneEmphasis,
  emptySceneFilters,
  type BuildSceneInput,
  type SceneEdgeInput,
  type SceneEmphasis,
  type SceneFilters,
  type NodeVisual,
  type ScenePositionedNode,
  type SceneSelection,
  type SceneSize,
} from './sceneTypes.ts'

/**
 * 一次性算出本帧所有子构建器都要用到的派生量。
 *
 * 屏幕坐标在这里算一遍并缓存：边、节点、标签三个构建器都要用，
 * 分头再算就是三倍的浮点运算加三份互相漂移的风险。
 */
function buildContext(input: BuildSceneInput): SceneContext {
  const scale = safeScale(input.viewport.scale)
  const screenById = new Map<string, GraphPoint>()
  const nodeById = new Map<string, ScenePositionedNode>()
  let maxDegree = 1

  for (const node of input.nodes) {
    nodeById.set(node.id, node)
    screenById.set(node.id, toScreen(node, input.viewport, input.size))
    if (node.degree > maxDegree) maxDegree = node.degree
  }

  const connectedIds = new Set<string>()
  const selectedId = input.selection.nodeId
  if (selectedId !== null && nodeById.has(selectedId)) {
    connectedIds.add(selectedId)
    for (const edge of input.edges) {
      if (edge.source === selectedId) connectedIds.add(edge.target)
      else if (edge.target === selectedId) connectedIds.add(edge.source)
    }
  }

  return {
    plan: input.lod ?? resolveLodPlan({ nodeCount: input.nodes.length, scale }),
    scale,
    maxDegree,
    nodeCount: input.nodes.length,
    screenById,
    nodeById,
    connectedIds,
    hasSelection: connectedIds.size > 0 || input.selection.edgeId !== null,
    search: input.filters.search.trim(),
  }
}

/**
 * 构建一帧的绘制清单。纯函数：同样的输入必然得到同样的 Scene，
 * 输入对象不会被就地修改。
 */
export function buildScene(input: BuildSceneInput): Scene {
  const context = buildContext(input)
  const edgeResult = buildEdges(input, context)
  const nodeResult = collectVisibleNodes(input, context)
  const aggregated = context.plan.aggregateNodes

  const nodes = aggregated
    ? aggregateNodes(nodeResult.visuals, input.palette)
    : nodeResult.visuals.map((visual) => nodeCommand(visual, input.palette))
  // 聚合态下一个点代表多个节点，展开环、焦点环和标签都失去了指向对象。
  const decorations = aggregated
    ? { rings: [], focus: [] }
    : buildDecorations(nodeResult.visuals, input)
  const labelResult = aggregated
    ? { labels: [], dropped: 0 }
    : buildLabels(nodeResult.visuals, input, context)

  return {
    width: input.size.width,
    height: input.size.height,
    devicePixelRatio: input.size.devicePixelRatio ?? 1,
    background: input.palette.surfaceCanvas,
    edges: edgeResult.edges,
    rings: decorations.rings,
    nodes,
    focus: decorations.focus,
    labels: labelResult.labels,
    stats: {
      tier: context.plan.tier,
      labelPolicy: context.plan.labelPolicy,
      nodeCount: nodes.length,
      edgeCount: edgeResult.edges.length,
      culledEdgeCount: edgeResult.culled,
      culledNodeCount: nodeResult.culled,
      droppedLabelCount: labelResult.dropped,
      aggregated,
    },
  }
}
