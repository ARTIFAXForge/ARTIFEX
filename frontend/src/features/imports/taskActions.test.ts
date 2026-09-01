import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  canCancelTask,
  canRerunTask,
  canRetryFailedItems,
  shouldUseReviewStatusLabel,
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

  it('allows cancelling selected discovery work while it is preparing or running', () => {
    assert.equal(canCancelTask('pending', 'discovery', 'pending'), false)
    assert.equal(canCancelTask('pending', 'discovery', 'preparing'), true)
    assert.equal(canCancelTask('running', 'discovery', 'approved'), true)
    assert.equal(canCancelTask('succeeded', 'discovery', 'approved'), false)
  })

  it('lets failed and cancelled task states override an earlier review phase', () => {
    assert.equal(
      shouldUseReviewStatusLabel('pending', 'discovery', 'preparing'),
      true,
    )
    assert.equal(
      shouldUseReviewStatusLabel('cancelled', 'discovery', 'preparing'),
      false,
    )
    assert.equal(
      shouldUseReviewStatusLabel('failed', 'discovery', 'preparing'),
      false,
    )
    assert.equal(
      shouldUseReviewStatusLabel('running', 'discovery', 'approved'),
      false,
    )
  })
})
