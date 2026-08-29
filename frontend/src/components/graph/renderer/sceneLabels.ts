/**
 * 标签的绘制清单：先按 LOD 策略挑候选，再交给网格避让排版。
 */

import {
  defaultLabelHeight,
  estimateLabelWidth,
  layoutLabels,
  type LabelCandidate,
} from '../interaction/labelLayout.ts'
import {
  labelFontSize,
  type BuildSceneInput,
  type NodeVisual,
  type SceneContext,
} from './sceneTypes.ts'
import type { GraphNodeKind } from '../model/graphTypes.ts'
import type { LabelDrawCommand } from './types.ts'

/** Evidence 是长句摘要，其余是短名词，两者的截断长度不同。 */
export function truncateNodeLabel(label: string, kind: GraphNodeKind): string {
  const characters = Array.from(label)
  const limit = kind === 'Evidence' ? 14 : 20
  return characters.length > limit
    ? `${characters.slice(0, limit).join('')}…`
    : label
}

function candidatesFor(
  visuals: readonly NodeVisual[],
  input: BuildSceneInput,
  context: SceneContext,
): LabelCandidate[] {
  const policy = context.plan.labelPolicy
  if (policy === 'none') return []
  const measure = input.measureLabel
    ?? ((text: string) => estimateLabelWidth(text, labelFontSize))

  const candidates: LabelCandidate[] = []
  for (const visual of visuals) {
    if (visual.isDimmed) continue
    if (policy === 'emphasis' && !visual.isEmphasised) continue
    // Evidence 的标签在非强调时永远不画：它挤掉的信息比它带来的多。
    if (visual.node.kind === 'Evidence' && !visual.isEmphasised) continue

    const text = truncateNodeLabel(visual.node.label, visual.node.kind)
    candidates.push({
      id: visual.node.id,
      x: visual.screen.x + visual.radius + 5,
      y: visual.screen.y - visual.radius - 8,
      text,
      width: measure(text),
      height: defaultLabelHeight,
      priority: visual.isEmphasised
        ? visual.node.degree + context.maxDegree + 1
        : visual.node.degree,
      force: visual.isSelected
        || visual.isSearchMatch
        || visual.node.id === input.hoverNodeId,
    })
  }
  return candidates
}

export type LabelSceneResult = {
  labels: LabelDrawCommand[]
  dropped: number
}

export function buildLabels(
  visuals: readonly NodeVisual[],
  input: BuildSceneInput,
  context: SceneContext,
): LabelSceneResult {
  const candidates = candidatesFor(visuals, input, context)
  if (candidates.length === 0) return { labels: [], dropped: 0 }

  const font = `600 ${labelFontSize}px ${input.palette.fontSans}`
  const result = layoutLabels(candidates, {
    budget: context.plan.labelBudget,
    width: input.size.width,
    height: input.size.height,
  })

  return {
    labels: result.placed.map((placed) => ({
      kind: 'label' as const,
      id: placed.id,
      x: placed.x,
      y: placed.y,
      text: placed.text,
      color: input.palette.ink,
      background: input.palette.surfaceDock,
      font,
      opacity: 1,
    })),
    dropped: result.droppedCount,
  }
}
