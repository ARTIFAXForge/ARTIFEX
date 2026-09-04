import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { describe, it } from 'node:test'

describe('EvidenceQualityPage evidence comparison contract', () => {
  it('keeps the evidence comparison readable and responsive', async () => {
    const css = await readFile(
      new URL('./EvidenceQualityPage.css', import.meta.url),
      'utf8',
    )

    assert.match(css, /\.evidence-quality-comparison[\s\S]*?border:\s*1px solid/)
    assert.match(css, /\.evidence-quality-claim-pair[\s\S]*?grid-template-columns:\s*minmax/)
    assert.match(css, /\.evidence-quality-claim-pair__evidence blockquote[\s\S]*?border:\s*1px solid/)
    assert.match(css, /@media \(max-width:\s*760px\)[\s\S]*?\.evidence-quality-claim-pair[\s\S]*?grid-template-columns:\s*1fr/)
    assert.match(css, /\.evidence-quality-section-heading > span:not\(\.evidence-quality-status\)/)
    // 结论、维度与行动建议是评分器的分析结果，必须有出口（F038）；
    // 来源台账与内部编号仍然不外露，那是 07733634 定下的口径。
    assert.match(css, /\.evidence-quality-verdict__dimensions[\s\S]*?grid-template-columns:\s*repeat/)
    assert.match(css, /\.evidence-quality-actions__item[\s\S]*?border-left-width:\s*3px/)
    assert.doesNotMatch(css, /\.evidence-quality-(workspace|overview|scope|boundary|table|ledger|sources?)/)
  })
})
