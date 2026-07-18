import {
  useEffect,
  useState,
  type FormEvent,
} from 'react'
import { ApiRequestError } from '../../api/client'
import { ImportJobPostingsForm } from './ImportJobPostingsForm'
import { ImportTaskDetail } from './ImportTaskDetail'
import {
  getImportTasks,
  type ImportTaskPage,
  type TaskStatus,
} from './api'

const taskStatusLabels: Record<TaskStatus, string> = {
  pending: '等待处理',
  running: '处理中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

const taskStatusOrder: TaskStatus[] = [
  'pending',
  'running',
  'succeeded',
  'failed',
  'cancelled',
]

type ImportTasksState =
  | { status: 'loading' }
  | { status: 'success'; data: ImportTaskPage }
  | { status: 'error'; message: string }

function getErrorMessage(error: unknown): string {
  if (
    error instanceof ApiRequestError &&
    error.code === 'INVALID_RESPONSE'
  ) {
    return '导入任务服务返回了无法识别的数据，请联系后端确认接口格式'
  }

  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) {
    return '无法连接导入任务服务，请确认 Mock 或后端服务已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '加载导入任务时发生未知错误'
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

export function ImportsPage() {
  const [statusFilter, setStatusFilter] =
    useState<TaskStatus | ''>('')
  const [sourceIdInput, setSourceIdInput] = useState('')
  const [sourceIdFilter, setSourceIdFilter] = useState('')
  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [selectedTaskId, setSelectedTaskId] = useState<
    string | null
  >(null)
  const [state, setState] = useState<ImportTasksState>({
    status: 'loading',
  })

  useEffect(() => {
    const controller = new AbortController()

    void getImportTasks({
      page,
      status: statusFilter || undefined,
      sourceId: sourceIdFilter || undefined,
      signal: controller.signal,
    })
      .then((data) => {
        setState({
          status: 'success',
          data,
        })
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
  }, [page, requestVersion, sourceIdFilter, statusFilter])

  function reloadFirstPage() {
    setState({ status: 'loading' })
    setPage(1)
    setRequestVersion(
      (currentVersion) => currentVersion + 1,
    )
  }

  function handleFilterSubmit(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault()
    const normalizedSourceId = sourceIdInput.trim()

    setState({ status: 'loading' })
    setPage(1)

    if (normalizedSourceId === sourceIdFilter) {
      setRequestVersion(
        (currentVersion) => currentVersion + 1,
      )
      return
    }

    setSourceIdFilter(normalizedSourceId)
  }

  function handleImportAccepted(sourceId: string) {
    setState({ status: 'loading' })
    setStatusFilter('')
    setSourceIdInput(sourceId)
    setSourceIdFilter(sourceId)
    setPage(1)
    setRequestVersion(
      (currentVersion) => currentVersion + 1,
    )
  }

  return (
    <section aria-labelledby="imports-heading">
      <header>
        <p>数据导入</p>
        <h2 id="imports-heading">导入任务</h2>
        <p>
          跟踪岗位 JD 数据的接收、处理进度和异常情况。
        </p>
      </header>

      <ImportJobPostingsForm
        onAccepted={handleImportAccepted}
      />

      <form
        className="import-task-filters"
        onSubmit={handleFilterSubmit}
      >
        <div>
          <label htmlFor="import-task-status-filter">
            任务状态
          </label>
          <select
            id="import-task-status-filter"
            value={statusFilter}
            onChange={(event) => {
              setState({ status: 'loading' })
              setPage(1)
              setStatusFilter(
                event.target.value as TaskStatus | '',
              )
            }}
          >
            <option value="">全部状态</option>
            {taskStatusOrder.map((taskStatus) => (
              <option key={taskStatus} value={taskStatus}>
                {taskStatusLabels[taskStatus]}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="import-task-source-filter">
            数据源 ID
          </label>
          <input
            id="import-task-source-filter"
            value={sourceIdInput}
            onChange={(event) => {
              setSourceIdInput(event.target.value)
            }}
            placeholder="例如 src_job_board_001"
          />
        </div>

        <button type="submit">应用筛选</button>
      </form>

      {sourceIdFilter && (
        <p className="import-task-filter-summary">
          当前数据源：<code>{sourceIdFilter}</code>
          <button
            type="button"
            onClick={() => {
              setSourceIdInput('')
              setSourceIdFilter('')
              reloadFirstPage()
            }}
          >
            清除
          </button>
        </p>
      )}

      {state.status === 'loading' && (
        <p role="status">正在加载导入任务……</p>
      )}

      {state.status === 'error' && (
        <div className="import-task-error">
          <p role="alert">
            无法加载导入任务：{state.message}
          </p>
          <button
            type="button"
            onClick={reloadFirstPage}
          >
            重新加载
          </button>
        </div>
      )}

      {state.status === 'success' && (
        <>
          {state.data.items.length === 0 ? (
            <div className="import-task-empty">
              <h3>暂无符合条件的导入任务</h3>
              <p>
                请使用上方 JD 导入表单创建任务，或调整当前筛选条件。
              </p>
            </div>
          ) : (
            <>
              <p>共 {state.data.total} 个导入任务</p>
              <ul className="import-task-list">
                {state.data.items.map((task) => {
                  const progressPercent =
                    getProgressPercent(task.progress)

                  return (
                    <li key={task.task_id}>
                      <article>
                        <header className="import-task-card__header">
                          <div>
                            <p>{task.task_id}</p>
                            <h3>岗位 JD 导入</h3>
                          </div>
                          <span
                            className={
                              'import-task-status ' +
                              `import-task-status--${task.status}`
                            }
                          >
                            {taskStatusLabels[task.status]}
                          </span>
                        </header>

                        <div className="import-task-progress">
                          <div>
                            <span>处理进度</span>
                            <strong>{progressPercent}%</strong>
                          </div>
                          <progress
                            value={progressPercent}
                            max={100}
                          >
                            {progressPercent}%
                          </progress>
                        </div>

                        <dl className="import-task-metrics">
                          <div>
                            <dt>已接收</dt>
                            <dd>{task.accepted_count}</dd>
                          </div>
                          <div>
                            <dt>已拒绝</dt>
                            <dd>{task.rejected_count}</dd>
                          </div>
                          <div>
                            <dt>已处理</dt>
                            <dd>{task.processed_count}</dd>
                          </div>
                          <div>
                            <dt>失败</dt>
                            <dd>{task.failed_count}</dd>
                          </div>
                        </dl>

                        <p>
                          数据源：<code>{task.source_id}</code>
                        </p>
                        <p>
                          {task.message ?? '任务暂时没有补充说明'}
                        </p>
                        <p>
                          更新时间：{formatDateTime(task.updated_at)}
                        </p>
                        <div className="import-task-card__actions">
                          <button
                            type="button"
                            onClick={() => {
                              setSelectedTaskId(task.task_id)
                            }}
                          >
                            查看详情
                          </button>
                        </div>
                      </article>
                    </li>
                  )
                })}
              </ul>
            </>
          )}

          {state.data.total > 0 && (
            <nav
              className="import-task-pagination"
              aria-label="导入任务分页"
            >
              <button
                type="button"
                disabled={page === 1}
                onClick={() => {
                  setState({ status: 'loading' })
                  setPage((currentPage) =>
                    Math.max(1, currentPage - 1),
                  )
                }}
              >
                上一页
              </button>
              <span>第 {state.data.page} 页</span>
              <button
                type="button"
                disabled={!state.data.has_next}
                onClick={() => {
                  setState({ status: 'loading' })
                  setPage(
                    (currentPage) => currentPage + 1,
                  )
                }}
              >
                下一页
              </button>
            </nav>
          )}
        </>
      )}

      {selectedTaskId && (
        <ImportTaskDetail
          taskId={selectedTaskId}
          onClose={() => {
            setSelectedTaskId(null)
          }}
        />
      )}
    </section>
  )
}
