import type {
  ImportTaskSummary,
  TaskStatus,
} from '../imports/api'

export const dashboardTaskStatuses: TaskStatus[] = [
  'pending',
  'running',
  'succeeded',
  'failed',
  'cancelled',
]

export const dashboardTaskStatusLabels: Record<TaskStatus, string> = {
  pending: '等待处理',
  running: '处理中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

function isAbnormalTask(task: ImportTaskSummary): boolean {
  return (
    task.status === 'failed' ||
    task.failed_count > 0 ||
    task.rejected_count > 0
  )
}

function toTimestamp(value: string): number {
  const timestamp = Date.parse(value)
  return Number.isNaN(timestamp) ? 0 : timestamp
}

export function buildImportDashboardSummary(
  tasks: ImportTaskSummary[],
) {
  const completedTasks = tasks.filter((task) =>
    ['succeeded', 'failed'].includes(task.status),
  )
  const statusCounts: Record<TaskStatus, number> = {
    pending: 0,
    running: 0,
    succeeded: 0,
    failed: 0,
    cancelled: 0,
  }

  tasks.forEach((task) => {
    statusCounts[task.status] += 1
  })

  const completedAcceptedCount = completedTasks.reduce(
    (total, task) => total + task.accepted_count,
    0,
  )
  const completedFailedCount = completedTasks.reduce(
    (total, task) => total + task.failed_count,
    0,
  )
  const completedSuccessfulCount = Math.max(
    completedAcceptedCount - completedFailedCount,
    0,
  )
  const acceptedCount = tasks.reduce(
    (total, task) => total + task.accepted_count,
    0,
  )
  const rejectedCount = tasks.reduce(
    (total, task) => total + task.rejected_count,
    0,
  )
  const processedCount = tasks.reduce(
    (total, task) => total + task.processed_count,
    0,
  )
  const failedCount = tasks.reduce(
    (total, task) => total + task.failed_count,
    0,
  )
  const successfulProcessedCount = Math.max(
    processedCount - failedCount,
    0,
  )
  const waitingItemCount = Math.max(acceptedCount - processedCount, 0)
  const itemSuccessRate =
    completedAcceptedCount === 0
      ? null
      : Math.round(
          (completedSuccessfulCount / completedAcceptedCount) * 100,
        )

  return {
    sampleSize: tasks.length,
    completedTaskCount: completedTasks.length,
    activeCount: statusCounts.pending + statusCounts.running,
    abnormalTasks: tasks.filter(isAbnormalTask),
    acceptedCount,
    rejectedCount,
    processedCount,
    failedCount,
    successfulProcessedCount,
    waitingItemCount,
    completedAcceptedCount,
    completedSuccessfulCount,
    itemSuccessRate,
    statusCounts,
    recentTasks: [...tasks]
      .sort(
        (firstTask, secondTask) =>
          toTimestamp(secondTask.updated_at) -
          toTimestamp(firstTask.updated_at),
      )
      .slice(0, 5),
  }
}

export function getShare(value: number, total: number): number {
  return total === 0 ? 0 : (value / total) * 100
}
