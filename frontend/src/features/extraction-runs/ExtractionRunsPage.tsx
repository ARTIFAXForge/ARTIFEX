import {
  useEffect,
  useState,
  type FormEvent,
} from 'react'
import {
  ArrowUpRight,
  ClipboardCheck,
  RefreshCw,
  Search,
  Trash2,
} from 'lucide-react'
import { ApiRequestError } from '../../api/client.ts'
import {
  ResourceEmpty,
  ResourceDrawer,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace.tsx'
import {
  clearExtractionRuns,
  getExtractionRuns,
  type ExtractionRunPage,
  type ExtractionRunRecord,
  type ExtractionStatus,
} from './api.ts'
import './ExtractionRunsPage.css'

type ExtractionRunsPageProps = {
  canManage?: boolean
  onOpenJob?: (jobId: string) => void
}

type ExtractionRunsState =
  | { status: 'loading' }
  | { status: 'success'; data: ExtractionRunPage }
  | { status: 'error'; message: string }

type AppliedFilters = {
  keyword: string
  status: ExtractionStatus | ''
}

const extractionStatusLabels: Record<ExtractionStatus, string> = {
  queued: '等待抽取',
  running: '抽取中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

function formatDateTime(value: string | null): string {
  if (!value) return '未完成'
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

function formatLatency(latencyMs: number | null): string {
  if (latencyMs === null) return '未记录'
  if (latencyMs < 1000) return `${latencyMs} 毫秒`
  return `${(latencyMs / 1000).toFixed(1)} 秒`
}

function formatTokens(record: ExtractionRunRecord): string {
  if (record.input_tokens === null && record.output_tokens === null) {
    return '未记录'
  }
  return `${record.input_tokens ?? 0} 输入 / ${record.output_tokens ?? 0} 输出`
}

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }
  if (error instanceof Error) return error.message
  return '加载抽取记录时发生未知错误'
}

export function ExtractionRunsPage({
  canManage = false,
  onOpenJob,
}: ExtractionRunsPageProps) {
  const [keywordInput, setKeywordInput] = useState('')
  const [statusInput, setStatusInput] = useState<ExtractionStatus | ''>('')
  const [filters, setFilters] = useState<AppliedFilters>({
    keyword: '',
    status: '',
  })
  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [state, setState] = useState<ExtractionRunsState>({ status: 'loading' })
  const [isClearConfirmOpen, setIsClearConfirmOpen] = useState(false)
  const [isClearing, setIsClearing] = useState(false)
  const [clearError, setClearError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()

    void getExtractionRuns({
      page,
      pageSize: 20,
      status: filters.status || undefined,
      keyword: filters.keyword || undefined,
      signal: controller.signal,
    })
      .then((data) => setState({ status: 'success', data }))
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === 'AbortError') return
        setState({ status: 'error', message: getErrorMessage(error) })
      })

    return () => controller.abort()
  }, [filters, page, requestVersion])

  const hasActiveFilters = filters.keyword !== '' || filters.status !== ''

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setState({ status: 'loading' })
    setPage(1)
    setFilters({
      keyword: keywordInput.trim(),
      status: statusInput,
    })
  }

  function clearFilters() {
    setState({ status: 'loading' })
    setKeywordInput('')
    setStatusInput('')
    setPage(1)
    setFilters({ keyword: '', status: '' })
  }

  function reload() {
    setState({ status: 'loading' })
    setRequestVersion((current) => current + 1)
  }

  async function confirmClearRuns() {
    setIsClearing(true)
    setClearError(null)
    try {
      await clearExtractionRuns()
      setIsClearConfirmOpen(false)
      setPage(1)
      setState({ status: 'loading' })
      setRequestVersion((current) => current + 1)
    } catch (error) {
      setClearError(getErrorMessage(error))
    } finally {
      setIsClearing(false)
    }
  }

  return (
    <section className="resource-page extraction-runs-page" aria-labelledby="extraction-runs-heading">
      <ResourcePageHeader
        icon={ClipboardCheck}
        headingId="extraction-runs-heading"
        eyebrow="标准与治理"
        title="抽取记录"
        actions={(
          <>
            {canManage && (
              <button
                className="rw-button rw-button--quiet"
                type="button"
                onClick={() => {
                  setClearError(null)
                  setIsClearConfirmOpen(true)
                }}
              >
                <Trash2 size={15} aria-hidden="true" />清空记录
              </button>
            )}
            <button className="rw-button rw-button--quiet" type="button" onClick={reload}>
              <RefreshCw size={15} aria-hidden="true" />刷新
            </button>
          </>
        )}
        context="查看岗位文本结构化抽取的状态、耗时与模型信息。"
      />

      <form className="rw-commandbar" role="search" onSubmit={applyFilters}>
        <div className="rw-commandbar__lead">
          <strong>运行索引</strong>
          <small>仅展示可读业务信息；岗位编号用于区分同名岗位。</small>
        </div>

        <label className="rw-control rw-control--wide">
          <span>岗位或数据源名称</span>
          <input
            value={keywordInput}
            onChange={(event) => setKeywordInput(event.target.value)}
            placeholder="输入岗位名称、岗位编号或数据源名称"
          />
        </label>

        <label className="rw-control">
          <span>抽取状态</span>
          <select
            value={statusInput}
            onChange={(event) => setStatusInput(event.target.value as ExtractionStatus | '')}
          >
            <option value="">全部状态</option>
            {Object.entries(extractionStatusLabels).map(([status, label]) => (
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
        <ResourceFeedback tone="loading">正在读取抽取记录……</ResourceFeedback>
      )}

      {state.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="抽取记录不可用"
          action={<button className="rw-button" type="button" onClick={reload}>重新加载</button>}
        >
          {state.message}
        </ResourceFeedback>
      )}

      {state.status === 'success' && state.data.items.length === 0 && (
        <ResourceEmpty
          title={hasActiveFilters ? '没有匹配的抽取记录' : '暂无抽取记录'}
          description={hasActiveFilters ? '调整或清除筛选条件后重试。' : '岗位完成结构化抽取后，运行信息会显示在这里。'}
          action={hasActiveFilters ? <button className="rw-button" type="button" onClick={clearFilters}>清除筛选</button> : undefined}
        />
      )}

      {state.status === 'success' && state.data.items.length > 0 && (
        <div className="rw-collection extraction-runs-list" aria-live="polite">
          <div className="rw-collection__titlebar">
            <div>
              <h2>抽取运行</h2>
              <p>共 {state.data.total} 条记录</p>
            </div>
          </div>

          <div className="extraction-runs-list__head" aria-hidden="true">
            <span>岗位</span>
            <span>数据源</span>
            <span>状态与模型</span>
            <span>运行数据</span>
            <span>时间</span>
          </div>

          {state.data.items.map((record) => (
            <article className="extraction-run-row" key={record.extraction_id}>
              <div className="extraction-run-row__job">
                <span className="extraction-run-row__mobile-label">岗位</span>
                <strong>{record.job_name}</strong>
                {record.job_number && <code>{record.job_number}</code>}
                {record.job_id && onOpenJob && (
                  <button
                    className="extraction-run-row__link"
                    type="button"
                    onClick={() => onOpenJob(record.job_id as string)}
                  >
                    打开岗位<ArrowUpRight size={14} aria-hidden="true" />
                  </button>
                )}
              </div>

              <div>
                <span className="extraction-run-row__mobile-label">数据源</span>
                <span>{record.source_name}</span>
              </div>

              <div className="extraction-run-row__runtime">
                <span className="extraction-run-row__mobile-label">状态与模型</span>
                <span className={`rw-pill rw-pill--${record.status}`}>
                  {extractionStatusLabels[record.status]}
                </span>
                <strong>{record.model_name}</strong>
                <small>提示词 {record.prompt_version} · 结构 {record.schema_version}</small>
              </div>

              <dl className="extraction-run-row__metrics">
                <div><dt>耗时</dt><dd>{formatLatency(record.latency_ms)}</dd></div>
                <div><dt>令牌</dt><dd>{formatTokens(record)}</dd></div>
              </dl>

              <div className="extraction-run-row__time">
                <span className="extraction-run-row__mobile-label">时间</span>
                <time dateTime={record.created_at}>开始 {formatDateTime(record.created_at)}</time>
                <time dateTime={record.finished_at ?? undefined}>结束 {formatDateTime(record.finished_at)}</time>
              </div>

              {record.error_message && (
                <p className="extraction-run-row__error" role="status">
                  <strong>失败原因：</strong>{record.error_message}
                </p>
              )}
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
          label="抽取记录分页"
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

      {isClearConfirmOpen && (
        <ResourceDrawer
          eyebrow="Confirm action"
          title="清空抽取记录"
          description="确认后，本页将不再展示当前工作区的抽取运行历史。"
          onClose={() => {
            if (!isClearing) setIsClearConfirmOpen(false)
          }}
          className="extraction-runs-clear-drawer"
        >
          <div className="extraction-runs-clear-confirm">
            {clearError && (
              <p className="extraction-runs-clear-confirm__error" role="alert">
                清空失败：{clearError}
              </p>
            )}
            <footer>
              <button
                className="rw-button"
                type="button"
                disabled={isClearing}
                onClick={() => setIsClearConfirmOpen(false)}
              >
                取消
              </button>
              <button
                className="rw-button rw-button--primary"
                type="button"
                disabled={isClearing}
                onClick={() => { void confirmClearRuns() }}
              >
                {isClearing ? '正在清空……' : '确认清空'}
              </button>
            </footer>
          </div>
        </ResourceDrawer>
      )}
    </section>
  )
}
