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
const tokenStyles = readFileSync(
  new URL('../../styles/tokens.css', import.meta.url),
  'utf8',
)

describe('graph presentation safeguards', () => {
  it('uses one solid color per node role and a neutral muted state', () => {
    for (const kind of ['job', 'field', 'skill', 'evidence', 'source', 'unknown']) {
      assert.match(tokenStyles, new RegExp(`--graph-${kind}:\\s*#[0-9a-f]{6}`, 'i'))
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

  it('uses compact filter overlays and a docked node inspector', () => {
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
    assert.match(inspectorRule[1], /display\s*:\s*flex/)
    assert.match(inspectorRule[1], /overflow-y\s*:\s*auto/)
    assert.match(canvasStyles, /graph-canvas__stage\.has-inspector\s*\{[^}]*grid-template-columns/)
    assert.match(canvasStyles, /graph-canvas__plot\s*\{[^}]*overflow\s*:\s*hidden/)
    assert.match(immersiveCanvasRule[1], /min-block-size\s*:\s*0/)
    assert.match(immersiveCanvasRule[1], /overflow\s*:\s*hidden/)
  })

  it('keeps the immersive exit discoverable and the overview composition inset', () => {
    const compositionRule = pageStyles.match(
      /\.graphs-snapshot-composition\s*\{([^}]*)\}/,
    )
    const closeRule = pageStyles.match(
      /\.graphs-split__canvas-actions \.graphs-immersive-canvas__close\s*\{([^}]*)\}/,
    )

    assert.ok(compositionRule)
    assert.ok(closeRule)
    assert.match(compositionRule[1], /padding-inline\s*:\s*var\(--space-3\)/)
    assert.match(closeRule[1], /border\s*:\s*1px solid var\(--btn-line\)/)
    assert.match(closeRule[1], /background\s*:\s*var\(--btn-face\)/)
    assert.match(pageSource, /aria-label="图谱查看路径"/)
    assert.match(pageSource, /immersiveHint="按 Esc 关闭图谱。"/)
  })

  it('keeps forced-colors edge emphasis effective with inline stroke opacity', () => {
    assert.match(canvasStyles, /stroke-opacity:\s*0\.65\s*!important/)
    assert.match(canvasStyles, /stroke-opacity:\s*1\s*!important/)
  })
})
