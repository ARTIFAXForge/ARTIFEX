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
import { useUiLanguage } from '../../i18n/uiLanguage'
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

const resourceTypeLabelsEnglish: Record<string, string> = {
  agent_action: 'Agent action', authentication: 'Authentication', data_source: 'Data source',
  extraction_revision: 'Job revision', job: 'Job', job_version: 'Job version',
  match: 'Match analysis', occupation_field: 'Job field', resume: 'Resume',
  resume_skill: 'Resume skill', review_status: 'Review status', skill: 'Skill',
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

const outcomeLabelsEnglish: Record<string, string> = {
  approved: 'Approved', completed: 'Completed', created: 'Created', failed: 'Failed',
  failure: 'Failed', published: 'Published', rejected: 'Rejected', success: 'Succeeded', succeeded: 'Succeeded',
}

/* 结果标记复用全站状态药丸；neutral 走 .rw-pill 的默认中性态。 */
const outcomePillModifiers: Record<AuditOutcomeTone, string> = {
  success: ' rw-pill--success',
  danger: ' rw-pill--danger',
  neutral: '',
}

function formatDateTime(value: string, locale: 'zh-CN' | 'en-US'): string {
  const date = new Date(value)

  if (Number.isNaN(date.getTime())) {
    return value
  }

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

function getActorType(item: AuditLogItem, english: boolean): string {
  if (item.actor_type === 'system' || item.actor_type === 'service') return english ? 'System' : '系统'
  return english ? 'User' : '用户'
}

function getActorId(item: AuditLogItem, english: boolean): string {
  if (item.actor_id?.includes('@')) return item.actor_id
  return getActorType(item, english)
}

function getRangeLabel(data: AuditLogPage, english: boolean): string {
  if (data.total === 0 || data.items.length === 0) {
    return english ? 'No records' : '暂无记录'
  }

  const start = (data.page - 1) * data.page_size + 1
  const end = Math.min(data.page * data.page_size, data.total)
  return english ? `Showing ${start}–${end}` : `当前显示 ${start}–${end}`
}

function AuditEvent({
  item,
  expanded,
  onToggle,
}: AuditEventProps) {
  const { english, language, locale, text } = useUiLanguage()
  const summary = getAuditSummary(item, language)
  const resources = english ? resourceTypeLabelsEnglish : resourceTypeLabels
  const outcomes = english ? outcomeLabelsEnglish : outcomeLabels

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
          <span className="audit-row__label">{text('时间', 'Time')}</span>
          <time dateTime={item.created_at}>{formatDateTime(item.created_at, locale)}</time>
        </span>
        <span className="audit-row__cell audit-row__actor">
          <span className="audit-row__label">{text('操作者', 'Actor')}</span>
          <strong>{getActorId(item, english)}</strong>
          {item.actor_id?.includes('@') && <small>{getActorType(item, english)}</small>}
        </span>
        <span className="audit-row__cell audit-row__action">
          <span className="audit-row__label">{text('动作', 'Action')}</span>
          <strong>{summary.label}</strong>
        </span>
        <span className="audit-row__cell audit-row__resource">
          <span className="audit-row__label">{text('资源', 'Resource')}</span>
          <strong>{resources[item.resource_type] ?? text('系统资源', 'System resource')}</strong>
        </span>
        <span className="audit-row__cell audit-row__outcome">
          <span className="audit-row__label">{text('结果', 'Result')}</span>
          <span className={`rw-pill${outcomePillModifiers[summary.tone]}`}>
            {outcomes[summary.outcome.toLowerCase()] ?? summary.outcome}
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
              <dt>{text('记录摘要', 'Summary')}</dt>
              <dd>{summary.description}</dd>
            </div>
            {summary.reason && (
              <div>
                <dt>{text('变更原因', 'Reason')}</dt>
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
  const { english, text } = useUiLanguage()
  const visibleResourceTypeLabels = english ? resourceTypeLabelsEnglish : resourceTypeLabels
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
        eyebrow={text('标准与治理', 'Standards and governance')}
        title={text('审计记录', 'Audit log')}
        actions={(
          <button className="rw-button rw-button--quiet" type="button" onClick={reloadAuditLogs}>
            <RefreshCw size={15} aria-hidden="true" />{text('刷新', 'Refresh')}
          </button>
        )}
      />

      <form className="rw-commandbar" role="search" onSubmit={applyFilters}>
        <div className="rw-commandbar__lead">
          <strong>{text('事件索引', 'Event index')}</strong>
        </div>

        <label className="rw-control rw-control--wide">
          <span>{text('资源类型', 'Resource type')}</span>
          <ThemedSelect
            value={resourceTypeInput}
            onChange={(event) => setResourceTypeInput(event.target.value)}
          >
            <option value="">{text('全部资源', 'All resources')}</option>
            {Object.entries(visibleResourceTypeLabels).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </ThemedSelect>
        </label>

        <div className="rw-inline-actions">
          {hasActiveFilters && (
            <button className="rw-button rw-button--quiet" type="button" onClick={clearFilters}>
              {text('清除', 'Clear')}
            </button>
          )}
          <button className="rw-button" type="submit">
            <Search size={15} aria-hidden="true" />{text('应用', 'Apply')}
          </button>
        </div>
      </form>

      {state.status === 'loading' && (
        <ResourceFeedback tone="loading">{text('正在读取审计记录……', 'Loading audit events…')}</ResourceFeedback>
      )}

      {state.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title={text('审计记录不可用', 'Audit log unavailable')}
          action={<button className="rw-button" type="button" onClick={reloadAuditLogs}>{text('重新加载', 'Reload')}</button>}
        >
          {state.message}
        </ResourceFeedback>
      )}

      {state.status === 'success' && state.data.items.length === 0 && (
        <ResourceEmpty
          title={hasActiveFilters ? text('没有匹配的审计记录', 'No matching audit events') : text('暂无审计记录', 'No audit events yet')}
          description={
            hasActiveFilters
              ? text('调整或清除筛选条件后重试。', 'Adjust or clear the filters and try again.')
              : text('工作区发生审核、认证或数据变更后，事件会显示在这里。', 'Review, authentication, and data changes in this workspace will appear here.')
          }
          action={hasActiveFilters ? <button className="rw-button" type="button" onClick={clearFilters}>{text('清除筛选', 'Clear filters')}</button> : undefined}
        />
      )}

      {state.status === 'success' && state.data.items.length > 0 && (
        <div className="rw-collection audit-list" aria-live="polite">
          <div className="rw-collection__titlebar">
            <div>
              <h2>{text('审计事件', 'Audit events')}</h2>
              <p>{text(`共 ${state.data.total} 条记录`, `${state.data.total} records`)}</p>
            </div>
          </div>

          <div className="audit-list__head" aria-hidden="true">
            <span>{text('时间', 'Time')}</span>
            <span>{text('操作者', 'Actor')}</span>
            <span>{text('动作', 'Action')}</span>
            <span>{text('资源', 'Resource')}</span>
            <span>{text('结果', 'Result')}</span>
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
          rangeLabel={getRangeLabel(state.data, english)}
          hasNext={state.data.has_next}
          label={text('审计记录分页', 'Audit log pagination')}
          onPrevious={() => goToPage(state.data.page - 1)}
          onNext={() => goToPage(state.data.page + 1)}
        />
      )}
    </section>
  )
}
