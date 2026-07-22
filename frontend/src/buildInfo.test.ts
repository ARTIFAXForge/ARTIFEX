import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { formatVersionTimestamp } from './buildInfo.ts'

describe('formatVersionTimestamp', () => {
  it('formats the injected ISO timestamp to minute precision', () => {
    assert.equal(
      formatVersionTimestamp('2026-07-23T01:36:47+08:00'),
      '2026-07-23 01:36',
    )
  })

  it('does not present invalid metadata as a real version time', () => {
    assert.equal(formatVersionTimestamp('not-a-date'), '时间未知')
  })
})
