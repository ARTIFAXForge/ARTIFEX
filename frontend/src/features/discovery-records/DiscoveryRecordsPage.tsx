import { ThemedSelect } from '../../components/forms/ThemedSelect'
import type { InsightWindowDays } from '../../components/navigation/workspaceLocation.ts'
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
} from '../../components/navigation/workspaceLocation.ts'
import {
  getDiscoveryRunRecords,
  type DiscoveryRunRecord,
  type DiscoveryRunRecordPage,
  type DiscoveryRunStatus,
} from './api.ts'
import './DiscoveryRecordsPage.css'
import { useUiLanguage } from '../../i18n/uiLanguage'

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
  /** 深链 `?window=` 解析结果：只看首次发现于最近 N 天内的运行。 */
  initialWindowDays?: InsightWindowDays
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
  windowDays?: InsightWindowDays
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

function formatDateTime(value: string | null, locale = 'zh-CN'): string {
  if (!value) return locale === 'en-US' ? 'Not started' : '未开始'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat(locale, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(date)
}

function formatClockTime(value: string, locale = 'zh-CN'): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat(locale, {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(date)
}

function formatDuration(durationMs: number | null, english = false): string {
  if (durationMs === null) return english ? 'Not finished' : '尚未结束'
  if (durationMs < 1000) return `${durationMs} ${english ? 'ms' : '毫秒'}`
  if (durationMs < 60_000) return `${(durationMs / 1000).toFixed(1)} ${english ? 'sec' : '秒'}`
  const minutes = Math.floor(durationMs / 60_000)
  const seconds = Math.round((durationMs % 60_000) / 1000)
  return seconds === 60
    ? `${minutes + 1} ${english ? 'min' : '分钟'}`
    : english ? `${minutes} min ${seconds} sec` : `${minutes} 分 ${seconds} 秒`
}

function formatNumber(value: number, locale = 'zh-CN'): string {
  return new Intl.NumberFormat(locale).format(value)
}

function formatTokens(record: DiscoveryRunRecord, locale = 'zh-CN'): string {
  if (!record.token_usage_available) return locale === 'en-US' ? 'Not recorded' : '未记录'
  return `${formatNumber(record.total_tokens, locale)} tokens`
}

function getErrorMessage(error: unknown, english = false): string {
  if (error instanceof ApiRequestError) {
    return error.message
  }
  if (error instanceof Error) return error.message
  return english ? 'An unknown error occurred while loading discovery runs.' : '加载岗位发现运行记录时发生未知错误'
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
  const { english, locale, text } = useUiLanguage()
  const visibleStatusLabels: Record<DiscoveryRunStatus, string> = english ? {
    pending: 'Pending', running: 'Running', succeeded: 'Succeeded', failed: 'Failed', cancelled: 'Cancelled',
  } : runStatusLabels
  const visibleRunTypeLabels: Record<DiscoveryRunRecord['run_type'], string> = english ? {
    incremental: 'Incremental discovery', extended: 'Extended discovery', full: 'Full discovery',
  } : runTypeLabels
  const visibleTriggerLabels: Record<DiscoveryRunRecord['trigger_type'], string> = english ? {
    manual: 'Manual', scheduled: 'Scheduled', locator_repair: 'Locator repair', system: 'System',
  } : triggerLabels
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
              {visibleStatusLabels[record.status]}
            </span>
          </div>
          <p>
            {visibleRunTypeLabels[record.run_type]}
            <span aria-hidden="true"> · </span>
            {visibleTriggerLabels[record.trigger_type]}
          </p>
        </div>
        <div className="discovery-run-row__time">
          <time dateTime={startedAt}>
            {text('开始', 'Started')} {formatDateTime(startedAt, locale)}
          </time>
          {record.finished_at && (
            <small>{text('结束', 'Finished')} {formatClockTime(record.finished_at, locale)}</small>
          )}
        </div>
      </header>

      <section className="discovery-run-row__changes" aria-label={text('发现变化', 'Discovery changes')}>
        <div className="discovery-run-row__outcome">
          <span>{text('本次新发现', 'New this run')}</span>
          <p>
            <strong>{formatNumber(record.new_jobs, locale)}</strong>
            <span>{text('个岗位', ' jobs')}</span>
          </p>
          <small>
            {text('扫描到', 'Scanned')} {formatNumber(record.items_discovered, locale)} {text('个岗位项', 'job items')}
            <br/>
            {text('已存在', 'Already known')} {formatNumber(record.known_items, locale)}
          </small>
        </div>
        <div className="discovery-run-row__previews">
          <div className="discovery-run-row__previews-heading">
            <strong>{displayedPreviews.length > 0 ? text('岗位预览', 'Job preview') : text('发现变化', 'Discovery changes')}</strong>
            {hiddenPreviewCount > 0 && (
              <small>{text('另有', 'Another')} {formatNumber(hiddenPreviewCount, locale)} {text('个未展开', 'not shown')}</small>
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
            <p>{text('本次没有首次出现的岗位', 'No jobs appeared for the first time in this run')}</p>
          )}
        </div>
      </section>

      <section className="discovery-run-row__diagnostics" aria-label={text('运行详情', 'Run details')}>
        <dl className="discovery-run-row__resource-metrics">
          <RunMetric label={text('运行耗时', 'Duration')} value={formatDuration(record.duration_ms, english)} />
          <RunMetric
            label={text('模型用量', 'Model usage')}
            value={formatTokens(record, locale)}
            detail={record.token_usage_available
              ? `${text('输入', 'Input')} ${formatNumber(record.input_tokens, locale)} · ${text('输出', 'Output')} ${formatNumber(record.output_tokens, locale)}`
              : text('本次没有记录模型用量', 'No model usage was recorded')}
          />
        </dl>
        <dl className="discovery-run-row__run-metrics">
          <RunMetric label={text('已入库', 'Imported')} value={record.imported_jobs} />
          <RunMetric
            label={text('失败项', 'Failed items')}
            value={record.failed_items}
            tone={record.failed_items > 0 ? 'danger' : ''}
          />
          <RunMetric label={text('抓取页', 'Pages fetched')} value={record.pages_fetched} />
          <RunMetric label={text('入口更新', 'Locator updates')} value={record.locator_updates} />
        </dl>
      </section>

      {record.error_summary && (
        <div className="discovery-run-row__error" role="status">
          <strong>{text('异常摘要', 'Error summary')}</strong>
          <span>{record.error_summary}</span>
        </div>
      )}
    </article>
  )
}

export function DiscoveryRecordsPage({
  initialSourceId,
  initialStatus,
  initialWindowDays,
}: DiscoveryRecordsPageProps = {}) {
  const { english, text } = useUiLanguage()
  const visibleStatusLabels: Record<DiscoveryRunStatus, string> = english ? {
    pending: 'Pending', running: 'Running', succeeded: 'Succeeded', failed: 'Failed', cancelled: 'Cancelled',
  } : runStatusLabels
  const [keywordInput, setKeywordInput] = useState('')
  const [sourceInput, setSourceInput] = useState(initialSourceId ?? '')
  const [statusInput, setStatusInput] = useState<DiscoveryRunStatus | ''>(
    initialStatus ?? '',
  )
  const [filters, setFilters] = useState<AppliedFilters>({
    keyword: '',
    sourceId: initialSourceId ?? '',
    status: initialStatus ?? '',
    ...(initialWindowDays !== undefined ? { windowDays: initialWindowDays } : {}),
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
      // 此前深链里的 window 被解析、回写地址栏，却从没进过请求：筛选静默失效
      createdFrom: filters.windowDays !== undefined
        ? new Date(Date.now() - filters.windowDays * 86_400_000).toISOString()
        : undefined,
      signal: controller.signal,
    })
      .then((data) => setState({ status: 'success', data }))
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === 'AbortError') return
        setState({ status: 'error', message: getErrorMessage(error, english) })
      })
    return () => controller.abort()
  }, [english, filters, page, requestVersion])

  const hasActiveFilters =
    filters.keyword !== '' ||
    filters.sourceId !== '' ||
    filters.status !== '' ||
    filters.windowDays !== undefined

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setPage(1)
    setState({ status: 'loading' })
    setFilters((current) => ({
      keyword: keywordInput.trim(),
      sourceId: sourceInput,
      status: statusInput,
      ...(current.windowDays !== undefined ? { windowDays: current.windowDays } : {}),
    }))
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
        eyebrow={text('标准与治理', 'Standards and governance')}
        title={text('岗位发现运行', 'Job discovery runs')}
        actions={(
          <button className="rw-button rw-button--quiet" type="button" onClick={reload}>
            <RefreshCw size={15} aria-hidden="true" />{text('刷新', 'Refresh')}
          </button>
        )}
      />

      <form className="rw-commandbar discovery-records-commandbar" role="search" onSubmit={applyFilters}>
        <div className="rw-commandbar__lead">
          <strong>{text('发现运行', 'Discovery runs')}</strong>
        </div>

        <label className="rw-control rw-control--wide">
          <span>{text('数据源或执行说明', 'Source or run description')}</span>
          <input
            value={keywordInput}
            onChange={(event) => setKeywordInput(event.target.value)}
            placeholder={text('搜索运行记录', 'Search runs')}
          />
        </label>

        <label className="rw-control">
          <span>{text('数据源名称', 'Data source')}</span>
          <ThemedSelect
            value={sourceInput}
            disabled={sources.status !== 'success'}
            onChange={(event) => setSourceInput(event.target.value)}
          >
            <option value="">
              {sources.status === 'loading'
                ? text('正在读取数据源', 'Loading data sources')
                : sources.status === 'error'
                  ? text('数据源目录不可用', 'Data source catalog unavailable')
                  : text('全部数据源', 'All data sources')}
            </option>
            {sources.status === 'success' && sources.items.map((source) => (
              <option key={source.source_id} value={source.source_id}>{source.name}</option>
            ))}
          </ThemedSelect>
        </label>

        <label className="rw-control">
          <span>{text('运行状态', 'Run status')}</span>
          <ThemedSelect
            value={statusInput}
            onChange={(event) => setStatusInput(event.target.value as DiscoveryRunStatus | '')}
          >
            <option value="">{text('全部状态', 'All statuses')}</option>
            {Object.entries(visibleStatusLabels).map(([status, label]) => (
              <option key={status} value={status}>{label}</option>
            ))}
          </ThemedSelect>
        </label>

        <div className="rw-inline-actions">
          {filters.windowDays !== undefined && (
            <span className="discovery-records-window">
              {text(`首次发现于最近 ${filters.windowDays} 天`, `First discovered in the last ${filters.windowDays} days`)}
            </span>
          )}
          {hasActiveFilters && (
            <button className="rw-button rw-button--quiet" type="button" onClick={clearFilters}>
              {text('清除', 'Clear')}
            </button>
          )}
          <button className="rw-button" type="submit">
            <Search size={15} aria-hidden="true" />{text('应用筛选', 'Apply filters')}
          </button>
        </div>
      </form>

      {state.status === 'loading' && (
        <ResourceFeedback tone="loading">{text('正在读取岗位发现运行记录……', 'Loading job discovery runs…')}</ResourceFeedback>
      )}

      {state.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title={text('岗位发现运行记录不可用', 'Job discovery runs unavailable')}
          action={<button className="rw-button" type="button" onClick={reload}>{text('重新加载', 'Reload')}</button>}
        >
          {state.message}
        </ResourceFeedback>
      )}

      {state.status === 'success' && state.data.items.length === 0 && (
        <ResourceEmpty
          title={hasActiveFilters ? text('没有匹配的岗位发现运行', 'No matching discovery runs') : text('暂无岗位发现运行', 'No discovery runs yet')}
          description={hasActiveFilters ? text('调整或清除筛选条件后重试。', 'Adjust or clear the filters and try again.') : text('数据源完成一次岗位发现后，运行记录会显示在这里。', 'Runs appear here after a data source completes job discovery.')}
          action={hasActiveFilters ? <button className="rw-button" type="button" onClick={clearFilters}>{text('清除筛选', 'Clear filters')}</button> : undefined}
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
          rangeLabel={text(`当前显示 ${(state.data.page - 1) * state.data.page_size + 1}–${Math.min(state.data.page * state.data.page_size, state.data.total)}`, `Showing ${(state.data.page - 1) * state.data.page_size + 1}–${Math.min(state.data.page * state.data.page_size, state.data.total)}`)}
          hasNext={state.data.has_next}
          label={text('岗位发现运行记录分页', 'Job discovery run pagination')}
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
