import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  formatJobPercentage,
  formatJobTimestamp,
  getJobFieldLabel,
  getJobLevelLabel,
} from './jobPresentation.ts'

describe('job presentation', () => {
  it('maps documented backend fields and levels', () => {
    assert.equal(getJobFieldLabel('artificial_intelligence'), '人工智能')
    assert.equal(getJobLevelLabel('senior'), '高级')
  })

  it('keeps unknown contract values visible', () => {
    assert.equal(getJobFieldLabel('quantum_computing'), 'quantum_computing')
    assert.equal(getJobLevelLabel('principal'), 'principal')
  })

  it('formats bounded confidence values and invalid values', () => {
    assert.equal(formatJobPercentage(0.936), '94%')
    assert.equal(formatJobPercentage(2), '100%')
    assert.equal(formatJobPercentage(Number.NaN), '—')
  })

  it('formats timestamps without inventing an invalid date', () => {
    assert.equal(formatJobTimestamp(null), '—')
    assert.equal(formatJobTimestamp('invalid'), 'invalid')
    assert.match(
      formatJobTimestamp('2026-08-01T08:30:00Z'),
      /2026/,
    )
  })
})
