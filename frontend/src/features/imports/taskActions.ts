import type {
  ImportReviewStatus,
  ImportTaskOrigin,
  TaskStatus,
} from './api'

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

export function canCancelTask(
  status: TaskStatus,
  origin: ImportTaskOrigin,
  reviewStatus: ImportReviewStatus,
): boolean {
  if (status !== 'pending' && status !== 'running') {
    return false
  }

  return origin === 'manual'
    ? reviewStatus === 'not_required'
    : reviewStatus === 'preparing' || reviewStatus === 'approved'
}

export function shouldUseReviewStatusLabel(
  status: TaskStatus,
  origin: ImportTaskOrigin,
  reviewStatus: ImportReviewStatus,
): boolean {
  return (
    origin === 'discovery' &&
    status !== 'failed' &&
    status !== 'cancelled' &&
    reviewStatus !== 'approved'
  )
}
