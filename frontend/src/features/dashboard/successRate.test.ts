import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { getSuccessRateBand } from './successRate.ts'

describe('getSuccessRateBand', () => {
  it('returns empty when the success rate is unavailable', () => {
    assert.equal(getSuccessRateBand(null), 'empty')
    assert.equal(getSuccessRateBand(undefined), 'empty')
  })

  it('uses the documented quality boundaries', () => {
    assert.equal(getSuccessRateBand(0), 'low')
    assert.equal(getSuccessRateBand(59.99), 'low')
    assert.equal(getSuccessRateBand(60), 'medium')
    assert.equal(getSuccessRateBand(79.99), 'medium')
    assert.equal(getSuccessRateBand(80), 'good')
    assert.equal(getSuccessRateBand(89.99), 'good')
    assert.equal(getSuccessRateBand(90), 'excellent')
    assert.equal(getSuccessRateBand(100), 'excellent')
  })

  it('clamps out-of-range values before classifying them', () => {
    assert.equal(getSuccessRateBand(-20), 'low')
    assert.equal(getSuccessRateBand(120), 'excellent')
  })
})
