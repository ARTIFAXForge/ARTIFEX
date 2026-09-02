import { ThemedSelect } from '../../components/forms/ThemedSelect'
import { useEffect, useState } from 'react'
import {
  Activity,
  Archive,
  ArchiveRestore,
  ArrowUpRight,
  Database,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Trash2,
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
  CreateDataSourceForm,
  EditDataSourceForm,
} from './CreateDataSourceForm'
import {
  archiveDataSource,
  deleteDataSource,
  getDataSources,
  getDiscoveryRun,
  probeDataSource,
  reprofileDataSource,
  startDataSourceDiscovery,
  unarchiveDataSource,
  type DataSource,
  type DataSourcePage,
  type CrawlRun,
  type CrawlRunStatus,
  type SourceType,
  type TrustLevel,
} from './api'

const sourceTypeLabels: Record<SourceType, string> = {
  job_board: '招聘网站',
  company_site: '企业官网',
  public_dataset: '公开数据集',
  industry_report: '行业报告',
  technical_community: '技术社区',
  manual: '人工录入',
  resume_sample: '简历样本',
}

const sourceTypeLabelsEnglish: Record<SourceType, string> = {
  job_board: 'Job board', company_site: 'Company website', public_dataset: 'Public dataset',
  industry_report: 'Industry report', technical_community: 'Technical community',
  manual: 'Manual entry', resume_sample: 'Resume sample',
}

const sourceTypeOrder: SourceType[] = [
  'job_board',
  'company_site',
  'public_dataset',
  'industry_report',
  'technical_community',
  'manual',
  'resume_sample',
]

const trustLevelLabels: Record<TrustLevel, string> = {
  low: '低',
  medium: '中',
  high: '高',
}
const trustLevelLabelsEnglish: Record<TrustLevel, string> = { low: 'Low', medium: 'Medium', high: 'High' }

const statusLabels: Record<DataSource['status'], string> = {
  pending_probe: '探测中',
  active: '可采集',
  degraded: '需检查',
  paused: '已暂停',
  authorization_required: '需授权',
  unsupported: '暂不支持',
  inactive: '停用',
  archived: '已归档',
}
const statusLabelsEnglish: Record<DataSource['status'], string> = {
  pending_probe: 'Probing', active: 'Collectible', degraded: 'Needs attention', paused: 'Paused',
  authorization_required: 'Authorization required', unsupported: 'Unsupported', inactive: 'Inactive', archived: 'Archived',
}

function getAutomaticCollectionLabel(
  source: DataSource,
  endpointCount: number,
  activeEndpointCount: number,
  english = false,
): string {
  if (source.status !== 'active') return (english ? statusLabelsEnglish : statusLabels)[source.status]
  if (source.crawl_enabled === false) return english ? 'Collection disabled' : '不可采集'
  if (endpointCount === 0) return english ? 'No endpoints' : '未配置入口'
  if (activeEndpointCount === 0) return english ? 'No active endpoints' : '无可用入口'
  if (!source.active_profile_id) return english ? 'Awaiting endpoint profile' : '待识别入口'
  return english ? 'Collectible' : '可采集'
}

function isAutomaticCollectionReady(
  source: DataSource,
  activeEndpointCount: number,
): boolean {
  return source.status === 'active'
    && source.crawl_enabled !== false
    && Boolean(source.active_profile_id)
    && activeEndpointCount > 0
}

function getDiscoverySummary(
  source: DataSource,
  endpointCount: number,
  activeEndpointCount: number,
  english = false,
  locale: 'zh-CN' | 'en-US' = 'zh-CN',
): string {
  if (source.last_discovery_at) {
    return english ? `Last discovery ${formatTimestamp(source.last_discovery_at, locale)}` : `上次发现 ${formatTimestamp(source.last_discovery_at, locale)}`
  }
  if (source.status !== 'active' || source.crawl_enabled === false || endpointCount === 0) return english ? 'Automatic discovery unavailable' : '自动发现不可用'
  if (activeEndpointCount === 0) return english ? 'Waiting for an active endpoint' : '等待可用入口'
  if (!source.active_profile_id) return english ? 'Waiting for endpoint profiling' : '等待入口识别'
  return english
    ? `No jobs discovered yet · Runs every ${formatCrawlInterval(source.crawl_interval_seconds, true)}`
    : `尚未发现岗位 · 每 ${formatCrawlInterval(source.crawl_interval_seconds, false)}运行`
}

const runStatusLabels: Record<CrawlRunStatus, string> = {
  pending: '排队中',
  running: '执行中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}
const runStatusLabelsEnglish: Record<CrawlRunStatus, string> = {
  pending: 'Queued', running: 'Running', succeeded: 'Completed', failed: 'Failed', cancelled: 'Cancelled',
}

const runTypeLabels: Record<'probe' | 'discovery' | 'reprofile', string> = {
  probe: '入口探测',
  discovery: '岗位发现',
  reprofile: '重新识别',
}
const runTypeLabelsEnglish: Record<'probe' | 'discovery' | 'reprofile', string> = {
  probe: 'Endpoint probe', discovery: 'Job discovery', reprofile: 'Reprofile',
}

type SourceAction = 'probe' | 'discovery' | 'reprofile'

type SourceLifecycleAction = 'archive' | 'unarchive' | 'delete'

type SourceLifecycleTarget = {
  source: DataSource
  action: SourceLifecycleAction
}

type ActiveRun = {
  sourceId: string
  sourceName: string
  runId: string
  kind: SourceAction
  status: CrawlRunStatus
}

type Feedback = {
  tone: 'success' | 'notice' | 'error'
  title: string
  message: string
}

type DataSourcesState =
  | { status: 'loading' }
  | { status: 'success'; data: DataSourcePage }
  | { status: 'error'; message: string }

type DataSourcesPageProps = {
  /** Mirrors the server's data.manage guard on POST /data-sources. */
  canManage?: boolean
  onManageImports: (source: DataSource) => void
}

function getErrorMessage(error: unknown, english = false): string {
  if (
    error instanceof ApiRequestError &&
    error.code === 'INVALID_RESPONSE'
  ) {
    return english ? 'The data service is temporarily unavailable. Try again later.' : '数据服务暂不可用，请稍后重试'
  }

  if (error instanceof ApiRequestError) {
    return error.message
  }

  if (error instanceof TypeError) {
    return english ? 'The data service is temporarily unavailable. Try again later.' : '数据服务暂不可用，请稍后重试'
  }

  if (error instanceof Error) {
    return error.message
  }

  return english ? 'An unknown error occurred' : '发生未知错误'
}

function formatTimestamp(value: string | null | undefined, locale: 'zh-CN' | 'en-US'): string {
  if (!value) {
    return locale === 'en-US' ? 'Not run yet' : '尚未运行'
  }

  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return locale === 'en-US' ? 'Time unknown' : '时间未知'
  }

  return new Intl.DateTimeFormat(locale, {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

function formatCrawlInterval(seconds: number | null | undefined, english = false): string {
  if (!seconds || seconds <= 0) {
    return english ? 'Not set' : '未设置'
  }

  if (seconds < 3600) {
    return english ? `${Math.max(1, Math.round(seconds / 60))} minutes` : `${Math.max(1, Math.round(seconds / 60))} 分钟`
  }

  const hours = Math.round(seconds / 3600)
  return hours % 24 === 0
    ? english ? `${hours / 24} days` : `${hours / 24} 天`
    : english ? `${hours} hours` : `${hours} 小时`
}

function runAcceptedMessage(
  source: DataSource,
  kind: SourceAction,
  english = false,
): Feedback {
  const labels = english ? runTypeLabelsEnglish : runTypeLabels
  return {
    tone: 'notice',
    title: english ? `${labels[kind]} queued` : `${labels[kind]}已排队`,
    message: english ? `${labels[kind]} for “${source.name}” was submitted. This page will update automatically.` : `数据源“${source.name}”的${labels[kind]}任务已提交，页面会自动更新执行状态。`,
  }
}

function completedRunFeedback(
  sourceName: string,
  kind: SourceAction,
  run: CrawlRun,
  english = false,
): Feedback {
  const labels = english ? runTypeLabelsEnglish : runTypeLabels
  if (run.status === 'failed') {
    return {
      tone: 'error',
      title: english ? `${labels[kind]} failed` : `${labels[kind]}失败`,
      message:
        run.error_summary ??
        english ? `${labels[kind]} for “${sourceName}” did not complete. Check endpoint status and try again.` : `数据源“${sourceName}”的${labels[kind]}未完成，请检查入口状态后重试。`,
    }
  }

  if (run.status === 'cancelled') {
    return {
      tone: 'notice',
      title: english ? `${labels[kind]} cancelled` : `${labels[kind]}已取消`,
      message: english ? `${labels[kind]} for “${sourceName}” was cancelled and its result was not added to the jobs catalog.` : `数据源“${sourceName}”的${labels[kind]}任务已取消，未将本次结果计入岗位库。`,
    }
  }

  if (kind === 'discovery') {
    return {
      tone: 'success',
      title: english ? 'Job discovery completed' : '岗位发现完成',
      message: english ? `“${sourceName}” discovered ${run.items_discovered} jobs, added ${run.new_candidates} candidates, and imported ${run.new_jobs_created} jobs.` : `数据源“${sourceName}”发现 ${run.items_discovered} 个岗位，新增 ${run.new_candidates} 个候选，已导入 ${run.new_jobs_created} 个岗位。`,
    }
  }

  return {
    tone: 'success',
    title: english ? `${labels[kind]} completed` : `${labels[kind]}完成`,
    message: english ? `“${sourceName}” probed ${run.pages_fetched} pages and identified ${run.items_discovered} endpoint items.` : `数据源“${sourceName}”已完成 ${run.pages_fetched} 页探测，识别 ${run.items_discovered} 个入口项。`,
  }
}

export function DataSourcesPage({
  canManage = true,
  onManageImports,
}: DataSourcesPageProps) {
  const { english, locale, text } = useUiLanguage()
  const visibleSourceTypeLabels = english ? sourceTypeLabelsEnglish : sourceTypeLabels
  const visibleTrustLabels = english ? trustLevelLabelsEnglish : trustLevelLabels
  const visibleRunStatusLabels = english ? runStatusLabelsEnglish : runStatusLabels
  const visibleRunTypeLabels = english ? runTypeLabelsEnglish : runTypeLabels
  const [sourceTypeFilter, setSourceTypeFilter] =
    useState<SourceType | ''>('')

  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [isCreateOpen, setIsCreateOpen] = useState(false)
  const [editSource, setEditSource] = useState<DataSource | null>(null)
  const [lifecycleTarget, setLifecycleTarget] =
    useState<SourceLifecycleTarget | null>(null)
  const [lifecyclePending, setLifecyclePending] = useState(false)
  const [deleteConfirmation, setDeleteConfirmation] = useState('')
  const [feedback, setFeedback] = useState<Feedback | null>(null)
  const [activeRuns, setActiveRuns] = useState<Record<string, ActiveRun>>({})
  const [pendingAction, setPendingAction] = useState<{
    sourceId: string
    kind: SourceAction
  } | null>(null)

  const [state, setState] = useState<DataSourcesState>({
    status: 'loading',
  })

  function handleCreated(dataSource: DataSource) {
    setIsCreateOpen(false)
    setFeedback({
      tone: dataSource.probe_run_id ? 'notice' : 'success',
      title: dataSource.probe_run_id ? text('数据源已登记，探测已排队', 'Data source registered; probe queued') : text('登记完成', 'Registration completed'),
      message: dataSource.probe_run_id
        ? text(`数据源“${dataSource.name}”已登记，入口探测任务已提交。`, `“${dataSource.name}” was registered and its endpoint probe was submitted.`)
        : text(`数据源“${dataSource.name}”已登记，可继续进入导入管理。`, `“${dataSource.name}” was registered and is ready for import management.`),
    })
    if (dataSource.probe_run_id) {
      setActiveRuns((current) => ({
        ...current,
        [dataSource.source_id]: {
          sourceId: dataSource.source_id,
          sourceName: dataSource.name,
          runId: dataSource.probe_run_id as string,
          kind: 'probe',
          status: 'pending',
        },
      }))
    }
    setPage(1)
    setRequestVersion(
      (currentVersion) => currentVersion + 1,
    )
  }

  function handleUpdated(dataSource: DataSource) {
    setEditSource(null)
    setFeedback({
      tone: dataSource.probe_run_id ? 'notice' : 'success',
      title: dataSource.probe_run_id ? text('数据源已更新，探测已排队', 'Data source updated; probe queued') : text('数据源已更新', 'Data source updated'),
      message: dataSource.probe_run_id
        ? text(`“${dataSource.name}”的采集配置已保存，入口探测任务已提交。`, `Collection settings for “${dataSource.name}” were saved and an endpoint probe was submitted.`)
        : text(`“${dataSource.name}”的资料与采集开关已保存。`, `Details and collection settings for “${dataSource.name}” were saved.`),
    })
    if (dataSource.probe_run_id) {
      setActiveRuns((current) => ({
        ...current,
        [dataSource.source_id]: {
          sourceId: dataSource.source_id,
          sourceName: dataSource.name,
          runId: dataSource.probe_run_id as string,
          kind: 'probe',
          status: 'pending',
        },
      }))
    }
    setRequestVersion((currentVersion) => currentVersion + 1)
  }

  function requestLifecycle(
    source: DataSource,
    action: SourceLifecycleAction,
  ) {
    setFeedback(null)
    setDeleteConfirmation('')
    setLifecycleTarget({ source, action })
  }

  async function confirmLifecycle(): Promise<void> {
    if (!lifecycleTarget || lifecyclePending) return
    const { source, action } = lifecycleTarget
    if (action === 'delete' && deleteConfirmation !== source.name) return

    setLifecyclePending(true)
    try {
      if (action === 'delete') {
        await deleteDataSource(source.source_id)
        setFeedback({
          tone: 'success',
          title: text('数据源已删除', 'Data source deleted'),
          message: text(`“${source.name}”及其独占岗位、导入和发现历史已永久删除。`, `“${source.name}”, its exclusive jobs, imports, and discovery history were permanently deleted.`),
        })
      } else {
        const result = action === 'archive'
          ? await archiveDataSource(source.source_id)
          : await unarchiveDataSource(source.source_id)
        setFeedback({
          tone: 'success',
          title: action === 'archive' ? text('数据源已归档', 'Data source archived') : text('数据源已恢复', 'Data source restored'),
          message: action === 'archive'
            ? text(`“${source.name}”已归档，并归档 ${result.affected_job_count} 个独占岗位；${result.shared_job_count} 个共享岗位保持不变。`, `“${source.name}” and ${result.affected_job_count} exclusive jobs were archived; ${result.shared_job_count} shared jobs were unchanged.`)
            : text(`“${source.name}”已恢复，并按原状态恢复 ${result.affected_job_count} 个岗位；${result.shared_job_count} 个共享岗位保持不变。`, `“${source.name}” and ${result.affected_job_count} jobs were restored to their previous states; ${result.shared_job_count} shared jobs were unchanged.`),
        })
      }
      setLifecycleTarget(null)
      setDeleteConfirmation('')
      setRequestVersion((currentVersion) => currentVersion + 1)
    } catch (error: unknown) {
      setLifecycleTarget(null)
      setFeedback({
        tone: 'error',
        title: action === 'delete'
          ? text('删除失败', 'Delete failed')
          : action === 'archive' ? text('归档失败', 'Archive failed') : text('恢复失败', 'Restore failed'),
        message: getErrorMessage(error, english),
      })
    } finally {
      setLifecyclePending(false)
    }
  }

  useEffect(() => {
    const controller = new AbortController()

    void getDataSources({
      page,
      sourceType: sourceTypeFilter || undefined,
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
          message: getErrorMessage(error, english),
        })
      })

    return () => {
      controller.abort()
    }
  }, [english, page, requestVersion, sourceTypeFilter])

  async function handleSourceAction(
    source: DataSource,
    kind: SourceAction,
  ): Promise<void> {
    if (!canManage || pendingAction) {
      return
    }

    setPendingAction({ sourceId: source.source_id, kind })
    setFeedback(null)

    try {
      const accepted =
        kind === 'probe'
          ? await probeDataSource(source.source_id)
          : kind === 'reprofile'
            ? await reprofileDataSource(source.source_id)
            : await startDataSourceDiscovery(source.source_id, {
                run_type: 'incremental',
                reason: 'manual_data_source_page',
              })

      setActiveRuns((current) => ({
        ...current,
        [source.source_id]: {
          sourceId: source.source_id,
          sourceName: source.name,
          runId: accepted.run_id,
          kind,
          status: accepted.status,
        },
      }))
      setFeedback(runAcceptedMessage(source, kind, english))
    } catch (error: unknown) {
      setFeedback({
        tone: 'error',
        title: english ? `${visibleRunTypeLabels[kind]} not submitted` : `${visibleRunTypeLabels[kind]}未提交`,
        message: getErrorMessage(error, english),
      })
    } finally {
      setPendingAction(null)
    }
  }

  useEffect(() => {
    const entries = Object.values(activeRuns)
    if (entries.length === 0) {
      return
    }

    const controller = new AbortController()
    let timeout: ReturnType<typeof setTimeout> | null = null

    async function pollRuns(): Promise<void> {
      try {
        // 逐个运行独立查询：一个失败不能把其余在跟踪的运行一起丢掉，否则它们的
        // 完成通知会永久丢失；失败的那个下一轮再查。
        const settled = await Promise.allSettled(
          entries.map(async (entry) => ({
            entry,
            run: await getDiscoveryRun(entry.runId, controller.signal),
          })),
        )
        if (controller.signal.aborted) {
          return
        }
        const results = settled.flatMap((outcome) =>
          outcome.status === 'fulfilled' ? [outcome.value] : [],
        )
        const failure = settled.find(
          (outcome): outcome is PromiseRejectedResult => outcome.status === 'rejected',
        )
        if (failure && results.length === 0) {
          setFeedback({
            tone: 'error',
            title: text('读取运行状态失败', 'Could not read run status'),
            message: getErrorMessage(failure.reason, english),
          })
        }

        let hasStateChange = false
        let shouldRefreshSources = false
        const nextRuns = { ...activeRuns }

        for (const { entry, run } of results) {
          if (
            run.status === 'succeeded' ||
            run.status === 'failed' ||
            run.status === 'cancelled'
          ) {
            delete nextRuns[entry.sourceId]
            hasStateChange = true
            shouldRefreshSources = true
            setFeedback(
              completedRunFeedback(
                entry.sourceName,
                entry.kind,
                run,
                english,
              ),
            )
          } else if (run.status !== entry.status) {
            nextRuns[entry.sourceId] = {
              ...entry,
              status: run.status,
            }
            hasStateChange = true
          }
        }

        if (hasStateChange) {
          setActiveRuns(nextRuns)
        }
        if (shouldRefreshSources) {
          setRequestVersion((currentVersion) => currentVersion + 1)
        }

        if (Object.keys(nextRuns).length > 0) {
          timeout = setTimeout(() => {
            void pollRuns()
          }, 1500)
        }
      } catch (error: unknown) {
        if (controller.signal.aborted) {
          return
        }

        setFeedback({
          tone: 'error',
          title: text('读取运行状态失败', 'Could not read run status'),
          message: getErrorMessage(error, english),
        })
        setActiveRuns((current) => {
          const next = { ...current }
          for (const entry of entries) {
            if (next[entry.sourceId]?.runId === entry.runId) {
              delete next[entry.sourceId]
            }
          }
          return next
        })
      }
    }

    void pollRuns()

    return () => {
      controller.abort()
      if (timeout) {
        clearTimeout(timeout)
      }
    }
  }, [activeRuns, english, text])

  return (
    <section
      className="resource-page data-sources-page"
      aria-labelledby="data-sources-heading"
    >
      <ResourcePageHeader
        icon={Database}
        headingId="data-sources-heading"
        eyebrow={text('数据管理', 'Data management')}
        title={text('数据源', 'Data sources')}
        actions={
          canManage ? (
            <button
              className="rw-button rw-button--primary"
              type="button"
              onClick={() => {
                setFeedback(null)
                setIsCreateOpen(true)
              }}
            >
              <Plus size={16} aria-hidden="true" />
              {text('登记数据源', 'Register data source')}
            </button>
          ) : undefined
        }
      />

      {feedback && (
        <ResourceFeedback
          tone={feedback.tone}
          title={feedback.title}
          action={
            <button
              className="rw-button rw-button--quiet"
              type="button"
              onClick={() => setFeedback(null)}
            >
              {text('关闭', 'Close')}
            </button>
          }
        >
          {feedback.message}
        </ResourceFeedback>
      )}

      {state.status === 'loading' && (
        <ResourceFeedback tone="loading">{text('正在读取数据源目录……', 'Loading data source directory…')}</ResourceFeedback>
      )}

      {state.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title={text('数据源目录不可用', 'Data source directory unavailable')}
          action={
            <button
              className="rw-button"
              type="button"
              onClick={() => {
                setState({ status: 'loading' })
                setRequestVersion((currentVersion) => currentVersion + 1)
              }}
            >
              <RefreshCw size={15} aria-hidden="true" />
              {text('重新加载', 'Reload')}
            </button>
          }
        >
          {state.message}
        </ResourceFeedback>
      )}

      {state.status === 'success' && (
        <>
          {state.data.items.length === 0 ? (
            <ResourceEmpty
              title={text('当前视图没有数据源', 'No data sources in this view')}
              description={canManage ? text('调整来源类型，或登记新来源。', 'Adjust the source type or register a new source.') : text('调整来源类型后重试。', 'Adjust the source type and try again.')}
              action={
                canManage ? (
                  <button
                    className="rw-button rw-button--primary"
                    type="button"
                    onClick={() => setIsCreateOpen(true)}
                  >
                    <Plus size={16} aria-hidden="true" />
                    {text('登记数据源', 'Register data source')}
                  </button>
                ) : undefined
              }
            />
          ) : (
            <div className="rw-collection rw-directory">
              <div className="rw-collection__titlebar">
                <div className="data-sources-page__collection-heading"><h2>{text('已登记来源', 'Registered sources')}</h2></div>
                <div className="rw-directory__tools">
                  <label className="rw-control rw-control--inline" htmlFor="data-source-type-filter">
                    <span>{text('来源类型', 'Source type')}</span>
                    <ThemedSelect
                      id="data-source-type-filter"
                      value={sourceTypeFilter}
                      onChange={(event) => {
                        setPage(1)
                        setSourceTypeFilter(
                          event.target.value as SourceType | '',
                        )
                      }}
                    >
                      <option value="">{text('全部类型', 'All types')}</option>

                      {sourceTypeOrder.map((sourceType) => (
                        <option key={sourceType} value={sourceType}>
                          {visibleSourceTypeLabels[sourceType]}
                        </option>
                      ))}
                    </ThemedSelect>
                  </label>
                  <span className="rw-count">{text(`${state.data.total} 个来源`, `${state.data.total} sources`)}</span>
                </div>
              </div>
              <div className="rw-directory__head" aria-hidden="true">
                <span>{text('来源', 'Source')}</span><span>{text('类型', 'Type')}</span><span>{text('状态与可信度', 'Status and trust')}</span>
                <span>{text('地址 / 发现配置', 'URL / discovery settings')}</span><span>{text('操作', 'Actions')}</span>
              </div>
              {state.data.items.map((source) => {
                const endpoints = source.endpoints ?? []
                const enabledEndpoints = endpoints.filter(
                  (endpoint) => endpoint.enabled && endpoint.endpoint_status === 'active',
                )
                const automaticCollectionReady = isAutomaticCollectionReady(
                  source,
                  enabledEndpoints.length,
                )
                const activeRun = activeRuns[source.source_id]
                const actionIsPending = pendingAction?.sourceId === source.source_id
                const canProbe =
                  canManage &&
                  endpoints.length > 0 &&
                  !activeRun &&
                  source.status !== 'inactive' &&
                  source.status !== 'archived'
                const canDiscover =
                  canManage &&
                  automaticCollectionReady &&
                  !activeRun
                const canReprofile =
                  canManage &&
                  endpoints.length > 0 &&
                  (source.status === 'active' || source.status === 'degraded') &&
                  !activeRun
                const health = automaticCollectionReady
                  ? typeof source.health_score === 'number'
                    ? text(`${Math.round(Math.min(1, Math.max(0, source.health_score)) * 100)}% 健康`, `${Math.round(Math.min(1, Math.max(0, source.health_score)) * 100)}% healthy`)
                    : text('健康度待评估', 'Health not assessed')
                  : endpoints.length > 0
                    ? text('采集不可用', 'Collection unavailable')
                    : null
                const endpointSummary =
                  endpoints.length > 0
                    ? text(`${enabledEndpoints.length}/${endpoints.length} 个入口`, `${enabledEndpoints.length}/${endpoints.length} endpoints`)
                    : text('未配置入口', 'No endpoints')

                return (
                  <article className="rw-source-row" key={source.source_id}>
                    <div className="rw-source-row__identity">
                      <strong>{source.name}</strong>
                      {source.description && <p>{source.description}</p>}
                    </div>
                    <span className="rw-source-row__type">
                      {visibleSourceTypeLabels[source.source_type]}
                    </span>
                    <div className="rw-source-row__state">
                      <div className="rw-source-row__status">
                        <span className={`rw-pill rw-pill--${source.status}`}>
                          {getAutomaticCollectionLabel(
                            source,
                            endpoints.length,
                            enabledEndpoints.length,
                            english,
                          )}
                        </span>
                        <span className={`rw-pill rw-pill--${source.trust_level}`}>
                          {visibleTrustLabels[source.trust_level]}{english ? ' trust' : '可信'}
                        </span>
                        {activeRun && (
                          <span className={`rw-pill rw-pill--${activeRun.status}`}>
                            <Activity size={12} aria-hidden="true" />
                            {visibleRunTypeLabels[activeRun.kind]} · {visibleRunStatusLabels[activeRun.status]}
                          </span>
                        )}
                      </div>
                    </div>
                    <div className="rw-source-row__details">
                      {source.base_url ? (
                        <a
                          className="rw-source-row__link"
                          href={source.base_url}
                          target="_blank"
                          rel="noreferrer"
                          title={source.base_url}
                        >
                          {source.base_url} <ArrowUpRight size={12} aria-hidden="true" />
                        </a>
                      ) : (
                        <span>{text('无外部地址', 'No external URL')}</span>
                      )}
                      {source.license && <small className="rw-source-row__license">{source.license}</small>}
                      <div className="rw-source-row__meta">
                        {endpoints.length > 0 && <span><Database size={12} aria-hidden="true" /> {endpointSummary}</span>}
                        {health && <span>{health}</span>}
                      </div>
                      <small className="rw-source-row__last-run">
                        {getDiscoverySummary(
                          source,
                          endpoints.length,
                          enabledEndpoints.length,
                          english,
                          locale,
                        )}
                      </small>
                    </div>
                    <div className="rw-source-row__actions">
                      <div className="rw-source-row__actions-primary">
                        <button
                          className="rw-button rw-button--primary"
                          type="button"
                          title={text('人工导入不受数据源状态影响', 'Manual imports are available regardless of source status')}
                          onClick={() => onManageImports(source)}
                        >
                          {text('进入导入', 'Open imports')}
                          <ArrowUpRight size={14} aria-hidden="true" />
                        </button>
                        {canManage && (
                          <button
                            className="rw-button"
                            type="button"
                            onClick={() => setEditSource(source)}
                          >
                            <Pencil size={14} aria-hidden="true" />
                            {text('编辑', 'Edit')}
                          </button>
                        )}
                      </div>
                      {canManage && (
                        <div className="rw-source-row__actions-secondary">
                          <button
                            className="rw-button rw-button--quiet"
                            type="button"
                            disabled={!canProbe || actionIsPending}
                            title={
                              endpoints.length === 0
                                ? text('请先登记至少一个岗位入口', 'Register at least one job endpoint first')
                                : canProbe
                                  ? text('重新探测入口并刷新来源状态', 'Probe endpoints again and refresh source status')
                                  : text('当前已有任务执行中或来源不可探测', 'A task is already running or this source cannot be probed')
                            }
                            onClick={() => {
                              void handleSourceAction(source, 'probe')
                            }}
                          >
                            <Search size={14} aria-hidden="true" />
                            {activeRun?.kind === 'probe' ? visibleRunStatusLabels[activeRun.status] : text('探测', 'Probe')}
                          </button>
                          <button
                            className="rw-button rw-button--quiet"
                            type="button"
                            disabled={!canDiscover || actionIsPending}
                            title={
                              canDiscover
                                ? text('按增量模式发现并落库新岗位', 'Discover and save new jobs incrementally')
                                : text('需要启用采集、完成入口探测并激活 Crawl Profile', 'Enable collection, complete endpoint probing, and activate a Crawl Profile')
                            }
                            onClick={() => {
                              void handleSourceAction(source, 'discovery')
                            }}
                          >
                            <Play size={14} aria-hidden="true" />
                            {activeRun?.kind === 'discovery' ? visibleRunStatusLabels[activeRun.status] : text('发现岗位', 'Discover jobs')}
                          </button>
                          <button
                            className="rw-button rw-button--quiet"
                            type="button"
                            disabled={!canReprofile || actionIsPending}
                            title={
                              canReprofile
                                ? text('重新生成 Crawl Profile', 'Regenerate the Crawl Profile')
                                : text('需要一个可用的岗位入口，且来源状态可操作', 'Requires an active job endpoint and an actionable source status')
                            }
                            onClick={() => {
                              void handleSourceAction(source, 'reprofile')
                            }}
                          >
                            <RotateCcw size={14} aria-hidden="true" />
                            {activeRun?.kind === 'reprofile' ? visibleRunStatusLabels[activeRun.status] : text('重新识别', 'Reprofile')}
                          </button>
                        </div>
                      )}
                      {canManage && (
                        <div className="rw-source-row__actions-management">
                          <button
                            className="rw-button rw-button--quiet"
                            type="button"
                            onClick={() => requestLifecycle(
                              source,
                              source.status === 'archived' ? 'unarchive' : 'archive',
                            )}
                          >
                            {source.status === 'archived'
                              ? <ArchiveRestore size={14} aria-hidden="true" />
                              : <Archive size={14} aria-hidden="true" />}
                            {source.status === 'archived' ? text('取消归档', 'Unarchive') : text('归档', 'Archive')}
                          </button>
                          <button
                            className="rw-button rw-button--quiet rw-source-row__delete"
                            type="button"
                            onClick={() => requestLifecycle(source, 'delete')}
                          >
                            <Trash2 size={14} aria-hidden="true" />
                            {text('删除', 'Delete')}
                          </button>
                        </div>
                      )}
                    </div>
                  </article>
                )
              })}
            </div>
          )}
          {state.data.total > 0 && (
            <ResourcePagination
              page={state.data.page}
              total={state.data.total}
              hasNext={state.data.has_next}
              label={text('数据源分页', 'Data source pagination')}
              onPrevious={() => setPage((currentPage) => Math.max(1, currentPage - 1))}
              onNext={() => setPage((currentPage) => currentPage + 1)}
            />
          )}
        </>
      )}

      {isCreateOpen && (
        <ResourceDrawer
          eyebrow={text('新建数据源', 'New data source')}
          title={text('登记数据源', 'Register data source')}
          description={text('创建后可用于岗位导入。', 'After creation, the source can be used for job imports.')}
          className="rw-drawer--data-source"
          onClose={() => setIsCreateOpen(false)}
        >
          <CreateDataSourceForm onCreated={handleCreated} />
        </ResourceDrawer>
      )}

      {editSource && (
        <ResourceDrawer
          key={editSource.source_id}
          eyebrow={text('编辑数据源', 'Edit data source')}
          title={text(`编辑 ${editSource.name}`, `Edit ${editSource.name}`)}
          description={text('可更新来源资料、自动岗位发现和岗位入口。', 'Update source details, automatic job discovery, and job endpoints.')}
          className="rw-drawer--data-source"
          onClose={() => setEditSource(null)}
        >
          <EditDataSourceForm
            source={editSource}
            onUpdated={handleUpdated}
          />
        </ResourceDrawer>
      )}

      {lifecycleTarget && (
        <ResourceDrawer
          eyebrow={lifecycleTarget.action === 'delete' ? text('不可逆操作', 'Irreversible action') : text('确认操作', 'Confirm action')}
          title={
            lifecycleTarget.action === 'delete'
              ? text('删除数据源', 'Delete data source')
              : lifecycleTarget.action === 'archive'
                ? text('归档数据源', 'Archive data source')
                : text('取消归档数据源', 'Unarchive data source')
          }
          description={
            lifecycleTarget.action === 'delete'
              ? text('删除会一并永久删除该数据源的独占岗位、导入和发现历史。', 'Deletion permanently removes this source, its exclusive jobs, imports, and discovery history.')
              : lifecycleTarget.action === 'archive'
                ? text('归档会一并归档该数据源的独占岗位，人工导入仍可使用。', 'Archiving also archives exclusive jobs; manual imports remain available.')
                : text('取消归档会按归档前状态恢复由本次归档影响的岗位。', 'Unarchiving restores affected jobs to their pre-archive states.')
          }
          onClose={() => {
            if (!lifecyclePending) setLifecycleTarget(null)
          }}
        >
          <div className="data-source-lifecycle-confirm">
            <p>
              <strong>{lifecycleTarget.source.name}</strong>
            </p>
            <p>
              {text('具有其他来源的共享岗位不会被归档或删除，只会在删除时移除当前来源关联。', 'Shared jobs with other sources are not archived or deleted; deletion only removes this source association.')}
            </p>
            {lifecycleTarget.action === 'delete' && (
              <label>
                <span>
                  {text(`请输入数据源名称「${lifecycleTarget.source.name}」以确认`, `Enter the data source name “${lifecycleTarget.source.name}” to confirm`)}
                </span>
                <input
                  value={deleteConfirmation}
                  autoComplete="off"
                  disabled={lifecyclePending}
                  onChange={(event) => setDeleteConfirmation(event.target.value)}
                />
              </label>
            )}
            <footer>
              <button
                className="rw-button"
                type="button"
                disabled={lifecyclePending}
                onClick={() => setLifecycleTarget(null)}
              >
                {text('取消', 'Cancel')}
              </button>
              <button
                className={
                  lifecycleTarget.action === 'delete'
                    ? 'rw-button rw-button--danger'
                    : 'rw-button rw-button--primary'
                }
                type="button"
                disabled={
                  lifecyclePending ||
                  (
                    lifecycleTarget.action === 'delete' &&
                    deleteConfirmation !== lifecycleTarget.source.name
                  )
                }
                onClick={() => void confirmLifecycle()}
              >
                {lifecyclePending
                  ? text('处理中……', 'Processing…')
                  : lifecycleTarget.action === 'delete'
                    ? text('永久删除', 'Delete permanently')
                    : lifecycleTarget.action === 'archive'
                      ? text('确认归档', 'Archive')
                      : text('确认取消归档', 'Unarchive')}
              </button>
            </footer>
          </div>
        </ResourceDrawer>
      )}
    </section>
  )
}
