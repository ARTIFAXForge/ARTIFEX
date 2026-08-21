import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { canEditOccupationField } from './fieldActions.ts'

describe('occupation field action guards', () => {
  it('only allows editing published fields', () => {
    assert.equal(canEditOccupationField('published'), true)
    assert.equal(canEditOccupationField('archived'), false)
  })
})
