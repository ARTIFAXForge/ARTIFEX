import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  buildReviewCenterSearch,
  buildReviewTransitionPath,
  readReviewCenterLocation,
} from './reviewRequests.ts'

describe('review transition runtime path', () => {
  it('encodes the implemented resource transition route', () => {
    assert.equal(
      buildReviewTransitionPath('job_version', 'job/version 1'),
      '/review-items/job_version/job%2Fversion%201/transitions',
    )
  })

  it('rejects an empty resource identifier before issuing a request', () => {
    assert.throws(
      () => buildReviewTransitionPath('skill', '   '),
      /审核资源 ID 不能为空/,
    )
  })
})

describe('review center location state', () => {
  it('reads item and detail state without restoring legacy queue tabs', () => {
    assert.deepEqual(
      readReviewCenterLocation(
        '?review_view=reviewing&review_type=skill&review_id=skill%2F01&review_detail=audit',
      ),
      {
        selectedResourceType: 'skill',
        selectedResourceId: 'skill/01',
        detailTab: 'audit',
      },
    )
  })

  it('falls back to the honest default for unsupported values', () => {
    assert.deepEqual(
      readReviewCenterLocation(
        '?review_view=owned&review_type=person&review_id=%20&review_detail=audit',
      ),
      {
        selectedResourceType: undefined,
        selectedResourceId: undefined,
        detailTab: 'summary',
      },
    )
  })

  it('preserves unrelated search state and removes legacy queue state', () => {
    assert.equal(
      buildReviewCenterSearch(
        '?section=reviews&source=legacy&review_view=mine',
        {
          detailTab: 'summary',
        },
      ),
      '?section=reviews&source=legacy',
    )

    assert.equal(
      buildReviewCenterSearch(
        '?section=reviews&review_view=mine&review_type=skill&review_id=old&review_detail=audit',
        {
          selectedResourceType: 'job_version',
          selectedResourceId: 'job/01',
          detailTab: 'audit',
        },
      ),
      '?section=reviews&review_type=job_version&review_id=job%2F01&review_detail=audit',
    )
  })
})
