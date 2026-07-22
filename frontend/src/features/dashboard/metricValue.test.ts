import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  formatMetricProgress,
  getMetricAnimationDuration,
  parseMetricValue,
} from './metricValue.ts'

describe('metric value animation helpers', () => {
  it('parses integer and percentage values without animating placeholders', () => {
    assert.deepEqual(parseMetricValue('128'), {
      decimalPlaces: 0,
      prefix: '',
      suffix: '',
      target: 128,
    })
    assert.deepEqual(parseMetricValue('93.5%'), {
      decimalPlaces: 1,
      prefix: '',
      suffix: '%',
      target: 93.5,
    })
    assert.equal(parseMetricValue('—'), null)
    assert.equal(parseMetricValue('…'), null)
  })

  it('formats a bounded frame while preserving precision and suffixes', () => {
    const metric = parseMetricValue('93.5%')

    assert.ok(metric)
    assert.equal(formatMetricProgress(metric, 0), '0.0%')
    assert.equal(formatMetricProgress(metric, 0.5), '46.8%')
    assert.equal(formatMetricProgress(metric, 2), '93.5%')
  })

  it('keeps animation duration within a compact console-friendly range', () => {
    assert.equal(getMetricAnimationDuration(0), 720)
    assert.ok(getMetricAnimationDuration(100) > 720)
    assert.equal(getMetricAnimationDuration(1_000_000), 1_100)
  })
})
