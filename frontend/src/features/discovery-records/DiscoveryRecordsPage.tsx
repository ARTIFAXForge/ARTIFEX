import {
  useEffect,
  useState,
  type FormEvent,
} from 'react'
import {
  ArrowUpRight,
  ExternalLink,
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
  getDiscoveryRecords,
  type DiscoveryRecordPage,
  type DiscoveryRecordStatus,
} from './api.ts'
import './DiscoveryRecordsPage.css'

type DiscoveryRecordsPageProps = {
  onOpenJob?: (jobId: string) => void
}

type RecordsState =
  | { status: 'loading' }
  | { status: 'success'; data: DiscoveryRecordPage }
  | { status: 'error'; message: string }

type SourcesState =
  | { status: 'loading' }
  | { status: 'success'; items: DataSource[] }
  | { status: 'error' }

type AppliedFilters = {
  keyword: string
  sourceId: string
  status: DiscoveryRecordStatus | ''
}

const discoveryStatusLabels: Record<DiscoveryRecordStatus, string> = {
  discovered: '已发现',
  pending_review: '待人工确认',
  approved: '已选择导入',
  queued: '等待抽取',
  fetching: '抽取中',
  ingested: '已导入',
  known: '已存在',
  dismissed: '已放弃',
  retryable_failed: '等待重试',
  permanent_failed: '处理失败',
}

const discoveryStatusTones: Record<DiscoveryRecordStatus, string> = {
  discovered: 'pending',
  pending_review: 'warning',
  approved: 'approved',
  queued: 'info',
  fetching: 'running',
  ingested: 'success',
  known: 'info',
  dismissed: 'archived',
  retryable_failed: 'warning',
  permanent_failed: 'failed',
}

function formatDateTime(value: string | null): string {
  if (!value) return '未记录'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(date)
}

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }
  if (error instanceof Error) return error.message
  return '加载发现岗位记录时发生未知错误'
}

export function DiscoveryRecordsPage({
  onOpenJob,
}: DiscoveryRecordsPageProps) {
  const [keywordInput, setKeywordInput] = useState('')
  const [sourceInput, setSourceInput] = useState('')
  const [statusInput, setStatusInput] = useState<DiscoveryRecordStatus | ''>('')
  const [filters, setFilters] = useState<AppliedFilters>({
    keyword: '',
    sourceId: '',
    status: '',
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
    void getDiscoveryRecords({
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
        title="发现岗位记录"
        actions={(
          <button className="rw-button rw-button--quiet" type="button" onClick={reload}>
            <RefreshCw size={15} aria-hidden="true" />刷新
          </button>
        )}
        context="查看数据源发现的岗位，以及人工确认、抽取和导入进度。"
      />

      <form className="rw-commandbar discovery-records-commandbar" role="search" onSubmit={applyFilters}>
        <div className="rw-commandbar__lead">
          <strong>岗位发现记录</strong>
          <small>仅展示业务信息；岗位编号用于区分同名岗位。</small>
        </div>

        <label className="rw-control rw-control--wide">
          <span>岗位名称</span>
          <input
            value={keywordInput}
            onChange={(event) => setKeywordInput(event.target.value)}
            placeholder="输入岗位名称或岗位编号"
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
          <span>发现状态</span>
          <select
            value={statusInput}
            onChange={(event) => setStatusInput(event.target.value as DiscoveryRecordStatus | '')}
          >
            <option value="">全部状态</option>
            {Object.entries(discoveryStatusLabels).map(([status, label]) => (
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
        <ResourceFeedback tone="loading">正在读取发现岗位记录……</ResourceFeedback>
      )}

      {state.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="发现岗位记录不可用"
          action={<button className="rw-button" type="button" onClick={reload}>重新加载</button>}
        >
          {state.message}
        </ResourceFeedback>
      )}

      {state.status === 'success' && state.data.items.length === 0 && (
        <ResourceEmpty
          title={hasActiveFilters ? '没有匹配的发现岗位记录' : '暂无发现岗位记录'}
          description={hasActiveFilters ? '调整或清除筛选条件后重试。' : '数据源完成岗位发现后，候选岗位会显示在这里。'}
          action={hasActiveFilters ? <button className="rw-button" type="button" onClick={clearFilters}>清除筛选</button> : undefined}
        />
      )}

      {state.status === 'success' && state.data.items.length > 0 && (
        <div className="rw-collection discovery-records-list" aria-live="polite">
          <div className="rw-collection__titlebar">
            <div>
              <h2>发现岗位</h2>
              <p>共 {state.data.total} 条记录</p>
            </div>
          </div>

          <div className="discovery-records-list__head" aria-hidden="true">
            <span>岗位</span>
            <span>数据源</span>
            <span>状态</span>
            <span>时间</span>
          </div>

          {state.data.items.map((record) => (
            <article className="discovery-record-row" key={record.candidate_id}>
              <div className="discovery-record-row__job">
                <span className="discovery-record-row__mobile-label">岗位</span>
                <strong>{record.job_title}</strong>
                {record.job_number && <code>{record.job_number}</code>}
                <small>{record.location || '地点未记录'}</small>
                {record.job_id && onOpenJob && (
                  <button
                    className="discovery-record-row__link"
                    type="button"
                    onClick={() => onOpenJob(record.job_id as string)}
                  >
                    打开岗位<ArrowUpRight size={14} aria-hidden="true" />
                  </button>
                )}
              </div>

              <div className="discovery-record-row__source">
                <span className="discovery-record-row__mobile-label">数据源</span>
                <strong>{record.source_name}</strong>
                {record.source_url && (
                  <a href={record.source_url} target="_blank" rel="noreferrer">
                    查看来源<ExternalLink size={13} aria-hidden="true" />
                  </a>
                )}
              </div>

              <div className="discovery-record-row__status">
                <span className="discovery-record-row__mobile-label">状态</span>
                <span className={`rw-pill rw-pill--${discoveryStatusTones[record.status]}`}>
                  {discoveryStatusLabels[record.status]}
                </span>
                {record.error_message && <small role="status">{record.error_message}</small>}
              </div>

              <div className="discovery-record-row__time">
                <span className="discovery-record-row__mobile-label">时间</span>
                <time dateTime={record.first_discovered_at}>
                  发现 {formatDateTime(record.first_discovered_at)}
                </time>
                <time dateTime={record.date_posted ?? undefined}>
                  发布 {formatDateTime(record.date_posted)}
                </time>
              </div>
            </article>
          ))}
        </div>
      )}

      {state.status === 'success' && state.data.total > 0 && (
        <ResourcePagination
          page={state.data.page}
          total={state.data.total}
          rangeLabel={`当前显示 ${(state.data.page - 1) * state.data.page_size + 1}–${Math.min(state.data.page * state.data.page_size, state.data.total)}`}
          hasNext={state.data.has_next}
          label="发现岗位记录分页"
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
