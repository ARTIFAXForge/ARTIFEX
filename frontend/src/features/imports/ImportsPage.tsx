import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from 'react'
import {
  ApiRequestError,
  formatApiRequestError,
} from '../../api/client'
import { getAllDataSources } from '../data-sources/api'
import {
  buildDataSourceNameMap,
  resolveDataSourceName,
  type NamedDataSource,
} from '../data-sources/dataSourceNames'
import { ImportJobPostingsForm } from './ImportJobPostingsForm'
import { ImportTaskDetail } from './ImportTaskDetail'
import {
  getImportTasks,
  type ImportTaskPage,
  type TaskStatus,
} from './api'
import {
  canContinueTaskPolling,
  getTaskPollingDelay,
  hasActiveImportTasks,
} from './polling'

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

type DataSourceCatalogState =
  | { status: 'loading' }
  | { status: 'success'; data: NamedDataSource[] }
  | { status: 'error'; message: string }

type ImportSource = {
  source_id: string
  name: string
  status: 'active' | 'inactive'
}

type ImportsPageProps = {
  source?: ImportSource
  onBackToDataSources?: () => void
  onOpenDataSources?: () => void
}

function getErrorMessage(error: unknown): string {
  if (
    error instanceof ApiRequestError &&
    error.code === 'INVALID_RESPONSE'
  ) {
    return '导入任务服务返回了无法识别的数据，请联系后端确认接口格式'
  }

  if (error instanceof ApiRequestError) {
    return formatApiRequestError(error)
  }

  if (error instanceof TypeError) {
    return '无法连接导入任务服务，请确认 Mock 或后端服务已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '加载导入任务时发生未知错误'
}

function getDataSourceCatalogErrorMessage(error: unknown): string {
  if (
    error instanceof ApiRequestError &&
    error.code === 'INVALID_RESPONSE'
  ) {
    return '数据源服务返回了无法识别的数据，请联系后端确认接口格式'
  }

  if (error instanceof ApiRequestError) {
    return formatApiRequestError(error)
  }

  if (error instanceof TypeError) {
    return '无法连接数据源服务，请确认 Mock 或后端服务已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '加载数据源名称时发生未知错误'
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

export function ImportsPage({
  source,
  onBackToDataSources,
  onOpenDataSources,
}: ImportsPageProps) {
  const scopedSourceId = source?.source_id ?? ''
  const [statusFilter, setStatusFilter] =
    useState<TaskStatus | ''>('')
  const [sourceIdInput, setSourceIdInput] =
    useState(scopedSourceId)
  const [sourceIdFilter, setSourceIdFilter] =
    useState(scopedSourceId)
  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [
    dataSourceCatalogRequestVersion,
    setDataSourceCatalogRequestVersion,
  ] = useState(0)
  const [selectedTaskId, setSelectedTaskId] = useState<
    string | null
  >(null)
  const backgroundRequestRef = useRef(false)
  const [isBackgroundRefreshing, setIsBackgroundRefreshing] =
    useState(false)
  const [pollingFailureCount, setPollingFailureCount] = useState(0)
  const [lastRefreshedAt, setLastRefreshedAt] = useState<Date | null>(null)
  const [state, setState] = useState<ImportTasksState>({
    status: 'loading',
  })
  const [dataSourceCatalog, setDataSourceCatalog] =
    useState<DataSourceCatalogState>(
      source
        ? { status: 'success', data: [source] }
        : { status: 'loading' },
    )

  useEffect(() => {
    if (source) {
      return
    }

    const controller = new AbortController()

    void getAllDataSources(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setDataSourceCatalog({ status: 'success', data })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setDataSourceCatalog({
            status: 'error',
            message: getDataSourceCatalogErrorMessage(error),
          })
        }
      })

    return () => controller.abort()
  }, [dataSourceCatalogRequestVersion, source])

  useEffect(() => {
    const controller = new AbortController()
    const isBackgroundRequest = backgroundRequestRef.current

    void getImportTasks({
      page,
      status: statusFilter || undefined,
      sourceId: sourceIdFilter || undefined,
      signal: controller.signal,
    })
      .then((data) => {
        if (controller.signal.aborted) {
          return
        }

        setState({
          status: 'success',
          data,
        })
        setLastRefreshedAt(new Date())
        setPollingFailureCount(0)
        setIsBackgroundRefreshing(false)
        backgroundRequestRef.current = false
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return
        }

        if (isBackgroundRequest) {
          setPollingFailureCount((count) => count + 1)
          setIsBackgroundRefreshing(false)
          backgroundRequestRef.current = false
        } else {
          setState({
            status: 'error',
            message: getErrorMessage(error),
          })
        }
      })

    return () => {
      controller.abort()
    }
  }, [page, requestVersion, sourceIdFilter, statusFilter])

  const hasActiveTasks = useMemo(
    () =>
      state.status === 'success' &&
      hasActiveImportTasks(state.data.items),
    [state],
  )

  const dataSourceNames = useMemo(
    () =>
      dataSourceCatalog.status === 'success'
        ? buildDataSourceNameMap(dataSourceCatalog.data)
        : new Map<string, string>(),
    [dataSourceCatalog],
  )

  useEffect(() => {
    if (
      !hasActiveTasks ||
      isBackgroundRefreshing ||
      !canContinueTaskPolling(pollingFailureCount)
    ) {
      return
    }

    let timerId: number | null = null

    const triggerRefresh = () => {
      if (document.visibilityState !== 'visible') {
        return
      }

      backgroundRequestRef.current = true
      setIsBackgroundRefreshing(true)
      setRequestVersion((version) => version + 1)
    }

    const scheduleRefresh = () => {
      timerId = window.setTimeout(
        triggerRefresh,
        getTaskPollingDelay(pollingFailureCount),
      )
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
      scheduleRefresh()
    }
    document.addEventListener('visibilitychange', handleVisibilityChange)

    return () => {
      if (timerId !== null) {
        window.clearTimeout(timerId)
      }
      document.removeEventListener('visibilitychange', handleVisibilityChange)
    }
  }, [hasActiveTasks, isBackgroundRefreshing, pollingFailureCount])

  function reloadFirstPage() {
    backgroundRequestRef.current = false
    setIsBackgroundRefreshing(false)
    setPollingFailureCount(0)
    setState({ status: 'loading' })
    setPage(1)
    setRequestVersion(
      (currentVersion) => currentVersion + 1,
    )
  }

  function reloadDataSourceCatalog() {
    setDataSourceCatalog({ status: 'loading' })
    setDataSourceCatalogRequestVersion(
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

  function handleImportAccepted() {
    setState({ status: 'loading' })
    setStatusFilter('')
    setSourceIdInput(scopedSourceId)
    setSourceIdFilter(scopedSourceId)
    setPage(1)
    setRequestVersion(
      (currentVersion) => currentVersion + 1,
    )
  }

  return (
    <section
      className="workspace-page imports-page"
      aria-labelledby="imports-heading"
    >
      {source ? (
        <header className="workspace-page__header source-imports-header">
          <div>
            <p>数据接入</p>
            <h2 id="imports-heading">{source.name}</h2>
            <p>
              在当前数据源下录入岗位，并查看其全部导入任务。
            </p>
          </div>
          <div className="source-imports-header__tools">
            <span className="source-imports-header__id">
              <small>数据源 ID</small>
              <code>{source.source_id}</code>
            </span>
            <span
              className={
                'data-source-status ' +
                `data-source-status--${source.status}`
              }
            >
              {source.status === 'active' ? '启用' : '停用'}
            </span>
            <button
              type="button"
              onClick={onBackToDataSources}
            >
              返回数据源
            </button>
          </div>
        </header>
      ) : (
        <header className="workspace-page__header">
          <p>任务监控</p>
          <h2 id="imports-heading">任务中心</h2>
          <p>
            跨数据源跟踪岗位 JD 的接收、处理进度和异常情况。
          </p>
        </header>
      )}

      {source ? (
        <ImportJobPostingsForm
          key={source.source_id}
          source={source}
          onAccepted={handleImportAccepted}
        />
      ) : (
        <section className="workspace-panel import-task-center-notice">
          <div>
            <strong>导入任务从数据源发起</strong>
            <p>
              选择目标数据源后再录入岗位，系统会自动锁定来源并关联任务。
            </p>
          </div>
          <button type="button" onClick={onOpenDataSources}>
            前往数据源
          </button>
        </section>
      )}

      <form
        className={
          'workspace-panel import-task-filters' +
          (source ? ' import-task-filters--scoped' : '')
        }
        onSubmit={handleFilterSubmit}
      >
        <div className="workspace-toolbar__lead import-task-filters__heading">
          <div>
            <strong>任务筛选</strong>
            <small>
              {source
                ? `当前范围：${source.name}`
                : '按状态与数据源定位'}
            </small>
          </div>
        </div>
        <div className="import-task-filters__field">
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

        {!source && (
          <div className="import-task-filters__field">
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
        )}

        <button type="submit">应用筛选</button>
      </form>

      {!source && sourceIdFilter ? (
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
      ) : null}

      {!source && dataSourceCatalog.status === 'error' && (
        <div className="import-task-catalog-warning" role="alert">
          <div>
            <strong>数据源名称加载失败</strong>
            <p>
              {dataSourceCatalog.message}。任务列表仍可正常查看，重试成功后会自动替换占位提示。
            </p>
          </div>
          <button type="button" onClick={reloadDataSourceCatalog}>
            重试名称加载
          </button>
        </div>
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
          {hasActiveTasks && (
            <div className="import-task-polling-status" role="status">
              <span>
                {isBackgroundRefreshing
                  ? '正在自动刷新活动任务……'
                  : !canContinueTaskPolling(pollingFailureCount)
                    ? '自动刷新已暂停，请手动重试'
                    : pollingFailureCount > 0
                      ? `自动刷新失败 ${pollingFailureCount} 次，正在退避重试`
                      : `活动任务自动刷新中${
                          lastRefreshedAt
                            ? ` · 最近更新 ${lastRefreshedAt.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`
                            : ''
                        }`}
              </span>
              <button type="button" onClick={reloadFirstPage}>立即刷新</button>
            </div>
          )}
          {state.data.items.length === 0 ? (
            <div className="import-task-empty">
              <h3>暂无符合条件的导入任务</h3>
              <p>
                {source
                  ? '使用上方单条录入或批量导入创建任务，或调整状态筛选。'
                  : '请从数据源列表进入“管理导入”创建任务，或调整当前筛选条件。'}
              </p>
            </div>
          ) : (
            <>
              <div className="workspace-panel resource-table-panel">
                <div className="resource-table-panel__header">
                  <div>
                    <h3>任务列表</h3>
                    <p>跟踪接收、处理进度与结果统计</p>
                  </div>
                  <span className="resource-table-panel__count">
                    {state.data.total} 项
                  </span>
                </div>

                <div className="resource-table-shell">
                  <table className="resource-table import-task-table">
                    <thead>
                      <tr>
                        <th scope="col">任务</th>
                        <th scope="col">数据源</th>
                        <th scope="col">状态</th>
                        <th scope="col">处理进度</th>
                        <th scope="col">处理统计</th>
                        <th scope="col">更新时间</th>
                        <th scope="col">操作</th>
                      </tr>
                    </thead>
                    <tbody>
                      {state.data.items.map((task) => {
                        const progressPercent =
                          getProgressPercent(task.progress)
                        const sourceName = resolveDataSourceName(
                          dataSourceNames,
                          task.source_id,
                        )

                        return (
                          <tr key={task.task_id}>
                            <td data-label="任务">
                              <div className="resource-table__primary">
                                <strong>岗位 JD 导入</strong>
                                <span>
                                  {task.message ??
                                    '任务暂时没有补充说明'}
                                </span>
                              </div>
                            </td>
                            <td data-label="数据源">
                              <span>
                                {sourceName ??
                                  (dataSourceCatalog.status === 'loading'
                                    ? '名称加载中…'
                                    : dataSourceCatalog.status === 'error'
                                      ? '目录加载失败'
                                      : '名称暂不可用')}
                              </span>
                            </td>
                            <td data-label="状态">
                              <span
                                className={
                                  'import-task-status ' +
                                  `import-task-status--${task.status}`
                                }
                              >
                                {taskStatusLabels[task.status]}
                              </span>
                            </td>
                            <td data-label="处理进度">
                              <div className="import-task-progress">
                                <div>
                                  <span>进度</span>
                                  <strong>{progressPercent}%</strong>
                                </div>
                                <progress
                                  value={progressPercent}
                                  max={100}
                                >
                                  {progressPercent}%
                                </progress>
                              </div>
                            </td>
                            <td data-label="处理统计">
                              <dl className="import-task-metrics">
                                <div>
                                  <dt>接收</dt>
                                  <dd>{task.accepted_count}</dd>
                                </div>
                                <div>
                                  <dt>处理</dt>
                                  <dd>{task.processed_count}</dd>
                                </div>
                                <div>
                                  <dt>拒绝</dt>
                                  <dd>{task.rejected_count}</dd>
                                </div>
                                <div>
                                  <dt>失败</dt>
                                  <dd>{task.failed_count}</dd>
                                </div>
                              </dl>
                            </td>
                            <td data-label="更新时间">
                              {formatDateTime(task.updated_at)}
                            </td>
                            <td data-label="操作">
                              <button
                                className="resource-table__action"
                                type="button"
                                onClick={() => {
                                  setSelectedTaskId(task.task_id)
                                }}
                              >
                                查看详情
                              </button>
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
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
          key={selectedTaskId}
          taskId={selectedTaskId}
          onClose={() => {
            setSelectedTaskId(null)
          }}
          onTaskCreated={(task) => {
            reloadFirstPage()
            setSelectedTaskId(task.task_id)
          }}
        />
      )}
    </section>
  )
}
