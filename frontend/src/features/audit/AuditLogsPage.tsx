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
}

type AuditEventProps = {
  item: AuditLogItem
  expanded: boolean
  onToggle: () => void
}

const resourceTypeLabels: Record<string, string> = {
  agent_action: '智能助手操作',
  authentication: '登录与认证',
  data_source: '数据源',
  extraction_revision: '岗位修订',
  job: '岗位',
  job_version: '岗位版本',
  match: '匹配分析',
  occupation_field: '岗位领域',
  resume: '简历',
  resume_skill: '简历技能',
  review_status: '审核状态',
  skill: '技能',
}

const outcomeLabels: Record<string, string> = {
  approved: '已通过',
  completed: '已完成',
  created: '已创建',
  failed: '失败',
  failure: '失败',
  published: '已发布',
  rejected: '已驳回',
  success: '成功',
  succeeded: '成功',
}

function getAuditErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return error.message
  }

  if (error instanceof TypeError) {
    return '审计服务暂不可用，请稍后重试'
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

function getActorType(item: AuditLogItem): string {
  if (item.actor_type === 'system' || item.actor_type === 'service') return '系统'
  return '用户'
}

function getActorId(item: AuditLogItem): string {
  if (item.actor_id?.includes('@')) return item.actor_id
  return getActorType(item)
}

function getPaginationLabel(data: AuditLogPage): string {
  if (data.total === 0 || data.items.length === 0) {
    return '暂无记录'
  }

  const start = (data.page - 1) * data.page_size + 1
  const end = Math.min(data.page * data.page_size, data.total)
  return `显示 ${start}-${end} 条 · 共 ${data.total} 条`
}

function AuditEvent({
  item,
  expanded,
  onToggle,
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
          {item.actor_id?.includes('@') && <span>{getActorType(item)}</span>}
        </span>
        <span className="audit-event__cell audit-event__action">
          <span className="audit-event__mobile-label">动作</span>
          <strong>{summary.label}</strong>
        </span>
        <span className="audit-event__cell audit-event__resource">
          <span className="audit-event__mobile-label">资源</span>
          <strong>{resourceTypeLabels[item.resource_type] ?? '系统资源'}</strong>
        </span>
        <span className={`audit-event__cell audit-event__outcome audit-event__outcome--${summary.tone}`}>
          <span className="audit-event__mobile-label">结果</span>
          <span className="audit-event__outcome-value">
            {outcomeLabels[summary.outcome.toLowerCase()] ?? summary.outcome}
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

            {summary.reason && <dl className="audit-event__facts">
              <div>
                <dt>变更原因</dt>
                <dd>{summary.reason}</dd>
              </div>
            </dl>}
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
  const [filters, setFilters] = useState<AppliedFilters>({
    resourceType: '',
  })
  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [expandedAuditId, setExpandedAuditId] = useState<string | null>(null)
  const [state, setState] = useState<AuditLogsState>({
    status: 'loading',
  })

  useEffect(() => {
    const controller = new AbortController()

    void getAuditLogs({
      page,
      resourceType: filters.resourceType || undefined,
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
  }

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()

    const nextFilters = {
      resourceType: resourceTypeInput.trim(),
    }
    const filtersUnchanged =
      nextFilters.resourceType === filters.resourceType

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
      filters.resourceType === ''

    setResourceTypeInput('')
    resetExpandedState()
    setState({ status: 'loading' })
    setFilters({ resourceType: '' })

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
            <p className="audit-page__eyebrow">治理</p>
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
            <select
              value={resourceTypeInput}
              onChange={(event) => setResourceTypeInput(event.target.value)}
            >
              <option value="">全部资源</option>
              {Object.entries(resourceTypeLabels).map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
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
                <p>可清除筛选后重试。</p>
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
                  onToggle={() => {
                    const nextExpanded = expandedAuditId === item.audit_id ? null : item.audit_id
                    setExpandedAuditId(nextExpanded)
                  }}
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
