import {
  useEffect,
  useState,
  type FormEvent,
} from 'react'
import { History, RefreshCw, Search, X } from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace'
import {
  getAuditLogs,
  type AuditJsonObject,
  type AuditLogPage,
} from './api'
import './AuditLogsPage.css'

type AuditLogsState =
  | { status: 'loading' }
  | { status: 'success'; data: AuditLogPage }
  | { status: 'error'; message: string }

type AppliedFilters = {
  resourceType: string
  resourceId: string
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

function AuditJsonDetails({
  label,
  data,
}: {
  label: string
  data: AuditJsonObject | null
}) {
  if (data === null) {
    return <span className="audit-json-empty">{label}：无</span>
  }

  return (
    <details className="audit-json-details">
      <summary>{label}</summary>
      <pre>{JSON.stringify(data, null, 2)}</pre>
    </details>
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

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const nextFilters = {
      resourceType: resourceTypeInput.trim(),
      resourceId: resourceIdInput.trim(),
    }
    const filtersUnchanged =
      nextFilters.resourceType === filters.resourceType &&
      nextFilters.resourceId === filters.resourceId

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
    setFilters({ resourceType: '', resourceId: '' })
    setState({ status: 'loading' })

    if (page !== 1) {
      setPage(1)
    } else if (filtersAlreadyClear) {
      setRequestVersion((version) => version + 1)
    }
  }

  function reloadAuditLogs() {
    setState({ status: 'loading' })
    setRequestVersion((version) => version + 1)
  }

  return (
    <section
      className="resource-page audit-logs-page"
      aria-labelledby="audit-logs-heading"
    >
      <ResourcePageHeader
        icon={History}
        headingId="audit-logs-heading"
        eyebrow="Trace timeline"
        title="审计记录"
        description="按时间阅读真实资源变更，沿操作者、请求编号和前后数据还原每一步。"
      />

      <form
        className="rw-commandbar"
        onSubmit={applyFilters}
      >
        <div className="rw-commandbar__lead">
          <strong>事件检索</strong>
          <span>两个条件同时填写时精确定位单一资源</span>
        </div>

        <label className="rw-control">
          <span>资源类型</span>
          <input
            list="audit-resource-type-options"
            value={resourceTypeInput}
            placeholder="例如 job_version"
            onChange={(event) => setResourceTypeInput(event.target.value)}
          />
          <datalist id="audit-resource-type-options">
            <option value="job_version" />
            <option value="skill" />
            <option value="occupation_field" />
            <option value="review_status" />
          </datalist>
        </label>

        <label className="rw-control rw-control--wide">
          <span>资源 ID</span>
          <input
            value={resourceIdInput}
            placeholder="输入完整资源 ID"
            onChange={(event) => setResourceIdInput(event.target.value)}
          />
        </label>

        <div className="rw-inline-actions">
          <button className="rw-button" type="submit"><Search size={15} aria-hidden="true" />检索事件</button>
          <button className="rw-button rw-button--quiet" type="button" onClick={clearFilters}>
            <X size={14} aria-hidden="true" />清除
          </button>
        </div>
      </form>

      {state.status === 'loading' && (
        <ResourceFeedback tone="loading">正在读取审计时间线……</ResourceFeedback>
      )}

      {state.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="审计时间线不可用"
          action={<button className="rw-button" type="button" onClick={reloadAuditLogs}><RefreshCw size={15} aria-hidden="true" />重新加载</button>}
        >
          {state.message}
        </ResourceFeedback>
      )}

      {state.status === 'success' &&
        (state.data.items.length === 0 ? (
          <ResourceEmpty
            title="当前检索没有审计事件"
            description="核对资源类型和完整资源 ID，或清除条件查看完整时间线。"
          />
        ) : (
          <div className="rw-audit-timeline" aria-live="polite">
            {state.data.items.map((item) => (
              <article className="rw-audit-event" key={item.audit_id}>
                <time className="rw-audit-event__time" dateTime={item.created_at}>
                  {formatDateTime(item.created_at)}
                </time>
                <span className="rw-audit-event__line" aria-hidden="true" />
                <div className="rw-audit-event__card">
                  <header className="rw-audit-event__header">
                    <div>
                      <strong>{item.action}</strong>
                      <code>{item.audit_id}</code>
                    </div>
                    <span className="rw-pill">{item.resource_type}</span>
                  </header>
                  <div className="rw-audit-event__resource">
                    <div>
                      <span>资源</span>
                      <code title={item.resource_id}>{item.resource_id}</code>
                    </div>
                    <div>
                      <span>操作者</span>
                      <code>{item.actor_id ?? '未记录身份'} · {item.actor_type ?? '未知类型'}</code>
                    </div>
                    <div>
                      <span>请求编号</span>
                      <code>{item.request_id ?? '—'}</code>
                    </div>
                  </div>
                  <div className="audit-change-data">
                    <AuditJsonDetails label="变更前" data={item.before_data} />
                    <AuditJsonDetails label="变更后" data={item.after_data} />
                  </div>
                </div>
              </article>
            ))}
          </div>
        ))}

      {state.status === 'success' && state.data.total > 0 && (
        <ResourcePagination
          page={state.data.page}
          total={state.data.total}
          hasNext={state.data.has_next}
          label="审计记录分页"
          onPrevious={() => {
            setState({ status: 'loading' })
            setPage((currentPage) => Math.max(1, currentPage - 1))
          }}
          onNext={() => {
            setState({ status: 'loading' })
            setPage((currentPage) => currentPage + 1)
          }}
        />
      )}
    </section>
  )
}
