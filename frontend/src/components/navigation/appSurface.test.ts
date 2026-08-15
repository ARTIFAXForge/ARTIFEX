import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { describe, it } from 'node:test'

import { getAppSurface } from './appSurface.ts'

const resourceWorkspaceStyles = readFileSync(
  new URL('../../styles/resource-workspace.css', import.meta.url),
  'utf8',
)

describe('application surface routing', () => {
  it('keeps the one-off Agent API test console outside the workbench shell', () => {
    assert.equal(getAppSurface('/agent-test'), 'agent-test')
    assert.equal(getAppSurface('/agent-test/extra'), 'login')
  })

  it('keeps workspace paths inside the operational console', () => {
    assert.equal(getAppSurface('/app'), 'workbench')
    assert.equal(getAppSurface('/app/imports'), 'workbench')
  })

  it('routes authentication and public paths to the same entry surface', () => {
    assert.equal(getAppSurface('/login'), 'login')
    assert.equal(getAppSurface('/login/callback'), 'login')
    assert.equal(getAppSurface('/'), 'login')
    assert.equal(getAppSurface('/unknown'), 'login')
  })

  it('keeps one-time invitation acceptance on its own public surface', () => {
    assert.equal(getAppSurface('/accept-invitation'), 'invitation')
    assert.equal(getAppSurface('/accept-invitation/extra'), 'login')
  })
})

describe('workspace transition feedback', () => {
  it('keeps the live status assistive without a generic visual overlay', () => {
    const statusRules = [
      ...resourceWorkspaceStyles.matchAll(/\.workspace-content-loading\s*\{([^}]*)\}/g),
    ]

    assert.equal(statusRules.length, 1)
    assert.doesNotMatch(statusRules[0][1], /display\s*:\s*none/)
    assert.match(statusRules[0][1], /clip-path\s*:\s*inset\(50%\)/)
    assert.doesNotMatch(
      resourceWorkspaceStyles,
      /\.workspace-content--with-rail\.is-transitioning::after/,
    )
    assert.doesNotMatch(resourceWorkspaceStyles, /@keyframes\s+workspace-content-sheen/)
  })
})

describe('resource workspace presentation safeguards', () => {
  it('keeps responsive run metrics on the canonical rendered class', () => {
    const metricRules = [
      ...resourceWorkspaceStyles.matchAll(/\.rw-run-metrics\s*\{([^}]*)\}/g),
    ]

    assert.equal(metricRules.length, 3)
    assert.match(metricRules[1][1], /grid-column\s*:\s*1\s*\/\s*-1/)
    assert.match(metricRules[2][1], /grid-column\s*:\s*auto/)
    assert.doesNotMatch(resourceWorkspaceStyles, /\.rw-run-card__metrics\s*\{/)
  })

  it('keeps solid focus outlines when color-mix is unsupported', () => {
    const interactiveFocusRule = resourceWorkspaceStyles.match(
      /\.resource-page :is\(button, input, select, textarea, summary, a\):focus-visible,\s*\.rw-drawer :is\(button, input, select, textarea, summary, a\):focus-visible\s*\{([^}]*)\}/,
    )
    const fieldFocusRule = resourceWorkspaceStyles.match(
      /\.resource-page :is\(input, select, textarea\):focus,\s*\.rw-drawer :is\(input, select, textarea\):focus\s*\{([^}]*)\}/,
    )

    assert.ok(interactiveFocusRule)
    assert.ok(fieldFocusRule)
    assert.match(
      interactiveFocusRule[1],
      /outline\s*:\s*2px solid var\(--rw-accent\);\s*outline\s*:\s*2px solid color-mix/,
    )
    assert.match(
      fieldFocusRule[1],
      /outline\s*:\s*3px solid var\(--rw-accent-soft\);\s*outline\s*:\s*3px solid color-mix/,
    )
  })
})
