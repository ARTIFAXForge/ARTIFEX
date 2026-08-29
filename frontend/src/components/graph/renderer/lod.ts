/**
 * LOD 分档：把 PERFORMANCE_BUDGET.md 的契约表翻译成一份可断言的绘制计划。
 *
 * 分档边界取自该文档的机器可读副本：299 属于 S、300 属于 M、1499 属于 M、
 * 1500 属于 L、5000 属于 L、5001 属于 XL。改这里必须同步改那份文档与 bench 基线。
 */

import type { GraphLodTier, LabelPolicy } from './types.ts'

/** M / L 档的 top-degree 标签预算。 */
export const labelBudgetByTier = 48

/** 低于此倍率时非强调边不再绘制，节点合并为聚合点。 */
export const aggregateScaleThreshold = 0.4
/** 低于此倍率时不画任何标签：字号已经小到不可读，只剩遮挡代价。 */
export const labelHideScaleThreshold = 0.8
/** 达到此倍率后进入「尽量多画标签」区间。 */
export const labelFullScaleThreshold = 1.35

export type LodPlan = {
  tier: GraphLodTier
  labelPolicy: LabelPolicy
  labelBudget: number
  /** 只画选中 / 相邻 / 支点边。 */
  hideUnemphasizedEdges: boolean
  /** 把屏幕上挤在一起的节点合并成带计数的聚合点。 */
  aggregateNodes: boolean
  simulation: 'always-on' | 'freeze' | 'off'
}

export function resolveLodTier(nodeCount: number): GraphLodTier {
  if (!Number.isFinite(nodeCount) || nodeCount < 300) return 'S'
  if (nodeCount < 1500) return 'M'
  if (nodeCount <= 5000) return 'L'
  return 'XL'
}

function simulationFor(tier: GraphLodTier): LodPlan['simulation'] {
  if (tier === 'S') return 'always-on'
  return tier === 'XL' ? 'off' : 'freeze'
}

function labelPolicyFor(tier: GraphLodTier, scale: number): LabelPolicy {
  if (tier === 'XL') return 'none'
  if (scale < labelHideScaleThreshold) return 'none'
  if (scale >= labelFullScaleThreshold) return tier === 'S' ? 'all' : 'budget'
  return tier === 'S' ? 'all' : 'emphasis'
}

export type LodPlanInput = {
  nodeCount: number
  scale: number
  /** 显式指定档位，用于「用户坚持要看 XL 图形视图」这类场景。 */
  tier?: GraphLodTier
}

/**
 * S 档不降级。
 *
 * 这不是随手放宽：PERFORMANCE_BUDGET.md 明确写着「S：无降级，所见即全量」。
 * 300 个以内的节点在任何倍率下都画得动，此时合并聚合点只会让用户看不到自己的图。
 */
export function resolveLodPlan(input: LodPlanInput): LodPlan {
  const tier = input.tier ?? resolveLodTier(input.nodeCount)
  const scale = Number.isFinite(input.scale) ? input.scale : 1
  const degradable = tier !== 'S'
  const dense = degradable && scale < aggregateScaleThreshold

  return {
    tier,
    labelPolicy: labelPolicyFor(tier, scale),
    labelBudget: tier === 'S'
      ? Number.POSITIVE_INFINITY
      : tier === 'XL' ? 0 : labelBudgetByTier,
    hideUnemphasizedEdges: dense || tier === 'XL',
    aggregateNodes: dense,
    simulation: simulationFor(tier),
  }
}
