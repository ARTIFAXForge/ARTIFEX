import type { TaskStatus } from './api'

const terminalTaskStatuses = new Set<TaskStatus>([
  'succeeded',
  'failed',
  'cancelled',
])

export function canRerunTask(status: TaskStatus): boolean {
  return terminalTaskStatuses.has(status)
}

export function canRetryFailedItems(
  status: TaskStatus,
  failedItemCount: number,
): boolean {
  return canRerunTask(status) && failedItemCount > 0
}
