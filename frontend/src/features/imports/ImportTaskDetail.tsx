import { useEffect, useRef, useState } from 'react'
import { ApiRequestError } from '../../api/client'
import {
  cancelImportTask,
  getImportTask,
  rerunImportTask,
  reviewDiscoveryImportTask,
  retryFailedImportTask,
  type ImportTaskAccepted,
  type ImportTaskDetail as ImportTaskDetailData,
  type TaskStatus,
} from './api'
import {
  ImportTaskItemsPanel,
  type FailedCountState,
} from './ImportTaskItemsPanel'
import {
  canCancelTask,
  canRerunTask,
  canRetryFailedItems,
  shouldUseReviewStatusLabel,
} from './taskActions'
import {
  canContinueTaskPolling,
  getTaskPollingDelay,
  isImportTaskActivelyProcessing,
} from './polling'
import './ImportTaskDetail.css'
import { useUiLanguage } from '../../i18n/uiLanguage'

const taskStatusLabels: Record<TaskStatus, string> = {
  pending: '等待处理',
  running: '处理中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

const discoveryReviewStatusLabels = {
  pending: '待人工确认',
  preparing: '正在准备导入',
  approved: '已确认导入',
  rejected: '已人工放弃',
  not_required: '无需确认',
} as const

type ImportTaskDetailProps = {
  taskId: string
  /** Mirrors the server's data.manage guard on review and task controls. */
  canManage?: boolean
  onClose: () => void
  onTaskCreated: (task: ImportTaskAccepted) => void
  onTaskUpdated?: () => void
}

type DetailState =
  | { status: 'loading' }
  | { status: 'success'; data: ImportTaskDetailData }
  | { status: 'error'; message: string }

type TaskAction =
  | 'cancel'
  | 'rerun'
  | 'retry-failed'
  | 'approve-selection'
  | 'approve-all'
  | 'reject-batch'

type ActionState =
  | { status: 'idle' }
  | { status: 'submitting'; action: TaskAction }
  | { status: 'error'; action: TaskAction; message: string }

function getErrorMessage(error: unknown, english = false): string {
  if (error instanceof ApiRequestError && error.status === 404) {
    return english ? 'The import task was not found; it may have been removed or is no longer available.' : '没有找到该导入任务，它可能已被清理或已不可用'
  }

  if (
    error instanceof ApiRequestError &&
    error.code === 'INVALID_RESPONSE'
  ) {
    return english ? 'Import task data is temporarily unavailable. Try again later.' : '导入任务数据暂不可用，请稍后重试'
  }

  if (error instanceof ApiRequestError) {
    return error.message
  }

  if (error instanceof TypeError) {
    return english ? 'The import task is temporarily unavailable. Try again later.' : '导入任务暂不可用，请稍后重试'
  }

  if (error instanceof Error) {
    return error.message
  }

  return english ? 'An unknown error occurred while processing the import task.' : '处理导入任务时发生未知错误'
}

function formatDateTime(value: string, locale = 'zh-CN'): string {
  const date = new Date(value)

  if (Number.isNaN(date.getTime())) {
    return value
  }

  return new Intl.DateTimeFormat(locale, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date)
}

function getProgressPercent(progress: number): number {
  return Math.round(Math.min(1, Math.max(0, progress)) * 100)
}

export function ImportTaskDetail({
  taskId,
  canManage = true,
  onClose,
  onTaskCreated,
  onTaskUpdated,
}: ImportTaskDetailProps) {
  const { english, locale, text } = useUiLanguage()
  const taskStatusLabel = (status: TaskStatus) => english
    ? ({ pending: 'Pending', running: 'Processing', succeeded: 'Completed', failed: 'Failed', cancelled: 'Cancelled' } as const)[status]
    : taskStatusLabels[status]
  const reviewStatusLabel = (status: keyof typeof discoveryReviewStatusLabels) => english
    ? ({ pending: 'Pending review', preparing: 'Preparing import', approved: 'Import approved', rejected: 'Declined', not_required: 'Review not required' } as const)[status]
    : discoveryReviewStatusLabels[status]
  const dialogRef = useRef<HTMLDialogElement>(null)
  const detailBackgroundRequestRef = useRef(false)
  const [detailRequestVersion, setDetailRequestVersion] = useState(0)
  const [itemsRefreshVersion, setItemsRefreshVersion] = useState(0)
  const [pendingAction, setPendingAction] = useState<TaskAction | null>(null)
  const [actionState, setActionState] = useState<ActionState>({ status: 'idle' })
  const [isDetailRefreshing, setIsDetailRefreshing] = useState(false)
  const [detailPollingFailureCount, setDetailPollingFailureCount] = useState(0)
  const [detailLastRefreshedAt, setDetailLastRefreshedAt] = useState<Date | null>(null)
  const [state, setState] = useState<DetailState>({ status: 'loading' })
  const [failedCountState, setFailedCountState] = useState<FailedCountState>({
    status: 'loading',
  })
  const [selectedItemIds, setSelectedItemIds] = useState<Set<number>>(
    () => new Set(),
  )
  const [reviewableTotalCount, setReviewableTotalCount] = useState<
    number | null
  >(null)
  const [reviewNotice, setReviewNotice] = useState<{
    taskId: string
    message: string
  } | null>(null)

  useEffect(() => {
    const dialog = dialogRef.current

    if (dialog && !dialog.open) {
      dialog.showModal()
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    const isBackgroundRequest = detailBackgroundRequestRef.current

    void getImportTask(taskId, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) {
          return
        }

        setState({ status: 'success', data })
        setDetailLastRefreshedAt(new Date())
        setDetailPollingFailureCount(0)
        setIsDetailRefreshing(false)
        detailBackgroundRequestRef.current = false
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return
        }

        if (isBackgroundRequest) {
          setDetailPollingFailureCount((count) => count + 1)
          setIsDetailRefreshing(false)
          detailBackgroundRequestRef.current = false
        } else {
          setState({ status: 'error', message: getErrorMessage(error, english) })
        }
      })

    return () => controller.abort()
  }, [detailRequestVersion, english, taskId])

  const isActiveTask =
    state.status === 'success' &&
    isImportTaskActivelyProcessing(
      state.data.status,
      state.data.review_status,
    )

  useEffect(() => {
    if (
      !isActiveTask ||
      isDetailRefreshing ||
      !canContinueTaskPolling(detailPollingFailureCount)
    ) {
      return
    }

    let timerId: number | null = null

    const triggerRefresh = () => {
      if (document.visibilityState !== 'visible') {
        return
      }

      detailBackgroundRequestRef.current = true
      setIsDetailRefreshing(true)
      setDetailRequestVersion((version) => version + 1)
      setItemsRefreshVersion((version) => version + 1)
    }

    const handleVisibilityChange = () => {
      if (document.visibilityState !== 'visible') {
        if (timerId !== null) {
          window.clearTimeout(timerId)
          timerId = null
        }
        return
      }

      if (timerId !== null) {
        window.clearTimeout(timerId)
      }
      triggerRefresh()
    }

    if (document.visibilityState === 'visible') {
      timerId = window.setTimeout(
        triggerRefresh,
        getTaskPollingDelay(detailPollingFailureCount),
      )
    }
    document.addEventListener('visibilitychange', handleVisibilityChange)

    return () => {
      if (timerId !== null) {
        window.clearTimeout(timerId)
      }
      document.removeEventListener('visibilitychange', handleVisibilityChange)
    }
  }, [
    detailPollingFailureCount,
    isActiveTask,
    isDetailRefreshing,
  ])

  async function confirmTaskAction() {
    if (!pendingAction) {
      return
    }

    const action = pendingAction
    const controller = new AbortController()
    setActionState({ status: 'submitting', action })

    try {
      if (action === 'cancel') {
        await cancelImportTask(taskId, controller.signal)
        setPendingAction(null)
        setActionState({ status: 'idle' })
        setState({ status: 'loading' })
        setDetailRequestVersion((version) => version + 1)
        setItemsRefreshVersion((version) => version + 1)
        onTaskUpdated?.()
        return
      }

      if (
        action === 'approve-selection' ||
        action === 'approve-all' ||
        action === 'reject-batch'
      ) {
        const result = await reviewDiscoveryImportTask(
          taskId,
          action === 'approve-selection'
            ? {
                decision: 'approve',
                selection_mode: 'selected',
                selected_item_ids: [...selectedItemIds].sort(
                  (left, right) => left - right,
                ),
              }
            : action === 'approve-all'
              ? {
                  decision: 'approve',
                  selection_mode: 'all',
                  selected_item_ids: [],
                }
            : {
                decision: 'reject',
                selection_mode: 'selected',
                selected_item_ids: [],
              },
          controller.signal,
        )
        setReviewNotice({
          taskId,
          message:
            action === 'approve-selection'
              ? text(
                  `已提交 ${result.selected_count} 条岗位导入，剩余 ${result.pending_count} 条继续待确认。`,
                  `Submitted ${result.selected_count} jobs; ${result.pending_count} remain pending review.`,
                )
              : action === 'approve-all'
                ? `${text('已提交全部', 'Submitted all')} ${result.selected_count} ${text('条待确认岗位。', 'pending jobs.')}`
              : `${text('已放弃全部', 'Declined all')} ${result.rejected_count} ${text('条待确认岗位。', 'pending jobs.')}`,
        })
        setSelectedItemIds(new Set())
        setPendingAction(null)
        setActionState({ status: 'idle' })
        onTaskUpdated?.()

        if (result.import_task_id && result.import_task_id !== taskId) {
          onTaskCreated({
            task_id: result.import_task_id,
            status: 'pending',
            accepted_count: result.selected_count,
            rejected_count: 0,
          })
          return
        }

        setState({ status: 'loading' })
        setDetailRequestVersion((version) => version + 1)
        setItemsRefreshVersion((version) => version + 1)
        return
      }

      const task =
        action === 'rerun'
          ? await rerunImportTask(taskId, controller.signal)
          : await retryFailedImportTask(taskId, controller.signal)

      setPendingAction(null)
      setActionState({ status: 'idle' })
      onTaskCreated(task)
    } catch (error) {
      setActionState({
        status: 'error',
        action,
        message: getErrorMessage(error, english),
      })
    }
  }

  const closeDialog = () => dialogRef.current?.close()
  const failedItemCount =
    failedCountState.status === 'success' ? failedCountState.count : 0

  return (
    <dialog
      ref={dialogRef}
      className="import-task-detail-dialog"
      aria-labelledby="import-task-detail-heading"
      onClose={onClose}
    >
      <article className="import-task-detail-dialog__panel">
        <header className="import-task-detail-dialog__header">
          <div>
            <p>{text('导入详情', 'Import details')}</p>
            <h2 id="import-task-detail-heading">
              {state.status === 'success' && state.data.origin === 'discovery'
                ? text('岗位发现结果', 'Job discovery results')
                : text('岗位导入', 'Job import')}
            </h2>
          </div>
          <button type="button" onClick={closeDialog}>{text('关闭', 'Close')}</button>
        </header>

        {isActiveTask && (
          <div className="import-task-detail-dialog__polling" role="status">
            <span>
              {isDetailRefreshing
                ? text('正在刷新任务状态……', 'Refreshing task status…')
                : !canContinueTaskPolling(detailPollingFailureCount)
                  ? text('自动刷新已暂停', 'Automatic refresh paused')
                  : detailPollingFailureCount > 0
                    ? `${text('刷新失败', 'Refresh failed')} ${detailPollingFailureCount} ${text('次，正在退避重试', 'times; retrying with backoff')}`
                    : `${text('活动任务自动刷新中', 'Automatically refreshing active task')}${
                        detailLastRefreshedAt
                          ? ` · ${detailLastRefreshedAt.toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`
                          : ''
                      }`}
            </span>
            <button
              type="button"
              onClick={() => {
                detailBackgroundRequestRef.current = false
                setDetailPollingFailureCount(0)
                setIsDetailRefreshing(false)
                setState({ status: 'loading' })
                setDetailRequestVersion((version) => version + 1)
              }}
            >
              {text('立即刷新', 'Refresh now')}
            </button>
          </div>
        )}

        {state.status === 'loading' && <p role="status">{text('正在加载任务详情……', 'Loading task details…')}</p>}

        {state.status === 'error' && (
          <div className="import-task-detail-dialog__error">
            <p role="alert">{text('无法加载任务详情：', 'Unable to load task details: ')}{state.message}</p>
            <button
              type="button"
              onClick={() => {
                setState({ status: 'loading' })
                setDetailRequestVersion((version) => version + 1)
              }}
            >
              {text('重新加载', 'Reload')}
            </button>
          </div>
        )}

        {state.status === 'success' && (() => {
          const task = state.data
          const progressPercent = getProgressPercent(task.progress)
          const isDiscoveryTask = task.origin === 'discovery'
          const isAwaitingReview =
            isDiscoveryTask && task.review_status === 'pending'
          const canRerun =
            canRerunTask(task.status) &&
            !(isDiscoveryTask && task.review_status === 'rejected')
          const canRetry = canRetryFailedItems(task.status, failedItemCount)
          const canCancel = canCancelTask(
            task.status,
            task.origin,
            task.review_status,
          )
          const statusLabel = shouldUseReviewStatusLabel(
            task.status,
            task.origin,
            task.review_status,
          )
            ? reviewStatusLabel(task.review_status)
            : taskStatusLabel(task.status)
          const remainingAfterSelection =
            reviewableTotalCount === null
              ? null
              : Math.max(0, reviewableTotalCount - selectedItemIds.size)
          const confirmation =
            pendingAction === 'approve-selection'
              ? {
                  title: `${text('确认导入已选的', 'Import the selected')} ${selectedItemIds.size} ${text('条岗位？', 'jobs?')}`,
                  description:
                    remainingAfterSelection === null
                      ? text('已选岗位会创建新的导入运行，未选岗位继续保留待确认。', 'Selected jobs create a new import run; unselected jobs remain pending review.')
                      : `${text('已选岗位会创建新的导入运行，其余', 'Selected jobs create a new import run;')} ${remainingAfterSelection} ${text('条继续保留待确认。', 'items remain pending review.')}`,
                  submitLabel: text('提交已选岗位', 'Submit selected jobs'),
                }
              : pendingAction === 'approve-all'
                ? {
                    title: `${text('确认全部导入', 'Import all')} ${reviewableTotalCount ?? 0} ${text('条岗位？', 'jobs?')}`,
                    description:
                      text('该数据源当前全部待确认岗位都会进入导入流程，本次待确认任务随即结束。', 'All pending jobs enter the import flow and this review task will finish.'),
                    submitLabel: text('确认全部导入', 'Confirm import all'),
                  }
              : pendingAction === 'reject-batch'
                ? {
                    title: text('确认全部不导入？', 'Decline all imports?'),
                    description:
                      `${reviewableTotalCount ?? 0} ${text('条待确认岗位会被明确放弃；此前已经提交的导入运行不受影响。', 'pending jobs will be declined; previously submitted runs are unaffected.')}`,
                    submitLabel: text('确认全部不导入', 'Confirm decline all'),
                  }
                : pendingAction === 'rerun'
                  ? {
                      title: text('确认重新运行任务？', 'Rerun this task?'),
                      description:
                        text('系统将复制原任务中可处理的岗位数据并创建新任务。', 'The system copies processable job data into a new task.'),
                      submitLabel: text('确认创建新任务', 'Create new task'),
                    }
                : pendingAction === 'retry-failed'
                    ? {
                        title: text('确认重试失败条目？', 'Retry failed items?'),
                        description: `${text('系统将复制', 'The system will copy')} ${failedItemCount} ${text('条可重试失败数据并创建新任务。', 'retryable failed items into a new task.')}`,
                        submitLabel: text('确认创建新任务', 'Create new task'),
                      }
                    : pendingAction === 'cancel'
                      ? {
                          title: text('确认取消导入任务？', 'Cancel this import task?'),
                          description: text(
                            '任务取消后，未开始和正在处理的岗位都不会继续导入；已完成的条目保持不变。',
                            'Pending and running jobs stop importing after cancellation; completed items remain unchanged.',
                          ),
                          submitLabel: text('确认取消任务', 'Cancel task'),
                        }
                      : null

          return (
            <div className="import-task-detail-dialog__content">
              <div className="import-task-detail-dialog__summary">
                <span className={`import-task-status import-task-status--${task.status}`}>
                  {statusLabel}
                </span>
                <strong>{progressPercent}%</strong>
              </div>

              <progress value={progressPercent} max={100}>{progressPercent}%</progress>

              <dl className="import-task-detail-dialog__metadata">
                {isDiscoveryTask ? (
                  <div>
                    <dt>{text('人工确认', 'Manual review')}</dt>
                    <dd>
                      {task.review_status === 'preparing' && task.status === 'cancelled'
                        ? text('已确认，任务已取消', 'Approved, task cancelled')
                        : task.review_status === 'preparing' && task.status === 'failed'
                          ? text('已确认，准备失败', 'Approved, preparation failed')
                          : reviewStatusLabel(task.review_status)}
                    </dd>
                  </div>
                ) : (
                  <div><dt>{text('处理方式', 'Processing method')}</dt><dd>{text('提交后直接抽取', 'Extract immediately after submission')}</dd></div>
                )}
                {isDiscoveryTask && (
                  <div>
                    <dt>{text('发现汇总', 'Discovery summary')}</dt>
                    <dd>{task.discovery_run_count} {text('次运行', 'runs')}</dd>
                  </div>
                )}
                <div><dt>{text('创建时间', 'Created')}</dt><dd>{formatDateTime(task.created_at, locale)}</dd></div>
                <div><dt>{text('更新时间', 'Updated')}</dt><dd>{formatDateTime(task.updated_at, locale)}</dd></div>
              </dl>

              {reviewNotice?.taskId === taskId && (
                <p
                  className="import-task-detail-dialog__review-notice"
                  role="status"
                >
                  {reviewNotice.message}
                </p>
              )}

              {isAwaitingReview && (
                <section className="import-task-detail-dialog__review" aria-label={text('岗位发现人工确认', 'Job discovery review')}>
                  <div>
                    <h3>{text('选择导入岗位', 'Select jobs to import')}</h3>
                    <p>{text('可分批提交已选岗位；未选条目会继续保留，稍后仍可处理。', 'Submit selected jobs in batches; unselected items remain available for later review.')}</p>
                  </div>
                  {canManage ? (
                    <div className="import-task-detail-dialog__review-actions">
                      <span>{text(
                        `已选 ${selectedItemIds.size} 条${reviewableTotalCount !== null ? ` · 共 ${reviewableTotalCount} 条` : ''}`,
                        `Selected ${selectedItemIds.size}${reviewableTotalCount !== null ? ` · ${reviewableTotalCount} total` : ''}`,
                      )}</span>
                      <button
                        type="button"
                        disabled={
                          selectedItemIds.size === 0 ||
                          actionState.status === 'submitting'
                        }
                        onClick={() => {
                          setActionState({ status: 'idle' })
                          setReviewNotice(null)
                          setPendingAction('approve-selection')
                        }}
                      >
                        {text(`导入已选（${selectedItemIds.size}）`, `Import selected (${selectedItemIds.size})`)}
                      </button>
                      <button
                        type="button"
                        disabled={
                          reviewableTotalCount === null ||
                          reviewableTotalCount === 0 ||
                          actionState.status === 'submitting'
                        }
                        onClick={() => {
                          setActionState({ status: 'idle' })
                          setReviewNotice(null)
                          setPendingAction('approve-all')
                        }}
                      >
                        {reviewableTotalCount === null
                          ? text('全部导入', 'Import all')
                          : text(`全部导入（${reviewableTotalCount}）`, `Import all (${reviewableTotalCount})`)}
                      </button>
                      <button
                        type="button"
                        disabled={actionState.status === 'submitting'}
                        onClick={() => {
                          setActionState({ status: 'idle' })
                          setReviewNotice(null)
                          setPendingAction('reject-batch')
                        }}
                      >
                        {reviewableTotalCount === null
                          ? text('全部不导入', 'Decline all')
                          : text(`全部不导入（${reviewableTotalCount}）`, `Decline all (${reviewableTotalCount})`)}
                      </button>
                    </div>
                  ) : (
                    <small>{text('当前角色为只读，仅数据管理员及以上可以提交导入决定。', 'Your role is read-only. Data managers and above can submit import decisions.')}</small>
                  )}
                  {actionState.status === 'error' && (
                    <p className="import-task-detail-dialog__action-error" role="alert">
                      {text('操作失败：', 'Action failed: ')}{actionState.message}
                    </p>
                  )}
                </section>
              )}

              {!isAwaitingReview && (
                <section className="import-task-detail-dialog__actions" aria-label={text('任务操作', 'Task actions')}>
                  <div>
                    <h3>{text('任务操作', 'Task actions')}</h3>
                    <p>
                      {canManage
                        ? text(
                            '可取消尚未完成的任务，也可为已结束任务创建新的重新运行或失败重试任务；原任务和历史结果保持不变。',
                            'You can cancel unfinished tasks or create new rerun and retry tasks for completed runs without changing the original task or history.',
                          )
                        : text('当前角色为只读，仅数据管理员及以上可以重新运行或重试失败条目。', 'Your role is read-only. Data managers and above can rerun or retry failed items.')}
                    </p>
                  </div>
                  {canManage && (
                    <div className="import-task-detail-dialog__action-buttons">
                      <button
                        type="button"
                        disabled={
                          !canCancel || actionState.status === 'submitting'
                        }
                        onClick={() => {
                          setActionState({ status: 'idle' })
                          setPendingAction('cancel')
                        }}
                      >
                        取消任务
                      </button>
                      <button
                        type="button"
                        disabled={
                          !canRerun || actionState.status === 'submitting'
                        }
                        onClick={() => {
                          setActionState({ status: 'idle' })
                          setPendingAction('rerun')
                        }}
                      >
                        {text('重新运行', 'Rerun')}
                      </button>
                      <button
                        type="button"
                        disabled={
                          !canRetry || actionState.status === 'submitting'
                        }
                        title={
                          failedCountState.status === 'loading'
                            ? text('正在检查失败条目', 'Checking failed items')
                            : failedCountState.status === 'error'
                              ? text('暂时无法确认失败条目', 'Unable to inspect failed items')
                              : failedItemCount === 0
                                ? text('当前任务没有可重试的失败条目', 'This task has no retryable failed items')
                                : undefined
                        }
                        onClick={() => {
                          setActionState({ status: 'idle' })
                          setPendingAction('retry-failed')
                        }}
                      >
                        {text('重试失败条目', 'Retry failed items')}
                        {failedItemCount > 0 ? `（${failedItemCount}）` : ''}
                      </button>
                    </div>
                  )}
                  {canManage && !canRerun && !canCancel && (
                    <small>{text('任务结束后才能重新运行或重试失败条目。', 'Wait for the task to finish before rerunning or retrying failed items.')}</small>
                  )}
                  {actionState.status === 'error' && (
                    <p
                      className="import-task-detail-dialog__action-error"
                      role="alert"
                    >
                      {text('操作失败：', 'Action failed: ')}{actionState.message}
                    </p>
                  )}
                </section>
              )}

              {pendingAction && confirmation && (
                <div className="import-task-detail-dialog__confirm" role="alertdialog" aria-labelledby="task-action-confirm-heading">
                  <strong id="task-action-confirm-heading">
                    {confirmation.title}
                  </strong>
                  <p>{confirmation.description}</p>
                  <div>
                    <button
                      type="button"
                      disabled={actionState.status === 'submitting'}
                      onClick={() => {
                        setPendingAction(null)
                        setActionState({ status: 'idle' })
                      }}
                    >
                      {text('取消', 'Cancel')}
                    </button>
                    <button
                      type="button"
                      disabled={actionState.status === 'submitting'}
                      onClick={() => void confirmTaskAction()}
                    >
                      {actionState.status === 'submitting'
                        ? text('正在提交……', 'Submitting…')
                        : confirmation.submitLabel}
                    </button>
                  </div>
                </div>
              )}

              <ImportTaskItemsPanel
                taskId={taskId}
                refreshVersion={itemsRefreshVersion}
                onFailedCountChange={setFailedCountState}
                selectable={isAwaitingReview}
                canManage={canManage}
                selectedItemIds={selectedItemIds}
                onSelectedItemIdsChange={setSelectedItemIds}
                onReviewableTotalChange={setReviewableTotalCount}
              />

              {task.message && (
                <div className="import-task-detail-dialog__message">
                  <h3>{text('任务说明', 'Task notes')}</h3>
                  <p>{task.message}</p>
                </div>
              )}
            </div>
          )
        })()}
      </article>
    </dialog>
  )
}
