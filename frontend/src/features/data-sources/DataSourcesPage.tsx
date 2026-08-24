import { useEffect, useState } from 'react'
import {
  Activity,
  ArrowUpRight,
  Database,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
} from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import {
  ResourceDrawer,
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace'
import { CreateDataSourceForm } from './CreateDataSourceForm'
import {
  getDataSources,
  getDiscoveryRun,
  probeDataSource,
  reprofileDataSource,
  startDataSourceDiscovery,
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

const statusLabels: Record<DataSource['status'], string> = {
  pending_probe: '探测中',
  active: '可采集',
  degraded: '需检查',
  paused: '已暂停',
  authorization_required: '需授权',
  unsupported: '暂不支持',
  inactive: '停用',
}

const runStatusLabels: Record<CrawlRunStatus, string> = {
  pending: '排队中',
  running: '执行中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

const runTypeLabels: Record<'probe' | 'discovery' | 'reprofile', string> = {
  probe: '入口探测',
  discovery: '岗位发现',
  reprofile: '重新识别',
}

type SourceAction = 'probe' | 'discovery' | 'reprofile'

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

function getErrorMessage(error: unknown): string {
  if (
    error instanceof ApiRequestError &&
    error.code === 'INVALID_RESPONSE'
  ) {
    return '数据服务暂不可用，请确认后端服务已启动'
  }

  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) {
    return '无法连接数据服务，请确认后端服务已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '发生未知错误'
}

function formatTimestamp(value: string | null | undefined): string {
  if (!value) {
    return '尚未运行'
  }

  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return '时间未知'
  }

  return new Intl.DateTimeFormat('zh-CN', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

function formatCrawlInterval(seconds: number | null | undefined): string {
  if (!seconds || seconds <= 0) {
    return '未设置'
  }

  if (seconds < 3600) {
    return `${Math.max(1, Math.round(seconds / 60))} 分钟`
  }

  const hours = Math.round(seconds / 3600)
  return hours % 24 === 0 ? `${hours / 24} 天` : `${hours} 小时`
}

function runAcceptedMessage(
  source: DataSource,
  kind: SourceAction,
  runId: string,
): Feedback {
  return {
    tone: 'notice',
    title: `${runTypeLabels[kind]}已排队`,
    message: `数据源“${source.name}”的${runTypeLabels[kind]}任务已提交（运行 ID：${runId}），页面会自动更新执行状态。`,
  }
}

function completedRunFeedback(
  sourceName: string,
  kind: SourceAction,
  run: CrawlRun,
): Feedback {
  if (run.status === 'failed') {
    return {
      tone: 'error',
      title: `${runTypeLabels[kind]}失败`,
      message:
        run.error_summary ??
        `数据源“${sourceName}”的${runTypeLabels[kind]}未完成，请检查入口状态后重试。`,
    }
  }

  if (run.status === 'cancelled') {
    return {
      tone: 'notice',
      title: `${runTypeLabels[kind]}已取消`,
      message: `数据源“${sourceName}”的${runTypeLabels[kind]}任务已取消，未将本次结果计入岗位库。`,
    }
  }

  if (kind === 'discovery') {
    return {
      tone: 'success',
      title: '岗位发现完成',
      message: `数据源“${sourceName}”发现 ${run.items_discovered} 个岗位项，新增 ${run.new_candidates} 个候选，已落库 ${run.new_jobs_created} 个岗位。`,
    }
  }

  return {
    tone: 'success',
    title: `${runTypeLabels[kind]}完成`,
    message: `数据源“${sourceName}”已完成 ${run.pages_fetched} 页探测，识别 ${run.items_discovered} 个入口项。`,
  }
}

export function DataSourcesPage({
  canManage = true,
  onManageImports,
}: DataSourcesPageProps) {
  const [sourceTypeFilter, setSourceTypeFilter] =
    useState<SourceType | ''>('')

  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [isCreateOpen, setIsCreateOpen] = useState(false)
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
      title: dataSource.probe_run_id ? '数据源已登记，探测已排队' : '登记完成',
      message: dataSource.probe_run_id
        ? `数据源“${dataSource.name}”已登记，入口探测任务已提交（运行 ID：${dataSource.probe_run_id}）。`
        : `数据源“${dataSource.name}”已登记，可继续进入导入管理。`,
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
          message: getErrorMessage(error),
        })
      })

    return () => {
      controller.abort()
    }
  }, [page, requestVersion, sourceTypeFilter])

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
      setFeedback(runAcceptedMessage(source, kind, accepted.run_id))
    } catch (error: unknown) {
      setFeedback({
        tone: 'error',
        title: `${runTypeLabels[kind]}未提交`,
        message: getErrorMessage(error),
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
        const results = await Promise.all(
          entries.map(async (entry) => ({
            entry,
            run: await getDiscoveryRun(entry.runId, controller.signal),
          })),
        )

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
          title: '读取运行状态失败',
          message: getErrorMessage(error),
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
  }, [activeRuns])

  return (
    <section
      className="resource-page data-sources-page"
      aria-labelledby="data-sources-heading"
    >
      <ResourcePageHeader
        icon={Database}
        headingId="data-sources-heading"
        eyebrow="Data registry"
        title="数据源"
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
              登记数据源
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
              关闭
            </button>
          }
        >
          {feedback.message}
        </ResourceFeedback>
      )}

      {state.status === 'loading' && (
        <ResourceFeedback tone="loading">正在读取数据源目录……</ResourceFeedback>
      )}

      {state.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="数据源目录不可用"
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
              重新加载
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
              title="当前视图没有数据源"
              description={canManage ? '调整来源类型，或登记一个新的真实来源。' : '调整来源类型后重试。'}
              action={
                canManage ? (
                  <button
                    className="rw-button rw-button--primary"
                    type="button"
                    onClick={() => setIsCreateOpen(true)}
                  >
                    <Plus size={16} aria-hidden="true" />
                    登记数据源
                  </button>
                ) : undefined
              }
            />
          ) : (
            <div className="rw-collection rw-directory">
              <div className="rw-collection__titlebar">
                <div className="data-sources-page__collection-heading">
                  <h2>已登记来源</h2>
                </div>
                <div className="rw-directory__tools">
                  <label className="rw-control rw-control--inline" htmlFor="data-source-type-filter">
                    <span>来源类型</span>
                    <select
                      id="data-source-type-filter"
                      value={sourceTypeFilter}
                      onChange={(event) => {
                        setPage(1)
                        setSourceTypeFilter(
                          event.target.value as SourceType | '',
                        )
                      }}
                    >
                      <option value="">全部类型</option>

                      {sourceTypeOrder.map((sourceType) => (
                        <option key={sourceType} value={sourceType}>
                          {sourceTypeLabels[sourceType]}
                        </option>
                      ))}
                    </select>
                  </label>
                  <span className="rw-count">{state.data.total} 个来源</span>
                </div>
              </div>
              <div className="rw-directory__head" aria-hidden="true">
                <span>来源</span><span>类型</span><span>可信度</span>
                <span>状态</span><span>地址 / 发现配置</span><span>操作</span>
              </div>
              {state.data.items.map((source) => {
                const endpoints = source.endpoints ?? []
                const enabledEndpoints = endpoints.filter(
                  (endpoint) => endpoint.enabled && endpoint.endpoint_status === 'active',
                )
                const activeRun = activeRuns[source.source_id]
                const actionIsPending = pendingAction?.sourceId === source.source_id
                const canProbe =
                  canManage &&
                  endpoints.length > 0 &&
                  !activeRun &&
                  source.status !== 'inactive'
                const canDiscover =
                  canManage &&
                  source.crawl_enabled !== false &&
                  source.status === 'active' &&
                  Boolean(source.active_profile_id) &&
                  enabledEndpoints.length > 0 &&
                  !activeRun
                const canReprofile =
                  canManage &&
                  endpoints.length > 0 &&
                  (source.status === 'active' || source.status === 'degraded') &&
                  !activeRun
                const health =
                  typeof source.health_score === 'number'
                    ? `${Math.round(source.health_score * 100)}% 健康`
                    : '健康度待评估'
                const endpointSummary =
                  endpoints.length > 0
                    ? `${enabledEndpoints.length}/${endpoints.length} 个入口`
                    : '未配置入口'

                return (
                  <article className="rw-source-row" key={source.source_id}>
                    <div className="rw-source-row__identity">
                      <strong>{source.name}</strong>
                      <p>{source.description ?? '尚未补充来源说明'}</p>
                    </div>
                    <span>{sourceTypeLabels[source.source_type]}</span>
                    <span className={`rw-pill rw-pill--${source.trust_level}`}>
                      {trustLevelLabels[source.trust_level]}可信
                    </span>
                    <div className="rw-source-row__status">
                      <span className={`rw-pill rw-pill--${source.status}`}>
                        {statusLabels[source.status]}
                      </span>
                      {activeRun && (
                        <span className={`rw-pill rw-pill--${activeRun.status}`}>
                          <Activity size={12} aria-hidden="true" />
                          {runTypeLabels[activeRun.kind]} · {runStatusLabels[activeRun.status]}
                        </span>
                      )}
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
                        <span>无外部地址</span>
                      )}
                      <small>{source.license ?? '授权信息未填写'}</small>
                      <div className="rw-source-row__meta">
                        <span><Database size={12} aria-hidden="true" /> {endpointSummary}</span>
                        <span>{source.crawl_enabled ? (source.active_profile_id ? 'Profile 已激活' : '等待探测') : '未启用采集'}</span>
                        <span>{health}</span>
                      </div>
                      <small>
                        {source.last_discovery_at
                          ? `上次发现 ${formatTimestamp(source.last_discovery_at)}`
                          : `尚未发现岗位 · 频率 ${formatCrawlInterval(source.crawl_interval_seconds)}`}
                      </small>
                    </div>
                    <div className="rw-source-row__actions">
                      {canManage && (
                        <>
                          <button
                            className="rw-button rw-button--quiet"
                            type="button"
                            disabled={!canProbe || actionIsPending}
                            title={
                              endpoints.length === 0
                                ? '请先登记至少一个岗位入口'
                                : canProbe
                                  ? '重新探测入口并刷新来源状态'
                                  : '当前已有任务执行中或来源不可探测'
                            }
                            onClick={() => {
                              void handleSourceAction(source, 'probe')
                            }}
                          >
                            <Search size={14} aria-hidden="true" />
                            {activeRun?.kind === 'probe' ? runStatusLabels[activeRun.status] : '探测'}
                          </button>
                          <button
                            className="rw-button rw-button--quiet"
                            type="button"
                            disabled={!canDiscover || actionIsPending}
                            title={
                              canDiscover
                                ? '按增量模式发现并落库新岗位'
                                : '需要启用采集、完成入口探测并激活 Crawl Profile'
                            }
                            onClick={() => {
                              void handleSourceAction(source, 'discovery')
                            }}
                          >
                            <Play size={14} aria-hidden="true" />
                            {activeRun?.kind === 'discovery' ? runStatusLabels[activeRun.status] : '发现岗位'}
                          </button>
                          <button
                            className="rw-button rw-button--quiet"
                            type="button"
                            disabled={!canReprofile || actionIsPending}
                            title={
                              canReprofile
                                ? '重新生成 Crawl Profile'
                                : '需要一个可用的岗位入口，且来源状态可操作'
                            }
                            onClick={() => {
                              void handleSourceAction(source, 'reprofile')
                            }}
                          >
                            <RotateCcw size={14} aria-hidden="true" />
                            {activeRun?.kind === 'reprofile' ? runStatusLabels[activeRun.status] : '重新识别'}
                          </button>
                        </>
                      )}
                      <button
                        className="rw-button"
                        type="button"
                        disabled={source.status !== 'active'}
                        title={
                          source.status === 'active'
                            ? '进入该数据源的导入管理'
                            : '数据源当前不可创建导入任务'
                        }
                        onClick={() => onManageImports(source)}
                      >
                        {source.status === 'active' ? '进入导入' : '不可导入'}
                      </button>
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
              label="数据源分页"
              onPrevious={() => setPage((currentPage) => Math.max(1, currentPage - 1))}
              onNext={() => setPage((currentPage) => currentPage + 1)}
            />
          )}
        </>
      )}

      {isCreateOpen && (
        <ResourceDrawer
          eyebrow="New source"
          title="登记数据源"
          description="只保存真实来源信息；创建后即可作为岗位导入的父级资源。"
          onClose={() => setIsCreateOpen(false)}
        >
          <CreateDataSourceForm onCreated={handleCreated} />
        </ResourceDrawer>
      )}
    </section>
  )
}
