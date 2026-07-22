import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import type { ImportTaskSummary, TaskStatus } from '../imports/api.ts'
import { buildImportDashboardSummary, getShare } from './importSummary.ts'

function createTask(
  taskId: string,
  status: TaskStatus,
  overrides: Partial<ImportTaskSummary> = {},
): ImportTaskSummary {
  return {
    task_id: taskId,
    source_id: 'source_1',
    task_type: 'import_job_postings',
    status,
    progress: status === 'succeeded' ? 1 : 0,
    accepted_count: 0,
    rejected_count: 0,
    processed_count: 0,
    failed_count: 0,
    message: null,
    created_at: '2026-07-22T00:00:00Z',
    updated_at: '2026-07-22T00:00:00Z',
    ...overrides,
  }
}

describe('buildImportDashboardSummary', () => {
  it('calculates the cross-task JD item success rate from terminal tasks', () => {
    const summary = buildImportDashboardSummary([
      createTask('task_1', 'succeeded', {
        accepted_count: 100,
        processed_count: 100,
        failed_count: 3,
      }),
      createTask('task_2', 'succeeded', {
        accepted_count: 32,
        processed_count: 32,
        failed_count: 1,
      }),
      createTask('task_3', 'running', {
        accepted_count: 50,
        processed_count: 20,
        failed_count: 2,
      }),
    ])

    assert.equal(summary.completedAcceptedCount, 132)
    assert.equal(summary.completedSuccessfulCount, 128)
    assert.equal(summary.itemSuccessRate, 97)
    assert.equal(summary.activeCount, 1)
  })

  it('keeps rejected items visible without adding them to the success denominator', () => {
    const summary = buildImportDashboardSummary([
      createTask('task_1', 'succeeded', {
        accepted_count: 10,
        rejected_count: 2,
        processed_count: 10,
      }),
    ])

    assert.equal(summary.itemSuccessRate, 100)
    assert.equal(summary.rejectedCount, 2)
    assert.equal(summary.abnormalTasks.length, 1)
  })

  it('returns no success rate when terminal tasks accepted no items', () => {
    const summary = buildImportDashboardSummary([
      createTask('task_1', 'pending'),
      createTask('task_2', 'cancelled'),
    ])

    assert.equal(summary.itemSuccessRate, null)
    assert.equal(summary.completedTaskCount, 0)
  })

  it('sorts recent tasks by update time and limits the result to five', () => {
    const tasks = Array.from({ length: 7 }, (_, index) =>
      createTask(`task_${index}`, 'succeeded', {
        updated_at: `2026-07-22T00:0${index}:00Z`,
      }),
    )
    const summary = buildImportDashboardSummary(tasks)

    assert.deepEqual(
      summary.recentTasks.map((task) => task.task_id),
      ['task_6', 'task_5', 'task_4', 'task_3', 'task_2'],
    )
  })
})

describe('getShare', () => {
  it('returns zero for an empty total', () => {
    assert.equal(getShare(4, 0), 0)
  })

  it('returns the percentage share without rounding', () => {
    assert.equal(getShare(1, 4), 25)
  })
})
