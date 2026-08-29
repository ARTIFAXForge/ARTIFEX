import {
  useEffect,
  useState,
  type FormEvent,
} from 'react'
import {
  Radar,
  RefreshCw,
  Search,
} from 'lucide-react'
import { ApiRequestError } from '../../api/client.ts'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace.tsx'
import {
  getAllDataSources,
  type DataSource,
} from '../data-sources/api.ts'
import {
  discoveryRunStatusChoices,
  type DiscoveryRunStatusFilter,
  type JobDynamicsWindowDays,
} from '../../components/navigation/workspaceLocation.ts'
import {
  getDiscoveryRunRecords,
  type DiscoveryRunRecord,
  type DiscoveryRunRecordPage,
  type DiscoveryRunStatus,
} from './api.ts'
import { CollectionHealthSection } from './CollectionHealthSection.tsx'
import './DiscoveryRecordsPage.css'

/*
 * 路由那侧的状态白名单必须和这里的运行状态联合类型一字不差，否则深链会静默
 * 落到「全部状态」。两个方向都断言一次，任何一侧改动都会在编译期炸出来。
 */
const _statusFilterMatchesApi: DiscoveryRunStatus =
  discoveryRunStatusChoices[0] satisfies DiscoveryRunStatusFilter
const _apiMatchesStatusFilter: DiscoveryRunStatusFilter =
  'succeeded' satisfies DiscoveryRunStatus
void _statusFilterMatchesApi
void _apiMatchesStatusFilter

export type DiscoveryRecordsPageProps = {
  /** 来自路由的下钻参数：从待关注事项或岗位动态跳过来时预置筛选。 */
  initialSourceId?: string
  initialStatus?: DiscoveryRunStatusFilter
  healthWindowDays?: JobDynamicsWindowDays
  onHealthWindowChange?: (windowDays: JobDynamicsWindowDays) => void
}

type RecordsState =
  | { status: 'loading' }
  | { status: 'success'; data: DiscoveryRunRecordPage }
  | { status: 'error'; message: string }

type SourcesState =
  | { status: 'loading' }
  | { status: 'success'; items: DataSource[] }
  | { status: 'error' }

type AppliedFilters = {
  keyword: string
  sourceId: string
  status: DiscoveryRunStatus | ''
}

const runStatusLabels: Record<DiscoveryRunStatus, string> = {
  pending: '排队中',
  running: '执行中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

const runStatusTones: Record<DiscoveryRunStatus, string> = {
  pending: 'pending',
  running: 'running',
  succeeded: 'success',
  failed: 'failed',
  cancelled: 'archived',
}

const runTypeLabels: Record<DiscoveryRunRecord['run_type'], string> = {
  incremental: '增量发现',
  extended: '扩展发现',
  full: '全量发现',
}

const triggerLabels: Record<DiscoveryRunRecord['trigger_type'], string> = {
  manual: '手动触发',
  scheduled: '按计划触发',
  locator_repair: '入口修复触发',
  system: '系统触发',
}

function formatDateTime(value: string | null): string {
  if (!value) return '未开始'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(date)
}

function formatClockTime(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(date)
}

function formatDuration(durationMs: number | null): string {
  if (durationMs === null) return '尚未结束'
  if (durationMs < 1000) return `${durationMs} 毫秒`
  if (durationMs < 60_000) return `${(durationMs / 1000).toFixed(1)} 秒`
  const minutes = Math.floor(durationMs / 60_000)
  const seconds = Math.round((durationMs % 60_000) / 1000)
  return seconds === 60
    ? `${minutes + 1} 分钟`
    : `${minutes} 分 ${seconds} 秒`
}

function formatNumber(value: number): string {
  return new Intl.NumberFormat('zh-CN').format(value)
}

function formatTokens(record: DiscoveryRunRecord): string {
  if (!record.token_usage_available) return '未记录'
  return `${formatNumber(record.total_tokens)} tokens`
}

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return error.message
  }
  if (error instanceof Error) return error.message
  return '加载岗位发现运行记录时发生未知错误'
}

function RunMetric({
  label,
  value,
  detail,
  tone = '',
}: {
  label: string
  value: string | number
  detail?: string
  tone?: string
}) {
  return (
    <div className={`discovery-run-metric ${tone ? `discovery-run-metric--${tone}` : ''}`}>
      <dt>{label}</dt>
      <dd>{typeof value === 'number' ? formatNumber(value) : value}</dd>
      {detail && <small>{detail}</small>}
    </div>
  )
}

function DiscoveryRunRow({ record }: { record: DiscoveryRunRecord }) {
  const displayedPreviews = record.new_job_previews.slice(0, 3)
  const hiddenPreviewCount = Math.max(
    0,
    record.new_jobs - displayedPreviews.length,
  )
  const startedAt = record.started_at ?? record.created_at

  return (
    <article className="discovery-run-row">
      <header className="discovery-run-row__heading">
        <div className="discovery-run-row__identity">
          <div className="discovery-run-row__title-line">
            <strong>{record.source_name}</strong>
            <span className={`rw-pill rw-pill--${runStatusTones[record.status]}`}>
              {runStatusLabels[record.status]}
            </span>
          </div>
          <p>
            {runTypeLabels[record.run_type]}
            <span aria-hidden="true"> · </span>
            {triggerLabels[record.trigger_type]}
          </p>
        </div>
        <div className="discovery-run-row__time">
          <time dateTime={startedAt}>
            开始 {formatDateTime(startedAt)}
          </time>
          {record.finished_at && (
            <small>结束 {formatClockTime(record.finished_at)}</small>
          )}
        </div>
      </header>

      <section className="discovery-run-row__changes" aria-label="发现变化">
        <div className="discovery-run-row__outcome">
          <span>本次新发现</span>
          <p>
            <strong>{formatNumber(record.new_jobs)}</strong>
            <span>个岗位</span>
          </p>
          <small>
            扫描到 {formatNumber(record.items_discovered)} 个岗位项
            <br/>
            已存在 {formatNumber(record.known_items)} 个
          </small>
        </div>
        <div className="discovery-run-row__previews">
          <div className="discovery-run-row__previews-heading">
            <strong>{displayedPreviews.length > 0 ? '岗位预览' : '发现变化'}</strong>
            {hiddenPreviewCount > 0 && (
              <small>另有 {formatNumber(hiddenPreviewCount)} 个未展开</small>
            )}
          </div>
          {displayedPreviews.length > 0 ? (
            <ul>
              {displayedPreviews.map((preview, index) => (
                <li key={`${preview.title}-${preview.location ?? 'unknown'}-${index}`}>
                  <span>{preview.title}</span>
                  {preview.location && <small>{preview.location}</small>}
                </li>
              ))}
            </ul>
          ) : (
            <p>本次没有首次出现的岗位</p>
          )}
        </div>
      </section>

      <section className="discovery-run-row__diagnostics" aria-label="运行详情">
        <dl className="discovery-run-row__resource-metrics">
          <RunMetric label="运行耗时" value={formatDuration(record.duration_ms)} />
          <RunMetric
            label="模型用量"
            value={formatTokens(record)}
            detail={record.token_usage_available
              ? `输入 ${formatNumber(record.input_tokens)} · 输出 ${formatNumber(record.output_tokens)}`
              : '本次没有记录模型用量'}
          />
        </dl>
        <dl className="discovery-run-row__run-metrics">
          <RunMetric label="已入库" value={record.imported_jobs} />
          <RunMetric
            label="失败项"
            value={record.failed_items}
            tone={record.failed_items > 0 ? 'danger' : ''}
          />
          <RunMetric label="抓取页" value={record.pages_fetched} />
          <RunMetric label="入口更新" value={record.locator_updates} />
        </dl>
      </section>

      {record.error_summary && (
        <div className="discovery-run-row__error" role="status">
          <strong>异常摘要</strong>
          <span>{record.error_summary}</span>
        </div>
      )}
    </article>
  )
}

export function DiscoveryRecordsPage({
  initialSourceId,
  initialStatus,
  healthWindowDays = 30,
  onHealthWindowChange,
}: DiscoveryRecordsPageProps = {}) {
  const [keywordInput, setKeywordInput] = useState('')
  const [sourceInput, setSourceInput] = useState(initialSourceId ?? '')
  const [statusInput, setStatusInput] = useState<DiscoveryRunStatus | ''>(
    initialStatus ?? '',
  )
  const [filters, setFilters] = useState<AppliedFilters>({
    keyword: '',
    sourceId: initialSourceId ?? '',
    status: initialStatus ?? '',
  })
  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [state, setState] = useState<RecordsState>({ status: 'loading' })
  const [sources, setSources] = useState<SourcesState>({ status: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    void getAllDataSources(controller.signal)
      .then((items) => setSources({ status: 'success', items }))
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === 'AbortError') return
        setSources({ status: 'error' })
      })
    return () => controller.abort()
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void getDiscoveryRunRecords({
      page,
      pageSize: 20,
      keyword: filters.keyword || undefined,
      sourceId: filters.sourceId || undefined,
      status: filters.status || undefined,
      signal: controller.signal,
    })
      .then((data) => setState({ status: 'success', data }))
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === 'AbortError') return
        setState({ status: 'error', message: getErrorMessage(error) })
      })
    return () => controller.abort()
  }, [filters, page, requestVersion])

  const hasActiveFilters =
    filters.keyword !== '' || filters.sourceId !== '' || filters.status !== ''

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setPage(1)
    setState({ status: 'loading' })
    setFilters({
      keyword: keywordInput.trim(),
      sourceId: sourceInput,
      status: statusInput,
    })
  }

  function clearFilters() {
    setKeywordInput('')
    setSourceInput('')
    setStatusInput('')
    setPage(1)
    setState({ status: 'loading' })
    setFilters({ keyword: '', sourceId: '', status: '' })
  }

  function reload() {
    setState({ status: 'loading' })
    setRequestVersion((current) => current + 1)
  }

  return (
    <section className="resource-page discovery-records-page" aria-labelledby="discovery-records-heading">
      <ResourcePageHeader
        icon={Radar}
        headingId="discovery-records-heading"
        eyebrow="标准与治理"
        title="岗位发现运行"
        actions={(
          <button className="rw-button rw-button--quiet" type="button" onClick={reload}>
            <RefreshCw size={15} aria-hidden="true" />刷新
          </button>
        )}
      />

      {/*
        运维口径的汇总从工作区概览搬到这里：先看管线整体好不好，再往下看逐条运行。
        概览只保留一行摘要与入口。
      */}
      <CollectionHealthSection
        windowDays={healthWindowDays}
        sourceId={filters.sourceId || undefined}
        onWindowChange={(days) => onHealthWindowChange?.(days)}
      />

      <form className="rw-commandbar discovery-records-commandbar" role="search" onSubmit={applyFilters}>
        <label className="rw-control">
          <span>数据源或执行说明</span>
          <input
            value={keywordInput}
            onChange={(event) => setKeywordInput(event.target.value)}
            placeholder="搜索运行记录"
          />
        </label>

        <label className="rw-control">
          <span>数据源名称</span>
          <select
            value={sourceInput}
            disabled={sources.status !== 'success'}
            onChange={(event) => setSourceInput(event.target.value)}
          >
            <option value="">
              {sources.status === 'loading'
                ? '正在读取数据源'
                : sources.status === 'error'
                  ? '数据源目录不可用'
                  : '全部数据源'}
            </option>
            {sources.status === 'success' && sources.items.map((source) => (
              <option key={source.source_id} value={source.source_id}>{source.name}</option>
            ))}
          </select>
        </label>

        <label className="rw-control">
          <span>运行状态</span>
          <select
            value={statusInput}
            onChange={(event) => setStatusInput(event.target.value as DiscoveryRunStatus | '')}
          >
            <option value="">全部状态</option>
            {Object.entries(runStatusLabels).map(([status, label]) => (
              <option key={status} value={status}>{label}</option>
            ))}
          </select>
        </label>

        <div className="rw-inline-actions">
          {hasActiveFilters && (
            <button className="rw-button rw-button--quiet" type="button" onClick={clearFilters}>
              清除
            </button>
          )}
          <button className="rw-button" type="submit">
            <Search size={15} aria-hidden="true" />应用
          </button>
        </div>
      </form>

      {state.status === 'loading' && (
        <ResourceFeedback tone="loading">正在读取岗位发现运行记录……</ResourceFeedback>
      )}

      {state.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="岗位发现运行记录不可用"
          action={<button className="rw-button" type="button" onClick={reload}>重新加载</button>}
        >
          {state.message}
        </ResourceFeedback>
      )}

      {state.status === 'success' && state.data.items.length === 0 && (
        <ResourceEmpty
          title={hasActiveFilters ? '没有匹配的岗位发现运行' : '暂无岗位发现运行'}
          description={hasActiveFilters ? '调整或清除筛选条件后重试。' : '数据源完成一次岗位发现后，运行记录会显示在这里。'}
          action={hasActiveFilters ? <button className="rw-button" type="button" onClick={clearFilters}>清除筛选</button> : undefined}
        />
      )}

      {state.status === 'success' && state.data.items.length > 0 && (
        <div className="rw-collection discovery-records-list" aria-live="polite">
          {state.data.items.map((record, index) => (
            <DiscoveryRunRow
              key={`${record.source_name}-${record.created_at}-${index}`}
              record={record}
            />
          ))}
        </div>
      )}

      {state.status === 'success' && state.data.total > 0 && (
        <ResourcePagination
          page={state.data.page}
          total={state.data.total}
          rangeLabel={`当前显示 ${(state.data.page - 1) * state.data.page_size + 1}–${Math.min(state.data.page * state.data.page_size, state.data.total)}`}
          hasNext={state.data.has_next}
          label="岗位发现运行记录分页"
          onPrevious={() => {
            setState({ status: 'loading' })
            setPage((current) => Math.max(1, current - 1))
          }}
          onNext={() => {
            setState({ status: 'loading' })
            setPage((current) => current + 1)
          }}
        />
      )}
    </section>
  )
}
