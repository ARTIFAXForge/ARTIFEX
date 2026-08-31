import { ThemedSelect } from '../../components/forms/ThemedSelect'
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from 'react'
import {
  ArrowLeft,
  Plus,
  RefreshCw,
  Trash2,
  Workflow,
} from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import {
  ResourceDrawer,
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace'
import {
  getAllDataSources,
  type DataSourceStatus,
} from '../data-sources/api'
import {
  buildDataSourceNameMap,
  resolveDataSourceName,
  type NamedDataSource,
} from '../data-sources/dataSourceNames'
import { ImportJobPostingsForm } from './ImportJobPostingsForm'
import { ImportTaskDetail } from './ImportTaskDetail'
import {
  cancelImportTasks,
  clearImportTasks,
  getImportTasks,
  type ImportReviewStatus,
  type ImportTaskPage,
  type TaskStatus,
} from './api'
import { canCancelTask } from './taskActions'
import {
  canContinueTaskPolling,
  getTaskPollingDelay,
  hasActiveImportTasks,
} from './polling'
import './ImportsPage.css'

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

const reviewStatusLabels: Record<ImportReviewStatus, string> = {
  not_required: '无需确认',
  pending: '待人工确认',
  preparing: '正在准备导入',
  approved: '已确认导入',
  rejected: '已人工放弃',
}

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
  status: DataSourceStatus
}

type ImportsPageProps = {
  source?: ImportSource
  initialTaskId?: string
  /**
   * Mirrors the server's data.manage guard on POST /imports/job-postings,
   * /rerun and /retry-failed. Reading runs and items only needs data.read.
   */
  canManage?: boolean
  onBackToDataSources?: () => void
  onTaskSelected?: (taskId: string) => void
  onTaskClosed?: () => void
}

function getErrorMessage(error: unknown): string {
  if (
    error instanceof ApiRequestError &&
    error.code === 'INVALID_RESPONSE'
  ) {
    return '导入任务数据暂不可用，请稍后重试'
  }

  if (error instanceof ApiRequestError) {
    return error.message
  }

  if (error instanceof TypeError) {
    return '导入任务暂不可用，请稍后重试'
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
    return '数据源暂不可用，请稍后重试'
  }

  if (error instanceof ApiRequestError) {
    return error.message
  }

  if (error instanceof TypeError) {
    return '数据源暂不可用，请稍后重试'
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
  initialTaskId,
  canManage = true,
  onBackToDataSources,
  onTaskSelected,
  onTaskClosed,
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
  const [localSelectedTaskId, setLocalSelectedTaskId] = useState<
    string | null
  >(initialTaskId ?? null)
  const isTaskSelectionControlled =
    onTaskSelected !== undefined && onTaskClosed !== undefined
  const selectedTaskId = isTaskSelectionControlled
    ? initialTaskId ?? null
    : localSelectedTaskId
  const backgroundRequestRef = useRef(false)
  const [isBackgroundRefreshing, setIsBackgroundRefreshing] =
    useState(false)
  const [pollingFailureCount, setPollingFailureCount] = useState(0)
  const [lastRefreshedAt, setLastRefreshedAt] = useState<Date | null>(null)
  const [isComposerOpen, setIsComposerOpen] = useState(false)
  const [isClearConfirmOpen, setIsClearConfirmOpen] = useState(false)
  const [isClearing, setIsClearing] = useState(false)
  const [clearError, setClearError] = useState('')
  const [clearFeedback, setClearFeedback] = useState('')
  const [selectedTaskIds, setSelectedTaskIds] = useState<Set<string>>(
    () => new Set(),
  )
  const [isCancelConfirmOpen, setIsCancelConfirmOpen] = useState(false)
  const [isCancelling, setIsCancelling] = useState(false)
  const [cancelError, setCancelError] = useState('')
  const [cancelFeedback, setCancelFeedback] = useState('')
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
  const pendingReviewCount = useMemo(
    () =>
      state.status === 'success'
        ? state.data.items.filter(
            (task) =>
              task.origin === 'discovery' && task.review_status === 'pending',
          ).length
        : 0,
    [state],
  )
  const cancellableTaskIds = useMemo(
    () =>
      state.status === 'success'
        ? state.data.items
            .filter((task) =>
              canCancelTask(task.status, task.origin, task.review_status),
            )
            .map((task) => task.task_id)
        : [],
    [state],
  )
  const allCancellableSelected =
    cancellableTaskIds.length > 0 &&
    cancellableTaskIds.every((taskId) => selectedTaskIds.has(taskId))

  const selectedVisibleTaskIds = useMemo(
    () =>
      new Set(
        [...selectedTaskIds].filter((taskId) =>
          cancellableTaskIds.includes(taskId),
        ),
      ),
    [cancellableTaskIds, selectedTaskIds],
  )
  const selectedTaskCount = selectedVisibleTaskIds.size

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

  function startForegroundRequest() {
    backgroundRequestRef.current = false
    setIsBackgroundRefreshing(false)
    setPollingFailureCount(0)
    setState({ status: 'loading' })
  }

  function reloadFirstPage() {
    startForegroundRequest()
    setPage(1)
    setRequestVersion(
      (currentVersion) => currentVersion + 1,
    )
  }

  function openTaskDetail(taskId: string) {
    if (isTaskSelectionControlled) {
      onTaskSelected?.(taskId)
      return
    }
    setLocalSelectedTaskId(taskId)
  }

  function closeTaskDetail() {
    if (isTaskSelectionControlled) {
      onTaskClosed?.()
      return
    }
    setLocalSelectedTaskId(null)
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

    startForegroundRequest()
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
    setIsComposerOpen(false)
    startForegroundRequest()
    setStatusFilter('')
    setSourceIdInput(scopedSourceId)
    setSourceIdFilter(scopedSourceId)
    setPage(1)
    setRequestVersion(
      (currentVersion) => currentVersion + 1,
    )
  }

  async function confirmClearHistory() {
    const controller = new AbortController()
    setIsClearing(true)
    setClearError('')

    try {
      const result = await clearImportTasks(controller.signal)
      setIsClearConfirmOpen(false)
      setClearFeedback(
        result.deleted_count > 0
          ? `已清空 ${result.deleted_count} 条运行记录。`
          : '当前没有可清空的运行记录。',
      )
      startForegroundRequest()
      setPage(1)
      setRequestVersion((version) => version + 1)
    } catch (error: unknown) {
      setClearError(getErrorMessage(error))
    } finally {
      setIsClearing(false)
    }
  }

  function requestCancelTasks(taskIds: string[]) {
    const normalizedIds = [...new Set(taskIds)]
    if (normalizedIds.length === 0) {
      return
    }
    setSelectedTaskIds(new Set(normalizedIds))
    setCancelError('')
    setCancelFeedback('')
    setIsCancelConfirmOpen(true)
  }

  function toggleAllCancellableTasks() {
    setSelectedTaskIds(
      allCancellableSelected ? new Set() : new Set(cancellableTaskIds),
    )
  }

  function toggleTaskSelection(taskId: string) {
    setSelectedTaskIds((current) => {
      const next = new Set(current)
      if (next.has(taskId)) {
        next.delete(taskId)
      } else {
        next.add(taskId)
      }
      return next
    })
  }

  async function confirmCancelTasks() {
    const taskIds = [...selectedVisibleTaskIds]
    if (taskIds.length === 0) {
      return
    }

    setIsCancelling(true)
    setCancelError('')

    try {
      const result = await cancelImportTasks({ task_ids: taskIds })
      setIsCancelConfirmOpen(false)
      setSelectedTaskIds(new Set())
      setCancelFeedback(
        result.skipped_count > 0
          ? `已取消 ${result.cancelled_count} 个导入任务，${result.skipped_count} 个任务因已结束或正在确认而跳过。`
          : `已取消 ${result.cancelled_count} 个导入任务。`,
      )
      reloadFirstPage()
    } catch (error: unknown) {
      setCancelError(getErrorMessage(error))
    } finally {
      setIsCancelling(false)
    }
  }

  return (
    <section className="resource-page imports-page" aria-labelledby="imports-heading">
      <ResourcePageHeader
        icon={Workflow}
        headingId="imports-heading"
        eyebrow={source ? '数据源导入' : '数据管理'}
        title={source ? source.name : '导入运行'}
        context={source ? (source.status === 'active' ? '启用' : '停用') : undefined}
        actions={
          source ? (
            <>
              {canManage && (
                <button
                  className="rw-button rw-button--primary"
                  type="button"
                  onClick={() => setIsComposerOpen(true)}
                >
                  <Plus size={15} aria-hidden="true" />导入岗位
                </button>
              )}
              <button className="rw-button" type="button" onClick={onBackToDataSources}>
                <ArrowLeft size={15} aria-hidden="true" />返回数据源
              </button>
            </>
          ) : canManage ? (
            <button
              className="rw-button"
              type="button"
              onClick={() => {
                setClearError('')
                setIsClearConfirmOpen(true)
              }}
            >
              <Trash2 size={15} aria-hidden="true" />清空运行记录
            </button>
          ) : undefined
        }
      />

      {clearFeedback && (
        <ResourceFeedback
          tone="success"
          action={<button className="rw-button rw-button--quiet" type="button" onClick={() => setClearFeedback('')}>知道了</button>}
        >
          {clearFeedback}
        </ResourceFeedback>
      )}

      {cancelFeedback && (
        <ResourceFeedback
          tone="success"
          action={<button className="rw-button rw-button--quiet" type="button" onClick={() => setCancelFeedback('')}>知道了</button>}
        >
          {cancelFeedback}
        </ResourceFeedback>
      )}

      <form className="rw-commandbar" onSubmit={handleFilterSubmit}>
        <label className="rw-control" htmlFor="import-task-status-filter">
          <span>运行状态</span>
          <ThemedSelect
            id="import-task-status-filter"
            value={statusFilter}
            onChange={(event) => {
              startForegroundRequest()
              setPage(1)
              setStatusFilter(event.target.value as TaskStatus | '')
            }}
          >
            <option value="">全部状态</option>
            {taskStatusOrder.map((taskStatus) => (
              <option key={taskStatus} value={taskStatus}>{taskStatusLabels[taskStatus]}</option>
            ))}
          </ThemedSelect>
        </label>
        {!source && (
          <label className="rw-control rw-control--wide" htmlFor="import-task-source-filter">
            <span>数据源名称</span>
            <ThemedSelect
              id="import-task-source-filter"
              value={sourceIdInput}
              onChange={(event) => setSourceIdInput(event.target.value)}
              disabled={dataSourceCatalog.status !== 'success'}
            >
              <option value="">
                {dataSourceCatalog.status === 'loading'
                  ? '正在加载数据源……'
                  : dataSourceCatalog.status === 'error'
                    ? '数据源名称暂不可用'
                    : '全部数据源'}
              </option>
              {dataSourceCatalog.status === 'success' && dataSourceCatalog.data.map((item) => (
                <option key={item.source_id} value={item.source_id}>{item.name}</option>
              ))}
            </ThemedSelect>
          </label>
        )}
        {!source && sourceIdFilter && (
          <button
            className="rw-button rw-button--quiet"
            type="button"
            onClick={() => {
              setSourceIdInput('')
              setSourceIdFilter('')
              reloadFirstPage()
            }}
          >
            清除来源
          </button>
        )}
        <button className="rw-button" type="submit">应用</button>
      </form>

      {!source && dataSourceCatalog.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="来源名称暂不可用"
          action={<button className="rw-button" type="button" onClick={reloadDataSourceCatalog}>重试目录</button>}
        >
          {dataSourceCatalog.message}。运行列表仍可正常展示。
        </ResourceFeedback>
      )}

      {state.status === 'loading' && (
        <ResourceFeedback tone="loading">正在读取导入运行……</ResourceFeedback>
      )}

      {state.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="导入运行不可用"
          action={
            <button className="rw-button" type="button" onClick={reloadFirstPage}>
              <RefreshCw size={15} aria-hidden="true" />重新加载
            </button>
          }
        >
          {state.message}
        </ResourceFeedback>
      )}

      {state.status === 'success' && (
        <>
          {pendingReviewCount > 0 && (
            <ResourceFeedback
              tone="notice"
              title={`${pendingReviewCount} 个数据源有岗位发现结果待确认`}
            >
              可分批导入已选岗位，未选岗位继续保留；也可一次全部导入或全部不导入。
            </ResourceFeedback>
          )}
          {hasActiveTasks && (
            <ResourceFeedback
              tone="notice"
              title={isBackgroundRefreshing ? '正在同步活动运行' : '活动运行自动同步中'}
              action={<button className="rw-button rw-button--quiet" type="button" onClick={reloadFirstPage}>立即刷新</button>}
            >
              {!canContinueTaskPolling(pollingFailureCount)
                ? '连续失败后已暂停自动刷新，请手动重试。'
                : pollingFailureCount > 0
                  ? `自动刷新失败 ${pollingFailureCount} 次，已进入退避重试。`
                  : lastRefreshedAt
                    ? `最近更新 ${lastRefreshedAt.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`
                    : '仅 pending / running 状态会触发自动刷新。'}
            </ResourceFeedback>
          )}

          {state.data.items.length === 0 ? (
            <ResourceEmpty
              title="当前视图没有导入运行"
              description={
                !canManage
                  ? '调整运行状态或筛选条件后重试。'
                  : source
                    ? '创建一次真实导入，或调整运行状态。'
                    : '从数据源发起导入，或调整当前筛选条件。'
              }
            />
          ) : (
            <>
              {canManage && cancellableTaskIds.length > 0 && (
                <div className="imports-bulk-toolbar" role="group" aria-label="批量取消导入任务">
                  <label className="imports-task-select imports-task-select--all">
                    <input
                      type="checkbox"
                      aria-label="全选当前页可取消任务"
                      checked={allCancellableSelected}
                      onChange={toggleAllCancellableTasks}
                    />
                    <span>
                      {allCancellableSelected
                        ? '已全选当前页可取消任务'
                        : `选择当前页可取消任务（${cancellableTaskIds.length}）`}
                    </span>
                  </label>
                  <span className="imports-bulk-toolbar__count">
                    已选 {selectedTaskCount} 个
                  </span>
                  <button
                    className="rw-button rw-button--quiet"
                    type="button"
                    disabled={selectedTaskCount === 0}
                    onClick={() => requestCancelTasks([...selectedVisibleTaskIds])}
                  >
                    批量取消
                  </button>
                </div>
              )}
              <div className="rw-run-list" aria-label="导入运行列表">
              {state.data.items.map((task) => {
                const progressPercent = getProgressPercent(task.progress)
                const isDiscoveryTask = task.origin === 'discovery'
                const isAwaitingReview =
                  isDiscoveryTask && task.review_status === 'pending'
                const isCancellable = canCancelTask(
                  task.status,
                  task.origin,
                  task.review_status,
                )
                const sourceName = resolveDataSourceName(dataSourceNames, task.source_id)
                const resolvedSourceName = sourceName ?? (
                  dataSourceCatalog.status === 'loading'
                    ? '来源名称加载中'
                    : dataSourceCatalog.status === 'error'
                      ? '来源目录不可用'
                      : '未知数据源'
                )

                return (
                  <article className="rw-run-card" key={task.task_id}>
                    <div className="rw-run-card__identity">
                      {canManage && isCancellable && (
                        <label className="imports-task-select">
                          <input
                            type="checkbox"
                            aria-label={`选择${resolvedSourceName}导入任务`}
                            checked={selectedVisibleTaskIds.has(task.task_id)}
                            onChange={() => toggleTaskSelection(task.task_id)}
                          />
                          <span>选择任务</span>
                        </label>
                      )}
                      <strong>{resolvedSourceName}</strong>
                      <small>
                        {isDiscoveryTask
                          ? `岗位发现结果 · 汇总 ${task.discovery_run_count} 次发现`
                          : '岗位导入'}
                        {' · '}{formatDateTime(task.updated_at)}
                      </small>
                      {task.message && <small>{task.message}</small>}
                    </div>
                    <div className="rw-run-card__state">
                      <span className={`rw-pill rw-pill--${task.status}`}>
                        {isDiscoveryTask
                          ? task.review_status === 'approved'
                            ? taskStatusLabels[task.status]
                            : reviewStatusLabels[task.review_status]
                          : taskStatusLabels[task.status]}
                      </span>
                      {isAwaitingReview ? (
                        <strong>默认导入 0 条</strong>
                      ) : (
                        <div className="rw-run-card__progress">
                          <progress value={progressPercent} max={100}>{progressPercent}%</progress>
                          <strong>{progressPercent}%</strong>
                        </div>
                      )}
                    </div>
                    <dl className="rw-run-metrics rw-run-card__metrics">
                      <div><dt>待处理</dt><dd>{task.pending_count}</dd></div>
                      <div><dt>处理</dt><dd>{task.processed_count}</dd></div>
                      <div><dt>失败</dt><dd>{task.failed_count}</dd></div>
                    </dl>
                    <div className="imports-task-actions">
                      <button className="rw-button" type="button" onClick={() => openTaskDetail(task.task_id)}>
                        {isAwaitingReview ? '审批岗位' : '查看运行'}
                      </button>
                      {canManage && isCancellable && (
                        <button
                          className="rw-button rw-button--quiet"
                          type="button"
                          onClick={() => requestCancelTasks([task.task_id])}
                        >
                          取消任务
                        </button>
                      )}
                    </div>
                  </article>
                )
              })}
              </div>
            </>
          )}

          {state.data.total > 0 && (
            <ResourcePagination
              page={state.data.page}
              total={state.data.total}
              hasNext={state.data.has_next}
              label="导入运行分页"
              onPrevious={() => {
                startForegroundRequest()
                setPage((currentPage) => Math.max(1, currentPage - 1))
              }}
              onNext={() => {
                startForegroundRequest()
                setPage((currentPage) => currentPage + 1)
              }}
            />
          )}
        </>
      )}

      {source && isComposerOpen && (
        <ResourceDrawer
          eyebrow="新建导入"
          title="创建岗位导入"
          description={`数据源已锁定为 ${source.name}。`}
          onClose={() => setIsComposerOpen(false)}
          className="rw-drawer--import"
        >
          <ImportJobPostingsForm
            key={source.source_id}
            source={source}
            onAccepted={handleImportAccepted}
          />
        </ResourceDrawer>
      )}

      {!source && isClearConfirmOpen && (
        <ResourceDrawer
          eyebrow="确认操作"
          title="清空运行记录"
          description="确认后将清空当前工作区的导入运行历史。"
          onClose={() => {
            if (!isClearing) setIsClearConfirmOpen(false)
          }}
          className="rw-drawer--compact"
        >
          <div className="imports-clear-confirm">
            {clearError && <p className="imports-clear-confirm__error" role="alert">清空失败：{clearError}</p>}
            <footer>
              <button className="rw-button" type="button" disabled={isClearing} onClick={() => setIsClearConfirmOpen(false)}>取消</button>
              <button className="rw-button rw-button--primary" type="button" disabled={isClearing} onClick={() => { void confirmClearHistory() }}>
                {isClearing ? '正在清空……' : '确认清空'}
              </button>
            </footer>
          </div>
        </ResourceDrawer>
      )}

      {canManage && isCancelConfirmOpen && (
        <ResourceDrawer
          eyebrow="确认操作"
          title={`取消 ${selectedTaskCount} 个导入任务`}
          description="取消后，未开始和正在处理的岗位都不会继续导入；已完成的条目保持不变。"
          onClose={() => {
            if (!isCancelling) setIsCancelConfirmOpen(false)
          }}
          className="rw-drawer--compact"
        >
          <div className="imports-cancel-confirm">
            {cancelError && <p className="imports-cancel-confirm__error" role="alert">取消失败：{cancelError}</p>}
            <footer>
              <button className="rw-button" type="button" disabled={isCancelling} onClick={() => setIsCancelConfirmOpen(false)}>返回</button>
              <button className="rw-button rw-button--primary" type="button" disabled={isCancelling} onClick={() => { void confirmCancelTasks() }}>
                {isCancelling ? '正在取消……' : '确认取消'}
              </button>
            </footer>
          </div>
        </ResourceDrawer>
      )}

      {selectedTaskId && (
        <ImportTaskDetail
          key={selectedTaskId}
          taskId={selectedTaskId}
          canManage={canManage}
          onClose={closeTaskDetail}
          onTaskCreated={(task) => {
            reloadFirstPage()
            openTaskDetail(task.task_id)
          }}
          onTaskUpdated={reloadFirstPage}
        />
      )}
    </section>
  )
}
