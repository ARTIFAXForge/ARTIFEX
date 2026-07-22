import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  canArchiveOccupationField,
  canEditOccupationField,
  canPublishOccupationField,
  getOccupationFieldActionLabel,
  getOccupationFieldActionTargetStatus,
} from './fieldActions.ts'

describe('occupation field action guards', () => {
  it('matches the backend lifecycle transitions', () => {
    assert.equal(canPublishOccupationField('draft'), true)
    assert.equal(canArchiveOccupationField('draft'), false)
    assert.equal(canPublishOccupationField('published'), false)
    assert.equal(canArchiveOccupationField('published'), true)
    assert.equal(canPublishOccupationField('archived'), false)
    assert.equal(canArchiveOccupationField('archived'), false)
  })

  it('only allows editing draft and published fields', () => {
    assert.equal(canEditOccupationField('draft'), true)
    assert.equal(canEditOccupationField('published'), true)
    assert.equal(canEditOccupationField('archived'), false)
    assert.equal(canEditOccupationField('needs_review'), false)
  })

  it('provides stable action labels and target states', () => {
    assert.equal(getOccupationFieldActionLabel('publish'), '发布领域')
    assert.equal(getOccupationFieldActionLabel('archive'), '归档领域')
    assert.equal(
      getOccupationFieldActionTargetStatus('publish'),
      'published',
    )
    assert.equal(
      getOccupationFieldActionTargetStatus('archive'),
      'archived',
    )
  })
})
