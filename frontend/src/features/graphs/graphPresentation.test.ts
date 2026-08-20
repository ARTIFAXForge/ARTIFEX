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
  it('uses one solid color per node role and a neutral muted state', () => {
    for (const kind of ['job', 'field', 'skill', 'evidence', 'source', 'unknown']) {
      assert.match(canvasStyles, new RegExp(`--graph-${kind}:\\s*#[0-9a-f]{6}`, 'i'))
      assert.match(canvasStyles, new RegExp(`graph-canvas__swatch--${kind}\\s*\\{\\s*background:\\s*var\\(--graph-${kind}\\)`))
      assert.match(canvasStyles, new RegExp(`graph-canvas__node--${kind} circle\\s*\\{\\s*fill:\\s*var\\(--graph-${kind}\\)`))
    }
    assert.match(canvasStyles, /graph-canvas__node\.is-muted circle\s*\{[^}]*fill:\s*var\(--graph-muted\)[^}]*opacity:\s*1/)
    assert.match(canvasStyles, /graph-canvas__edge\.is-spoke\s*\{[^}]*stroke:\s*var\(--n-500\)/)
    assert.match(canvasStyles, /graph-canvas__node\.is-pivot circle\s*\{[^}]*fill:\s*var\(--n-900\)/)
  })

  it('keeps the graph inside an inline, resizable three-pane workspace', () => {
    const workspaceRule = pageStyles.match(
      /\.graphs-immersive-workspace\s*\{([^}]*)\}/,
    )

    assert.ok(workspaceRule)
    assert.match(workspaceRule[1], /display\s*:\s*grid/)
    assert.match(workspaceRule[1], /grid-template-columns\s*:\s*minmax\(/)
    assert.match(workspaceRule[1], /min-block-size\s*:\s*560px/)
    assert.match(pageStyles, /\.graphs-immersive-workspace\.is-inspector-hidden/)
    assert.match(pageSource, /graphs-immersive-workspace/)
    assert.match(pageSource, /role="separator"/)
    assert.match(pageSource, /Ctrl\+Alt\+B/)
    assert.doesNotMatch(pageSource, /graphs-visualizer-dialog/)
    assert.doesNotMatch(canvasSource, /<dialog/)
  })

  it('uses compact filter overlays and an in-canvas node inspector', () => {
    const panelRule = canvasStyles.match(
      /\.graph-canvas__filter-panel\s*\{([^}]*)\}/,
    )
    const inspectorRule = canvasStyles.match(
      /\.graph-canvas__inspector\s*\{([^}]*)\}/,
    )
    const immersiveCanvasRule = pageStyles.match(
      /\.graphs-immersive-canvas__body\s*\{([^}]*)\}/,
    )

    assert.ok(panelRule)
    assert.ok(inspectorRule)
    assert.ok(immersiveCanvasRule)
    assert.match(panelRule[1], /position\s*:\s*absolute/)
    assert.match(inspectorRule[1], /position\s*:\s*absolute/)
    assert.match(immersiveCanvasRule[1], /min-block-size\s*:\s*0/)
    assert.match(immersiveCanvasRule[1], /overflow\s*:\s*hidden/)
  })
})
