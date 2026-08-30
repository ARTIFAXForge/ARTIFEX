import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import type { ImportTaskSummary, TaskStatus } from './api.ts'
import {
  canContinueTaskPolling,
  getTaskPollingDelay,
  hasActiveImportTasks,
  isImportTaskActivelyProcessing,
  isActiveTaskStatus,
} from './polling.ts'

function createTask(status: TaskStatus): ImportTaskSummary {
  return {
    task_id: `task_${status}`,
    source_id: 'source_1',
    task_type: 'import_job_postings',
    status,
    progress: 0,
    origin: 'manual',
    review_status: 'not_required',
    discovery_run_id: null,
    discovery_run_count: 0,
    reviewed_by_actor_id: null,
    reviewed_at: null,
    accepted_count: 1,
    pending_count: 1,
    rejected_count: 0,
    processed_count: 0,
    failed_count: 0,
    message: null,
    created_at: '2026-07-22T00:00:00Z',
    updated_at: '2026-07-22T00:00:00Z',
  }
}

describe('task polling policy', () => {
  it('only treats pending and running tasks as active', () => {
    assert.equal(isActiveTaskStatus('pending'), true)
    assert.equal(isActiveTaskStatus('running'), true)
    assert.equal(isActiveTaskStatus('succeeded'), false)
    assert.equal(isActiveTaskStatus('failed'), false)
    assert.equal(isActiveTaskStatus('cancelled'), false)
  })

  it('detects active tasks in a list', () => {
    assert.equal(
      hasActiveImportTasks([
        createTask('succeeded'),
        createTask('running'),
      ]),
      true,
    )
    assert.equal(
      hasActiveImportTasks([
        createTask('succeeded'),
        createTask('failed'),
      ]),
      false,
    )
  })

  it('does not poll a discovery batch that is waiting for a human decision', () => {
    const reviewTask = {
      ...createTask('pending'),
      origin: 'discovery' as const,
      review_status: 'pending' as const,
    }

    assert.equal(
      isImportTaskActivelyProcessing('pending', 'pending'),
      false,
    )
    assert.equal(
      isImportTaskActivelyProcessing('pending', 'preparing'),
      true,
    )
    assert.equal(hasActiveImportTasks([reviewTask]), false)
  })

  it('backs off failures and caps the delay', () => {
    assert.equal(getTaskPollingDelay(0), 4_000)
    assert.equal(getTaskPollingDelay(1), 8_000)
    assert.equal(getTaskPollingDelay(2), 16_000)
    assert.equal(getTaskPollingDelay(3), 30_000)
    assert.equal(getTaskPollingDelay(20), 30_000)
  })

  it('pauses after four consecutive failures', () => {
    assert.equal(canContinueTaskPolling(3), true)
    assert.equal(canContinueTaskPolling(4), false)
  })
})
