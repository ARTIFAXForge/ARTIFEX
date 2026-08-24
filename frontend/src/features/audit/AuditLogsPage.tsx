import {
  useEffect,
  useState,
  type FormEvent,
} from 'react'
import {
  AlertCircle,
  Check,
  Clock,
  ChevronDown,
  ChevronUp,
  RefreshCw,
  Search,
  X,
} from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import {
  getAuditLogs,
  type AuditJsonObject,
  type AuditLogItem,
  type AuditLogPage,
} from './api'
import { getAuditSummary } from './auditSummary'
import './AuditLogsPage.css'

type AuditLogsState =
  | { status: 'loading' }
  | { status: 'success'; data: AuditLogPage }
  | { status: 'error'; message: string }

type AppliedFilters = {
  resourceType: string
  resourceId: string
}

type AuditEventProps = {
  item: AuditLogItem
  expanded: boolean
  rawDataOpen: boolean
  onToggle: () => void
  onToggleRawData: () => void
}

function getAuditErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) {
    return '无法连接审计服务，请确认后端服务已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '加载审计记录时发生未知错误'
}

function formatDateTime(value: string): string {
  const date = new Date(value)

  if (Number.isNaN(date.getTime())) {
    return value
  }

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

function formatRawJson(data: AuditJsonObject | null): string {
  return data === null ? 'null' : JSON.stringify(data, null, 2) ?? 'null'
}

function getActorType(item: AuditLogItem): string {
  return item.actor_type ?? '未知类型'
}

function getActorId(item: AuditLogItem): string {
  return item.actor_id ?? '未记录身份'
}

function getPaginationLabel(data: AuditLogPage): string {
  if (data.total === 0 || data.items.length === 0) {
    return '暂无记录'
  }

  const start = (data.page - 1) * data.page_size + 1
  const end = Math.min(data.page * data.page_size, data.total)
  return `显示 ${start}-${end} 条 · 共 ${data.total} 条`
}

function AuditJsonPane({
  label,
  data,
}: {
  label: string
  data: AuditJsonObject | null
}) {
  return (
    <div className="audit-json-pane">
      <div className="audit-json-pane__header">
        <span>{label}</span>
        <span className="audit-json-pane__type">JSON</span>
      </div>
      <pre>{formatRawJson(data)}</pre>
    </div>
  )
}

function AuditEvent({
  item,
  expanded,
  rawDataOpen,
  onToggle,
  onToggleRawData,
}: AuditEventProps) {
  const summary = getAuditSummary(item)

  return (
    <article
      className={`audit-event${expanded ? ' audit-event--expanded' : ''}`}
      data-tone={summary.tone}
    >
      <button
        className="audit-event__row"
        type="button"
        aria-expanded={expanded}
        aria-controls={`audit-detail-${item.audit_id}`}
        onClick={onToggle}
      >
        <span className="audit-event__cell audit-event__time">
          <span className="audit-event__mobile-label">时间</span>
          <time dateTime={item.created_at}>{formatDateTime(item.created_at)}</time>
        </span>
        <span className="audit-event__cell audit-event__actor">
          <span className="audit-event__mobile-label">操作者</span>
          <strong>{getActorId(item)}</strong>
          <code>{getActorType(item)}</code>
        </span>
        <span className="audit-event__cell audit-event__action">
          <span className="audit-event__mobile-label">动作</span>
          <strong>{summary.label}</strong>
          <code>{item.action}</code>
        </span>
        <span className="audit-event__cell audit-event__resource">
          <span className="audit-event__mobile-label">资源</span>
          <strong>{item.resource_type}</strong>
          <code title={item.resource_id}>{item.resource_id}</code>
        </span>
        <span className={`audit-event__cell audit-event__outcome audit-event__outcome--${summary.tone}`}>
          <span className="audit-event__mobile-label">结果</span>
          <span className="audit-event__outcome-value">
            {summary.outcome}
            {summary.tone === 'success' && <Check size={15} aria-hidden="true" />}
          </span>
        </span>
        <span className="audit-event__toggle" aria-hidden="true">
          {expanded ? <ChevronUp size={17} /> : <ChevronDown size={17} />}
        </span>
      </button>

      {expanded && (
        <div
          className="audit-event__detail"
          id={`audit-detail-${item.audit_id}`}
        >
          <div className="audit-event__summary">
            <div className="audit-event__summary-copy">
              <span className="audit-detail-label">记录摘要</span>
              <p>{summary.description}</p>
            </div>

            <dl className="audit-event__facts">
              <div>
                <dt>变更原因</dt>
                <dd>{summary.reason ?? '未提供'}</dd>
              </div>
              <div>
                <dt>请求编号</dt>
                <dd>{item.request_id ?? '未记录'}</dd>
              </div>
              <div>
                <dt>审计 ID</dt>
                <dd>{item.audit_id}</dd>
              </div>
            </dl>
          </div>

          <div className="audit-raw-data">
            <div className="audit-raw-data__header">
              <div>
                <span className="audit-detail-label">原始变更数据</span>
                <span className="audit-raw-data__helper">仅用于管理员排查</span>
              </div>
              <button
                className="audit-raw-data__toggle"
                type="button"
                aria-expanded={rawDataOpen}
                onClick={onToggleRawData}
              >
                {rawDataOpen ? '收起原始变更数据' : '查看原始变更数据'}
                {rawDataOpen ? <ChevronUp size={15} aria-hidden="true" /> : <ChevronDown size={15} aria-hidden="true" />}
              </button>
            </div>

            {rawDataOpen && (
              <div className="audit-json-grid">
                <AuditJsonPane label="变更前" data={item.before_data} />
                <AuditJsonPane label="变更后" data={item.after_data} />
              </div>
            )}
          </div>
        </div>
      )}
    </article>
  )
}

function AuditLogsSkeleton() {
  return (
    <div className="audit-list audit-list--skeleton" aria-label="正在加载审计记录">
      {[1, 2, 3].map((row) => (
        <div className="audit-skeleton-row" key={row}>
          <span />
          <span />
          <span />
          <span />
          <span />
        </div>
      ))}
    </div>
  )
}

export function AuditLogsPage() {
  const [resourceTypeInput, setResourceTypeInput] = useState('')
  const [resourceIdInput, setResourceIdInput] = useState('')
  const [filters, setFilters] = useState<AppliedFilters>({
    resourceType: '',
    resourceId: '',
  })
  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [expandedAuditId, setExpandedAuditId] = useState<string | null>(null)
  const [rawDataOpen, setRawDataOpen] = useState(false)
  const [state, setState] = useState<AuditLogsState>({
    status: 'loading',
  })

  useEffect(() => {
    const controller = new AbortController()

    void getAuditLogs({
      page,
      resourceType: filters.resourceType || undefined,
      resourceId: filters.resourceId || undefined,
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) {
          setState({ status: 'success', data })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setState({
            status: 'error',
            message: getAuditErrorMessage(error),
          })
        }
      })

    return () => controller.abort()
  }, [filters, page, requestVersion])

  function resetExpandedState() {
    setExpandedAuditId(null)
    setRawDataOpen(false)
  }

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()

    const nextFilters = {
      resourceType: resourceTypeInput.trim(),
      resourceId: resourceIdInput.trim(),
    }
    const filtersUnchanged =
      nextFilters.resourceType === filters.resourceType &&
      nextFilters.resourceId === filters.resourceId

    resetExpandedState()
    setState({ status: 'loading' })
    setFilters(nextFilters)

    if (page !== 1) {
      setPage(1)
    } else if (filtersUnchanged) {
      setRequestVersion((version) => version + 1)
    }
  }

  function clearFilters() {
    const filtersAlreadyClear =
      filters.resourceType === '' && filters.resourceId === ''

    setResourceTypeInput('')
    setResourceIdInput('')
    resetExpandedState()
    setState({ status: 'loading' })
    setFilters({ resourceType: '', resourceId: '' })

    if (page !== 1) {
      setPage(1)
    } else if (filtersAlreadyClear) {
      setRequestVersion((version) => version + 1)
    }
  }

  function reloadAuditLogs() {
    resetExpandedState()
    setState({ status: 'loading' })
    setRequestVersion((version) => version + 1)
  }

  function goToPage(nextPage: number) {
    if (nextPage < 1) {
      return
    }

    if (
      state.status === 'success' &&
      nextPage > state.data.page &&
      !state.data.has_next
    ) {
      return
    }

    resetExpandedState()
    setState({ status: 'loading' })
    setPage(nextPage)
  }

  return (
    <main className="audit-page" aria-labelledby="audit-logs-heading">
      <div className="audit-page__inner">
        <header className="audit-page__header">
          <div>
            <p className="audit-page__eyebrow">GOVERNANCE / TRACE</p>
            <div className="audit-page__title-row">
              <h1 id="audit-logs-heading" className="audit-page__title">
                <span className="audit-page__title-icon" aria-hidden="true">
                  <Clock size={22} strokeWidth={1.8} />
                </span>
                <span>审计记录</span>
              </h1>
            </div>
          </div>

          <button className="audit-page__reload" type="button" onClick={reloadAuditLogs}>
            <RefreshCw size={16} aria-hidden="true" />
            重新加载
          </button>
        </header>

        <form className="audit-filter" onSubmit={applyFilters}>
          <label className="audit-field">
            <span>资源类型</span>
            <input
              value={resourceTypeInput}
              placeholder="如 skill / extraction_revision"
              onChange={(event) => setResourceTypeInput(event.target.value)}
            />
          </label>

          <label className="audit-field">
            <span>资源 ID</span>
            <input
              value={resourceIdInput}
              placeholder="输入完整资源 ID"
              onChange={(event) => setResourceIdInput(event.target.value)}
            />
          </label>

          <div className="audit-filter__actions">
            <button className="audit-button audit-button--primary" type="submit">
              <Search size={15} aria-hidden="true" />
              应用筛选
            </button>
            <button className="audit-button audit-button--quiet" type="button" onClick={clearFilters}>
              <X size={15} aria-hidden="true" />
              清除
            </button>
          </div>
        </form>

        <section className="audit-results" aria-labelledby="audit-results-heading">
            <div className="audit-results__heading">
              <div>
                <h2 id="audit-results-heading">审计事件</h2>
              </div>
            </div>

          {state.status === 'loading' && <AuditLogsSkeleton />}

          {state.status === 'error' && (
            <div className="audit-state audit-state--error" role="alert">
              <div className="audit-state__icon" aria-hidden="true">
                <AlertCircle size={18} />
              </div>
              <div>
                <h3>审计记录暂时不可用</h3>
                <p>{state.message}</p>
              </div>
              <button className="audit-button audit-button--quiet" type="button" onClick={reloadAuditLogs}>
                <RefreshCw size={15} aria-hidden="true" />
                重新加载
              </button>
            </div>
          )}

          {state.status === 'success' && state.data.items.length === 0 && (
            <div className="audit-state audit-state--empty">
              <div>
                <h3>没有找到审计记录</h3>
                <p>尝试清除资源筛选，或输入完整资源 ID。</p>
              </div>
              <button className="audit-button audit-button--quiet" type="button" onClick={clearFilters}>
                清除筛选
              </button>
            </div>
          )}

          {state.status === 'success' && state.data.items.length > 0 && (
            <div className="audit-list" aria-live="polite">
              <div className="audit-list__head" aria-hidden="true">
                <span>时间</span>
                <span>操作者</span>
                <span>动作</span>
                <span>资源</span>
                <span>结果</span>
                <span />
              </div>
              {state.data.items.map((item) => (
                <AuditEvent
                  key={item.audit_id}
                  item={item}
                  expanded={expandedAuditId === item.audit_id}
                  rawDataOpen={expandedAuditId === item.audit_id && rawDataOpen}
                  onToggle={() => {
                    const nextExpanded = expandedAuditId === item.audit_id ? null : item.audit_id
                    setExpandedAuditId(nextExpanded)
                    setRawDataOpen(false)
                  }}
                  onToggleRawData={() => setRawDataOpen((open) => !open)}
                />
              ))}
            </div>
          )}
        </section>

        {state.status === 'success' && state.data.total > 0 && (
          <nav className="audit-pagination" aria-label="审计记录分页">
            <button
              className="audit-button audit-button--pagination"
              type="button"
              disabled={state.data.page <= 1}
              onClick={() => goToPage(state.data.page - 1)}
            >
              上一页
            </button>
            <span className="audit-pagination__page" aria-current="page">{state.data.page}</span>
            <button
              className="audit-button audit-button--pagination"
              type="button"
              disabled={!state.data.has_next}
              onClick={() => goToPage(state.data.page + 1)}
            >
              下一页
            </button>
            <span className="audit-pagination__label">{getPaginationLabel(state.data)}</span>
          </nav>
        )}
      </div>
    </main>
  )
}
