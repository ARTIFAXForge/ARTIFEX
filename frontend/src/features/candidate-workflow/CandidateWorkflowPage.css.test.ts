import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { describe, it } from 'node:test'

describe('CandidateWorkflowPage matching layout', () => {
  it('keeps records in a desktop rail and centers the matching canvas', async () => {
    const css = await readFile(
      new URL('./CandidateWorkflowPage.css', import.meta.url),
      'utf8',
    )

    assert.match(
      css,
      /:where\(\.cw-workbench, \.match-workspace\)\s*\{[\s\S]*?--cw-context-rail-width:\s*296px/,
    )
    assert.match(
      css,
      /\.match-workspace__content\s*\{[\s\S]*?grid-template-columns:\s*var\(--cw-context-rail-width\) minmax\(0, 1fr\)/,
    )
    assert.match(
      css,
      /\.match-workspace__main-inner\s*\{[\s\S]*?width:\s*min\(100%, 1060px\)[\s\S]*?margin:\s*0 auto/,
    )
    assert.match(
      css,
      /\.match-report > \.cw-empty\s*\{[\s\S]*?justify-content:\s*center[\s\S]*?margin:\s*0 auto/,
    )
    assert.match(
      css,
      /@media \(max-width:\s*900px\)[\s\S]*?\.match-workspace__content\s*\{[\s\S]*?display:\s*block/,
    )
  })
})
