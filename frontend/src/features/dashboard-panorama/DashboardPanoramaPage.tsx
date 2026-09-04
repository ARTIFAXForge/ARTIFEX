import { ThemedSelect } from '../../components/forms/ThemedSelect'
import {
  ArrowUpRight,
  RefreshCw,
} from 'lucide-react'
import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
  type WheelEvent as ReactWheelEvent,
} from 'react'
import { ApiRequestError } from '../../api/client.ts'
import {
  canRoleReachSection,
  type WorkspaceSection,
} from '../../components/navigation/navigationConfig.ts'
import type { WorkspaceRole } from '../auth/api.ts'
import {
  getDashboardCleaningValidation,
  getDashboardDynamics,
  getDashboardQualitySummary,
  getDashboardRoleGrowth,
  getLatestGenerationTrends,
  getPanoramaJobs,
  getPanoramaOverview,
  type EcosystemTrendTopic,
  type PanoramaScopeFilters,
  type TimeWindow,
} from './api.ts'
import type {
  DashboardCleaningMetric,
  DashboardDynamicsBucket,
  DashboardRoleGrowthItem,
  MetricRatio,
} from './types.ts'
import './DashboardPanoramaPage.css'
import { useUiLanguage } from '../../i18n/uiLanguage'

export type DashboardPanoramaPageProps = {
  role: WorkspaceRole
  canRunAgent: boolean
  onNavigate: (section: WorkspaceSection) => void
  onOpenImportTask?: (taskId: string) => void
}

const EM_DASH = '—'
const WINDOW_CHOICES = [7, 30, 90] as const
const DAY_MS = 24 * 60 * 60 * 1000
const HOUR_MS = 60 * 60 * 1000
const WINDOW_ANCHOR_MS = 60 * 1000
const AVAILABILITY_WINDOW_DAYS = 7
const AVAILABILITY_BLOCK_HOURS = 4
const AVAILABILITY_EDGE_ZONE_RATIO = 0.2
const AVAILABILITY_EDGE_MAX_SPEED = 1.4
const AVAILABILITY_FRAME_CAP_MS = 32
const GROWTH_PAGE_SIZE = 100
const JOB_SAMPLE_SIZE = 6
const TOP_SKILL_COUNT = 7
const FIELD_CHART_COUNT = 4
const TECH_TREND_COUNT = 5

function currentWindowAnchor(): number {
  return Math.ceil(Date.now() / WINDOW_ANCHOR_MS) * WINDOW_ANCHOR_MS
}

const LEVEL_LABELS: Record<string, string> = {
  intern: '实习',
  junior: '初级',
  intermediate: '中级',
  senior: '高级',
  expert: '专家',
}
const LEVEL_LABELS_EN: Record<string, string> = {
  intern: 'Intern', junior: 'Junior', intermediate: 'Intermediate', senior: 'Senior', expert: 'Expert',
}

const QUALITY_DIMENSION_LABELS: Record<string, string> = {
  data_record: '数据记录',
  content_quality: '内容质量',
  extraction_evidence: '抽取证据',
  temporal: '时效性',
  content_independence: '内容独立性',
}
const QUALITY_DIMENSION_LABELS_EN: Record<string, string> = {
  data_record: 'Data records', content_quality: 'Content quality', extraction_evidence: 'Extraction evidence', temporal: 'Freshness', content_independence: 'Content independence',
}

/*
 * 生命周期词汇与 JobsPage 的 ecosystemLifecycleLabels 保持一致，两个页面
 * 指同一个快照时用词不能互相矛盾。
 */
const TECH_LIFECYCLE_LABELS: Record<EcosystemTrendTopic['lifecycle_state'], string> = {
  discovered: '已发现',
  emerging: '萌芽',
  rising: '上升',
  established: '成熟',
  stable: '稳定',
  declining: '回落',
  dormant: '休眠',
  obsolete: '退出',
}

const RUN_STATUS_ORDER = [
  'succeeded',
  'running',
  'pending',
  'cancelled',
  'failed',
]

const RUN_STATUS_LABELS: Record<string, string> = {
  succeeded: '成功',
  running: '进行中',
  pending: '等待中',
  cancelled: '已取消',
  failed: '失败',
}
const RUN_STATUS_LABELS_EN: Record<string, string> = {
  succeeded: 'Succeeded', running: 'Running', pending: 'Pending', cancelled: 'Cancelled', failed: 'Failed',
}

const BACKLOG_STATUS_ORDER = [
  'pending_review',
  'discovered',
  'queued',
  'fetching',
  'retryable_failed',
  'permanent_failed',
]

const RECORD_STATUS_LABELS: Record<string, string> = {
  pending_review: '待审核',
  discovered: '已发现',
  queued: '排队中',
  fetching: '抓取中',
  retryable_failed: '可重试',
  permanent_failed: '处理失败',
}
const RECORD_STATUS_LABELS_EN: Record<string, string> = {
  pending_review: 'Needs review', discovered: 'Discovered', queued: 'Queued', fetching: 'Fetching', retryable_failed: 'Retryable', permanent_failed: 'Failed',
}

type CleaningMetricKey =
  | 'cleaning_coverage'
  | 'duplicate_record_rate'
  | 'duplicate_segment_rate'
  | 'schema_evidence_valid_rate'

const CLEANING_METRICS: {
  key: CleaningMetricKey
  label: string
  lowerIsBetter: boolean
}[] = [
  { key: 'cleaning_coverage', label: '清洗覆盖', lowerIsBetter: false },
  { key: 'schema_evidence_valid_rate', label: '抽取成功', lowerIsBetter: false },
  { key: 'duplicate_record_rate', label: '重复记录', lowerIsBetter: true },
  { key: 'duplicate_segment_rate', label: '重复片段', lowerIsBetter: true },
]
const CLEANING_METRICS_EN: typeof CLEANING_METRICS = [
  { key: 'cleaning_coverage', label: 'Cleaning coverage', lowerIsBetter: false },
  { key: 'schema_evidence_valid_rate', label: 'Extraction success', lowerIsBetter: false },
  { key: 'duplicate_record_rate', label: 'Duplicate records', lowerIsBetter: true },
  { key: 'duplicate_segment_rate', label: 'Duplicate segments', lowerIsBetter: true },
]

/**
 * 交叉验证的三个指标。后端在 build_cleaning_validation 里已经把它们算了出来，
 * 而面板此前只渲染前四个清洗指标——最能体现「多源互证 / 幻觉防控」的数字
 * 因此在界面上没有出口。三个都是越高越好。
 */
type CrossValidationMetricKey =
  | 'cross_source_coverage'
  | 'cross_source_field_agreement'
  | 'repeat_extraction_consistency'

const CROSS_VALIDATION_METRICS: {
  key: CrossValidationMetricKey
  label: string
  hint: string
}[] = [
  { key: 'cross_source_coverage', label: '多源覆盖', hint: '至少被两个数据源同时收录的岗位占比。' },
  { key: 'cross_source_field_agreement', label: '多源领域一致', hint: '多源岗位中各源抽取出同一领域的占比。' },
  { key: 'repeat_extraction_consistency', label: '重复抽取一致', hint: '同一份文档重复抽取得到一致结果的占比。' },
]
const CROSS_VALIDATION_METRICS_EN: typeof CROSS_VALIDATION_METRICS = [
  { key: 'cross_source_coverage', label: 'Multi-source coverage', hint: 'Share of jobs collected by at least two sources.' },
  { key: 'cross_source_field_agreement', label: 'Multi-source field agreement', hint: 'Share of multi-source jobs whose sources extract the same field.' },
  { key: 'repeat_extraction_consistency', label: 'Repeat extraction consistency', hint: 'Share of documents whose repeated extractions agree.' },
]

function formatInteger(value: number | null | undefined, locale = 'zh-CN'): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return EM_DASH
  return value.toLocaleString(locale)
}

function formatScore(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return EM_DASH
  return value.toFixed(1)
}

function formatPercent(
  value: number | null | undefined,
  digits = 1,
): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return EM_DASH
  return (value * 100).toFixed(digits) + '%'
}

function formatFraction(ratio: MetricRatio | null | undefined): string {
  if (!ratio) return EM_DASH
  return (
    formatInteger(ratio.numerator) +
    ' / ' +
    formatInteger(ratio.denominator)
  )
}

function formatDateTime(value: string | null | undefined, locale = 'zh-CN'): string {
  if (!value) return EM_DASH
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return EM_DASH
  return parsed.toLocaleString(locale, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function formatDayLabel(value: string, locale = 'zh-CN'): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return EM_DASH
  return parsed.toLocaleDateString(locale, {
    month: '2-digit',
    day: '2-digit',
  })
}

function formatHourLabel(value: string): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return EM_DASH
  return parsed.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
    timeZone: 'Asia/Shanghai',
  })
}

function formatAvailabilityRange(bucket: DashboardDynamicsBucket): string {
  return formatHourLabel(bucket.start) + ' – ' + formatHourLabel(bucket.end)
}

function levelLabel(value: string | null | undefined, english = false): string {
  if (!value) return english ? 'Unspecified level' : '未标注级别'
  return (english ? LEVEL_LABELS_EN : LEVEL_LABELS)[value] ?? (english ? 'Other level' : '其他级别')
}

function textOrDefault(
  value: string | null | undefined,
  fallback: string,
): string {
  const trimmed = value?.trim()
  return trimmed ? trimmed : fallback
}

function hasComputableRatio(
  value: number | null | undefined,
  denominator: number | null | undefined,
): boolean {
  return (
    typeof value === 'number' &&
    Number.isFinite(value) &&
    typeof denominator === 'number' &&
    denominator > 0
  )
}

function describeApiError(error: unknown, english: boolean): string {
  if (error instanceof ApiRequestError) {
    if (error.status === 403) return english ? 'You do not have permission to view this data.' : '暂无权限查看这部分数据。'
    if (error.status === 404) return english ? 'This data is not ready yet.' : '这部分数据尚未准备好。'
  }
  return english ? 'Data is temporarily unavailable. Try again later.' : '数据暂时不可用，请稍后重试。'
}

type PanelStatus = 'loading' | 'ready' | 'error'

type PanelResource<T> = {
  status: PanelStatus
  data: T | null
  error: string | null
  reload: () => void
}

type PanelSnapshot<T> = {
  load: (signal: AbortSignal) => Promise<T>
  resetKey: number
  retryKey: number
  data: T | null
  error: string | null
}

function usePanel<T>(
  load: (signal: AbortSignal) => Promise<T>,
  resetKey: number,
): PanelResource<T> {
  const { english } = useUiLanguage()
  const [snapshot, setSnapshot] = useState<PanelSnapshot<T> | null>(null)
  const [retryKey, setRetryKey] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    let cancelled = false

    load(controller.signal).then(
      (data) => {
        if (cancelled) return
        setSnapshot({ load, resetKey, retryKey, data, error: null })
      },
      (error: unknown) => {
        if (cancelled || controller.signal.aborted) return
        setSnapshot({
          load,
          resetKey,
          retryKey,
          data: null,
          error: describeApiError(error, english),
        })
      },
    )

    return () => {
      cancelled = true
      controller.abort()
    }
  }, [english, load, resetKey, retryKey])

  const current =
    snapshot &&
    snapshot.load === load &&
    snapshot.resetKey === resetKey &&
    snapshot.retryKey === retryKey
      ? snapshot
      : null

  const reload = useCallback(() => {
    setRetryKey((key) => key + 1)
  }, [])

  return {
    status:
      current === null ? 'loading' : current.error === null ? 'ready' : 'error',
    data: current?.data ?? null,
    error: current?.error ?? null,
    reload,
  }
}

function PanelNotice({
  children,
  onRetry,
}: {
  children: ReactNode
  onRetry?: () => void
}) {
  const { text } = useUiLanguage()
  return (
    <div className="insight-board__notice" role="status">
      <span>{children}</span>
      {onRetry && (
        <button className="rw-button" type="button" onClick={onRetry}>
          {text('重试', 'Retry')}
        </button>
      )}
    </div>
  )
}

type PanelProps = {
  title: string
  headingId: string
  status: PanelStatus
  onRetry: () => void
  meta?: ReactNode
  className?: string
  fallback?: ReactNode
  children: ReactNode
}

function Panel({
  title,
  headingId,
  status,
  onRetry,
  meta,
  className,
  fallback,
  children,
}: PanelProps) {
  const { text } = useUiLanguage()
  const classes =
    'insight-board__panel' + (className ? ' ' + className : '')

  return (
    <section className={classes} aria-labelledby={headingId}>
      <header className="insight-board__panel-head">
        <h3 id={headingId}>{title}</h3>
        {meta && <div className="insight-board__panel-meta">{meta}</div>}
      </header>
      {status === 'loading' && (
        <div className="insight-board__skeleton" role="status">
          <span />
          <span />
          <span />
          <span className="insight-board__visually-hidden">{text('正在加载', 'Loading')}</span>
        </div>
      )}
      {status === 'error' && (
        <>
          <PanelNotice onRetry={onRetry}>
            {text('数据暂时不可用，请稍后重试。', 'Data is temporarily unavailable. Try again later.')}
          </PanelNotice>
          {fallback}
        </>
      )}
      {status === 'ready' && children}
    </section>
  )
}

function SummaryMetric({
  label,
  value,
  valueLabel,
  caption,
  status,
  onRetry,
}: {
  label: string
  value: string
  valueLabel?: string
  caption?: string
  status: PanelStatus
  onRetry: () => void
}) {
  const { text } = useUiLanguage()
  return (
    <div className="insight-board__summary-item">
      <span>{label}</span>
      {status === 'ready' && valueLabel && (
        <small className="insight-board__summary-value-label">
          {valueLabel}
        </small>
      )}
      <strong>{status === 'ready' ? value : EM_DASH}</strong>
      {status === 'ready' && caption && <small>{caption}</small>}
      {status === 'loading' && <small>{text('正在加载', 'Loading')}</small>}
      {status === 'error' && (
        <button type="button" onClick={onRetry}>
          {text('暂不可用，重试', 'Unavailable, retry')}
        </button>
      )}
    </div>
  )
}

type AvailabilityState = 'success' | 'partial' | 'failed' | 'idle'

function availabilityState(bucket: DashboardDynamicsBucket): AvailabilityState {
  if (bucket.run_count <= 0) return 'idle'
  if (bucket.failed <= 0) return 'success'
  if (bucket.succeeded > 0) return 'partial'
  return 'failed'
}

function availabilityDescription(bucket: DashboardDynamicsBucket, english = false): string {
  const suffix = bucket.complete ? '' : english ? ', data is still updating' : '，当前时段数据仍在更新'
  if (bucket.run_count <= 0) return (english ? 'No collection runs' : '没有采集运行') + suffix
  return (
    formatInteger(bucket.succeeded) +
    (english ? ' succeeded, ' : ' 次成功，') +
    formatInteger(bucket.failed) +
    (english ? ' failed' : ' 次失败') +
    suffix
  )
}

function availabilityEdgeVelocity(pointerX: number, width: number): number {
  if (width <= 0) return 0
  const position = Math.min(width, Math.max(0, pointerX))
  const edgeWidth = width * AVAILABILITY_EDGE_ZONE_RATIO

  if (position < edgeWidth) {
    const intensity = (edgeWidth - position) / edgeWidth
    return -AVAILABILITY_EDGE_MAX_SPEED * intensity * intensity
  }
  if (position > width - edgeWidth) {
    const intensity = (position - (width - edgeWidth)) / edgeWidth
    return AVAILABILITY_EDGE_MAX_SPEED * intensity * intensity
  }
  return 0
}

function groupAvailabilityBuckets(
  buckets: DashboardDynamicsBucket[],
): DashboardDynamicsBucket[] {
  const grouped: DashboardDynamicsBucket[] = []
  for (let index = 0; index < buckets.length; index += AVAILABILITY_BLOCK_HOURS) {
    const group = buckets.slice(index, index + AVAILABILITY_BLOCK_HOURS)
    const first = group[0]
    const last = group.at(-1)
    if (!first || !last) continue
    grouped.push({
      start: first.start,
      end: last.end,
      complete:
        group.length === AVAILABILITY_BLOCK_HOURS &&
        group.every((bucket) => bucket.complete),
      run_count: group.reduce((sum, bucket) => sum + bucket.run_count, 0),
      succeeded: group.reduce((sum, bucket) => sum + bucket.succeeded, 0),
      failed: group.reduce((sum, bucket) => sum + bucket.failed, 0),
      items_discovered: group.reduce(
        (sum, bucket) => sum + bucket.items_discovered,
        0,
      ),
      new_candidates: group.reduce(
        (sum, bucket) => sum + bucket.new_candidates,
        0,
      ),
      new_jobs_created: group.reduce(
        (sum, bucket) => sum + bucket.new_jobs_created,
        0,
      ),
      failed_items: group.reduce(
        (sum, bucket) => sum + bucket.failed_items,
        0,
      ),
      first_discovered_count: group.reduce(
        (sum, bucket) => sum + bucket.first_discovered_count,
        0,
      ),
    })
  }
  return grouped
}

function AvailabilityStrip({
  buckets,
}: {
  buckets: DashboardDynamicsBucket[]
}) {
  const { english, text } = useUiLanguage()
  const detailId = useId()
  const stripRef = useRef<HTMLOListElement>(null)
  const itemRefs = useRef<Array<HTMLButtonElement | null>>([])
  const dragState = useRef<{
    pointerId: number
    startX: number
    scrollLeft: number
  } | null>(null)
  const edgeVelocityRef = useRef(0)
  const edgeFrameRef = useRef<number | null>(null)
  const edgeTimestampRef = useRef<number | null>(null)
  const [dragging, setDragging] = useState(false)
  const [edgeDirection, setEdgeDirection] = useState<-1 | 0 | 1>(0)
  const [activeStart, setActiveStart] = useState<string | null>(null)
  const activeIndex = activeStart === null
    ? -1
    : buckets.findIndex((bucket) => bucket.start === activeStart)
  const selectedIndex = activeIndex >= 0
    ? activeIndex
    : Math.max(0, buckets.length - 1)

  useEffect(() => {
    itemRefs.current[selectedIndex]?.scrollIntoView?.({
      behavior: 'smooth',
      block: 'nearest',
      inline: 'nearest',
    })
  }, [selectedIndex])

  const animateEdgeScroll = useCallback(function animateEdgeScroll(
    timestamp: number,
  ) {
    const strip = stripRef.current
    const velocity = edgeVelocityRef.current
    if (!strip || velocity === 0) {
      edgeFrameRef.current = null
      edgeTimestampRef.current = null
      return
    }

    const previousTimestamp = edgeTimestampRef.current
    if (previousTimestamp !== null) {
      const elapsed = Math.min(
        AVAILABILITY_FRAME_CAP_MS,
        Math.max(0, timestamp - previousTimestamp),
      )
      strip.scrollLeft += velocity * elapsed
    }
    edgeTimestampRef.current = timestamp
    edgeFrameRef.current = window.requestAnimationFrame(animateEdgeScroll)
  }, [])

  const stopEdgeScroll = useCallback(() => {
    edgeVelocityRef.current = 0
    edgeTimestampRef.current = null
    if (edgeFrameRef.current !== null) {
      window.cancelAnimationFrame(edgeFrameRef.current)
      edgeFrameRef.current = null
    }
    setEdgeDirection(0)
  }, [])

  const updateEdgeScroll = useCallback((velocity: number) => {
    edgeVelocityRef.current = velocity
    setEdgeDirection(velocity < 0 ? -1 : velocity > 0 ? 1 : 0)

    if (velocity === 0) {
      edgeTimestampRef.current = null
      if (edgeFrameRef.current !== null) {
        window.cancelAnimationFrame(edgeFrameRef.current)
        edgeFrameRef.current = null
      }
      return
    }
    if (edgeFrameRef.current === null) {
      edgeFrameRef.current = window.requestAnimationFrame(animateEdgeScroll)
    }
  }, [animateEdgeScroll])

  useEffect(() => () => {
    if (edgeFrameRef.current !== null) {
      window.cancelAnimationFrame(edgeFrameRef.current)
    }
  }, [])

  if (buckets.length === 0) {
    return <p className="insight-board__empty">{text('当前窗口内暂无运行记录。', 'No runs in the current window.')}</p>
  }

  const selected = buckets[selectedIndex]

  function handleKeyDown(event: ReactKeyboardEvent<HTMLElement>) {
    let nextIndex = selectedIndex
    if (event.key === 'ArrowLeft') nextIndex = Math.max(0, selectedIndex - 1)
    if (event.key === 'ArrowRight') {
      nextIndex = Math.min(buckets.length - 1, selectedIndex + 1)
    }
    if (event.key === 'Home') nextIndex = 0
    if (event.key === 'End') nextIndex = buckets.length - 1
    if (nextIndex === selectedIndex) return
    event.preventDefault()
    setActiveStart(buckets[nextIndex]?.start ?? null)
  }

  function handlePointerDown(event: ReactPointerEvent<HTMLOListElement>) {
    if (event.pointerType === 'mouse' && event.button !== 0) return
    stopEdgeScroll()
    dragState.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      scrollLeft: event.currentTarget.scrollLeft,
    }
    event.currentTarget.setPointerCapture?.(event.pointerId)
    setDragging(true)
  }

  function handlePointerMove(event: ReactPointerEvent<HTMLOListElement>) {
    const drag = dragState.current
    if (drag && drag.pointerId === event.pointerId) {
      event.currentTarget.scrollLeft =
        drag.scrollLeft - (event.clientX - drag.startX)
      return
    }
    if (event.pointerType !== 'mouse') return
    const bounds = event.currentTarget.getBoundingClientRect()
    updateEdgeScroll(
      availabilityEdgeVelocity(event.clientX - bounds.left, bounds.width),
    )
  }

  function handlePointerEnd(event: ReactPointerEvent<HTMLOListElement>) {
    const drag = dragState.current
    if (!drag || drag.pointerId !== event.pointerId) return
    event.currentTarget.releasePointerCapture?.(event.pointerId)
    dragState.current = null
    setDragging(false)
    stopEdgeScroll()
  }

  function handleWheel(event: ReactWheelEvent<HTMLOListElement>) {
    if (Math.abs(event.deltaY) <= Math.abs(event.deltaX)) return
    event.preventDefault()
    event.currentTarget.scrollLeft += event.deltaY
  }

  return (
    <figure
      className="insight-board__availability"
      role="group"
      tabIndex={0}
      aria-label={text('四小时运行情况，可拖动、滚轮滑动或将鼠标悬停在两侧查看', 'Four-hour run status. Drag, scroll, or hover near the edges to browse.')}
      aria-describedby={detailId}
      onKeyDown={handleKeyDown}
    >
      <figcaption className="insight-board__availability-toolbar">
        <span className="insight-board__availability-title">
          {text('运行状况', 'Run status')} <span>{text('每格 4 小时', '4 hours per cell')}</span>
        </span>
      </figcaption>
      <ol
        ref={stripRef}
        className={
          'insight-board__availability-strip' +
          (dragging ? ' is-dragging' : '') +
          (edgeDirection < 0 ? ' is-edge-scrolling-left' : '') +
          (edgeDirection > 0 ? ' is-edge-scrolling-right' : '')
        }
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerEnd}
        onPointerCancel={handlePointerEnd}
        onPointerLeave={stopEdgeScroll}
        onWheel={handleWheel}
      >
        {buckets.map((bucket, index) => {
          const state = availabilityState(bucket)
          return (
            <li
              key={bucket.start}
              className={
                'is-' + state +
                (bucket.complete ? '' : ' is-incomplete') +
                (index === selectedIndex ? ' is-selected' : '')
              }
              onMouseMove={() => {
                if (!dragState.current && edgeVelocityRef.current === 0) {
                  setActiveStart(bucket.start)
                }
              }}
            >
              <button
                ref={(node) => {
                  itemRefs.current[index] = node
                }}
                type="button"
                tabIndex={index === selectedIndex ? 0 : -1}
                aria-pressed={index === selectedIndex}
                aria-label={
                  formatAvailabilityRange(bucket) +
                  '：' +
                  availabilityDescription(bucket, english)
                }
                title={
                  formatAvailabilityRange(bucket) +
                  '：' +
                  availabilityDescription(bucket, english)
                }
                onFocus={() => setActiveStart(bucket.start)}
                onClick={() => setActiveStart(bucket.start)}
              />
            </li>
          )
        })}
      </ol>
      <output
        className="insight-board__chart-detail"
        id={detailId}
        aria-live="polite"
      >
        <strong>{formatAvailabilityRange(selected)}</strong>
        <span>{availabilityDescription(selected, english)}</span>
      </output>
      <div className="insight-board__availability-axis">
        <span>{formatHourLabel(buckets[0].start)}</span>
        <span>{formatHourLabel(buckets[buckets.length - 1].end)}</span>
      </div>
      <ul className="insight-board__legend">
        <li><span className="is-success" aria-hidden="true" />{text('全部成功', 'All succeeded')}</li>
        <li><span className="is-partial" aria-hidden="true" />{text('部分失败', 'Partially failed')}</li>
        <li><span className="is-failed" aria-hidden="true" />{text('全部失败', 'All failed')}</li>
        <li><span className="is-idle" aria-hidden="true" />{text('暂无运行', 'No runs')}</li>
        <li><span className="is-incomplete" aria-hidden="true" />{text('数据更新中', 'Updating')}</li>
      </ul>
    </figure>
  )
}

type DonutSegment = {
  key: string
  label: string
  value: number
  tone: 'ready' | 'waiting' | 'idle'
}

function DonutChart({
  segments,
  centerValue,
  centerLabel,
  emptyText,
}: {
  segments: DonutSegment[]
  centerValue: string
  centerLabel: string
  emptyText: string
}) {
  const { text } = useUiLanguage()
  const visible = segments.filter((segment) => segment.value > 0)
  const total = visible.reduce((sum, segment) => sum + segment.value, 0)
  const arcs = visible.reduce<
    Array<DonutSegment & { share: number, offset: number }>
  >((result, segment) => {
    const previous = result.at(-1)
    const offset = previous ? previous.offset + previous.share : 0
    const share = total > 0 ? (segment.value / total) * 100 : 0
    return [...result, { ...segment, share, offset }]
  }, [])

  if (total <= 0) {
    return <p className="insight-board__empty">{emptyText}</p>
  }

  const description = visible
    .map((segment) => segment.label + ' ' + formatInteger(segment.value))
    .join('，')

  return (
    <figure className="insight-board__donut">
      <svg
        viewBox="0 0 120 120"
        role="img"
        aria-label={text('数据源状态：', 'Data source status: ') + description}
      >
        <circle className="insight-board__donut-track" cx="60" cy="60" r="45" />
        {arcs.map((segment) => (
          <circle
            key={segment.key}
            className={'insight-board__donut-arc is-' + segment.tone}
            cx="60"
            cy="60"
            r="45"
            pathLength="100"
            strokeDasharray={segment.share + ' ' + (100 - segment.share)}
            strokeDashoffset={String(-segment.offset)}
            transform="rotate(-90 60 60)"
          />
        ))}
        <text className="insight-board__donut-value" x="60" y="57">
          {centerValue}
        </text>
        <text className="insight-board__donut-label" x="60" y="75">
          {centerLabel}
        </text>
      </svg>
      <ul className="insight-board__donut-legend">
        {visible.map((segment) => (
          <li key={segment.key}>
            <span className={'is-' + segment.tone} aria-hidden="true" />
            <span>{segment.label}</span>
            <strong>{formatInteger(segment.value)}</strong>
          </li>
        ))}
      </ul>
    </figure>
  )
}

const TREND_WIDTH = 760
const TREND_HEIGHT = 220
const TREND_PAD_X = 12
const TREND_PAD_TOP = 18
const TREND_PAD_BOTTOM = 20

function DiscoveryTrendChart({
  buckets,
  titleId,
}: {
  buckets: DashboardDynamicsBucket[]
  titleId: string
}) {
  const { text } = useUiLanguage()
  const [activeIndex, setActiveIndex] = useState(
    Math.max(0, buckets.length - 1),
  )
  const selectedIndex = Math.min(activeIndex, buckets.length - 1)
  const selected = buckets[selectedIndex]
  const peak = Math.max(
    1,
    ...buckets.map((bucket) => bucket.items_discovered),
  )
  const usableHeight = TREND_HEIGHT - TREND_PAD_TOP - TREND_PAD_BOTTOM
  const usableWidth = TREND_WIDTH - TREND_PAD_X * 2
  const xAt = (index: number) =>
    buckets.length <= 1
      ? TREND_WIDTH / 2
      : TREND_PAD_X + (index / (buckets.length - 1)) * usableWidth
  const yAt = (value: number) =>
    TREND_PAD_TOP + usableHeight - (Math.max(0, value) / peak) * usableHeight

  const totalLine = buckets
    .map(
      (bucket, index) =>
        (index === 0 ? 'M ' : ' L ') +
        xAt(index).toFixed(2) +
        ' ' +
        yAt(bucket.items_discovered).toFixed(2),
    )
    .join('')
  const firstLine = buckets
    .map(
      (bucket, index) =>
        (index === 0 ? 'M ' : ' L ') +
        xAt(index).toFixed(2) +
        ' ' +
        yAt(bucket.first_discovered_count).toFixed(2),
    )
    .join('')
  const area =
    totalLine +
    ' L ' +
    xAt(buckets.length - 1).toFixed(2) +
    ' ' +
    (TREND_HEIGHT - TREND_PAD_BOTTOM) +
    ' L ' +
    xAt(0).toFixed(2) +
    ' ' +
    (TREND_HEIGHT - TREND_PAD_BOTTOM) +
    ' Z'

  function handlePointerMove(event: ReactMouseEvent<SVGSVGElement>) {
    const bounds = event.currentTarget.getBoundingClientRect()
    if (bounds.width <= 0 || buckets.length <= 1) return
    const ratio = Math.min(
      1,
      Math.max(0, (event.clientX - bounds.left) / bounds.width),
    )
    setActiveIndex(Math.round(ratio * (buckets.length - 1)))
  }

  function handleKeyDown(event: ReactKeyboardEvent<HTMLElement>) {
    let nextIndex = selectedIndex
    if (event.key === 'ArrowLeft') nextIndex = Math.max(0, selectedIndex - 1)
    if (event.key === 'ArrowRight') {
      nextIndex = Math.min(buckets.length - 1, selectedIndex + 1)
    }
    if (event.key === 'Home') nextIndex = 0
    if (event.key === 'End') nextIndex = buckets.length - 1
    if (nextIndex === selectedIndex) return
    event.preventDefault()
    setActiveIndex(nextIndex)
  }

  return (
    <figure
      className="insight-board__trend"
      role="group"
      tabIndex={0}
      aria-label={text('每日发现条目趋势，可悬停或使用左右方向键查看', 'Daily discovery trend. Hover or use the arrow keys to inspect.')}
      aria-describedby={titleId + '-detail'}
      onKeyDown={handleKeyDown}
    >
      <ul className="insight-board__legend">
        <li><span className="is-total" aria-hidden="true" />{text('发现条目', 'Discovered items')}</li>
        <li><span className="is-first" aria-hidden="true" />{text('首次发现', 'First discovered')}</li>
        <li><span className="is-incomplete" aria-hidden="true" />{text('仍在更新', 'Still updating')}</li>
      </ul>
      <svg
        viewBox={'0 0 ' + TREND_WIDTH + ' ' + TREND_HEIGHT}
        preserveAspectRatio="none"
        role="img"
        aria-labelledby={titleId}
        onMouseMove={handlePointerMove}
      >
        <title id={titleId}>
          {text('每日发现条目趋势，峰值', 'Daily discovery trend, peak')} {formatInteger(peak)}
        </title>
        {[0, 0.5, 1].map((step) => {
          const y = TREND_PAD_TOP + usableHeight * step
          return (
            <line
              key={step}
              className="insight-board__trend-grid"
              x1={TREND_PAD_X}
              x2={TREND_WIDTH - TREND_PAD_X}
              y1={y}
              y2={y}
              vectorEffect="non-scaling-stroke"
            />
          )
        })}
        <path className="insight-board__trend-area" d={area} />
        <path
          className="insight-board__trend-line is-total"
          d={totalLine}
          vectorEffect="non-scaling-stroke"
        />
        <line
          className="insight-board__trend-cursor"
          x1={xAt(selectedIndex)}
          x2={xAt(selectedIndex)}
          y1={TREND_PAD_TOP}
          y2={TREND_HEIGHT - TREND_PAD_BOTTOM}
          vectorEffect="non-scaling-stroke"
        />
        <path
          className="insight-board__trend-line is-first"
          d={firstLine}
          vectorEffect="non-scaling-stroke"
        />
        {buckets.map((bucket, index) => (
          <circle
            key={bucket.start}
            className={
              'insight-board__trend-point' +
              (bucket.complete ? '' : ' is-incomplete')
            }
            cx={xAt(index)}
            cy={yAt(bucket.items_discovered)}
            r={bucket.complete ? 3 : 4}
            vectorEffect="non-scaling-stroke"
          >
            <title>
              {formatDayLabel(bucket.start)}：
              {formatInteger(bucket.items_discovered)} {text('条', 'items')}
            </title>
          </circle>
        ))}
        <circle
          className="insight-board__trend-point is-active"
          cx={xAt(selectedIndex)}
          cy={yAt(selected.items_discovered)}
          r="5"
          vectorEffect="non-scaling-stroke"
        />
      </svg>
      <output
        className="insight-board__chart-detail insight-board__chart-detail--trend"
        id={titleId + '-detail'}
        aria-live="polite"
      >
        <strong>{formatDayLabel(selected.start)}</strong>
        <span>{text(`发现 ${formatInteger(selected.items_discovered)} 条`, `Discovered ${formatInteger(selected.items_discovered)}`)}</span>
        <span>{text('首次发现', 'First discovered')} {formatInteger(selected.first_discovered_count)}</span>
        <span>{text(`新增岗位 ${formatInteger(selected.new_jobs_created)} 个`, `New jobs ${formatInteger(selected.new_jobs_created)}`)}</span>
      </output>
      <div className="insight-board__trend-axis">
        <span>{formatDayLabel(buckets[0].start)}</span>
        <span>{text('单日峰值', 'Daily peak')} {formatInteger(peak)}</span>
        <span>{formatDayLabel(buckets[buckets.length - 1].start)}</span>
      </div>
    </figure>
  )
}

function FunnelRow({
  label,
  value,
  base,
  parentLabel,
  parentValue,
  tone,
}: {
  label: string
  value: number
  base: number
  parentLabel?: string
  parentValue?: number
  tone: 'base' | 'known' | 'candidate' | 'job' | 'failed'
}) {
  const { english } = useUiLanguage()
  const width = base > 0 ? Math.min(1, Math.max(0, value / base)) : 0
  const share =
    parentValue !== undefined && parentValue > 0
      ? english
        ? `Share of ${parentLabel} ${formatPercent(value / parentValue)}`
        : `占${parentLabel} ${formatPercent(value / parentValue)}`
      : EM_DASH

  return (
    <li className={'insight-board__funnel-row is-' + tone}>
      <div>
        <span>{label}</span>
        <strong>{formatInteger(value)}</strong>
      </div>
      <span className="insight-board__funnel-track" aria-hidden="true">
        <span style={{ inlineSize: (width * 100).toFixed(3) + '%' }} />
      </span>
      <small>{share}</small>
    </li>
  )
}

function RankRow({
  label,
  value,
  max,
  caption,
  emphasis,
}: {
  label: string
  value: number
  max: number
  caption: string
  emphasis?: 'lead' | 'low'
}) {
  const ratio = max > 0 ? Math.min(1, Math.max(0, value / max)) : 0

  return (
    <li className="insight-board__rank-row">
      <span className="insight-board__rank-label">{label}</span>
      <span
        className={
          'insight-board__rank-track' +
          (emphasis ? ' is-' + emphasis : '')
        }
        aria-hidden="true"
      >
        <span style={{ inlineSize: (ratio * 100).toFixed(2) + '%' }}>
          <i />
        </span>
      </span>
      <span className="insight-board__rank-value">{caption}</span>
    </li>
  )
}

function RadialMetric({
  label,
  lowerIsBetter,
  metric,
}: {
  label: string
  lowerIsBetter: boolean
  metric: DashboardCleaningMetric
}) {
  const { text } = useUiLanguage()
  const available =
    metric.status !== 'unavailable' &&
    hasComputableRatio(metric.value, metric.denominator)
  const percentage = available
    ? Math.min(100, Math.max(0, (metric.value ?? 0) * 100))
    : 0
  const description = available
    ? formatPercent(metric.value, 1)
    : text('暂无数据', 'No data')

  return (
    <li className="insight-board__radial">
      <svg
        viewBox="0 0 80 80"
        role="img"
        aria-label={label + '：' + description}
      >
        <circle className="insight-board__radial-track" cx="40" cy="40" r="30" />
        {available && (
          <circle
            className={
              'insight-board__radial-value' +
              (lowerIsBetter ? ' is-lower' : '')
            }
            cx="40"
            cy="40"
            r="30"
            pathLength="100"
            strokeDasharray={percentage + ' ' + (100 - percentage)}
            transform="rotate(-90 40 40)"
          />
        )}
        <text x="40" y="45">{available ? percentage.toFixed(0) + '%' : EM_DASH}</text>
      </svg>
      <div>
        <strong>{label}</strong>
        <small>
          {metric.denominator > 0
            ? formatInteger(metric.numerator) +
              ' / ' +
              formatInteger(metric.denominator) +
              text(' 条', ' samples')
            : text('暂无可用样本', 'No usable samples')}
        </small>
      </div>
    </li>
  )
}

/**
 * 交叉验证指标行。这三个指标经常没有可用样本（单源库、没跑过重复抽取），
 * 那时必须说「暂无可用样本」而不是渲染 0%——后者会被读成「一条都没互证上」，
 * 是一个后端从未给过的结论。
 */
function ValidationMetricRow({
  label,
  hint,
  metric,
}: {
  label: string
  hint: string
  metric: DashboardCleaningMetric
}) {
  const { text } = useUiLanguage()
  const available =
    metric.status !== 'unavailable' &&
    hasComputableRatio(metric.value, metric.denominator)

  return (
    <li className="insight-board__validation-item">
      <div className="insight-board__validation-head">
        <span>{label}</span>
        <strong>{available ? formatPercent(metric.value, 1) : EM_DASH}</strong>
      </div>
      <div
        className="insight-board__validation-bar"
        role="img"
        aria-label={label + '：' + (available ? formatPercent(metric.value, 1) : text('暂无数据', 'No data'))}
      >
        {available && (
          <span style={{ inlineSize: Math.min(100, Math.max(0, (metric.value ?? 0) * 100)) + '%' }} />
        )}
      </div>
      <small>
        {available
          ? formatInteger(metric.numerator) + ' / ' + formatInteger(metric.denominator) + text(' 条 · ', ' samples · ') + hint
          : text('暂无可用样本 · ', 'No usable samples · ') + hint}
      </small>
    </li>
  )
}

type FieldGrowthSummary = {
  name: string
  current: number
  baseline: number
  roles: number
}

function safeCount(value: number | null | undefined): number {
  return typeof value === 'number' && Number.isFinite(value)
    ? Math.max(0, value)
    : 0
}

function aggregateFieldGrowth(
  items: DashboardRoleGrowthItem[],
  fieldLabels: ReadonlyMap<string, string>,
  fallbackName = '未分类领域',
): FieldGrowthSummary[] {
  return items
    .reduce<FieldGrowthSummary[]>((groups, item) => {
      /*
       * 领域显示名只能来自 facets 的 by_field 映射。/dashboard/role-growth 的条目
       * 不带 field_name——契约示例 dashboard-role-growth.json 里没有这个键，读它
       * 恒为 undefined，整列会静默退化成「未分类领域」。
       */
      const fieldCode = item.field?.trim() ?? ''
      const name = fieldLabels.get(fieldCode) ?? fallbackName
      const existing = groups.find((group) => group.name === name)
      if (!existing) {
        return [
          ...groups,
          {
            name,
            current: safeCount(item.current_count),
            baseline: safeCount(item.baseline_count),
            roles: 1,
          },
        ]
      }
      return groups.map((group) =>
        group.name === name
          ? {
              ...group,
              current: group.current + safeCount(item.current_count),
              baseline: group.baseline + safeCount(item.baseline_count),
              roles: group.roles + 1,
            }
          : group,
      )
    }, [])
    .toSorted((left, right) => right.current - left.current)
}

function fieldGrowthChange(field: FieldGrowthSummary, english = false): string {
  if (field.baseline <= 0) {
    return field.current > 0 ? (english ? 'New' : '新出现') : EM_DASH
  }
  const change = ((field.current - field.baseline) / field.baseline) * 100
  return (change > 0 ? '+' : '') + change.toFixed(1) + '%'
}

function FieldGrowthChart({
  fields,
  mode = 'growth',
  total = 0,
}: {
  fields: FieldGrowthSummary[]
  mode?: 'growth' | 'distribution'
  total?: number
}) {
  const { english, text } = useUiLanguage()
  const [activeIndex, setActiveIndex] = useState(0)
  const selectedIndex = Math.min(activeIndex, Math.max(0, fields.length - 1))
  const selected = fields[selectedIndex]
  const isDistribution = mode === 'distribution'
  const peak = Math.max(
    1,
    ...fields.flatMap((field) => [field.current, field.baseline]),
  )

  if (fields.length === 0 || !selected) {
    return <p className="insight-board__empty">{text('当前范围内暂无领域增长数据。', 'No field growth data in the current scope.')}</p>
  }

  return (
    <figure
      className={
        'insight-board__field-growth' +
        (isDistribution ? ' is-distribution' : '')
      }
      aria-label={isDistribution ? text('当前领域分布', 'Current field distribution') : text('领域增长对比', 'Field growth comparison')}
    >
      <ul className="insight-board__legend">
        <li>
          <span className="is-current" aria-hidden="true" />
          {isDistribution ? text('当前岗位', 'Current jobs') : text('本期', 'Current')}
        </li>
        {!isDistribution && (
          <li><span className="is-baseline" aria-hidden="true" />{text('基期', 'Baseline')}</li>
        )}
      </ul>
      <ol>
        {fields.map((field, index) => (
          <li key={field.name}>
            <button
              type="button"
              aria-pressed={index === selectedIndex}
              onMouseEnter={() => setActiveIndex(index)}
              onFocus={() => setActiveIndex(index)}
              onClick={() => setActiveIndex(index)}
            >
              <span>{field.name}</span>
              <span className="insight-board__field-bars" aria-hidden="true">
                <i
                  className="is-current"
                  style={{ inlineSize: (field.current / peak) * 100 + '%' }}
                />
                {!isDistribution && (
                  <i
                    className="is-baseline"
                    style={{ inlineSize: (field.baseline / peak) * 100 + '%' }}
                  />
                )}
              </span>
              <strong>{formatInteger(field.current)}</strong>
            </button>
          </li>
        ))}
      </ol>
      <output className="insight-board__chart-detail" aria-live="polite">
        <strong>{selected.name}</strong>
        {isDistribution ? (
          <>
            <span>{formatInteger(selected.current)} {text('个岗位', 'jobs')}</span>
            <span>
              {text('占当前岗位', 'Share of current jobs')}{' '}
              {formatPercent(total > 0 ? selected.current / total : null, 1)}
            </span>
          </>
        ) : (
          <>
            <span>{text('本期', 'Current')} {formatInteger(selected.current)}</span>
            <span>{text('基期', 'Baseline')} {formatInteger(selected.baseline)}</span>
            <span>{text('变化', 'Change')} {fieldGrowthChange(selected, english)}</span>
            <span>{text('包含', 'Includes')} {formatInteger(selected.roles)} {text('类岗位', 'job types')}</span>
          </>
        )}
      </output>
    </figure>
  )
}

function techLifecycleLabel(topic: EcosystemTrendTopic, english: boolean): string {
  return english
    ? topic.lifecycle_state.charAt(0).toUpperCase() + topic.lifecycle_state.slice(1)
    : TECH_LIFECYCLE_LABELS[topic.lifecycle_state]
}

function TechTrendChart({ topics }: { topics: EcosystemTrendTopic[] }) {
  const { english, locale, text } = useUiLanguage()
  const [activeIndex, setActiveIndex] = useState(0)
  const selectedIndex = Math.min(activeIndex, Math.max(0, topics.length - 1))
  const selected = topics[selectedIndex]
  const peak = Math.max(
    1e-9,
    ...topics.flatMap((topic) => [
      topic.weekly_score,
      topic.monthly_score,
      topic.quarterly_score,
    ]),
  )

  if (topics.length === 0 || !selected) {
    return (
      <p className="insight-board__empty">
        {text('当前快照没有可展示的技术热点。', 'No tech hotspots in the current snapshot.')}
      </p>
    )
  }

  return (
    <figure
      className="insight-board__tech-trend"
      aria-label={text('技术热点趋势对比', 'Tech hotspot trend comparison')}
    >
      <ul className="insight-board__legend">
        <li><span className="is-week" aria-hidden="true" />{text('本周', 'This week')}</li>
        <li><span className="is-month" aria-hidden="true" />{text('近30天', '30 days')}</li>
        <li><span className="is-quarter" aria-hidden="true" />{text('近90天', '90 days')}</li>
      </ul>
      <ol>
        {topics.map((topic, index) => (
          <li key={topic.topic_id}>
            <button
              type="button"
              aria-pressed={index === selectedIndex}
              onMouseEnter={() => setActiveIndex(index)}
              onFocus={() => setActiveIndex(index)}
              onClick={() => setActiveIndex(index)}
            >
              <span>{topic.topic_name}</span>
              <span className="insight-board__field-bars" aria-hidden="true">
                <i
                  className="is-week"
                  style={{ inlineSize: (topic.weekly_score / peak) * 100 + '%' }}
                />
                <i
                  className="is-month"
                  style={{ inlineSize: (topic.monthly_score / peak) * 100 + '%' }}
                />
                <i
                  className="is-quarter"
                  style={{ inlineSize: (topic.quarterly_score / peak) * 100 + '%' }}
                />
              </span>
              <strong>{formatPercent(topic.weekly_score, 0)}</strong>
            </button>
          </li>
        ))}
      </ol>
      <output className="insight-board__chart-detail" aria-live="polite">
        <strong>{selected.topic_name}</strong>
        <span>{text('阶段', 'Stage')} {techLifecycleLabel(selected, english)}</span>
        <span>
          {text('本周', 'This week')} {formatPercent(selected.weekly_score, 0)}
        </span>
        <span>
          {text('近30天', '30 days')} {formatPercent(selected.monthly_score, 0)}
        </span>
        <span>
          {text('近90天', '90 days')} {formatPercent(selected.quarterly_score, 0)}
        </span>
        <span>
          {text('来源', 'Sources')} {formatInteger(selected.source_count, locale)}
        </span>
      </output>
    </figure>
  )
}

export function DashboardPanoramaPage({
  role,
  canRunAgent,
  onNavigate,
}: DashboardPanoramaPageProps) {
  const { english, locale, text } = useUiLanguage()
  const visibleRunStatusLabels = english ? RUN_STATUS_LABELS_EN : RUN_STATUS_LABELS
  const visibleRecordStatusLabels = english ? RECORD_STATUS_LABELS_EN : RECORD_STATUS_LABELS
  const visibleQualityDimensionLabels = english ? QUALITY_DIMENSION_LABELS_EN : QUALITY_DIMENSION_LABELS
  const visibleCleaningMetrics = english ? CLEANING_METRICS_EN : CLEANING_METRICS
  const visibleCrossValidationMetrics = english
    ? CROSS_VALIDATION_METRICS_EN
    : CROSS_VALIDATION_METRICS
  const idPrefix = useId()
  const [scope, setScope] = useState<PanoramaScopeFilters>({})
  const [windowDays, setWindowDays] = useState<number>(30)
  const [windowAnchor, setWindowAnchor] = useState<number>(currentWindowAnchor)
  const [refreshToken, setRefreshToken] = useState(0)

  const timeWindow = useMemo<TimeWindow>(() => {
    const to = new Date(windowAnchor)
    const from = new Date(windowAnchor - windowDays * DAY_MS)
    return { from: from.toISOString(), to: to.toISOString() }
  }, [windowAnchor, windowDays])
  const availabilityWindow = useMemo<TimeWindow>(() => {
    const blockMs = AVAILABILITY_BLOCK_HOURS * HOUR_MS
    const toMs = Math.floor(windowAnchor / blockMs) * blockMs + blockMs
    return {
      from: new Date(toMs - AVAILABILITY_WINDOW_DAYS * DAY_MS).toISOString(),
      to: new Date(toMs).toISOString(),
    }
  }, [windowAnchor])

  const loadFacets = useCallback(
    (signal: AbortSignal) => getPanoramaOverview({ topN: 1, signal }),
    [],
  )
  const loadOverview = useCallback(
    (signal: AbortSignal) =>
      getPanoramaOverview({ ...scope, topN: TOP_SKILL_COUNT, signal }),
    [scope],
  )
  const loadDynamics = useCallback(
    (signal: AbortSignal) =>
      getDashboardDynamics({ window: timeWindow, signal }),
    [timeWindow],
  )
  const loadAvailability = useCallback(
    (signal: AbortSignal) =>
      getDashboardDynamics({
        window: availabilityWindow,
        bucket: 'hour',
        signal,
      }),
    [availabilityWindow],
  )
  const loadQuality = useCallback(
    (signal: AbortSignal) =>
      getDashboardQualitySummary({
        field: scope.field,
        level: scope.level,
        signal,
      }),
    [scope.field, scope.level],
  )
  const loadGrowth = useCallback(
    async (signal: AbortSignal) => {
      const firstPage = await getDashboardRoleGrowth({
        window: timeWindow,
        field: scope.field,
        level: scope.level,
        page: 1,
        pageSize: GROWTH_PAGE_SIZE,
        signal,
      })
      if (!firstPage.has_next) return firstPage

      const pageCount = Math.ceil(firstPage.total / GROWTH_PAGE_SIZE)
      const remaining = await Promise.all(
        Array.from({ length: pageCount - 1 }, (_, index) =>
          getDashboardRoleGrowth({
            window: timeWindow,
            field: scope.field,
            level: scope.level,
            page: index + 2,
            pageSize: GROWTH_PAGE_SIZE,
            signal,
          }),
        ),
      )
      return {
        ...firstPage,
        items: [firstPage, ...remaining].flatMap((page) => page.items),
        has_next: false,
      }
    },
    [timeWindow, scope.field, scope.level],
  )
  const loadCleaning = useCallback(
    (signal: AbortSignal) =>
      getDashboardCleaningValidation({ window: timeWindow, signal }),
    [timeWindow],
  )
  const loadJobs = useCallback(
    (signal: AbortSignal) =>
      getPanoramaJobs({ ...scope, page: 1, pageSize: JOB_SAMPLE_SIZE, signal }),
    [scope],
  )
  const loadTrends = useCallback(async (signal: AbortSignal) => {
    try {
      return await getLatestGenerationTrends(signal)
    } catch (error) {
      // 还没跑过生态趋势扫描时接口会 404，这是正常空态而不是面板故障。
      if (error instanceof ApiRequestError && error.status === 404) return null
      throw error
    }
  }, [])

  const facets = usePanel(loadFacets, refreshToken)
  const overview = usePanel(loadOverview, refreshToken)
  const dynamics = usePanel(loadDynamics, refreshToken)
  const availability = usePanel(loadAvailability, refreshToken)
  const quality = usePanel(loadQuality, refreshToken)
  const growth = usePanel(loadGrowth, refreshToken)
  const cleaning = usePanel(loadCleaning, refreshToken)
  const jobs = usePanel(loadJobs, refreshToken)
  const trends = usePanel(loadTrends, refreshToken)

  const serverAsOf =
    availability.data?.as_of ?? dynamics.data?.as_of ?? quality.data?.as_of ?? null
  const hasScopeFilter = Boolean(scope.field || scope.level || scope.category)

  function refreshAll() {
    setWindowAnchor(currentWindowAnchor())
    setRefreshToken((token) => token + 1)
  }

  function updateScope(key: keyof PanoramaScopeFilters, value: string) {
    setScope((previous) => ({ ...previous, [key]: value || undefined }))
  }

  const topSkills = overview.data?.top_skills ?? []
  const maxSkillDemand = Math.max(
    1,
    ...topSkills.map((skill) => skill.demand_jobs),
  )
  const qualityDimensions = quality.data?.dimensions ?? []
  const lowestQualityKey = qualityDimensions.reduce<string | null>(
    (lowest, dimension) => {
      if (dimension.denominator <= 0 || typeof dimension.mean !== 'number') {
        return lowest
      }
      if (lowest === null) return dimension.key
      const current = qualityDimensions.find((item) => item.key === lowest)
      return typeof current?.mean === 'number' && current.mean <= dimension.mean
        ? lowest
        : dimension.key
    },
    null,
  )

  const sourceSnapshot =
    dynamics.data?.source_snapshot ?? availability.data?.source_snapshot
  const registeredSources = Math.max(0, sourceSnapshot?.registered_count ?? 0)
  const readySources = Math.min(
    registeredSources,
    Math.max(0, sourceSnapshot?.collection_ready_count ?? 0),
  )
  const enabledSources = Math.min(
    registeredSources,
    Math.max(readySources, sourceSnapshot?.crawl_enabled_count ?? 0),
  )
  const sourceSegments: DonutSegment[] = [
    {
      key: 'ready',
      label: text('已就绪', 'Ready'),
      value: readySources,
      tone: 'ready',
    },
    {
      key: 'waiting',
      label: text('已启用未就绪', 'Enabled, not ready'),
      value: Math.max(0, enabledSources - readySources),
      tone: 'waiting',
    },
    {
      key: 'idle',
      label: text('未启用', 'Disabled'),
      value: Math.max(0, registeredSources - enabledSources),
      tone: 'idle',
    },
  ]
  const sourceReadiness =
    registeredSources > 0 ? readySources / registeredSources : null

  const availabilityRunStatusItems = RUN_STATUS_ORDER.map((status) => ({
    status,
    label: visibleRunStatusLabels[status] ?? text('其他状态', 'Other status'),
    value: availability.data?.runs.by_status[status] ?? 0,
  })).filter((item) => item.value > 0)

  const backlogCounts = dynamics.data?.backlog.status_counts ?? {}
  const cleaningData = cleaning.data
  const availabilityBuckets = useMemo(
    () => groupAvailabilityBuckets(availability.data?.buckets ?? []),
    [availability.data],
  )
  const fieldLabels = useMemo(
    () =>
      new Map(
        (facets.data?.by_field ?? []).map((field) => [field.field, field.name]),
      ),
    [facets.data],
  )
  const fieldGrowth = useMemo(
    () =>
      aggregateFieldGrowth(
        growth.data?.items ?? [],
        fieldLabels,
        text('未分类领域', 'Uncategorized field'),
      )
        .slice(0, FIELD_CHART_COUNT),
    [fieldLabels, growth.data, text],
  )
  const fieldDistribution = useMemo<FieldGrowthSummary[]>(
    () =>
      (overview.data?.by_field ?? [])
        .map((field) => ({
          name: textOrDefault(field.name, text('未分类领域', 'Uncategorized field')),
          current: safeCount(field.job_count),
          baseline: 0,
          roles: 0,
        }))
        .filter((field) => field.current > 0)
        .toSorted((left, right) => right.current - left.current)
        .slice(0, FIELD_CHART_COUNT),
    [overview.data, text],
  )
  const showFieldDistribution =
    growth.status === 'ready' && fieldGrowth.length === 0
  const fieldPanelStatus = showFieldDistribution
    ? overview.status
    : growth.status

  const techTrends = useMemo<EcosystemTrendTopic[]>(
    () =>
      (trends.data?.topics ?? [])
        .filter((topic) =>
          topic.weekly_score > 0 ||
          topic.monthly_score > 0 ||
          topic.quarterly_score > 0)
        // 热点按最新窗口的分数排：本周的信号比累计热度更能代表“现在热”。
        .toSorted(
          (left, right) =>
            right.weekly_score - left.weekly_score ||
            right.monthly_score - left.monthly_score,
        )
        .slice(0, TECH_TREND_COUNT),
    [trends.data],
  )

  function reloadFieldPanel() {
    growth.reload()
    overview.reload()
  }

  return (
    <div className="insight-board">
      <header className="insight-board__masthead">
        <div className="insight-board__identity">
          <h1 className="insight-board__title">{text('工作区概览', 'Workspace overview')}</h1>
          <p className="insight-board__lede">
            {text('查看采集稳定性、数据增长和岗位质量。', 'Monitor collection reliability, data growth, and job quality.')}
          </p>
          <p className="insight-board__stamp">
            {text('数据更新于', 'Data updated')} {serverAsOf ? formatDateTime(serverAsOf, locale) : EM_DASH}
          </p>
        </div>

        <div className="insight-board__controls">
          <label className="insight-board__control">
            <span>{text('领域', 'Field')}</span>
            <ThemedSelect
              value={scope.field ?? ''}
              onChange={(event) => updateScope('field', event.target.value)}
            >
              <option value="">{text('全部领域', 'All fields')}</option>
              {(facets.data?.by_field ?? []).map((entry) => (
                <option key={entry.field} value={entry.field}>
                  {entry.name}
                </option>
              ))}
            </ThemedSelect>
          </label>

          <label className="insight-board__control">
            <span>{text('级别', 'Level')}</span>
            <ThemedSelect
              value={scope.level ?? ''}
              onChange={(event) => updateScope('level', event.target.value)}
            >
              <option value="">{text('全部级别', 'All levels')}</option>
              {(facets.data?.by_level ?? []).map((entry) => (
                <option key={entry.level} value={entry.level}>
                  {levelLabel(entry.level, english)}
                </option>
              ))}
            </ThemedSelect>
          </label>

          <label className="insight-board__control">
            <span>{text('技术方向', 'Technology')}</span>
            <ThemedSelect
              value={scope.category ?? ''}
              onChange={(event) => updateScope('category', event.target.value)}
            >
              <option value="">{text('全部方向', 'All technologies')}</option>
              {(facets.data?.by_category ?? []).map((entry) => (
                <option key={entry.category} value={entry.category}>
                  {entry.name}
                </option>
              ))}
            </ThemedSelect>
          </label>

          <div
            className="insight-board__control"
            role="group"
            aria-label={text('统计窗口', 'Reporting window')}
          >
            <span>{text('时间范围', 'Time range')}</span>
            <div className="insight-board__segmented">
              {WINDOW_CHOICES.map((days) => (
                <button
                  key={days}
                  type="button"
                  aria-pressed={windowDays === days}
                  onClick={() => {
                    setWindowDays(days)
                    setWindowAnchor(currentWindowAnchor())
                  }}
                >
                  {days} {text('天', 'days')}
                </button>
              ))}
            </div>
          </div>

          <div className="insight-board__control-actions">
            {hasScopeFilter && (
              <button
                className="rw-button"
                type="button"
                onClick={() => setScope({})}
              >
                {text('重置', 'Reset')}
              </button>
            )}
            <button className="rw-button" type="button" onClick={refreshAll}>
              <RefreshCw size={14} aria-hidden="true" />
              {text('刷新', 'Refresh')}
            </button>
            {canRunAgent && (
              <button
                className="rw-button"
                type="button"
                onClick={() => onNavigate('agent')}
              >
                {text('开始新任务', 'Start new task')}
                <ArrowUpRight size={14} aria-hidden="true" />
              </button>
            )}
          </div>
        </div>
      </header>

      {facets.status === 'error' && (
        <PanelNotice onRetry={facets.reload}>
          {text('筛选项暂时不可用，当前展示全部范围。', 'Filters are temporarily unavailable. Showing the full scope.')}
        </PanelNotice>
      )}

      <section className="insight-board__summary" aria-label={text('关键概览', 'Key metrics')}>
        <SummaryMetric
          label={text('岗位资产', 'Job assets')}
          value={formatInteger(overview.data?.total_jobs)}
          caption={formatInteger(overview.data?.total_fields, locale) + text(' 个领域', ' fields')}
          status={overview.status}
          onRetry={overview.reload}
        />
        <SummaryMetric
          label={text('技能覆盖', 'Skill coverage')}
          value={formatInteger(overview.data?.total_skills)}
          caption={formatInteger(overview.data?.total_levels, locale) + text(' 个岗位级别', ' job levels')}
          status={overview.status}
          onRetry={overview.reload}
        />
        <SummaryMetric
          label={text('新增岗位', 'New jobs')}
          value={formatInteger(dynamics.data?.runs.new_jobs_created)}
          caption={text('最近', 'Last') + ' ' + windowDays + ' ' + text('天', 'days')}
          status={dynamics.status}
          onRetry={dynamics.reload}
        />
        <SummaryMetric
          label={text('岗位质量', 'Job quality')}
          value={formatScore(quality.data?.overall_score.mean)}
          valueLabel={text('平均', 'Average')}
          status={quality.status}
          onRetry={quality.reload}
        />
      </section>

      <section
        className="insight-board__section"
        aria-labelledby={idPrefix + '-operations'}
      >
        <header className="insight-board__section-head">
          <div>
            <h2 id={idPrefix + '-operations'}>{text('运行概况', 'Operations')}</h2>
            <p>{text('采集链路与数据源的当前状态。', 'Current collection pipeline and data source status.')}</p>
          </div>
        </header>

        <div className="insight-board__grid insight-board__grid--operations">
          <Panel
            className="insight-board__panel--availability"
            title={text('采集服务可用度', 'Collection availability')}
            headingId={idPrefix + '-availability'}
            status={availability.status}
            onRetry={availability.reload}
            meta={<span>{text('最近', 'Last')} {AVAILABILITY_WINDOW_DAYS} {text('天', 'days')}</span>}
          >
            {availability.data && (
              <>
                <div className="insight-board__availability-metrics">
                  <div className="insight-board__availability-metric">
                    <span>{text('运行可用度', 'Run availability')} ({AVAILABILITY_WINDOW_DAYS} {text('天', 'days')})</span>
                    <strong>
                      {hasComputableRatio(
                        availability.data.runs.success_rate.value,
                        availability.data.runs.success_rate.denominator,
                      )
                        ? formatPercent(
                            availability.data.runs.success_rate.value,
                            2,
                          )
                        : EM_DASH}
                    </strong>
                    <small>
                      {availability.data.runs.total > 0
                        ? text('成功运行', 'Successful runs') + ' ' +
                          formatFraction(availability.data.runs.success_rate)
                        : text('当前窗口内暂无采集运行', 'No collection runs in this window')}
                    </small>
                  </div>
                  <div className="insight-board__availability-metric">
                    <span>{text('数据源可用度', 'Data source availability')}</span>
                    <strong>{formatPercent(sourceReadiness, 0)}</strong>
                    <small>
                      {text('就绪', 'Ready')} {formatInteger(readySources, locale)} /{' '}
                      {formatInteger(registeredSources, locale)}
                    </small>
                  </div>
                </div>

                <AvailabilityStrip buckets={availabilityBuckets} />

                <ul className="insight-board__run-counts" aria-label={text('运行状态统计', 'Run status counts')}>
                  {availabilityRunStatusItems.map((item) => (
                    <li key={item.status} className={'is-' + item.status}>
                      <span>{item.label}</span>
                      <strong>{formatInteger(item.value)}</strong>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </Panel>

          <Panel
            className="insight-board__panel--sources"
            title={text('数据源状态', 'Data source status')}
            headingId={idPrefix + '-sources'}
            status={dynamics.status}
            onRetry={dynamics.reload}
            meta={
              dynamics.data && (
                <span>
                  {text('最近采集', 'Latest collection')}{' '}
                  {formatDateTime(
                    dynamics.data.source_snapshot.latest_discovery_at, locale,
                  )}
                </span>
              )
            }
          >
            {dynamics.data && (
              <>
                <DonutChart
                  segments={sourceSegments}
                  centerValue={formatInteger(registeredSources)}
                  centerLabel={text('数据源', 'Data sources')}
                  emptyText={text('尚未登记数据源。', 'No data sources registered.')}
                />
                <div className="insight-board__source-output">
                  <span>{text('本期采集', 'This period')}</span>
                  <dl>
                    <div>
                      <dt>{text('抓取页数', 'Pages fetched')}</dt>
                      <dd>{formatInteger(dynamics.data.runs.pages_fetched)}</dd>
                    </div>
                    <div>
                      <dt>{text('发现条目', 'Items discovered')}</dt>
                      <dd>{formatInteger(dynamics.data.runs.items_discovered)}</dd>
                    </div>
                    <div>
                      <dt>{text('新增岗位', 'New jobs')}</dt>
                      <dd>{formatInteger(dynamics.data.runs.new_jobs_created)}</dd>
                    </div>
                  </dl>
                </div>
              </>
            )}
          </Panel>
        </div>
      </section>

      <section
        className="insight-board__section"
        aria-labelledby={idPrefix + '-flow'}
      >
        <header className="insight-board__section-head">
          <div>
            <h2 id={idPrefix + '-flow'}>{text('数据流动', 'Data flow')}</h2>
            <p>{text('从发现记录到形成岗位的变化与转化。', 'Changes and conversion from discovered items to jobs.')}</p>
          </div>
        </header>

        <div className="insight-board__grid insight-board__grid--flow">
          <Panel
            title={text('采集趋势', 'Collection trend')}
            headingId={idPrefix + '-trend'}
            status={dynamics.status}
            onRetry={dynamics.reload}
            meta={
              dynamics.data && (
                <span>
                  {text('发现', 'Discovered')} {formatInteger(dynamics.data.runs.items_discovered, locale)}
                </span>
              )
            }
          >
            {dynamics.data &&
              (dynamics.data.buckets.length === 0 ? (
                <p className="insight-board__empty">
                  {text('当前窗口内暂无采集数据。', 'No collection data in this window.')}
                </p>
              ) : (
                <>
                  <DiscoveryTrendChart
                    buckets={dynamics.data.buckets}
                    titleId={idPrefix + '-trend-chart'}
                  />
                  <details className="insight-board__table-alt">
                    <summary>{text('查看每日明细', 'View daily details')}</summary>
                    <div className="insight-board__scroller">
                      <table>
                        <caption className="insight-board__visually-hidden">
                          {text('每日采集明细', 'Daily collection details')}
                        </caption>
                        <thead>
                          <tr>
                            <th scope="col">{text('日期', 'Date')}</th>
                            <th scope="col">{text('运行', 'Runs')}</th>
                            <th scope="col">{text('成功', 'Succeeded')}</th>
                            <th scope="col">{text('失败', 'Failed')}</th>
                            <th scope="col">{text('首次发现', 'First discovered')}</th>
                            <th scope="col">{text('新增岗位', 'New jobs')}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {dynamics.data.buckets.map((bucket) => (
                            <tr key={bucket.start}>
                              <th scope="row">{formatDayLabel(bucket.start, locale)}</th>
                              <td>{formatInteger(bucket.run_count)}</td>
                              <td>{formatInteger(bucket.succeeded)}</td>
                              <td>{formatInteger(bucket.failed)}</td>
                              <td>{formatInteger(bucket.first_discovered_count)}</td>
                              <td>{formatInteger(bucket.new_jobs_created)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </details>
                </>
              ))}
          </Panel>

          <Panel
            title={text('转化路径', 'Conversion funnel')}
            headingId={idPrefix + '-funnel'}
            status={dynamics.status}
            onRetry={dynamics.reload}
            meta={
              dynamics.data && (
                <span>
                  {text('新增岗位', 'New jobs')} {formatInteger(dynamics.data.runs.new_jobs_created, locale)}
                </span>
              )
            }
          >
            {dynamics.data &&
              (dynamics.data.runs.items_discovered <= 0 ? (
                <p className="insight-board__empty">
                  {text('当前窗口内暂无可分析的发现记录。', 'No discovery records are available for analysis in this window.')}
                </p>
              ) : (
                <>
                  <ol className="insight-board__funnel">
                    <FunnelRow
                      tone="base"
                      label={text('发现条目', 'Discovered items')}
                      value={dynamics.data.runs.items_discovered}
                      base={dynamics.data.runs.items_discovered}
                    />
                    <FunnelRow
                      tone="known"
                      label={text('去重命中', 'Duplicates')}
                      value={dynamics.data.runs.known_items}
                      base={dynamics.data.runs.items_discovered}
                      parentLabel={text('发现条目', 'discovered items')}
                      parentValue={dynamics.data.runs.items_discovered}
                    />
                    <FunnelRow
                      tone="candidate"
                      label={text('新候选', 'New candidates')}
                      value={dynamics.data.runs.new_candidates}
                      base={dynamics.data.runs.items_discovered}
                      parentLabel={text('发现条目', 'discovered items')}
                      parentValue={dynamics.data.runs.items_discovered}
                    />
                    <FunnelRow
                      tone="job"
                      label={text('新增岗位', 'New jobs')}
                      value={dynamics.data.runs.new_jobs_created}
                      base={dynamics.data.runs.items_discovered}
                      parentLabel={text('新候选', 'new candidates')}
                      parentValue={dynamics.data.runs.new_candidates}
                    />
                    <FunnelRow
                      tone="failed"
                      label={text('处理失败', 'Processing failures')}
                      value={dynamics.data.runs.failed_items}
                      base={dynamics.data.runs.items_discovered}
                      parentLabel={text('发现条目', 'discovered items')}
                      parentValue={dynamics.data.runs.items_discovered}
                    />
                  </ol>

                  <div className="insight-board__backlog">
                    <span>
                      {text('待处理', 'Backlog')} {formatInteger(dynamics.data.backlog.total, locale)}
                    </span>
                    <ul>
                      {BACKLOG_STATUS_ORDER.filter(
                        (status) => (backlogCounts[status] ?? 0) > 0,
                      ).map((status) => (
                        <li key={status}>
                          {visibleRecordStatusLabels[status] ?? text('其他状态', 'Other status')}{' '}
                          <strong>{formatInteger(backlogCounts[status])}</strong>
                        </li>
                      ))}
                      {BACKLOG_STATUS_ORDER.every(
                        (status) => (backlogCounts[status] ?? 0) === 0,
                      ) && <li>{text('当前没有积压记录', 'No backlog')}</li>}
                    </ul>
                  </div>
                </>
              ))}
          </Panel>
        </div>
      </section>

      <section
        className="insight-board__section"
        aria-labelledby={idPrefix + '-quality'}
      >
        <header className="insight-board__section-head">
          <div>
            <h2 id={idPrefix + '-quality'}>{text('数据质量', 'Data quality')}</h2>
            <p>{text('岗位内容与数据处理结果。', 'Job content and data processing outcomes.')}</p>
          </div>
        </header>

        <div className="insight-board__grid insight-board__grid--quality">
          <Panel
            title={text('岗位质量', 'Job quality')}
            headingId={idPrefix + '-job-quality'}
            status={quality.status}
            onRetry={quality.reload}
          >
            {quality.data &&
              (qualityDimensions.length === 0 ? (
                <p className="insight-board__empty">{text('暂无岗位质量数据。', 'No job quality data.')}</p>
              ) : (
                <ul className="insight-board__rank">
                  {qualityDimensions.map((dimension) => {
                    const scored =
                      dimension.denominator > 0 &&
                      typeof dimension.mean === 'number'
                    const isLowest =
                      lowestQualityKey !== null &&
                      dimension.key === lowestQualityKey
                    return (
                      <RankRow
                        key={dimension.key}
                        label={
                          visibleQualityDimensionLabels[dimension.key] ??
                          text('其他维度', 'Other dimension')
                        }
                        value={dimension.mean ?? 0}
                        max={100}
                        emphasis={isLowest ? 'low' : undefined}
                        caption={
                          scored ? formatScore(dimension.mean) : text('暂无数据', 'No data')
                        }
                      />
                    )
                  })}
                </ul>
              ))}
          </Panel>

          <Panel
            title={text('数据处理质量', 'Processing quality')}
            headingId={idPrefix + '-processing-quality'}
            status={cleaning.status}
            onRetry={cleaning.reload}
            meta={
              cleaning.data && (
                <span>
                  {formatInteger(cleaning.data.raw_record_count, locale)} {text('条记录', 'records')}
                </span>
              )
            }
            fallback={
              <ul className="insight-board__radials">
                {visibleCleaningMetrics.map((item) => (
                  <li key={item.key} className="insight-board__radial is-empty">
                    <span>{item.label}</span>
                    <strong>{EM_DASH}</strong>
                  </li>
                ))}
              </ul>
            }
          >
            {cleaningData && (
              <ul className="insight-board__radials">
                {visibleCleaningMetrics.map((item) => (
                  <RadialMetric
                    key={item.key}
                    label={item.label}
                    lowerIsBetter={item.lowerIsBetter}
                    metric={cleaningData[item.key]}
                  />
                ))}
              </ul>
            )}
          </Panel>

          <Panel
            title={text('交叉验证', 'Cross validation')}
            headingId={idPrefix + '-cross-validation'}
            status={cleaning.status}
            onRetry={cleaning.reload}
            meta={
              cleaningData && (
                <span>
                  {cleaningData.source_id
                    ? text('已按单一数据源筛选', 'Filtered to a single source')
                    : text('全部数据源', 'All sources')}
                </span>
              )
            }
            fallback={
              <ul className="insight-board__validation">
                {visibleCrossValidationMetrics.map((item) => (
                  <li key={item.key} className="insight-board__validation-item is-empty">
                    <span>{item.label}</span>
                    <strong>{EM_DASH}</strong>
                  </li>
                ))}
              </ul>
            }
          >
            {cleaningData && (
              <ul className="insight-board__validation">
                {visibleCrossValidationMetrics.map((item) => (
                  <ValidationMetricRow
                    key={item.key}
                    label={item.label}
                    hint={item.hint}
                    metric={cleaningData[item.key]}
                  />
                ))}
              </ul>
            )}
          </Panel>

        </div>
      </section>

      <section
        className="insight-board__section"
        aria-labelledby={idPrefix + '-roles'}
      >
        <header className="insight-board__section-head">
          <div>
            <h2 id={idPrefix + '-roles'}>{text('岗位洞察', 'Job insights')}</h2>
            <p>{text('需求集中的技能、增长领域与代表岗位。', 'In-demand skills, growing fields, and representative jobs.')}</p>
          </div>
        </header>

        <div className="insight-board__grid insight-board__grid--roles">
          <Panel
            title={text('高需求技能', 'In-demand skills')}
            headingId={idPrefix + '-skills'}
            status={overview.status}
            onRetry={overview.reload}
          >
            {topSkills.length === 0 ? (
              <p className="insight-board__empty">
                {text('当前筛选范围内暂无技能需求。', 'No skill demand in the current scope.')}
              </p>
            ) : (
              <ul className="insight-board__rank">
                {topSkills.map((skill, index) => (
                  <RankRow
                    key={skill.skill_id}
                    label={skill.name}
                    value={skill.demand_jobs}
                    max={maxSkillDemand}
                    emphasis={index === 0 ? 'lead' : undefined}
                    caption={formatInteger(skill.demand_jobs, locale) + text(' 个岗位', ' jobs')}
                  />
                ))}
              </ul>
            )}
          </Panel>

          <Panel
            title={showFieldDistribution ? text('领域分布', 'Field distribution') : text('领域增长', 'Field growth')}
            headingId={idPrefix + '-growth'}
            status={fieldPanelStatus}
            onRetry={reloadFieldPanel}
            meta={
              showFieldDistribution && overview.data ? (
                <span>
                  {formatInteger(overview.data.total_fields, locale)} {text('个领域', 'fields')} ·{' '}
                  {formatInteger(overview.data.total_jobs, locale)} {text('个岗位', 'jobs')}
                </span>
              ) : growth.data ? (
                <span>
                  {text('本期', 'Current')} {formatInteger(growth.data.current_total, locale)} · {text('基期', 'baseline')}{' '}
                  {formatInteger(growth.data.baseline_total)}
                </span>
              ) : null
            }
            fallback={
              overview.status === 'ready' && fieldDistribution.length > 0 ? (
                <FieldGrowthChart
                  fields={fieldDistribution}
                  mode="distribution"
                  total={overview.data?.total_jobs ?? 0}
                />
              ) : undefined
            }
          >
            {showFieldDistribution && overview.data ? (
              fieldDistribution.length === 0 ? (
                <p className="insight-board__empty">
                  {text('当前筛选范围内暂无岗位领域数据。', 'No job field data in the current scope.')}
                </p>
              ) : (
                <FieldGrowthChart
                  fields={fieldDistribution}
                  mode="distribution"
                  total={overview.data.total_jobs}
                />
              )
            ) : growth.data && fieldGrowth.length > 0 ? (
              <FieldGrowthChart fields={fieldGrowth} />
            ) : null}
          </Panel>

          <Panel
            title={text('技术热点趋势', 'Tech hotspot trends')}
            headingId={idPrefix + '-tech-trends'}
            status={trends.status}
            onRetry={trends.reload}
            meta={
              trends.data && (
                <span>
                  {text('快照', 'Snapshot')} {formatDateTime(trends.data.finished_at, locale)}
                </span>
              )
            }
          >
            {trends.data ? (
              <TechTrendChart topics={techTrends} />
            ) : (
              <p className="insight-board__empty">
                {text('尚未生成技术热点快照，运行生态趋势扫描后展示。', 'No tech hotspot snapshot yet. Run an ecosystem trend scan to populate this panel.')}
              </p>
            )}
          </Panel>
        </div>

        <Panel
          className="insight-board__panel--jobs"
          title={text('代表岗位', 'Representative jobs')}
          headingId={idPrefix + '-jobs'}
          status={jobs.status}
          onRetry={jobs.reload}
          meta={
            jobs.data && (
              <span>
                {text('展示', 'Showing')} {formatInteger(jobs.data.items.length, locale)} {text('个岗位', 'jobs')}
              </span>
            )
          }
        >
          {jobs.data &&
            (jobs.data.items.length === 0 ? (
              <p className="insight-board__empty">
                {text('当前筛选范围内暂无岗位。', 'No jobs in the current scope.')}
              </p>
            ) : (
              <ul className="insight-board__jobs">
                {jobs.data.items.map((job) => (
                  <li key={job.job_id}>
                    <div>
                      <strong>{job.name}</strong>
                      <span>
                        {job.field_name} · {levelLabel(job.level, english)} ·{' '}
                        {formatInteger(job.skill_count, locale)} {text('个技能', 'skills')}
                      </span>
                    </div>
                    <ul>
                      {job.top_skills.slice(0, 4).map((skill) => (
                        <li key={skill.skill_id}>
                          <span>{skill.name}</span>
                          <small>{skill.required ? text('必备', 'Required') : text('加分', 'Preferred')}</small>
                        </li>
                      ))}
                    </ul>
                  </li>
                ))}
              </ul>
            ))}
          {canRoleReachSection(role, 'jobs') && (
            <button
              className="rw-button"
              type="button"
              onClick={() => onNavigate('jobs')}
            >
              {text('查看岗位库', 'Open job catalog')}
              <ArrowUpRight size={14} aria-hidden="true" />
            </button>
          )}
        </Panel>
      </section>
    </div>
  )
}
