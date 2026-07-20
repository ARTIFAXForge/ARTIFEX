import { useEffect, useRef, useState } from 'react'
import { ApiRequestError } from '../../api/client'
import {
  getImportTask,
  type ImportTaskDetail as ImportTaskDetailData,
  type TaskStatus,
} from './api'

const taskStatusLabels: Record<TaskStatus, string> = {
  pending: '等待处理',
  running: '处理中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

type ImportTaskDetailProps = {
  taskId: string
  onClose: () => void
}

type DetailState =
  | { status: 'loading' }
  | { status: 'success'; data: ImportTaskDetailData }
  | { status: 'error'; message: string }

function getErrorMessage(error: unknown): string {
  if (
    error instanceof ApiRequestError &&
    error.status === 404
  ) {
    return '没有找到该导入任务，它可能已被删除或任务编号已经失效'
  }

  if (
    error instanceof ApiRequestError &&
    error.code === 'INVALID_RESPONSE'
  ) {
    return '任务详情服务返回了无法识别的数据，请联系后端确认接口格式'
  }

  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) {
    return '无法连接任务详情服务，请确认共享 Mock 或后端服务已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '加载任务详情时发生未知错误'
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
  onClose,
}: ImportTaskDetailProps) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const [requestVersion, setRequestVersion] = useState(0)
  const [state, setState] = useState<DetailState>({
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

    void getImportTask(taskId, controller.signal)
      .then((data) => {
        setState({ status: 'success', data })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return
        }

        setState({
          status: 'error',
          message: getErrorMessage(error),
        })
      })

    return () => {
      controller.abort()
    }
  }, [requestVersion, taskId])

  const closeDialog = () => {
    dialogRef.current?.close()
  }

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
            <h2 id="import-task-detail-heading">
              岗位 JD 导入
            </h2>
          </div>
          <button type="button" onClick={closeDialog}>
            关闭
          </button>
        </header>

        <p className="import-task-detail-dialog__task-id">
          任务编号：<code>{taskId}</code>
        </p>

        {state.status === 'loading' && (
          <p role="status">正在加载任务详情……</p>
        )}

        {state.status === 'error' && (
          <div className="import-task-detail-dialog__error">
            <p role="alert">
              无法加载任务详情：{state.message}
            </p>
            <button
              type="button"
              onClick={() => {
                setState({ status: 'loading' })
                setRequestVersion(
                  (currentVersion) => currentVersion + 1,
                )
              }}
            >
              重新加载
            </button>
          </div>
        )}

        {state.status === 'success' && (() => {
          const task = state.data
          const progressPercent = getProgressPercent(
            task.progress,
          )
          const hasResult =
            task.result && Object.keys(task.result).length > 0

          return (
            <div className="import-task-detail-dialog__content">
              <div className="import-task-detail-dialog__summary">
                <span
                  className={
                    'import-task-status ' +
                    `import-task-status--${task.status}`
                  }
                >
                  {taskStatusLabels[task.status]}
                </span>
                <strong>{progressPercent}%</strong>
              </div>

              <progress value={progressPercent} max={100}>
                {progressPercent}%
              </progress>

              <dl className="import-task-detail-dialog__metadata">
                <div>
                  <dt>任务类型</dt>
                  <dd>岗位 JD 导入</dd>
                </div>
                <div>
                  <dt>结果编号</dt>
                  <dd>{task.result_id ?? '暂未生成'}</dd>
                </div>
                <div>
                  <dt>创建时间</dt>
                  <dd>{formatDateTime(task.created_at)}</dd>
                </div>
                <div>
                  <dt>更新时间</dt>
                  <dd>{formatDateTime(task.updated_at)}</dd>
                </div>
              </dl>

              <div className="import-task-detail-dialog__message">
                <h3>任务说明</h3>
                <p>{task.message ?? '任务暂时没有补充说明'}</p>
              </div>

              <div className="import-task-detail-dialog__result">
                <h3>任务结果</h3>
                {hasResult ? (
                  <pre>{JSON.stringify(task.result, null, 2)}</pre>
                ) : (
                  <p>当前任务尚未返回结构化结果。</p>
                )}
              </div>
            </div>
          )
        })()}
      </article>
    </dialog>
  )
}
