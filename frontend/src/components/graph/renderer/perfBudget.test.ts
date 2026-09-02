/**
 * PERFORMANCE_BUDGET.md 的机器可读副本必须和代码、和它自己的散文表格一致。
 *
 * 那份文档自称「bench 脚本读这一段」，但仓库里从来没有对应的前端脚本，于是这份
 * 「契约」实际上没有任何东西在执行：改了 `resolveLodTier` 的边界、或者改了表格
 * 却忘了同步 JSON，都不会有人发现。这条测试把它接回门禁。
 *
 * 能静态断言的只有分档规则本身；帧率、首帧和堆内存需要真实浏览器，那部分仍然
 * 只能靠部署态记录，不在这里假装验过。
 */
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, it } from 'node:test'
import {
  denseSmallLabelBudget,
  labelBudgetByTier,
  resolveLodPlan,
  resolveLodTier,
} from './lod.ts'

const budgetPath = join(
  import.meta.dirname,
  '..',
  '..',
  '..',
  '..',
  'PERFORMANCE_BUDGET.md',
)

type BudgetTier = {
  id: 'S' | 'M' | 'L' | 'XL'
  maxNodes: number | null
  simulation: string
  labels?: string
  minFpsP95?: number
  labelBudget?: number
  progressiveDisclosure?: boolean
  requiresBanner?: boolean
  requiresTableEntry?: boolean
  defaultView?: string
  requiresExplicitOptIn?: boolean
  requiresSlowWarning?: boolean
}

type BudgetDocument = {
  tiers: BudgetTier[]
  budgets: {
    routeChunkGzipBytes: number
    hitTestMs: number
    getComputedStyleCallsPerFrame: number
  }
}

function readBudget(): { markdown: string; parsed: BudgetDocument } {
  // 仓库里这些 .md 是 CRLF，正则必须容忍 \r，否则整条门禁会在解析阶段就假红。
  const markdown = readFileSync(budgetPath, 'utf8')
  const block = /```json\r?\n([\s\S]*?)\r?\n```/.exec(markdown)
  assert.ok(block?.[1], 'PERFORMANCE_BUDGET.md 里找不到机器可读的 json 代码块')
  return { markdown, parsed: JSON.parse(block[1]) as BudgetDocument }
}

describe('PERFORMANCE_BUDGET.md 与图谱 LOD 实现', () => {
  const { markdown, parsed } = readBudget()
  const tierById = new Map(parsed.tiers.map((tier) => [tier.id, tier]))

  it('四个档位齐全且按节点数递增', () => {
    assert.deepEqual(parsed.tiers.map((tier) => tier.id), ['S', 'M', 'L', 'XL'])
    assert.equal(parsed.tiers.at(-1)?.maxNodes, null, 'XL 档不应有上界')
  })

  it('resolveLodTier 的边界和契约表逐点一致', () => {
    // 文档写死了闭区间下界：299→S、300→M、1499→M、1500→L、5000→L、5001→XL。
    for (const tier of parsed.tiers) {
      if (tier.maxNodes === null) continue
      assert.equal(
        resolveLodTier(tier.maxNodes),
        tier.id,
        `${tier.maxNodes} 个节点应落在 ${tier.id} 档`,
      )
      assert.notEqual(
        resolveLodTier(tier.maxNodes + 1),
        tier.id,
        `${tier.maxNodes + 1} 个节点不应再留在 ${tier.id} 档`,
      )
    }
  })

  it('每一档的力导向策略与契约一致', () => {
    for (const tier of parsed.tiers) {
      const nodeCount = tier.maxNodes ?? 9_000
      const plan = resolveLodPlan({ nodeCount, scale: 1 })
      assert.equal(
        plan.simulation,
        tier.simulation,
        `${tier.id} 档的力导向应为 ${tier.simulation}`,
      )
    }
  })

  it('标签预算与契约一致：小图不限量，密集 S 档 32 个，M/L 档 48 个', () => {
    assert.equal(
      resolveLodPlan({ nodeCount: 100, scale: 2 }).labelBudget,
      Number.POSITIVE_INFINITY,
      '120 个以内的小图应显示全部标签',
    )
    assert.equal(tierById.get('S')?.labelBudget, denseSmallLabelBudget)
    assert.equal(
      resolveLodPlan({ nodeCount: 299, scale: 1 }).labelBudget,
      denseSmallLabelBudget,
    )
    for (const id of ['M', 'L'] as const) {
      assert.equal(tierById.get(id)?.labelBudget, labelBudgetByTier)
      assert.equal(
        resolveLodPlan({ nodeCount: tierById.get(id)!.maxNodes!, scale: 2 }).labelBudget,
        labelBudgetByTier,
      )
    }
  })

  it('散文表格没有和机器可读副本脱节', () => {
    // 文档自己写着「bench 脚本读这一段，勿与上文表格脱节」——那就真的对一遍。
    for (const tier of parsed.tiers) {
      if (tier.minFpsP95 === undefined) continue
      assert.ok(
        markdown.includes(`≥ ${tier.minFpsP95} fps`),
        `表格里找不到 ${tier.id} 档的 ≥ ${tier.minFpsP95} fps`,
      )
    }
    assert.ok(
      markdown.includes('≤ 120 KB（gzip）'),
      '表格里的路由体积预算和 routeChunkGzipBytes 对不上',
    )
    assert.equal(parsed.budgets.routeChunkGzipBytes, 120 * 1024)
    assert.equal(
      parsed.budgets.getComputedStyleCallsPerFrame,
      0,
      '这一条是零容忍项，不允许被悄悄放宽',
    )
  })
})
