/**
 * LOD 分档：把 PERFORMANCE_BUDGET.md 的契约表翻译成一份可断言的绘制计划。
 *
 * 分档边界取自该文档的机器可读副本：299 属于 S、300 属于 M、1499 属于 M、
 * 1500 属于 L、5000 属于 L、5001 属于 XL。改这里必须同步改那份文档与 bench 基线。
 */

import type { GraphLodTier, LabelPolicy } from './types.ts'

/** M / L 档的 top-degree 标签预算。 */
export const labelBudgetByTier = 48
/** S 档接近上限时的默认标签预算；完整标签仍可通过放大或显式开关查看。 */
export const denseSmallLabelBudget = 32
/** 这个规模以内默认展示全部可放置标签。 */
export const fullLabelNodeThreshold = 120
/** 每个默认标签预留的近似屏幕面积，避免窄屏把预算硬塞进小画布。 */
export const labelViewportAreaPerItem = 9_000
export const minimumViewportLabelBudget = 8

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

function labelPolicyFor(
  tier: GraphLodTier,
  scale: number,
  nodeCount: number,
): LabelPolicy {
  if (tier === 'XL') return 'none'
  if (scale < labelHideScaleThreshold) return 'none'
  if (scale >= labelFullScaleThreshold) return tier === 'S' ? 'all' : 'budget'
  if (tier === 'S') {
    return nodeCount <= fullLabelNodeThreshold ? 'all' : 'budget'
  }
  return 'emphasis'
}

export type LodPlanInput = {
  nodeCount: number
  scale: number
  /** 显式指定档位，用于「用户坚持要看 XL 图形视图」这类场景。 */
  tier?: GraphLodTier
}

/**
 * 节点数预算只回答“最多需要多少标签”，画布面积预算再回答“当前放得下多少”。
 * 强调标签仍由 sceneLabels 排在最前，因此缩小预算不会藏掉选中、搜索或悬停对象。
 */
export function fitLabelBudgetToViewport(
  plan: LodPlan,
  width: number,
  height: number,
): LodPlan {
  if (plan.labelPolicy !== 'budget' || !Number.isFinite(plan.labelBudget)) return plan
  const areaBudget = Math.max(
    minimumViewportLabelBudget,
    Math.floor(Math.max(0, width) * Math.max(0, height) / labelViewportAreaPerItem),
  )
  return { ...plan, labelBudget: Math.min(plan.labelBudget, areaBudget) }
}

/**
 * S 档不裁剪节点和关系。
 *
 * 标签需要根据画布密度自适应，否则接近 300 个节点时虽能画完，却会被文字遮住；
 * 节点和关系仍保持全量，不使用聚合点。
 */
export function resolveLodPlan(input: LodPlanInput): LodPlan {
  const tier = input.tier ?? resolveLodTier(input.nodeCount)
  const scale = Number.isFinite(input.scale) ? input.scale : 1
  const degradable = tier !== 'S'
  const dense = degradable && scale < aggregateScaleThreshold

  return {
    tier,
    labelPolicy: labelPolicyFor(tier, scale, input.nodeCount),
    labelBudget: tier === 'S'
      ? input.nodeCount <= fullLabelNodeThreshold
        ? Number.POSITIVE_INFINITY
        : denseSmallLabelBudget
      : tier === 'XL' ? 0 : labelBudgetByTier,
    hideUnemphasizedEdges: dense || tier === 'XL',
    aggregateNodes: dense,
    simulation: simulationFor(tier),
  }
}
