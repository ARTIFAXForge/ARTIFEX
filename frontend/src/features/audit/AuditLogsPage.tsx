import { ThemedSelect } from '../../components/forms/ThemedSelect'
import {
  useEffect,
  useState,
  type FormEvent,
} from 'react'
import {
  ChevronDown,
  ChevronUp,
  Clock3,
  RefreshCw,
  Search,
} from 'lucide-react'
import {
  getApiErrorMessage,
  isAbortError,
} from '../../shared/errors/apiError.ts'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace.tsx'
import {
  getAuditLogs,
  type AuditLogItem,
  type AuditLogPage,
} from './api'
import { getAuditSummary, type AuditOutcomeTone } from './auditSummary'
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

/* 结果标记复用全站状态药丸；neutral 走 .rw-pill 的默认中性态。 */
const outcomePillModifiers: Record<AuditOutcomeTone, string> = {
  success: ' rw-pill--success',
  danger: ' rw-pill--danger',
  neutral: '',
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

function getRangeLabel(data: AuditLogPage): string {
  if (data.total === 0 || data.items.length === 0) {
    return '暂无记录'
  }

  const start = (data.page - 1) * data.page_size + 1
  const end = Math.min(data.page * data.page_size, data.total)
  return `当前显示 ${start}–${end}`
}

function AuditEvent({
  item,
  expanded,
  onToggle,
}: AuditEventProps) {
  const summary = getAuditSummary(item)

  return (
    <article className={`audit-row${expanded ? ' is-expanded' : ''}`}>
      <button
        className="audit-row__summary"
        type="button"
        aria-expanded={expanded}
        aria-controls={`audit-detail-${item.audit_id}`}
        onClick={onToggle}
      >
        <span className="audit-row__cell audit-row__time">
          <span className="audit-row__label">时间</span>
          <time dateTime={item.created_at}>{formatDateTime(item.created_at)}</time>
        </span>
        <span className="audit-row__cell audit-row__actor">
          <span className="audit-row__label">操作者</span>
          <strong>{getActorId(item)}</strong>
          {item.actor_id?.includes('@') && <small>{getActorType(item)}</small>}
        </span>
        <span className="audit-row__cell audit-row__action">
          <span className="audit-row__label">动作</span>
          <strong>{summary.label}</strong>
        </span>
        <span className="audit-row__cell audit-row__resource">
          <span className="audit-row__label">资源</span>
          <strong>{resourceTypeLabels[item.resource_type] ?? '系统资源'}</strong>
        </span>
        <span className="audit-row__cell audit-row__outcome">
          <span className="audit-row__label">结果</span>
          <span className={`rw-pill${outcomePillModifiers[summary.tone]}`}>
            {outcomeLabels[summary.outcome.toLowerCase()] ?? summary.outcome}
          </span>
        </span>
        <span className="audit-row__chevron" aria-hidden="true">
          {expanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
        </span>
      </button>

      {expanded && (
        <div className="audit-row__detail" id={`audit-detail-${item.audit_id}`}>
          <dl className="audit-row__facts">
            <div>
              <dt>记录摘要</dt>
              <dd>{summary.description}</dd>
            </div>
            {summary.reason && (
              <div>
                <dt>变更原因</dt>
                <dd>{summary.reason}</dd>
              </div>
            )}
          </dl>
        </div>
      )}
    </article>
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
        if (isAbortError(error) || controller.signal.aborted) return
        setState({
          status: 'error',
          message: getApiErrorMessage(error, '审计记录'),
        })
      })

    return () => controller.abort()
  }, [filters, page, requestVersion])

  const hasActiveFilters = filters.resourceType !== ''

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
    <section className="resource-page audit-page" aria-labelledby="audit-logs-heading">
      <ResourcePageHeader
        icon={Clock3}
        headingId="audit-logs-heading"
        eyebrow="标准与治理"
        title="审计记录"
        actions={(
          <button className="rw-button rw-button--quiet" type="button" onClick={reloadAuditLogs}>
            <RefreshCw size={15} aria-hidden="true" />刷新
          </button>
        )}
      />

      <form className="rw-commandbar" role="search" onSubmit={applyFilters}>
        <div className="rw-commandbar__lead">
          <strong>事件索引</strong>
        </div>

        <label className="rw-control rw-control--wide">
          <span>资源类型</span>
          <ThemedSelect
            value={resourceTypeInput}
            onChange={(event) => setResourceTypeInput(event.target.value)}
          >
            <option value="">全部资源</option>
            {Object.entries(resourceTypeLabels).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </ThemedSelect>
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
        <ResourceFeedback tone="loading">正在读取审计记录……</ResourceFeedback>
      )}

      {state.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="审计记录不可用"
          action={<button className="rw-button" type="button" onClick={reloadAuditLogs}>重新加载</button>}
        >
          {state.message}
        </ResourceFeedback>
      )}

      {state.status === 'success' && state.data.items.length === 0 && (
        <ResourceEmpty
          title={hasActiveFilters ? '没有匹配的审计记录' : '暂无审计记录'}
          description={
            hasActiveFilters
              ? '调整或清除筛选条件后重试。'
              : '工作区发生审核、认证或数据变更后，事件会显示在这里。'
          }
          action={hasActiveFilters ? <button className="rw-button" type="button" onClick={clearFilters}>清除筛选</button> : undefined}
        />
      )}

      {state.status === 'success' && state.data.items.length > 0 && (
        <div className="rw-collection audit-list" aria-live="polite">
          <div className="rw-collection__titlebar">
            <div>
              <h2>审计事件</h2>
              <p>共 {state.data.total} 条记录</p>
            </div>
          </div>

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

      {state.status === 'success' && state.data.total > 0 && (
        <ResourcePagination
          page={state.data.page}
          total={state.data.total}
          rangeLabel={getRangeLabel(state.data)}
          hasNext={state.data.has_next}
          label="审计记录分页"
          onPrevious={() => goToPage(state.data.page - 1)}
          onNext={() => goToPage(state.data.page + 1)}
        />
      )}
    </section>
  )
}
