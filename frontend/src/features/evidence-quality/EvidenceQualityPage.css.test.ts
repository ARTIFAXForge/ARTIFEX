import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { describe, it } from 'node:test'

describe('EvidenceQualityPage touch and responsive contract', () => {
  it('keeps score interactions accessible and responsive', async () => {
    const css = await readFile(
      new URL('./EvidenceQualityPage.css', import.meta.url),
      'utf8',
    )

    assert.match(css, /\.jd-score-panel__dimension-toggle[\s\S]*?cursor:\s*pointer/)
    assert.match(css, /@media \(max-width:\s*760px\)[\s\S]*?\.resource-page\.evidence-quality-page \.rw-button[\s\S]*?min-height:\s*44px/)
    assert.match(css, /@media \(max-width:\s*1080px\)[\s\S]*?\.jd-score-panel[\s\S]*?grid-template-columns:\s*1fr/)
    assert.match(css, /\.evidence-quality-section-heading > span:not\(\.evidence-quality-status\)/)
    assert.doesNotMatch(css, /\.evidence-quality-(comparison-intro|workspace|overview|scope|boundary|dimensions?|table|findings?)/)
  })
})
