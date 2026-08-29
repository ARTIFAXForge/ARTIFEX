/**
 * 边的绘制清单。
 *
 * 两处修复：
 * - **视口裁剪**。旧实现对每条边无条件 moveTo/lineTo/stroke，放大到 800% 时
 *   仍在为画面外的几千条边发绘制指令。
 * - 宽度与透明度统一走 model/presentation.ts 的 `getGraphEdgePresentation`，
 *   而不是在绘制循环里散落一堆魔法数字。
 */

import { getGraphEdgePresentation } from '../model/presentation.ts'
import {
  segmentIntersectsRect,
  viewportRect,
} from '../interaction/viewport.ts'
import { edgeCullMargin, type BuildSceneInput, type SceneContext } from './sceneTypes.ts'
import type { EdgeDrawCommand } from './types.ts'

type EdgeEmphasis = {
  isFocused: boolean
  isMuted: boolean
  isSpoke: boolean
}

function describeEdge(
  edgeId: string,
  source: string,
  target: string,
  input: BuildSceneInput,
  context: SceneContext,
): EdgeEmphasis {
  const isSelected = input.selection.edgeId === edgeId
  // 只高亮**直接连到选中节点**的边。
  //
  // 曾经这里用的是 `connectedIds`（选中节点 ∪ 它的全部邻居），于是「任一端点是邻居」
  // 的边也算高亮——邻居彼此之间的边全被点亮。中心节点有几十个邻居时，
  // 整个 1 跳子图的边一起变粗变蓝，画面就成了一团放射状意面，
  // 而这恰恰淹没了用户真正想看的那几条关系。
  // connectedIds 仍然用于节点降透明：邻居要保持明亮。
  const selectedNodeId = input.selection.nodeId
  const isConnected = selectedNodeId !== null
    && (source === selectedNodeId || target === selectedNodeId)
  const pivotId = input.emphasis.pivotId
  const isSpoke = pivotId !== null && (source === pivotId || target === pivotId)
  const isFocused = isSelected || isConnected

  return {
    isFocused,
    isSpoke,
    isMuted: context.hasSelection && !isFocused && !isSpoke,
  }
}

export type EdgeSceneResult = {
  edges: EdgeDrawCommand[]
  culled: number
}

export function buildEdges(
  input: BuildSceneInput,
  context: SceneContext,
): EdgeSceneResult {
  const rect = viewportRect(input.size, edgeCullMargin)
  const edges: EdgeDrawCommand[] = []
  let culled = 0

  for (const edge of input.edges) {
    const start = context.screenById.get(edge.source)
    const end = context.screenById.get(edge.target)
    // 端点缺失说明这条边悬空，GraphModel.danglingEdgeCount 已经在别处如实报数。
    if (start === undefined || end === undefined) continue

    const emphasis = describeEdge(
      edge.id,
      edge.source,
      edge.target,
      input,
      context,
    )
    if (
      context.plan.hideUnemphasizedEdges
      && !emphasis.isFocused
      && !emphasis.isSpoke
    ) {
      culled += 1
      continue
    }
    if (!segmentIntersectsRect(start, end, rect)) {
      culled += 1
      continue
    }

    const presentation = getGraphEdgePresentation({
      nodeCount: context.nodeCount,
      zoom: context.scale,
      isFocused: emphasis.isFocused,
      isMuted: emphasis.isMuted,
      isSpoke: emphasis.isSpoke,
    })
    edges.push({
      kind: 'edge',
      id: edge.id,
      x1: start.x,
      y1: start.y,
      x2: end.x,
      y2: end.y,
      strokeWidth: presentation.strokeWidth,
      strokeOpacity: presentation.strokeOpacity,
      color: emphasis.isFocused
        ? input.palette.edgeFocus
        : emphasis.isMuted ? input.palette.edgeMuted : input.palette.edge,
    })
  }

  return { edges, culled }
}
