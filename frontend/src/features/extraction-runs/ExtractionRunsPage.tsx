import { ThemedSelect } from '../../components/forms/ThemedSelect'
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
import { getApiErrorMessage } from '../../shared/errors/apiError.ts'
import { useUiLanguage } from '../../i18n/uiLanguage'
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

const extractionStatusLabelsEnglish: Record<ExtractionStatus, string> = {
  queued: 'Queued', running: 'Running', succeeded: 'Completed', failed: 'Failed', cancelled: 'Cancelled',
}

function formatDateTime(value: string | null, locale: 'zh-CN' | 'en-US'): string {
  if (!value) return locale === 'en-US' ? 'Not completed' : '未完成'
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

function formatLatency(latencyMs: number | null, english: boolean): string {
  if (latencyMs === null) return english ? 'Not recorded' : '未记录'
  if (latencyMs < 1000) return english ? `${latencyMs} ms` : `${latencyMs} 毫秒`
  return english ? `${(latencyMs / 1000).toFixed(1)} s` : `${(latencyMs / 1000).toFixed(1)} 秒`
}

function formatTokens(record: ExtractionRunRecord, english: boolean): string {
  if (record.input_tokens === null && record.output_tokens === null) {
    return english ? 'Not recorded' : '未记录'
  }
  return english
    ? `${record.input_tokens ?? 0} input / ${record.output_tokens ?? 0} output`
    : `${record.input_tokens ?? 0} 输入 / ${record.output_tokens ?? 0} 输出`
}

export function ExtractionRunsPage({
  canManage = false,
  onOpenJob,
}: ExtractionRunsPageProps) {
  const { english, locale, text } = useUiLanguage()
  const visibleStatusLabels = english ? extractionStatusLabelsEnglish : extractionStatusLabels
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
        setState({ status: 'error', message: getApiErrorMessage(error, '抽取记录') })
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
      setClearError(getApiErrorMessage(error, '抽取记录'))
    } finally {
      setIsClearing(false)
    }
  }

  return (
    <section className="resource-page extraction-runs-page" aria-labelledby="extraction-runs-heading">
      <ResourcePageHeader
        icon={ClipboardCheck}
        headingId="extraction-runs-heading"
        eyebrow={text('标准与治理', 'Standards and governance')}
        title={text('抽取记录', 'Extraction runs')}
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
                <Trash2 size={15} aria-hidden="true" />{text('清空记录', 'Clear records')}
              </button>
            )}
            <button className="rw-button rw-button--quiet" type="button" onClick={reload}>
              <RefreshCw size={15} aria-hidden="true" />{text('刷新', 'Refresh')}
            </button>
          </>
        )}
      />

      <form className="rw-commandbar" role="search" onSubmit={applyFilters}>
        <div className="rw-commandbar__lead">
          <strong>{text('运行索引', 'Run index')}</strong>
        </div>

        <label className="rw-control rw-control--wide">
          <span>{text('岗位或数据源名称', 'Job or data source')}</span>
          <input
            value={keywordInput}
            onChange={(event) => setKeywordInput(event.target.value)}
            placeholder={text('输入岗位或数据源名称', 'Enter a job or data source name')}
          />
        </label>

        <label className="rw-control">
          <span>{text('抽取状态', 'Extraction status')}</span>
          <ThemedSelect
            value={statusInput}
            onChange={(event) => setStatusInput(event.target.value as ExtractionStatus | '')}
          >
            <option value="">{text('全部状态', 'All statuses')}</option>
            {Object.entries(visibleStatusLabels).map(([status, label]) => (
              <option key={status} value={status}>{label}</option>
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
        <ResourceFeedback tone="loading">{text('正在读取抽取记录……', 'Loading extraction runs…')}</ResourceFeedback>
      )}

      {state.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title={text('抽取记录不可用', 'Extraction runs unavailable')}
          action={<button className="rw-button" type="button" onClick={reload}>{text('重新加载', 'Reload')}</button>}
        >
          {state.message}
        </ResourceFeedback>
      )}

      {state.status === 'success' && state.data.items.length === 0 && (
        <ResourceEmpty
          title={hasActiveFilters ? text('没有匹配的抽取记录', 'No matching extraction runs') : text('暂无抽取记录', 'No extraction runs yet')}
          description={hasActiveFilters ? text('调整或清除筛选条件后重试。', 'Adjust or clear the filters and try again.') : text('岗位完成结构化抽取后，运行信息会显示在这里。', 'Run details will appear after a job completes structured extraction.')}
          action={hasActiveFilters ? <button className="rw-button" type="button" onClick={clearFilters}>{text('清除筛选', 'Clear filters')}</button> : undefined}
        />
      )}

      {state.status === 'success' && state.data.items.length > 0 && (
        <div className="rw-collection extraction-runs-list" aria-live="polite">
          <div className="rw-collection__titlebar">
            <div>
              <h2>{text('抽取运行', 'Extraction runs')}</h2>
              <p>{text(`共 ${state.data.total} 条记录`, `${state.data.total} records`)}</p>
            </div>
          </div>

          <div className="extraction-runs-list__head" aria-hidden="true">
            <span>{text('岗位', 'Job')}</span>
            <span>{text('数据源', 'Data source')}</span>
            <span>{text('状态与模型', 'Status and model')}</span>
            <span>{text('运行数据', 'Run metrics')}</span>
            <span>{text('时间', 'Time')}</span>
          </div>

          {state.data.items.map((record) => (
            <article className="extraction-run-row" key={record.extraction_id}>
              <div className="extraction-run-row__job">
                <span className="extraction-run-row__mobile-label">{text('岗位', 'Job')}</span>
                <strong>{record.job_name}</strong>
                {record.job_id && onOpenJob && (
                  <button
                    className="extraction-run-row__link"
                    type="button"
                    onClick={() => onOpenJob(record.job_id as string)}
                  >
                    {text('打开岗位', 'Open job')}<ArrowUpRight size={14} aria-hidden="true" />
                  </button>
                )}
              </div>

              <div>
                <span className="extraction-run-row__mobile-label">{text('数据源', 'Data source')}</span>
                <span>{record.source_name}</span>
              </div>

              <div className="extraction-run-row__runtime">
                <span className="extraction-run-row__mobile-label">{text('状态与模型', 'Status and model')}</span>
                <span className={`rw-pill rw-pill--${record.status}`}>
                  {visibleStatusLabels[record.status]}
                </span>
                <strong>{record.model_name}</strong>
              </div>

              <dl className="extraction-run-row__metrics">
                <div><dt>{text('耗时', 'Duration')}</dt><dd>{formatLatency(record.latency_ms, english)}</dd></div>
                <div><dt>{text('令牌', 'Tokens')}</dt><dd>{formatTokens(record, english)}</dd></div>
              </dl>

              <div className="extraction-run-row__time">
                <span className="extraction-run-row__mobile-label">{text('时间', 'Time')}</span>
                <time dateTime={record.created_at}>{text('开始', 'Started')} {formatDateTime(record.created_at, locale)}</time>
                <time dateTime={record.finished_at ?? undefined}>{text('结束', 'Finished')} {formatDateTime(record.finished_at, locale)}</time>
              </div>

              {record.error_message && (
                <p className="extraction-run-row__error" role="status">
                  <strong>{text('失败原因：', 'Failure reason: ')}</strong>{record.error_message}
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
          rangeLabel={text(`当前显示 ${(state.data.page - 1) * state.data.page_size + 1}–${Math.min(state.data.page * state.data.page_size, state.data.total)}`, `Showing ${(state.data.page - 1) * state.data.page_size + 1}–${Math.min(state.data.page * state.data.page_size, state.data.total)}`)}
          hasNext={state.data.has_next}
          label={text('抽取记录分页', 'Extraction run pagination')}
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
          eyebrow={text('确认操作', 'Confirm action')}
          title={text('清空抽取记录', 'Clear extraction runs')}
          description={text('确认后，本页将不再展示当前工作区的抽取运行历史。', 'After confirmation, this workspace extraction history will no longer appear here.')}
          onClose={() => {
            if (!isClearing) setIsClearConfirmOpen(false)
          }}
          className="extraction-runs-clear-drawer"
        >
          <div className="extraction-runs-clear-confirm">
            {clearError && (
              <p className="extraction-runs-clear-confirm__error" role="alert">
                {text('清空失败：', 'Clear failed: ')}{clearError}
              </p>
            )}
            <footer>
              <button
                className="rw-button"
                type="button"
                disabled={isClearing}
                onClick={() => setIsClearConfirmOpen(false)}
              >
                {text('取消', 'Cancel')}
              </button>
              <button
                className="rw-button rw-button--primary"
                type="button"
                disabled={isClearing}
                onClick={() => { void confirmClearRuns() }}
              >
                {isClearing ? text('正在清空……', 'Clearing…') : text('确认清空', 'Clear records')}
              </button>
            </footer>
          </div>
        </ResourceDrawer>
      )}
    </section>
  )
}
