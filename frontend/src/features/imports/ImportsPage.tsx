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
import { useUiLanguage } from '../../i18n/uiLanguage'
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
import { ImportJobPostingsForm, type ImportAcceptedSummary } from './ImportJobPostingsForm'
import { ImportTaskDetail } from './ImportTaskDetail'
import {
  cancelImportTasks,
  clearImportTasks,
  getImportTasks,
  type ImportReviewStatus,
  type ImportTaskPage,
  type TaskStatus,
} from './api'
import { canCancelTask, shouldUseReviewStatusLabel } from './taskActions'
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
const taskStatusLabelsEnglish: Record<TaskStatus, string> = {
  pending: 'Pending', running: 'Running', succeeded: 'Completed', failed: 'Failed', cancelled: 'Cancelled',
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
const reviewStatusLabelsEnglish: Record<ImportReviewStatus, string> = {
  not_required: 'No review required', pending: 'Awaiting review', preparing: 'Preparing import',
  approved: 'Approved for import', rejected: 'Declined',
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

function getErrorMessage(error: unknown, english = false): string {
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
    return english ? 'Import tasks are temporarily unavailable. Try again later.' : '导入任务暂不可用，请稍后重试'
  }

  if (error instanceof Error) {
    return error.message
  }

  return english ? 'An unknown error occurred while loading import tasks' : '加载导入任务时发生未知错误'
}

function getDataSourceCatalogErrorMessage(error: unknown, english = false): string {
  if (
    error instanceof ApiRequestError &&
    error.code === 'INVALID_RESPONSE'
  ) {
    return english ? 'Data sources are temporarily unavailable. Try again later.' : '数据源暂不可用，请稍后重试'
  }

  if (error instanceof ApiRequestError) {
    return error.message
  }

  if (error instanceof TypeError) {
    return english ? 'Data sources are temporarily unavailable. Try again later.' : '数据源暂不可用，请稍后重试'
  }

  if (error instanceof Error) {
    return error.message
  }

  return english ? 'An unknown error occurred while loading data source names' : '加载数据源名称时发生未知错误'
}

function formatDateTime(value: string, locale: 'zh-CN' | 'en-US'): string {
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

export function ImportsPage({
  source,
  initialTaskId,
  canManage = true,
  onBackToDataSources,
  onTaskSelected,
  onTaskClosed,
}: ImportsPageProps) {
  const { english, locale, text } = useUiLanguage()
  const visibleTaskStatusLabels = english ? taskStatusLabelsEnglish : taskStatusLabels
  const visibleReviewStatusLabels = english ? reviewStatusLabelsEnglish : reviewStatusLabels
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
  const [importFeedback, setImportFeedback] = useState<{
    tone: 'success' | 'error'
    message: string
  } | null>(null)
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
            message: getDataSourceCatalogErrorMessage(error, english),
          })
        }
      })

    return () => controller.abort()
  }, [dataSourceCatalogRequestVersion, english, source])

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
            message: getErrorMessage(error, english),
          })
        }
      })

    return () => {
      controller.abort()
    }
  }, [english, page, requestVersion, sourceIdFilter, statusFilter])

  const hasActiveTasks = useMemo(
    () =>
      state.status === 'success' &&
      hasActiveImportTasks(state.data.items),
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

  function handleImportAccepted(summary: ImportAcceptedSummary) {
    // 表单里的受理摘要会随抽屉关闭同帧卸载，用户看不到有多少条被拒；改由本页展示。
    setImportFeedback({
      tone: summary.rejectedCount > 0 ? 'error' : 'success',
      message: text(
        `本次提交 ${summary.submittedCount} 条：服务已接收 ${summary.acceptedCount} 条，拒绝 ${summary.rejectedCount} 条。`,
        `Submitted ${summary.submittedCount}: accepted ${summary.acceptedCount}, rejected ${summary.rejectedCount}.`,
      ),
    })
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
          ? text(`已清空 ${result.deleted_count} 条运行记录。`, `Cleared ${result.deleted_count} run records.`)
          : text('当前没有可清空的运行记录。', 'There are no run records to clear.'),
      )
      startForegroundRequest()
      setPage(1)
      setRequestVersion((version) => version + 1)
    } catch (error: unknown) {
      setClearError(getErrorMessage(error, english))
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
        eyebrow={source ? text('数据源导入', 'Data source imports') : text('数据管理', 'Data management')}
        title={source ? source.name : text('导入运行', 'Import runs')}
        context={source ? (source.status === 'active' ? text('启用', 'Active') : text('停用', 'Inactive')) : undefined}
        actions={
          source ? (
            <>
              {canManage && (
                <button
                  className="rw-button rw-button--primary"
                  type="button"
                  onClick={() => setIsComposerOpen(true)}
                >
                  <Plus size={15} aria-hidden="true" />{text('导入岗位', 'Import jobs')}
                </button>
              )}
              <button className="rw-button" type="button" onClick={onBackToDataSources}>
                <ArrowLeft size={15} aria-hidden="true" />{text('返回数据源', 'Back to data sources')}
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
              <Trash2 size={15} aria-hidden="true" />{text('清空运行记录', 'Clear run history')}
            </button>
          ) : undefined
        }
      />

      {importFeedback && (
        <ResourceFeedback
          tone={importFeedback.tone}
          action={<button className="rw-button rw-button--quiet" type="button" onClick={() => setImportFeedback(null)}>{text('知道了', 'Dismiss')}</button>}
        >
          {importFeedback.message}
        </ResourceFeedback>
      )}

      {clearFeedback && (
        <ResourceFeedback
          tone="success"
          action={<button className="rw-button rw-button--quiet" type="button" onClick={() => setClearFeedback('')}>{text('知道了', 'Dismiss')}</button>}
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
          <span>{text('运行状态', 'Run status')}</span>
          <ThemedSelect
            id="import-task-status-filter"
            value={statusFilter}
            onChange={(event) => {
              startForegroundRequest()
              setPage(1)
              setStatusFilter(event.target.value as TaskStatus | '')
            }}
          >
            <option value="">{text('全部状态', 'All statuses')}</option>
            {taskStatusOrder.map((taskStatus) => (
              <option key={taskStatus} value={taskStatus}>{visibleTaskStatusLabels[taskStatus]}</option>
            ))}
          </ThemedSelect>
        </label>
        {!source && (
          <label className="rw-control rw-control--wide" htmlFor="import-task-source-filter">
            <span>{text('数据源名称', 'Data source')}</span>
            <ThemedSelect
              id="import-task-source-filter"
              value={sourceIdInput}
              onChange={(event) => setSourceIdInput(event.target.value)}
              disabled={dataSourceCatalog.status !== 'success'}
            >
              <option value="">
                {dataSourceCatalog.status === 'loading'
                  ? text('正在加载数据源……', 'Loading data sources…')
                  : dataSourceCatalog.status === 'error'
                    ? text('数据源名称暂不可用', 'Data source names unavailable')
                    : text('全部数据源', 'All data sources')}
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
            {text('清除来源', 'Clear source')}
          </button>
        )}
        <button className="rw-button" type="submit">{text('应用', 'Apply')}</button>
      </form>

      {!source && dataSourceCatalog.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title={text('来源名称暂不可用', 'Source names unavailable')}
          action={<button className="rw-button" type="button" onClick={reloadDataSourceCatalog}>{text('重试目录', 'Retry directory')}</button>}
        >
          {dataSourceCatalog.message}{text('。运行列表仍可正常展示。', '. The run list remains available.')}
        </ResourceFeedback>
      )}

      {state.status === 'loading' && (
        <ResourceFeedback tone="loading">{text('正在读取导入运行……', 'Loading import runs…')}</ResourceFeedback>
      )}

      {state.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title={text('导入运行不可用', 'Import runs unavailable')}
          action={
            <button className="rw-button" type="button" onClick={reloadFirstPage}>
              <RefreshCw size={15} aria-hidden="true" />{text('重新加载', 'Reload')}
            </button>
          }
        >
          {state.message}
        </ResourceFeedback>
      )}

      {state.status === 'success' && (
        <>
          {hasActiveTasks && (
            <ResourceFeedback
              tone="notice"
              title={isBackgroundRefreshing ? text('正在同步活动运行', 'Syncing active runs') : text('活动运行自动同步中', 'Active runs are syncing automatically')}
              action={<button className="rw-button rw-button--quiet" type="button" onClick={reloadFirstPage}>{text('立即刷新', 'Refresh now')}</button>}
            >
              {!canContinueTaskPolling(pollingFailureCount)
                ? text('连续失败后已暂停自动刷新，请手动重试。', 'Automatic refresh paused after repeated failures. Retry manually.')
                : pollingFailureCount > 0
                  ? text(`自动刷新失败 ${pollingFailureCount} 次，已进入退避重试。`, `Automatic refresh failed ${pollingFailureCount} times and is backing off before retrying.`)
                  : lastRefreshedAt
                    ? text(`最近更新 ${lastRefreshedAt.toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`, `Last updated ${lastRefreshedAt.toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`)
                    : text('仅 pending / running 状态会触发自动刷新。', 'Only pending and running tasks trigger automatic refresh.')}
            </ResourceFeedback>
          )}

          {state.data.items.length === 0 ? (
            <ResourceEmpty
              title={text('当前视图没有导入运行', 'No import runs in this view')}
              description={
                !canManage
                  ? text('调整运行状态或筛选条件后重试。', 'Adjust the run status or filters and try again.')
                  : source
                    ? text('创建一次真实导入，或调整运行状态。', 'Create an import or adjust the run status.')
                    : text('从数据源发起导入，或调整当前筛选条件。', 'Start an import from a data source or adjust the current filters.')
              }
            />
          ) : (
            <>
              {canManage && cancellableTaskIds.length > 0 && (
                <div className="imports-bulk-toolbar" role="group" aria-label={text('批量取消导入任务', 'Cancel import tasks in bulk')}>
                  <label className="imports-task-select imports-task-select--all">
                    <input
                      type="checkbox"
                      aria-label={text('全选当前页可取消任务', 'Select all cancellable tasks on this page')}
                      checked={allCancellableSelected}
                      onChange={toggleAllCancellableTasks}
                    />
                    <span>
                      {allCancellableSelected
                        ? text('已全选当前页可取消任务', 'All cancellable tasks on this page selected')
                        : text(`选择当前页可取消任务（${cancellableTaskIds.length}）`, `Select cancellable tasks on this page (${cancellableTaskIds.length})`)}
                    </span>
                  </label>
                  <span className="imports-bulk-toolbar__count">
                    {text(`已选 ${selectedTaskCount} 个`, `${selectedTaskCount} selected`)}
                  </span>
                  <button
                    className="rw-button rw-button--quiet"
                    type="button"
                    disabled={selectedTaskCount === 0}
                    onClick={() => requestCancelTasks([...selectedVisibleTaskIds])}
                  >
                    {text('批量取消', 'Cancel selected')}
                  </button>
                </div>
              )}
              <div className="rw-run-list" aria-label={text('导入运行列表', 'Import run list')}>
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
                    ? text('来源名称加载中', 'Loading source name')
                    : dataSourceCatalog.status === 'error'
                      ? text('来源目录不可用', 'Source directory unavailable')
                      : text('未知数据源', 'Unknown data source')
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
                          ? text(`岗位发现结果 · 汇总 ${task.discovery_run_count} 次发现`, `Job discovery result · ${task.discovery_run_count} discovery runs`)
                          : text('岗位导入', 'Job import')}
                        {' · '}{formatDateTime(task.updated_at, locale)}
                      </small>
                      {task.message && <small>{task.message}</small>}
                    </div>
                    <div className="rw-run-card__state">
                      <span className={`rw-pill rw-pill--${task.status}`}>
                        {shouldUseReviewStatusLabel(
                          task.status,
                          task.origin,
                          task.review_status,
                        )
                          ? visibleReviewStatusLabels[task.review_status]
                          : visibleTaskStatusLabels[task.status]}
                      </span>
                      {isAwaitingReview ? (
                        <strong>{text('默认导入 0 条', 'Default: import 0')}</strong>
                      ) : (
                        <div className="rw-run-card__progress">
                          <progress value={progressPercent} max={100}>{progressPercent}%</progress>
                          <strong>{progressPercent}%</strong>
                        </div>
                      )}
                    </div>
                    <dl className="rw-run-metrics rw-run-card__metrics">
                      <div>
                        <dt>{text('待处理', 'Pending')}</dt>
                        <dd>{task.pending_count}</dd>
                      </div>
                      <div><dt>{text('处理', 'Processed')}</dt><dd>{task.processed_count}</dd></div>
                      <div><dt>{text('失败', 'Failed')}</dt><dd>{task.failed_count}</dd></div>
                    </dl>
                    <div className="imports-task-actions">
                      <button className="rw-button" type="button" onClick={() => openTaskDetail(task.task_id)}>
                        {isAwaitingReview ? text('审批岗位', 'Review jobs') : text('查看运行', 'View run')}
                      </button>
                      {canManage && isCancellable && (
                        <button
                          className="rw-button rw-button--quiet"
                          type="button"
                          onClick={() => requestCancelTasks([task.task_id])}
                        >
                          {text('取消任务', 'Cancel task')}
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
              label={text('导入运行分页', 'Import run pagination')}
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
          eyebrow={text('新建导入', 'New import')}
          title={text('创建岗位导入', 'Create job import')}
          description={text(`数据源已锁定为 ${source.name}。`, `Data source is locked to ${source.name}.`)}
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
          eyebrow={text('确认操作', 'Confirm action')}
          title={text('清空运行记录', 'Clear run history')}
          description={text('确认后将清空当前工作区的导入运行历史。', 'Confirmation clears the import run history for this workspace.')}
          onClose={() => {
            if (!isClearing) setIsClearConfirmOpen(false)
          }}
          className="rw-drawer--compact"
        >
          <div className="imports-clear-confirm">
            {clearError && <p className="imports-clear-confirm__error" role="alert">{text('清空失败：', 'Clear failed: ')}{clearError}</p>}
            <footer>
              <button className="rw-button" type="button" disabled={isClearing} onClick={() => setIsClearConfirmOpen(false)}>{text('取消', 'Cancel')}</button>
              <button className="rw-button rw-button--primary" type="button" disabled={isClearing} onClick={() => { void confirmClearHistory() }}>
                {isClearing ? text('正在清空……', 'Clearing…') : text('确认清空', 'Clear history')}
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
