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
    assert.match(css, /--evidence-warning-ink:\s*#79451f/)
    assert.match(css, /\.evidence-quality-section-heading > span:not\(\.evidence-quality-status\)/)
  })
})
