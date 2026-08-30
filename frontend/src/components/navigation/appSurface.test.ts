import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { describe, it } from 'node:test'

import { getAppSurface } from './appSurface.ts'

const resourceWorkspaceStyles = readFileSync(
  new URL('../../styles/resource-workspace.css', import.meta.url),
  'utf8',
)
const tokenStyles = readFileSync(
  new URL('../../styles/tokens.css', import.meta.url),
  'utf8',
)
const loginStyles = readFileSync(
  new URL('../../features/auth/LoginPage.css', import.meta.url),
  'utf8',
)
const appSurfaceSource = readFileSync(
  new URL('./appSurface.ts', import.meta.url),
  'utf8',
)
const featurePaletteStyles = [
  ['candidate-workflow', readFileSync(new URL('../../features/candidate-workflow/CandidateWorkflowPage.css', import.meta.url), 'utf8')],
  ['graphs', readFileSync(new URL('../../features/graphs/GraphsPage.css', import.meta.url), 'utf8')],
] as const

describe('application surface routing', () => {
  it('keeps the one-off Agent API test console development-only', () => {
    assert.equal(getAppSurface('/agent-test'), 'login')
    assert.equal(getAppSurface('/agent-test/extra'), 'login')
    assert.match(appSurfaceSource, /import\.meta[\s\S]*?env[\s\S]*?DEV/)
  })

  it('keeps workspace paths inside the operational console', () => {
    assert.equal(getAppSurface('/app'), 'workbench')
    assert.equal(getAppSurface('/app/imports'), 'workbench')
  })

  it('keeps the public marketing and technical surfaces explicit', () => {
    assert.equal(getAppSurface('/'), 'marketing')
    assert.equal(getAppSurface('/technology'), 'technical')
    assert.equal(getAppSurface('/technology/extra'), 'login')
  })

  it('keeps authentication paths on the login surface', () => {
    assert.equal(getAppSurface('/login'), 'login')
    assert.equal(getAppSurface('/login/callback'), 'login')
    assert.equal(getAppSurface('/unknown'), 'login')
  })

  it('keeps one-time invitation acceptance on its own public surface', () => {
    assert.equal(getAppSurface('/accept-invitation'), 'invitation')
    assert.equal(getAppSurface('/accept-invitation/extra'), 'login')
  })

  it('gives the multi-use invite link its own public surface', () => {
    assert.equal(getAppSurface('/join'), 'join')
    assert.equal(getAppSurface('/join/extra'), 'login')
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
  it('keeps workbench accents neutral without recoloring the login surface', () => {
    const paletteRule = [
      ...resourceWorkspaceStyles.matchAll(/\.app-shell--workbench\s*\{([^}]*)\}/g),
    ].find((match) => /--accent-rgb\s*:/.test(match[1]))

    assert.ok(paletteRule)
    assert.match(paletteRule[1], /--accent:\s*var\(--n-700\)/)
    assert.match(paletteRule[1], /--accent-hover:\s*var\(--n-800\)/)
    assert.match(paletteRule[1], /--accent-active:\s*var\(--n-900\)/)
    assert.match(paletteRule[1], /--accent-soft:\s*var\(--selected-face\)/)
    assert.match(paletteRule[1], /--accent-line:\s*var\(--selected-line\)/)
    assert.match(paletteRule[1], /--accent-rgb:\s*var\(--workbench-accent-rgb\)/)
    assert.match(paletteRule[1], /--artifex-brand:\s*var\(--n-700\)/)
    assert.match(paletteRule[1], /--artifex-brand-hover:\s*var\(--n-800\)/)
    assert.match(paletteRule[1], /--artifex-brand-active:\s*var\(--n-900\)/)
    assert.match(paletteRule[1], /--artifex-brand-light:\s*var\(--selected-face\)/)
    assert.match(paletteRule[1], /--artifex-info:\s*var\(--n-700\)/)
    assert.match(paletteRule[1], /--state-info:\s*var\(--n-700\)/)
    assert.match(paletteRule[1], /--state-info-soft:\s*var\(--selected-face\)/)
    assert.match(paletteRule[1], /--state-info-line:\s*var\(--selected-line\)/)
    assert.match(paletteRule[1], /--artifex-selection-text:\s*var\(--n-700\)/)
    assert.match(paletteRule[1], /--artifex-selection-hover:\s*var\(--n-800\)/)
    assert.match(paletteRule[1], /--artifex-selection-bg:\s*var\(--selected-face\)/)
    assert.match(paletteRule[1], /--artifex-selection-border:\s*var\(--selected-line\)/)
    assert.match(paletteRule[1], /--motion-blue:\s*var\(--n-700\)/)
    assert.match(paletteRule[1], /--motion-violet:\s*var\(--n-800\)/)
    assert.match(paletteRule[1], /--motion-info-soft:\s*var\(--selected-face\)/)
    assert.match(paletteRule[1], /--rw-accent:\s*var\(--artifex-brand\)/)
    assert.match(paletteRule[1], /--rw-accent-hover:\s*var\(--artifex-brand-hover\)/)
    assert.match(paletteRule[1], /--rw-accent-strong:\s*var\(--n-800\)/)
    assert.match(paletteRule[1], /--rw-accent-soft:\s*var\(--artifex-brand-light\)/)
    assert.match(paletteRule[1], /--rw-info:\s*var\(--n-700\)/)
    assert.match(paletteRule[1], /--rw-info-soft:\s*var\(--selected-face\)/)
    assert.match(paletteRule[1], /--focus-ring:\s*2px solid var\(--n-700\)/)
    assert.match(
      paletteRule[1],
      /--focus-glow:\s*0 0 0 3px rgb\(var\(--workbench-accent-rgb\) \/ 0\.18\)/,
    )
    assert.match(paletteRule[1], /--motion-focus:\s*var\(--focus-glow\)/)
    assert.match(
      paletteRule[1],
      /-webkit-tap-highlight-color:\s*rgb\(var\(--workbench-accent-rgb\) \/ 0\.16\)/,
    )
    assert.doesNotMatch(paletteRule[1], /#[\da-f]{3,8}\b/i)

    assert.deepEqual(
      [...tokenStyles.matchAll(/--workbench-accent-rgb:\s*([\d ]+);/g)]
        .map((match) => match[1].trim()),
      ['64 64 64', '201 201 201', '201 201 201'],
    )
    assert.match(tokenStyles, /--accent:\s*#2f6fd0/)
    assert.match(loginStyles, /--login-accent:\s*var\(--accent\)/)
    assert.match(
      resourceWorkspaceStyles,
      /\.app-shell--workbench :is\([\s\S]*?progress[\s\S]*?\)\s*\{\s*accent-color:\s*var\(--n-700\)/,
    )
    assert.match(
      resourceWorkspaceStyles,
      /\.app-shell--workbench ::selection\s*\{[^}]*background:\s*var\(--n-700\)/,
    )

    const localPaletteDeclaration = /--(?:accent(?:-(?:hover|active|soft|line|rgb))?|artifex-brand(?:-(?:hover|active|light))?|artifex-info|state-info(?:-(?:soft|line))?|artifex-selection-(?:text|hover|bg|border)|rw-accent(?:-(?:hover|strong|soft))?|rw-info(?:-soft)?|focus-(?:ring|glow)|motion-(?:blue|violet|info-soft|focus))\s*:/
    for (const [feature, styles] of featurePaletteStyles) {
      assert.doesNotMatch(
        styles,
        localPaletteDeclaration,
        `${feature} must inherit the shared workbench palette`,
      )
    }
  })

  it('keeps graph controls above a full-row canvas', () => {
    const studioRule = resourceWorkspaceStyles.match(
      /\.rw-graph-studio\s*\{([^}]*)\}/,
    )
    const controlsRule = resourceWorkspaceStyles.match(
      /\.rw-graph-studio__controls\s*\{([^}]*)\}/,
    )

    assert.ok(studioRule)
    assert.ok(controlsRule)
    assert.match(
      studioRule[1],
      /grid-template-columns\s*:\s*minmax\(0,\s*1fr\)/,
    )
    assert.doesNotMatch(controlsRule[1], /position\s*:\s*sticky/)
    assert.match(controlsRule[1], /grid-template-columns\s*:\s*repeat\(auto-fit,/)
  })

  it('keeps responsive run metrics on the canonical rendered class', () => {
    const metricRules = [
      ...resourceWorkspaceStyles.matchAll(/\.rw-run-metrics\s*\{([^}]*)\}/g),
    ]

    assert.equal(metricRules.length, 3)
    assert.match(metricRules[1][1], /grid-column\s*:\s*1\s*\/\s*-1/)
    assert.match(metricRules[2][1], /grid-column\s*:\s*auto/)
    assert.doesNotMatch(resourceWorkspaceStyles, /\.rw-run-card__metrics\s*\{/)
  })

  it('draws focus rings from tokens rather than color-mix', () => {
    const interactiveFocusRule = resourceWorkspaceStyles.match(
      /\.resource-page :is\(button, input, select, textarea, summary, a\):focus-visible,\s*\.rw-drawer :is\(button, input, select, textarea, summary, a\):focus-visible\s*\{([^}]*)\}/,
    )
    const fieldFocusRule = resourceWorkspaceStyles.match(
      /\.resource-page :is\(input, select, textarea\):focus,\s*\.rw-drawer :is\(input, select, textarea\):focus\s*\{([^}]*)\}/,
    )

    assert.ok(interactiveFocusRule)
    assert.ok(fieldFocusRule)
    // 焦点必须可见，且不能依赖 color-mix 支持——令牌只用 rgb() 通道语法。
    assert.match(interactiveFocusRule[1], /outline\s*:\s*var\(--focus-ring\)/)
    assert.match(
      interactiveFocusRule[1],
      /outline-offset\s*:\s*var\(--focus-offset\)/,
    )
    assert.match(fieldFocusRule[1], /box-shadow\s*:\s*var\(--focus-glow\)/)
    assert.doesNotMatch(interactiveFocusRule[1], /color-mix/)
    assert.doesNotMatch(fieldFocusRule[1], /color-mix/)
  })
})
