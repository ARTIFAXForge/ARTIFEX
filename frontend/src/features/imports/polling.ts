import type {
  ImportReviewStatus,
  ImportTaskSummary,
  TaskStatus,
} from './api'

export const taskPollingBaseDelayMs = 4_000
export const taskPollingMaxDelayMs = 30_000
export const taskPollingFailureLimit = 4

export function isActiveTaskStatus(status: TaskStatus): boolean {
  return status === 'pending' || status === 'running'
}

export function isImportTaskActivelyProcessing(
  status: TaskStatus,
  reviewStatus: ImportReviewStatus,
): boolean {
  if (!isActiveTaskStatus(status)) {
    return false
  }

  return reviewStatus !== 'pending'
}

export function hasActiveImportTasks(
  tasks: ImportTaskSummary[],
): boolean {
  return tasks.some((task) =>
    isImportTaskActivelyProcessing(task.status, task.review_status),
  )
}

export function getTaskPollingDelay(failureCount: number): number {
  const normalizedFailures = Math.max(0, Math.floor(failureCount))

  return Math.min(
    taskPollingBaseDelayMs * 2 ** normalizedFailures,
    taskPollingMaxDelayMs,
  )
}

export function canContinueTaskPolling(failureCount: number): boolean {
  return failureCount < taskPollingFailureLimit
}
