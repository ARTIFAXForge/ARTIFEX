import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { getAppSurface } from './appSurface.ts'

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
