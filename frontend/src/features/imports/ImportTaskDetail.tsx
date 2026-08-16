import { useEffect, useRef, useState } from 'react'
import { ApiRequestError } from '../../api/client'
import {
  getImportTask,
  rerunImportTask,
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
  canRerunTask,
  canRetryFailedItems,
} from './taskActions'
import {
  canContinueTaskPolling,
  getTaskPollingDelay,
  isActiveTaskStatus,
} from './polling'
import './ImportTaskDetail.css'

const taskStatusLabels: Record<TaskStatus, string> = {
  pending: '等待处理',
  running: '处理中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

type ImportTaskDetailProps = {
  taskId: string
  /** Mirrors the server's data.manage guard on /rerun and /retry-failed. */
  canManage?: boolean
  onClose: () => void
  onTaskCreated: (task: ImportTaskAccepted) => void
}

type DetailState =
  | { status: 'loading' }
  | { status: 'success'; data: ImportTaskDetailData }
  | { status: 'error'; message: string }

type TaskAction = 'rerun' | 'retry-failed'

type ActionState =
  | { status: 'idle' }
  | { status: 'submitting'; action: TaskAction }
  | { status: 'error'; action: TaskAction; message: string }

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError && error.status === 404) {
    return '没有找到该导入任务，它可能已被删除或任务编号已经失效'
  }

  if (
    error instanceof ApiRequestError &&
    error.code === 'INVALID_RESPONSE'
  ) {
    return '服务返回了无法识别的数据，请联系后端确认接口格式'
  }

  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) {
    return '无法连接导入任务服务，请确认共享 Mock 或后端服务已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '处理导入任务时发生未知错误'
}

function formatDateTime(value: string): string {
  const date = new Date(value)

  if (Number.isNaN(date.getTime())) {
    return value
  }

  return new Intl.DateTimeFormat('zh-CN', {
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
}: ImportTaskDetailProps) {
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
          setState({ status: 'error', message: getErrorMessage(error) })
        }
      })

    return () => controller.abort()
  }, [detailRequestVersion, taskId])

  const isActiveTask =
    state.status === 'success' && isActiveTaskStatus(state.data.status)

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
        message: getErrorMessage(error),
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
            <p>导入任务详情</p>
            <h2 id="import-task-detail-heading">岗位 JD 导入</h2>
          </div>
          <button type="button" onClick={closeDialog}>关闭</button>
        </header>

        <p className="import-task-detail-dialog__task-id">
          任务编号：<code>{taskId}</code>
        </p>

        {isActiveTask && (
          <div className="import-task-detail-dialog__polling" role="status">
            <span>
              {isDetailRefreshing
                ? '正在刷新任务状态……'
                : !canContinueTaskPolling(detailPollingFailureCount)
                  ? '自动刷新已暂停'
                  : detailPollingFailureCount > 0
                    ? `刷新失败 ${detailPollingFailureCount} 次，正在退避重试`
                    : `活动任务自动刷新中${
                        detailLastRefreshedAt
                          ? ` · ${detailLastRefreshedAt.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`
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
              立即刷新
            </button>
          </div>
        )}

        {state.status === 'loading' && <p role="status">正在加载任务详情……</p>}

        {state.status === 'error' && (
          <div className="import-task-detail-dialog__error">
            <p role="alert">无法加载任务详情：{state.message}</p>
            <button
              type="button"
              onClick={() => {
                setState({ status: 'loading' })
                setDetailRequestVersion((version) => version + 1)
              }}
            >
              重新加载
            </button>
          </div>
        )}

        {state.status === 'success' && (() => {
          const task = state.data
          const progressPercent = getProgressPercent(task.progress)
          const hasResult = task.result && Object.keys(task.result).length > 0
          const canRerun = canRerunTask(task.status)
          const canRetry = canRetryFailedItems(task.status, failedItemCount)

          return (
            <div className="import-task-detail-dialog__content">
              <div className="import-task-detail-dialog__summary">
                <span className={`import-task-status import-task-status--${task.status}`}>
                  {taskStatusLabels[task.status]}
                </span>
                <strong>{progressPercent}%</strong>
              </div>

              <progress value={progressPercent} max={100}>{progressPercent}%</progress>

              <dl className="import-task-detail-dialog__metadata">
                <div><dt>任务类型</dt><dd>岗位 JD 导入</dd></div>
                <div><dt>结果编号</dt><dd>{task.result_id ?? '暂未生成'}</dd></div>
                <div><dt>创建时间</dt><dd>{formatDateTime(task.created_at)}</dd></div>
                <div><dt>更新时间</dt><dd>{formatDateTime(task.updated_at)}</dd></div>
              </dl>

              <section className="import-task-detail-dialog__actions" aria-label="任务操作">
                <div>
                  <h3>任务操作</h3>
                  <p>
                    {canManage
                      ? '操作会创建新的待处理任务，原任务和历史结果保持不变。'
                      : '当前角色为只读，仅数据管理员及以上可以重新运行或重试失败条目。'}
                  </p>
                </div>
                {canManage && (
                <div className="import-task-detail-dialog__action-buttons">
                  <button
                    type="button"
                    disabled={!canRerun || actionState.status === 'submitting'}
                    onClick={() => {
                      setActionState({ status: 'idle' })
                      setPendingAction('rerun')
                    }}
                  >
                    重新运行
                  </button>
                  <button
                    type="button"
                    disabled={!canRetry || actionState.status === 'submitting'}
                    title={
                      failedCountState.status === 'loading'
                        ? '正在检查失败条目'
                        : failedCountState.status === 'error'
                          ? '暂时无法确认失败条目'
                          : failedItemCount === 0
                            ? '当前任务没有可重试的失败条目'
                            : undefined
                    }
                    onClick={() => {
                      setActionState({ status: 'idle' })
                      setPendingAction('retry-failed')
                    }}
                  >
                    重试失败条目{failedItemCount > 0 ? `（${failedItemCount}）` : ''}
                  </button>
                </div>
                )}
                {canManage && !canRerun && <small>任务结束后才能重新运行或重试失败条目。</small>}
                {actionState.status === 'error' && (
                  <p className="import-task-detail-dialog__action-error" role="alert">
                    操作失败：{actionState.message}
                  </p>
                )}
              </section>

              {pendingAction && (
                <div className="import-task-detail-dialog__confirm" role="alertdialog" aria-labelledby="task-action-confirm-heading">
                  <strong id="task-action-confirm-heading">
                    {pendingAction === 'rerun' ? '确认重新运行任务？' : '确认重试失败条目？'}
                  </strong>
                  <p>
                    {pendingAction === 'rerun'
                      ? '系统将复制原任务中可处理的岗位数据并创建新任务。'
                      : `系统将复制 ${failedItemCount} 条可重试失败数据并创建新任务。`}
                  </p>
                  <div>
                    <button
                      type="button"
                      disabled={actionState.status === 'submitting'}
                      onClick={() => {
                        setPendingAction(null)
                        setActionState({ status: 'idle' })
                      }}
                    >
                      取消
                    </button>
                    <button
                      type="button"
                      disabled={actionState.status === 'submitting'}
                      onClick={() => void confirmTaskAction()}
                    >
                      {actionState.status === 'submitting' ? '正在创建……' : '确认创建新任务'}
                    </button>
                  </div>
                </div>
              )}

              <ImportTaskItemsPanel
                taskId={taskId}
                refreshVersion={itemsRefreshVersion}
                onFailedCountChange={setFailedCountState}
              />

              <div className="import-task-detail-dialog__message">
                <h3>任务说明</h3>
                <p>{task.message ?? '任务暂时没有补充说明'}</p>
              </div>

              <div className="import-task-detail-dialog__result">
                <h3>任务结果</h3>
                {hasResult ? <pre>{JSON.stringify(task.result, null, 2)}</pre> : <p>当前任务尚未返回结构化结果。</p>}
              </div>
            </div>
          )
        })()}
      </article>
    </dialog>
  )
}
