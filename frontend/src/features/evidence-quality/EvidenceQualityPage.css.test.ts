import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { describe, it } from 'node:test'

describe('EvidenceQualityPage touch and responsive contract', () => {
  it('keeps primary interactions at least 44px and collapses to one column', async () => {
    const css = await readFile(
      new URL('./EvidenceQualityPage.css', import.meta.url),
      'utf8',
    )

    assert.match(css, /\.evidence-quality-table__detail-row summary[\s\S]*?min-height:\s*44px/)
    assert.match(css, /@media \(max-width:\s*760px\)[\s\S]*?\.resource-page\.evidence-quality-page \.rw-button[\s\S]*?min-height:\s*44px/)
    assert.match(css, /\.evidence-quality-claim-evidence[\s\S]*?grid-template-columns:\s*1fr/)
    // 警告文字色必须引用共享状态令牌，不得写死 hex。此前这里钉的是 #79451f，
    // 与其他页面的警告色不同族；现在统一为 --state-warning，在 --state-warning-soft
    // 上实测 4.86:1，既满足对比度又不会再各页漂移。
    assert.match(css, /--evidence-warning-ink:\s*var\(--state-warning\)/)
    assert.doesNotMatch(css, /--evidence-warning-ink:\s*#/)
    assert.match(css, /\.evidence-quality-section-heading > span:not\(\.evidence-quality-status\)/)
  })
})
