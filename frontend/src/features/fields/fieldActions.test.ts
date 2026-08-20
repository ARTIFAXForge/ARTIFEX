import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { canEditOccupationField } from './fieldActions.ts'

describe('occupation field action guards', () => {
  it('allows editing every active compatibility state', () => {
    assert.equal(canEditOccupationField('draft'), true)
    assert.equal(canEditOccupationField('rejected'), true)
    assert.equal(canEditOccupationField('needs_review'), true)
    assert.equal(canEditOccupationField('approved'), true)
    assert.equal(canEditOccupationField('published'), true)
    assert.equal(canEditOccupationField('archived'), false)
  })
})
