import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { describe, it } from 'node:test'

describe('Agent test event rail layout contract', () => {
  it('keeps the event rail in the viewport on wide layouts and restores document flow on narrow layouts', async () => {
    const css = await readFile(
      new URL('./AgentTestPage.css', import.meta.url),
      'utf8',
    )

    assert.match(
      css,
      /\.agent-test-page__side-column\s*\{[\s\S]*?position:\s*sticky[\s\S]*?top:\s*18px[\s\S]*?max-height:\s*calc\(100vh - 36px\)[\s\S]*?overflow-y:\s*auto/,
    )
    assert.match(
      css,
      /@media \(max-width:\s*1100px\)[\s\S]*?\.agent-test-page__side-column\s*\{[\s\S]*?position:\s*static[\s\S]*?max-height:\s*none[\s\S]*?overflow:\s*visible/,
    )
  })
})
