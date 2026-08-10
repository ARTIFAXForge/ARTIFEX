import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import type { WorkspaceRole } from '../auth/api.ts'
import type { ReviewAction, ReviewItem, ReviewTransitionResult } from './api.ts'
import {
  applyReviewTransitionResult,
  applyReviewTransitionToPage,
  buildReviewTransitionInput,
  canPerformReviewAction,
  getAvailableReviewActions,
  reviewActionRequiresNote,
} from './reviewActions.ts'

const item: ReviewItem = {
  resource_type: 'job_version',
  resource_id: 'job/version 1',
  title: 'AI 应用工程师',
  status: 'needs_review',
  created_at: '2026-08-10T08:00:00Z',
  allowed_actions: ['approve', 'reject', 'withdraw'],
}

describe('review action permissions', () => {
  it('matches the backend edit and review permission split for all six roles', () => {
    const actions: ReviewAction[] = [
      'submit',
      'approve',
      'reject',
      'withdraw',
      'publish',
      'archive',
    ]
    const expectedByRole: Record<WorkspaceRole, ReviewAction[]> = {
      owner: actions,
      admin: actions,
      data_manager: ['submit', 'withdraw', 'publish', 'archive'],
      reviewer: ['approve', 'reject'],
      analyst: [],
      viewer: [],
    }

    for (const [role, expected] of Object.entries(expectedByRole) as Array<
      [WorkspaceRole, ReviewAction[]]
    >) {
      assert.deepEqual(
        actions.filter((action) => canPerformReviewAction(role, action)),
        expected,
        role,
      )
    }
  })

  it('uses only server-allowed actions, preserves order and removes duplicates', () => {
    assert.deepEqual(
      getAvailableReviewActions(
        { allowed_actions: ['withdraw', 'approve', 'approve', 'reject'] },
        'reviewer',
      ),
      ['approve', 'reject'],
    )
    assert.deepEqual(getAvailableReviewActions(item, 'data_manager'), ['withdraw'])
    assert.deepEqual(getAvailableReviewActions(item, 'viewer'), [])
  })
})

describe('review transition input', () => {
  it('builds the exact authenticated request body without a client actor', () => {
    assert.deepEqual(
      buildReviewTransitionInput(item, 'reviewer', 'approve', '   '),
      {
        ok: true,
        input: {
          action: 'approve',
          expected_status: 'needs_review',
        },
      },
    )
  })

  it('trims required notes and rejects missing reject or archive notes', () => {
    assert.equal(reviewActionRequiresNote('reject'), true)
    assert.equal(reviewActionRequiresNote('archive'), true)
    assert.equal(reviewActionRequiresNote('approve'), false)

    assert.deepEqual(
      buildReviewTransitionInput(item, 'reviewer', 'reject', '  证据不足  '),
      {
        ok: true,
        input: {
          action: 'reject',
          expected_status: 'needs_review',
          note: '证据不足',
        },
      },
    )
    assert.deepEqual(
      buildReviewTransitionInput(item, 'reviewer', 'reject', '  '),
      { ok: false, field: 'note', message: '请填写驳回说明。' },
    )

    const publishedItem = {
      ...item,
      status: 'published' as const,
      allowed_actions: ['archive' as const],
    }
    assert.deepEqual(
      buildReviewTransitionInput(publishedItem, 'owner', 'archive', '\n'),
      { ok: false, field: 'note', message: '请填写归档说明。' },
    )
  })

  it('rejects actions missing from allowed_actions or forbidden to the role', () => {
    assert.deepEqual(
      buildReviewTransitionInput(item, 'reviewer', 'publish', ''),
      {
        ok: false,
        field: 'action',
        message: '当前状态或角色不允许执行此操作，请刷新后重试。',
      },
    )
    assert.deepEqual(
      buildReviewTransitionInput(item, 'viewer', 'approve', ''),
      {
        ok: false,
        field: 'action',
        message: '当前状态或角色不允许执行此操作，请刷新后重试。',
      },
    )
  })
})

describe('review transition result updates', () => {
  const result: ReviewTransitionResult = {
    resource_type: 'job_version',
    resource_id: 'job/version 1',
    action: 'approve',
    from_status: 'needs_review',
    status: 'approved',
    allowed_actions: ['publish', 'withdraw'],
    audit_id: 'audit_1',
  }

  it('updates the selected item and page while preserving identity metadata', () => {
    assert.deepEqual(applyReviewTransitionResult(item, result), {
      ...item,
      status: 'approved',
      allowed_actions: ['publish', 'withdraw'],
    })

    const otherItem: ReviewItem = {
      ...item,
      resource_id: 'job_2',
      title: '其他岗位',
    }
    const page = {
      items: [item, otherItem],
      page: 1,
      page_size: 20,
      total: 2,
      has_next: false,
    }
    const updated = applyReviewTransitionToPage(page, result)
    assert.equal(updated.items[0]?.status, 'approved')
    assert.equal(updated.items[1], otherItem)
    assert.equal(updated.total, 2)
  })

  it('ignores a result for another resource', () => {
    assert.equal(
      applyReviewTransitionResult(item, { ...result, resource_id: 'other' }),
      item,
    )
  })
})
