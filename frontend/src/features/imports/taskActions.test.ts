import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  canRerunTask,
  canRetryFailedItems,
} from './taskActions.ts'

describe('import task action guards', () => {
  it('only allows rerun for terminal tasks', () => {
    assert.equal(canRerunTask('pending'), false)
    assert.equal(canRerunTask('running'), false)
    assert.equal(canRerunTask('succeeded'), true)
    assert.equal(canRerunTask('failed'), true)
    assert.equal(canRerunTask('cancelled'), true)
  })

  it('requires at least one failed item before retrying failures', () => {
    assert.equal(canRetryFailedItems('running', 3), false)
    assert.equal(canRetryFailedItems('failed', 0), false)
    assert.equal(canRetryFailedItems('failed', 3), true)
  })
})
