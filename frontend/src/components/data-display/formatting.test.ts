import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  EM_DASH,
  formatDateTime,
  formatDayLabel,
  formatFraction,
  formatInteger,
  formatPercent,
  formatScore,
  hasComputableRatio,
  textOrDash,
} from './formatting.ts'

describe('shared data-display formatting', () => {
  it('keeps missing and non-finite numeric values visibly unavailable', () => {
    for (const value of [null, undefined, Number.NaN, Number.POSITIVE_INFINITY]) {
      assert.equal(formatInteger(value), EM_DASH)
      assert.equal(formatScore(value), EM_DASH)
      assert.equal(formatPercent(value), EM_DASH)
    }
  })

  it('formats finite numbers, percentages and fractions without inventing values', () => {
    assert.equal(formatInteger(12_345), '12,345')
    assert.equal(formatScore(9.25), '9.3')
    assert.equal(formatPercent(0.125), '12.5%')
    assert.equal(formatPercent(0.125, 2), '12.50%')
    assert.equal(formatFraction(null), EM_DASH)
    assert.equal(formatFraction({ numerator: 7, denominator: 30 }), '7 / 30')
  })

  it('formats valid dates and rejects empty or invalid dates', () => {
    assert.equal(formatDateTime(null), EM_DASH)
    assert.equal(formatDateTime('not-a-date'), EM_DASH)
    assert.match(formatDateTime('2026-08-31T08:30:00+08:00'), /2026/)
    assert.equal(formatDayLabel('not-a-date'), EM_DASH)
    assert.match(formatDayLabel('2026-08-31T08:30:00+08:00'), /08.*31/)
  })

  it('normalizes optional text and validates ratio preconditions', () => {
    assert.equal(textOrDash(null), EM_DASH)
    assert.equal(textOrDash('   '), EM_DASH)
    assert.equal(textOrDash('  岗位研究  '), '岗位研究')

    assert.equal(hasComputableRatio(null, 3), false)
    assert.equal(hasComputableRatio(Number.NaN, 3), false)
    assert.equal(hasComputableRatio(0, undefined), false)
    assert.equal(hasComputableRatio(0, 0), false)
    assert.equal(hasComputableRatio(0, -1), false)
    assert.equal(hasComputableRatio(0, 3), true)
  })
})
