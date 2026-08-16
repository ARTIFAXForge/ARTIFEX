import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { describe, it } from 'node:test'

const pageSource = readFileSync(
  new URL('./GraphsPage.tsx', import.meta.url),
  'utf8',
)
const canvasSource = readFileSync(
  new URL('./GraphCanvas.tsx', import.meta.url),
  'utf8',
)
const pageStyles = readFileSync(
  new URL('./GraphsPage.css', import.meta.url),
  'utf8',
)
const canvasStyles = readFileSync(
  new URL('./GraphCanvas.css', import.meta.url),
  'utf8',
)

describe('graph presentation safeguards', () => {
  it('removes blue from graph role colors', () => {
    assert.match(canvasStyles, /graph-canvas__swatch--job\s*\{\s*background:\s*var\(--n-600\)/)
    assert.match(canvasStyles, /graph-canvas__edge\.is-spoke\s*\{[^}]*stroke:\s*var\(--n-500\)/)
    assert.match(canvasStyles, /graph-canvas__node--job circle\s*\{\s*fill:\s*var\(--n-600\)/)
    assert.match(canvasStyles, /graph-canvas__node\.is-pivot circle\s*\{[^}]*fill:\s*var\(--n-900\)/)
    assert.doesNotMatch(`${pageStyles}\n${canvasStyles}`, /#(?:6f9ce0|1f4a89)\b/i)
  })

  it('keeps the graph inside one centered immersive dialog', () => {
    const visualizerRule = [
      ...pageStyles.matchAll(/\.graphs-visualizer-dialog\s*\{([^}]*)\}/g),
    ].find((match) => /inline-size\s*:/.test(match[1]))

    assert.ok(visualizerRule)
    assert.match(visualizerRule[1], /inline-size\s*:\s*min\(94vw,\s*1680px\)/)
    assert.match(visualizerRule[1], /block-size\s*:\s*min\(90dvh,\s*980px\)/)
    assert.match(pageStyles, /inline-size\s*:\s*100vw/)
    assert.match(pageStyles, /block-size\s*:\s*100dvh/)
    assert.match(pageStyles, /border-radius\s*:\s*0/)
    assert.match(pageSource, /className="graphs-visualizer-dialog"/)
    assert.doesNotMatch(canvasSource, /<dialog/)
  })

  it('uses compact filter overlays and an in-canvas node inspector', () => {
    const panelRule = canvasStyles.match(
      /\.graph-canvas__filter-panel\s*\{([^}]*)\}/,
    )
    const inspectorRule = canvasStyles.match(
      /\.graph-canvas__inspector\s*\{([^}]*)\}/,
    )
    const visualizerCanvasRule = pageStyles.match(
      /\.graphs-visualizer__canvas\s*\{([^}]*)\}/,
    )

    assert.ok(panelRule)
    assert.ok(inspectorRule)
    assert.ok(visualizerCanvasRule)
    assert.match(panelRule[1], /position\s*:\s*absolute/)
    assert.match(inspectorRule[1], /position\s*:\s*absolute/)
    assert.match(visualizerCanvasRule[1], /min-block-size\s*:\s*0/)
    assert.match(visualizerCanvasRule[1], /overflow\s*:\s*hidden/)
  })
})
