import type { ImportTaskSummary, TaskStatus } from './api'

export const taskPollingBaseDelayMs = 4_000
export const taskPollingMaxDelayMs = 30_000
export const taskPollingFailureLimit = 4

export function isActiveTaskStatus(status: TaskStatus): boolean {
  return status === 'pending' || status === 'running'
}

export function hasActiveImportTasks(
  tasks: ImportTaskSummary[],
): boolean {
  return tasks.some((task) => isActiveTaskStatus(task.status))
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
