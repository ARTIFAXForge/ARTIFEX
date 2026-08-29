import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  aggregateScaleThreshold,
  labelBudgetByTier,
  labelFullScaleThreshold,
  labelHideScaleThreshold,
  resolveLodPlan,
  resolveLodTier,
} from './lod.ts'

test('规模分档边界与 PERFORMANCE_BUDGET.md 的机器可读副本一致', () => {
  assert.equal(resolveLodTier(0), 'S')
  assert.equal(resolveLodTier(299), 'S')
  assert.equal(resolveLodTier(300), 'M')
  assert.equal(resolveLodTier(1499), 'M')
  assert.equal(resolveLodTier(1500), 'L')
  assert.equal(resolveLodTier(5000), 'L')
  assert.equal(resolveLodTier(5001), 'XL')
})

test('标签策略随倍率分三段切换', () => {
  const at = (scale: number) => resolveLodPlan({ nodeCount: 800, scale }).labelPolicy

  assert.equal(at(labelHideScaleThreshold - 0.01), 'none')
  assert.equal(at(labelHideScaleThreshold), 'emphasis')
  assert.equal(at(labelFullScaleThreshold - 0.01), 'emphasis')
  assert.equal(at(labelFullScaleThreshold), 'budget')
  assert.equal(at(4), 'budget')
})

test('低倍率下隐藏非强调边并合并聚合点', () => {
  const dense = resolveLodPlan({
    nodeCount: 2000,
    scale: aggregateScaleThreshold - 0.01,
  })
  assert.equal(dense.aggregateNodes, true)
  assert.equal(dense.hideUnemphasizedEdges, true)
  assert.equal(dense.tier, 'L')

  const normal = resolveLodPlan({ nodeCount: 2000, scale: aggregateScaleThreshold })
  assert.equal(normal.aggregateNodes, false)
  assert.equal(normal.hideUnemphasizedEdges, false)
})

test('S 档在任何倍率下都不降级', () => {
  const plan = resolveLodPlan({ nodeCount: 120, scale: 0.1 })
  assert.equal(plan.tier, 'S')
  assert.equal(plan.aggregateNodes, false)
  assert.equal(plan.hideUnemphasizedEdges, false)
  assert.equal(plan.simulation, 'always-on')
  assert.equal(plan.labelBudget, Number.POSITIVE_INFINITY)
  // 但 0.1 倍率下字号不可读，标签仍然全隐藏。
  assert.equal(plan.labelPolicy, 'none')
  assert.equal(resolveLodPlan({ nodeCount: 120, scale: 1 }).labelPolicy, 'all')
})

test('M 与 L 档的标签预算是 48，XL 档不画标签也不跑力导向', () => {
  assert.equal(resolveLodPlan({ nodeCount: 800, scale: 2 }).labelBudget, labelBudgetByTier)
  assert.equal(resolveLodPlan({ nodeCount: 3000, scale: 2 }).labelBudget, labelBudgetByTier)
  assert.equal(resolveLodPlan({ nodeCount: 800, scale: 2 }).simulation, 'freeze')

  const extraLarge = resolveLodPlan({ nodeCount: 9000, scale: 3 })
  assert.equal(extraLarge.tier, 'XL')
  assert.equal(extraLarge.labelPolicy, 'none')
  assert.equal(extraLarge.labelBudget, 0)
  assert.equal(extraLarge.simulation, 'off')
  assert.equal(extraLarge.hideUnemphasizedEdges, true)
})

test('显式指定档位可以覆盖按节点数的自动分档', () => {
  const forced = resolveLodPlan({ nodeCount: 9000, scale: 2, tier: 'L' })
  assert.equal(forced.tier, 'L')
  assert.equal(forced.labelPolicy, 'budget')
  assert.equal(forced.hideUnemphasizedEdges, false)
})
