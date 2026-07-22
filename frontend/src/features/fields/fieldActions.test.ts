import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { canEditOccupationField } from './fieldActions.ts'

describe('occupation field action guards', () => {
  it('only allows editing draft and rejected fields', () => {
    assert.equal(canEditOccupationField('draft'), true)
    assert.equal(canEditOccupationField('rejected'), true)
    assert.equal(canEditOccupationField('needs_review'), false)
    assert.equal(canEditOccupationField('approved'), false)
    assert.equal(canEditOccupationField('published'), false)
    assert.equal(canEditOccupationField('archived'), false)
  })
})
