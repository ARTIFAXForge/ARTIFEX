import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { getAppSurface } from './appSurface.ts'

describe('application surface routing', () => {
  it('keeps workspace paths inside the operational console', () => {
    assert.equal(getAppSurface('/app'), 'workbench')
    assert.equal(getAppSurface('/app/imports'), 'workbench')
  })

  it('routes the reserved authentication surface independently', () => {
    assert.equal(getAppSurface('/login'), 'login')
    assert.equal(getAppSurface('/login/callback'), 'login')
  })

  it('falls back to the public landing surface', () => {
    assert.equal(getAppSurface('/'), 'landing')
    assert.equal(getAppSurface('/unknown'), 'landing')
  })
})
