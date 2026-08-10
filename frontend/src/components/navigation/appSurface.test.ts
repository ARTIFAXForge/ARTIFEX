import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { describe, it } from 'node:test'

import { getAppSurface } from './appSurface.ts'

const resourceWorkspaceStyles = readFileSync(
  new URL('../../styles/resource-workspace.css', import.meta.url),
  'utf8',
)

describe('application surface routing', () => {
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
