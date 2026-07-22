import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  getReviewActionLabel,
  getReviewResourceTypeMeta,
  getReviewStatusMeta,
  reviewResourceTypeOrder,
  reviewStatusOrder,
} from './reviewPresentation.ts'

describe('review queue presentation', () => {
  it('keeps the shared workflow status order', () => {
    assert.deepEqual(reviewStatusOrder, [
      'draft',
      'needs_review',
      'approved',
      'rejected',
      'published',
      'archived',
    ])
  })

  it('maps all review resource types to user-facing labels', () => {
    assert.deepEqual(reviewResourceTypeOrder, [
      'job_version',
      'skill',
      'occupation_field',
    ])
    assert.equal(
      getReviewResourceTypeMeta('occupation_field').label,
      '领域',
    )
  })

  it('maps backend allowed actions without inventing transitions', () => {
    assert.equal(getReviewActionLabel('submit'), '提交审核')
    assert.equal(getReviewActionLabel('archive'), '归档')
    assert.equal(getReviewActionLabel('supersede'), 'supersede')
  })

  it('keeps unknown statuses visible as contract anomalies', () => {
    assert.deepEqual(getReviewStatusMeta('superseded'), {
      label: 'superseded',
      tone: 'unknown',
    })
  })
})
