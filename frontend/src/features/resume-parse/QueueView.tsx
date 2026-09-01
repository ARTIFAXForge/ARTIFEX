import { Fragment, useCallback, useEffect, useRef, useState } from 'react'
import { ApiRequestError } from '../../api/client.ts'
import {
  cancelParseItem,
  createManualEntry,
  deleteParseItem,
  getParseQueue,
  ignoreParseItem,
  retryParseItem,
} from './api.ts'
import {
  formatPercent,
  formatQueuePosition,
  formatSnapshotNotice,
  formatTimeHM,
  unknownValueText,
} from './format.ts'
import type {
  ParseFailure,
  ParseQueueCounts,
  ParseQueueItem,
  ParseQueuePage,
  ParseQueueStatus,
} from './types.ts'
import './QueueView.css'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'

export type QueueViewProps = {
  canManage: boolean
  onOpenReview: (resumeId: string) => void
  onOpenTalent: (talentId: string) => void
  /** 队列 counts.review 变化后同步 Tab 角标。 */
  onReviewCountChange: (count: number) => void
}

const pageSize = 20
/**
 * 轮询节奏。基准 2s，每次请求失败翻倍退避到 30s 上限，成功后回到基准；
 * 页面不可见时完全停摆。固定 2s 轮询在后端故障时会变成每秒半次的请求风暴，
 * 在后台标签页里也会一直空转。
 */
const pollBaseIntervalMs = 2000
const pollMaxIntervalMs = 30_000
/** 搜索输入 220ms 防抖。 */
const searchDebounceMs = 220

type StatusFilter = ParseQueueStatus | 'all'

const statusChips: ReadonlyArray<{
  value: StatusFilter
  label: string
  countKey: keyof ParseQueueCounts
}> = [
  { value: 'all', label: '全部', countKey: 'all' },
  { value: 'parsing', label: '解析中', countKey: 'parsing' },
  { value: 'review', label: '待校对', countKey: 'review' },
  { value: 'confirmed', label: '画像可用', countKey: 'confirmed' },
  { value: 'failed', label: '失败', countKey: 'failed' },
]

const statusPresentation: Record<
  ParseQueueStatus,
  { label: string; badgeClass: string }
> = {
  confirmed: { label: '画像可用', badgeClass: 'rpx-badge--green' },
  review: { label: '待校对', badgeClass: 'rpx-badge--amber' },
  parsing: { label: '解析中', badgeClass: 'rpx-badge--ink' },
  waiting: { label: '等待中', badgeClass: 'rpx-badge--gray' },
  failed: { label: '失败', badgeClass: 'rpx-badge--red' },
}

const loadErrorFallback = '解析队列加载失败，请稍后重试。'
const actionErrorFallback = '操作失败，请稍后重试。'

function toErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiRequestError && error.message) return error.message
  return fallback
}

/** UI-W2 解析队列：真实进度、失败处置、批量重试/删除与 2s 轮询。 */
export function QueueView({
  canManage,
  onOpenReview,
  onOpenTalent,
  onReviewCountChange,
}: QueueViewProps) {
  const { english, text } = useUiLanguage()
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const [keywordInput, setKeywordInput] = useState('')
  const [keyword, setKeyword] = useState('')
  const [page, setPage] = useState(1)
  const [data, setData] = useState<ParseQueuePage | null>(null)
  const [loadError, setLoadError] = useState('')
  const [actionError, setActionError] = useState('')
  const [selectedIds, setSelectedIds] = useState<ReadonlySet<string>>(
    () => new Set(),
  )
  const [expandedId, setExpandedId] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [reloadToken, setReloadToken] = useState(0)
  const prevKeywordRef = useRef('')
  // 上一次轮询还没回来就不再发下一次，避免请求叠加。
  const pollInFlightRef = useRef(false)
  const pollDelayRef = useRef(pollBaseIntervalMs)
  const [documentHidden, setDocumentHidden] = useState(
    () => typeof document !== 'undefined' && document.hidden,
  )

  // 搜索防抖：停止输入 220ms 后生效。
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setKeyword(keywordInput)
    }, searchDebounceMs)
    return () => window.clearTimeout(timer)
  }, [keywordInput])

  // 关键词生效后回到第 1 页（挂载时两者同为空串，不触发）。
  useEffect(() => {
    if (prevKeywordRef.current === keyword) return
    prevKeywordRef.current = keyword
    setPage(1)
  }, [keyword])

  // 主加载：筛选 / 关键词 / 页码 / 手动刷新变化即拉取当前页。
  useEffect(() => {
    const controller = new AbortController()
    void getParseQueue({
      status: statusFilter,
      keyword,
      page,
      pageSize,
      signal: controller.signal,
    })
      .then((next) => {
        // 成功后再清错误：失败提示保留到下一次成功加载。
        setLoadError('')
        setData(next)
        onReviewCountChange(next.counts.review)
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setLoadError(toErrorMessage(error, loadErrorFallback))
      })
    return () => controller.abort()
  }, [statusFilter, keyword, page, reloadToken, onReviewCountChange])

  // 页面被切到后台时停摆，回到前台再继续。
  useEffect(() => {
    if (typeof document === 'undefined') return
    const sync = () => setDocumentHidden(document.hidden)
    document.addEventListener('visibilitychange', sync)
    return () => document.removeEventListener('visibilitychange', sync)
  }, [])

  // 轮询：只有真的存在解析中 / 等待中的任务才轮询。counts.parsing 已经把
  // waiting 并进了 parsing 桶，所以它为 0 就意味着没有任何在途任务。
  const hasActiveItems = (data?.counts.parsing ?? 0) > 0
  const shouldPoll = hasActiveItems && !documentHidden

  useEffect(() => {
    if (!shouldPoll) {
      pollDelayRef.current = pollBaseIntervalMs
      return
    }
    const controller = new AbortController()
    let timer = 0
    let stopped = false

    const schedule = (delay: number) => {
      if (stopped) return
      timer = window.setTimeout(run, delay)
    }

    const run = () => {
      // 上一轮还在飞：跳过这一次，按当前节奏重排，不叠加请求。
      if (pollInFlightRef.current) {
        schedule(pollDelayRef.current)
        return
      }
      pollInFlightRef.current = true
      void getParseQueue({
        status: statusFilter,
        keyword,
        page,
        pageSize,
        signal: controller.signal,
      })
        .then((next) => {
          if (stopped) return
          pollDelayRef.current = pollBaseIntervalMs
          setData(next)
          onReviewCountChange(next.counts.review)
        })
        .catch(() => {
          // 轮询失败静默降速：指数退避到上限，后端故障时不会变成请求风暴。
          pollDelayRef.current = Math.min(
            pollDelayRef.current * 2,
            pollMaxIntervalMs,
          )
        })
        .finally(() => {
          pollInFlightRef.current = false
          schedule(pollDelayRef.current)
        })
    }

    schedule(pollDelayRef.current)
    return () => {
      stopped = true
      window.clearTimeout(timer)
      controller.abort()
      pollInFlightRef.current = false
    }
  }, [shouldPoll, statusFilter, keyword, page, onReviewCountChange])

  const refresh = useCallback(() => {
    setReloadToken((token) => token + 1)
  }, [])

  const runAction = useCallback(
    async (task: () => Promise<unknown>, refreshAfter = true) => {
      setActionError('')
      setBusy(true)
      try {
        await task()
        if (refreshAfter) refresh()
      } catch (error) {
        setActionError(toErrorMessage(error, actionErrorFallback))
      } finally {
        setBusy(false)
      }
    },
    [refresh],
  )

  const handleStatusFilter = (value: StatusFilter) => {
    setStatusFilter(value)
    setPage(1)
    setSelectedIds(new Set())
    setExpandedId(null)
  }

  const handlePageChange = (nextPage: number) => {
    setPage(nextPage)
    setSelectedIds(new Set())
    setExpandedId(null)
  }

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) {
        next.delete(id)
      } else {
        next.add(id)
      }
      return next
    })
  }

  const toggleExpand = (id: string) => {
    setExpandedId((prev) => (prev === id ? null : id))
  }

  const handleCancel = (id: string) => {
    void runAction(() => cancelParseItem(id))
  }

  const handleDelete = (id: string) => {
    void runAction(() => deleteParseItem(id))
  }

  const handleRetry = (id: string) => {
    void runAction(() => retryParseItem(id))
  }

  const handleIgnore = (id: string) => {
    void runAction(() => ignoreParseItem(id))
  }

  const handleManualEntry = (id: string) => {
    void runAction(async () => {
      const result = await createManualEntry(id)
      onOpenReview(result.resume_id)
    })
  }

  const handleBatchRetry = () => {
    if (!data || selectedIds.size === 0) return
    const ids = data.items
      .filter(
        (item) =>
          selectedIds.has(item.id) &&
          item.status === 'failed' &&
          item.error?.retryable !== false,
      )
      .map((item) => item.id)
    if (ids.length === 0) {
      setActionError(text('请选择可重试的失败记录', 'Select retryable failed records'))
      return
    }
    void runAction(async () => {
      await Promise.all(ids.map((id) => retryParseItem(id)))
      setSelectedIds(new Set())
    })
  }

  const handleBatchDelete = () => {
    if (!data || selectedIds.size === 0) return
    const ids = data.items
      .filter((item) => selectedIds.has(item.id))
      .map((item) => item.id)
    void runAction(async () => {
      for (const id of ids) {
        await deleteParseItem(id)
      }
      setSelectedIds(new Set())
    })
  }

  if (!data) {
    return (
      <div className="rpx-queue">
        {loadError ? (
          <p className="rpx-error" role="alert">
            {loadError}{' '}
            {/* 首次加载失败时没有任何数据可展示，必须给一个显式重试入口，
                而不是让用户只能刷新整页。 */}
            <button
              type="button"
              className="rpx-link"
              onClick={refresh}
            >
              {text('重试', 'Retry')}
            </button>
          </p>
        ) : (
          <p className="rpx-loading">{text('解析队列加载中…', 'Loading parsing queue…')}</p>
        )}
      </div>
    )
  }

  const counts = data.counts
  const totalPages = Math.max(1, Math.ceil(data.total / data.page_size))
  const batchDisabled = !canManage || busy || selectedIds.size === 0

  return (
    <div className="rpx-queue">
      <div className="rpx-queue__filters">
        <div className="rpx-queue__chips" role="group" aria-label={text('状态筛选', 'Status filters')}>
          {statusChips.map((chip) => (
            <button
              key={chip.value}
              type="button"
              className={`rpx-queue__chip${
                statusFilter === chip.value ? ' is-active' : ''
              }`}
              aria-pressed={statusFilter === chip.value}
              onClick={() => handleStatusFilter(chip.value)}
            >
              {`${english ? ({ all: 'All', parsing: 'Parsing', waiting: 'Waiting', review: 'Awaiting review', confirmed: 'Profile ready', failed: 'Failed' } as const)[chip.value] : chip.label} ${counts[chip.countKey]}`}
            </button>
          ))}
        </div>
        <input
          type="search"
          className="rpx-queue__search"
          placeholder={text('搜索文件 / 候选人…', 'Search files / candidates…')}
          aria-label={text('搜索文件 / 候选人', 'Search files / candidates')}
          value={keywordInput}
          onChange={(event) => setKeywordInput(event.target.value)}
        />
        <button
          type="button"
          className="rpx-queue__batch-btn"
          disabled={batchDisabled}
          onClick={handleBatchRetry}
        >
          {text('批量重试', 'Retry selected')}
        </button>
        <button
          type="button"
          className="rpx-queue__batch-btn"
          disabled={batchDisabled}
          onClick={handleBatchDelete}
        >
          {text('批量删除', 'Delete selected')}
        </button>
      </div>

      {loadError && (
        <p className="rpx-error rpx-queue__inline-error" role="alert">
          {loadError}
        </p>
      )}
      {actionError && (
        <p className="rpx-error rpx-queue__inline-error" role="alert">
          {actionError}
        </p>
      )}
      {data.snapshot_truncated && (
        <p className="rpx-queue__inline-error rpx-mono" role="status">
          {formatSnapshotNotice(data.snapshot_limit, '状态计数与总数')}
        </p>
      )}

      <div className="rpx-queue__table" role="grid" aria-label={text('解析队列', 'Parsing queue')}>
        <div role="rowgroup">
          <div role="row" className="rpx-queue__head">
            <div role="columnheader">☐</div>
            <div role="columnheader">{text('文件', 'File')}</div>
            <div role="columnheader">{text('候选人', 'Candidate')}</div>
            <div role="columnheader">{text('状态', 'Status')}</div>
            <div role="columnheader">{text('处理状态 / 置信度', 'Progress / confidence')}</div>
            <div role="columnheader">{text('技能数', 'Skills')}</div>
            <div role="columnheader">{text('提交时间', 'Submitted')}</div>
            <div role="columnheader">{text('操作', 'Actions')}</div>
          </div>
        </div>
        <div role="rowgroup" className="rpx-queue__body">
          {data.items.length === 0 ? (
            <p className="rpx-queue__empty-hint">{text('暂无匹配的解析记录', 'No parsing records match')}</p>
          ) : (
            data.items.map((item) => (
              <Fragment key={item.id}>
                <QueueRow
                  item={item}
                  canManage={canManage}
                  busy={busy}
                  selected={selectedIds.has(item.id)}
                  expanded={expandedId === item.id}
                  onToggleSelect={toggleSelect}
                  onToggleExpand={toggleExpand}
                  onCancel={handleCancel}
                  onOpenReview={onOpenReview}
                  onOpenTalent={onOpenTalent}
                />
                {item.status === 'failed' &&
                  expandedId === item.id &&
                  item.error && (
                    <FailureDetail
                      itemId={item.id}
                      error={item.error}
                      canManage={canManage}
                      busy={busy}
                      onRetry={handleRetry}
                      onIgnore={handleIgnore}
                      onManualEntry={handleManualEntry}
                      onDelete={handleDelete}
                    />
                  )}
              </Fragment>
            ))
          )}
        </div>
      </div>

      <div className="rpx-queue__pager">
        <span>{text(`共 ${data.total} 条 · 每页 ${data.page_size}`, `${data.total} total · ${data.page_size} per page`)}</span>
        <div className="rpx-queue__pages">
          <button
            type="button"
            className="rpx-queue__page-btn"
            aria-label={text('上一页', 'Previous page')}
            disabled={data.page <= 1}
            onClick={() => handlePageChange(Math.max(1, data.page - 1))}
          >
            ‹
          </button>
          <span>{`${data.page} / ${totalPages}`}</span>
          <button
            type="button"
            className="rpx-queue__page-btn"
            aria-label={text('下一页', 'Next page')}
            disabled={!data.has_next}
            onClick={() => handlePageChange(data.page + 1)}
          >
            ›
          </button>
        </div>
      </div>
    </div>
  )
}

type QueueRowProps = {
  item: ParseQueueItem
  canManage: boolean
  busy: boolean
  selected: boolean
  expanded: boolean
  onToggleSelect: (id: string) => void
  onToggleExpand: (id: string) => void
  onCancel: (id: string) => void
  onOpenReview: (resumeId: string) => void
  onOpenTalent: (talentId: string) => void
}

/** 单行：状态徽标 / 处理状态或置信度 / 操作列均按状态分派。 */
function QueueRow({
  item,
  canManage,
  busy,
  selected,
  expanded,
  onToggleSelect,
  onToggleExpand,
  onCancel,
  onOpenReview,
  onOpenTalent,
}: QueueRowProps) {
  const { english, text } = useUiLanguage()
  const presentation = statusPresentation[item.status]
  const rowClass = [
    'rpx-queue__row',
    item.status === 'review' ? 'rpx-queue__row--review' : '',
    item.status === 'failed' ? 'rpx-queue__row--failed' : '',
  ]
    .filter(Boolean)
    .join(' ')

  return (
    <div
      role="row"
      className={rowClass}
      onClick={
        item.status === 'failed' ? () => onToggleExpand(item.id) : undefined
      }
    >
      <div role="gridcell">
        <button
          type="button"
          className={`rpx-queue__check${selected ? ' is-checked' : ''}`}
          aria-pressed={selected}
          aria-label={`${text('选择', 'Select')} ${item.file_name}`}
          onClick={(event) => {
            event.stopPropagation()
            onToggleSelect(item.id)
          }}
        >
          {selected ? '☑' : '☐'}
        </button>
      </div>
      <div role="gridcell" className="rpx-queue__file" title={item.file_name}>
        {item.file_name}
      </div>
      <div role="gridcell">
        {item.candidate_name ?? (
          <span className="rpx-queue__blank">{unknownValueText}</span>
        )}
      </div>
      <div role="gridcell">
        <span className={`rpx-badge ${presentation.badgeClass}`}>
          {english ? ({ confirmed: 'Profile ready', review: 'Awaiting review', parsing: 'Parsing', waiting: 'Waiting', failed: 'Failed' } as const)[item.status] : presentation.label}
        </span>
      </div>
      <div role="gridcell" className="rpx-queue__progress-cell">
        <ProgressCell item={item} />
      </div>
      <div role="gridcell">
        {item.skill_count ?? (
          <span className="rpx-queue__blank">{unknownValueText}</span>
        )}
      </div>
      <div role="gridcell" className="rpx-queue__time rpx-mono">
        {formatTimeHM(item.submitted_at)}
      </div>
      <div role="gridcell">
        <OperationCell
          item={item}
          canManage={canManage}
          busy={busy}
          expanded={expanded}
          onToggleExpand={onToggleExpand}
          onCancel={onCancel}
          onOpenReview={onOpenReview}
          onOpenTalent={onOpenTalent}
        />
      </div>
    </div>
  )
}

/** 处理状态 / 置信度列；进度与阶段以最新 parse run 为准。 */
function ProgressCell({ item }: { item: ParseQueueItem }) {
  const { text } = useUiLanguage()
  const progress =
    typeof item.progress === 'number' && Number.isFinite(item.progress)
      ? Math.max(0, Math.min(1, item.progress))
      : null
  if (item.status === 'confirmed') {
    return (
      <span className="rpx-queue__conf rpx-queue__conf--green rpx-mono">
        {item.confidence !== null
          ? formatPercent(item.confidence)
          : unknownValueText}
      </span>
    )
  }
  if (item.status === 'review') {
    const percent =
      item.confidence !== null
        ? formatPercent(item.confidence)
        : unknownValueText
    const suffix =
      item.low_confidence_count !== null
        ? text(` · 低置信 ${item.low_confidence_count} 项`, ` · ${item.low_confidence_count} low-confidence items`)
        : ''
    return (
      <span className="rpx-queue__conf rpx-queue__conf--amber rpx-mono">
        {`${percent}${suffix}`}
      </span>
    )
  }
  if (item.status === 'parsing') {
    return (
      <>
        <progress
          className="rpx-queue__bar"
          aria-label={text('解析进度', 'Parsing progress')}
          {...(progress === null
            ? {}
            : { value: Math.round(progress * 100), max: 100 })}
        />
        <span className="rpx-queue__stage rpx-mono">
          {item.stage_label ?? text('处理中…', 'Processing…')}
          {progress === null ? '' : ` · ${Math.round(progress * 100)}%`}
        </span>
      </>
    )
  }
  if (item.status === 'waiting') {
    return (
      <span className="rpx-queue__stage rpx-mono">
        {item.stage_label ?? text('等待后端调度', 'Waiting for backend scheduling')}
        {/* queue_position 是 1 起的排队名次，不是「前方还有几份」。 */}
        {item.queue_position === null
          ? ''
          : ` · ${formatQueuePosition(item.queue_position)}`}
      </span>
    )
  }
  return (
    <span className="rpx-queue__fail-msg">
      {item.error?.message ?? text('解析失败', 'Parsing failed')}
    </span>
  )
}

type OperationCellProps = {
  item: ParseQueueItem
  canManage: boolean
  busy: boolean
  expanded: boolean
  onToggleExpand: (id: string) => void
  onCancel: (id: string) => void
  onOpenReview: (resumeId: string) => void
  onOpenTalent: (talentId: string) => void
}

/** 操作列（按状态）：查看画像 / 去校对 → / 取消解析 / 展开收起。 */
function OperationCell({
  item,
  canManage,
  busy,
  expanded,
  onToggleExpand,
  onCancel,
  onOpenReview,
  onOpenTalent,
}: OperationCellProps) {
  const { text } = useUiLanguage()
  if (item.status === 'confirmed') {
    const talentId = item.talent_id
    if (!talentId) {
      return <span className="rpx-queue__blank">{unknownValueText}</span>
    }
    return (
      <button
        type="button"
        className="rpx-link"
        onClick={() => onOpenTalent(talentId)}
      >
        {text('查看画像', 'View profile')}
      </button>
    )
  }
  if (item.status === 'review') {
    return (
      <button
        type="button"
        className="rpx-link rpx-queue__op-strong"
        onClick={() => onOpenReview(item.id)}
      >
        {text('去校对', 'Review')} →
      </button>
    )
  }
  if (item.status === 'parsing' || item.status === 'waiting') {
    return (
      <button
        type="button"
        className="rpx-queue__op-btn"
        disabled={!canManage || busy}
        onClick={() => onCancel(item.id)}
      >
        {text('取消解析', 'Cancel parsing')}
      </button>
    )
  }
  return (
    <button
      type="button"
      className="rpx-queue__op-btn"
      aria-expanded={expanded}
      onClick={(event) => {
        event.stopPropagation()
        onToggleExpand(item.id)
      }}
    >
      {expanded ? text('收起 ▴', 'Collapse ▴') : text('展开 ▾', 'Expand ▾')}
    </button>
  )
}

type FailureDetailProps = {
  itemId: string
  error: ParseFailure
  canManage: boolean
  busy: boolean
  onRetry: (id: string) => void
  onIgnore: (id: string) => void
  onManualEntry: (id: string) => void
  onDelete: (id: string) => void
}

/** 失败展开区：重试、手动录入、忽略与显式删除均调用对应服务端接口。 */
function FailureDetail({
  itemId,
  error,
  canManage,
  busy,
  onRetry,
  onIgnore,
  onManualEntry,
  onDelete,
}: FailureDetailProps) {
  const { text } = useUiLanguage()
  return (
    <div role="row" className="rpx-queue__fail-detail-row">
      <div role="gridcell" aria-colspan={8} className="rpx-queue__fail-detail">
        <p className="rpx-queue__fail-title rpx-mono">
          {`${text('失败详情 · 错误码', 'Failure details · error code')} ${error.code}`}
        </p>
        <p className="rpx-queue__fail-text">
          {error.detail ?? error.message}
        </p>
        <p className="rpx-queue__fail-text rpx-mono">
          {error.max_retries == null
            ? `${text('已尝试', 'Attempted')} ${error.retry_count ?? 0} ${text('次', 'times')}`
            : `${text('已尝试', 'Attempted')} ${error.retry_count ?? 0} / ${error.max_retries}`}
        </p>
        <div className="rpx-queue__fail-actions">
          <button
            type="button"
            className="rpx-queue__fail-btn rpx-queue__fail-btn--primary"
            disabled={!canManage || busy || error.retryable === false}
            onClick={() => onRetry(itemId)}
          >
            {text('重试解析', 'Retry parsing')}
          </button>
          <button
            type="button"
            className="rpx-queue__fail-btn rpx-queue__fail-btn--ghost"
            disabled={!canManage || busy}
            onClick={() => onManualEntry(itemId)}
          >
            {text('手动录入', 'Manual entry')}
          </button>
          <button
            type="button"
            className="rpx-queue__fail-btn rpx-queue__fail-btn--ghost"
            disabled={!canManage || busy}
            onClick={() => onIgnore(itemId)}
          >
            {text('忽略', 'Ignore')}
          </button>
          <button
            type="button"
            className="rpx-queue__fail-btn rpx-queue__fail-btn--ghost"
            disabled={!canManage || busy}
            onClick={() => onDelete(itemId)}
          >
            {text('删除', 'Delete')}
          </button>
        </div>
      </div>
    </div>
  )
}
