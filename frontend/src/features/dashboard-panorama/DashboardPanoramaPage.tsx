import {
  ArrowUpRight,
  RefreshCw,
} from 'lucide-react'
import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import { ApiRequestError } from '../../api/client.ts'
import {
  canRoleReachSection,
  type WorkspaceSection,
} from '../../components/navigation/navigationConfig.ts'
import type { WorkspaceRole } from '../auth/api.ts'
import { GraphCanvas } from '../graphs/GraphCanvas.tsx'
import {
  getDashboardAttentionItems,
  getDashboardCleaningValidation,
  getDashboardDynamics,
  getDashboardEvaluationSummary,
  getDashboardGraph,
  getDashboardQualitySummary,
  getDashboardRoleGrowth,
  getPanoramaJobs,
  getPanoramaOverview,
  type PanoramaScopeFilters,
  type TimeWindow,
} from './api.ts'
import { adaptDashboardGraph } from './graphAdapter.ts'
import type {
  AttentionKind,
  AttentionSeverity,
  DashboardAttentionItem,
  DashboardCleaningMetric,
  DashboardCleaningValidationData,
  DashboardDynamicsBucket,
  DashboardEvaluationItem,
  DashboardRoleGrowthItem,
  EvaluationStatus,
  EvaluationType,
  MetricRatio,
} from './types.ts'
import './DashboardPanoramaPage.css'

export type DashboardPanoramaPageProps = {
  role: WorkspaceRole
  canRunAgent: boolean
  onNavigate: (section: WorkspaceSection) => void
  onOpenImportTask?: (taskId: string) => void
}

/* ------------------------------------------------------------ 常量与词表 -- */

const EM_DASH = '—'

const WINDOW_CHOICES = [7, 30, 90] as const

const DAY_MS = 24 * 60 * 60 * 1000
const WINDOW_ANCHOR_MS = 60 * 1000

const GRAPH_JOB_LIMIT = 80
const GRAPH_EDGE_LIMIT = 400
const ATTENTION_PAGE_SIZE = 6
const GROWTH_PAGE_SIZE = 6
const JOB_SAMPLE_SIZE = 8
const TOP_SKILL_COUNT = 8

function currentWindowAnchor(): number {
  // Round forward so concurrent viewers share one cache key without excluding
  // records committed during the current minute.
  return Math.ceil(Date.now() / WINDOW_ANCHOR_MS) * WINDOW_ANCHOR_MS
}

const LEVEL_LABELS: Record<string, string> = {
  intern: '实习',
  junior: '初级',
  intermediate: '中级',
  senior: '高级',
  expert: '专家',
}

const QUALITY_DIMENSION_LABELS: Record<string, string> = {
  data_record: '数据记录',
  content_quality: '内容质量',
  extraction_evidence: '抽取证据',
  temporal: '时效性',
  content_independence: '内容独立性',
}

const EVALUATION_ORDER: EvaluationType[] = [
  'jd_parsing',
  'resume_extraction',
  'matching',
]

const EVALUATION_LABELS: Record<EvaluationType, string> = {
  jd_parsing: '岗位解析',
  resume_extraction: '简历抽取',
  matching: '人岗匹配',
}

const EVALUATION_STATUS_LABELS: Record<EvaluationStatus, string> = {
  certified: '已达阈值',
  below_threshold: '未达阈值',
  unavailable: '尚无可复算评测',
}

const ATTENTION_KIND_LABELS: Record<string, string> = {
  source_health: '数据源健康',
  discovery_run_failure: '采集运行失败',
  import_review: '导入待审核',
  candidate_failure: '候选岗位失败',
  extraction_failure: '抽取失败',
  quality_evaluation: '质量评估',
  quality_finding: '质量问题',
}

const SEVERITY_LABELS: Record<AttentionSeverity, string> = {
  info: '提示',
  minor: '轻微',
  major: '重要',
  critical: '严重',
}

const SEVERITY_TONES: Record<AttentionSeverity, StatusTone> = {
  info: 'idle',
  minor: 'minor',
  major: 'major',
  critical: 'bad',
}

const ATTENTION_SECTIONS: Record<AttentionKind, WorkspaceSection> = {
  source_health: 'data-sources',
  discovery_run_failure: 'discovery-records',
  import_review: 'imports',
  candidate_failure: 'discovery-records',
  extraction_failure: 'extraction-runs',
  quality_evaluation: 'jobs',
  quality_finding: 'jobs',
}

const RECORD_STATUS_LABELS: Record<string, string> = {
  pending_review: '待审核',
  discovered: '已发现',
  queued: '排队中',
  fetching: '抓取中',
  retryable_failed: '可重试失败',
  permanent_failed: '永久失败',
  ingested: '已入库',
  known: '已知',
  approved: '已批准',
  dismissed: '已忽略',
}

const BACKLOG_STATUS_ORDER = [
  'pending_review',
  'discovered',
  'queued',
  'fetching',
  'retryable_failed',
  'permanent_failed',
]

/** 候选记录的真实处理顺序；终止态排在最后，堆叠条才读得出流水线方向。 */
const RECORD_PIPELINE_ORDER = [
  'discovered',
  'pending_review',
  'approved',
  'queued',
  'fetching',
  'ingested',
  'known',
  'dismissed',
  'retryable_failed',
  'permanent_failed',
]

const RECORD_STATUS_TONES: Record<string, StackSegment['tone']> = {
  discovered: 'faint',
  pending_review: 'info',
  approved: 'info',
  queued: 'muted',
  fetching: 'active',
  ingested: 'ok',
  known: 'faint',
  dismissed: 'faint',
  retryable_failed: 'danger-soft',
  permanent_failed: 'danger',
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

const RUN_STATUS_TONES: Record<string, StackSegment['tone']> = {
  succeeded: 'ok',
  running: 'active',
  pending: 'muted',
  cancelled: 'faint',
  failed: 'danger',
}

type CleaningMetricKey =
  | 'cleaning_coverage'
  | 'duplicate_record_rate'
  | 'duplicate_segment_rate'
  | 'schema_evidence_valid_rate'
  | 'cross_source_coverage'
  | 'cross_source_field_agreement'
  | 'repeat_extraction_consistency'

const CLEANING_METRICS: {
  key: CleaningMetricKey
  label: string
  lowerIsBetter: boolean
}[] = [
  { key: 'cleaning_coverage', label: '清洗覆盖率', lowerIsBetter: false },
  { key: 'duplicate_record_rate', label: '重复记录率', lowerIsBetter: true },
  { key: 'duplicate_segment_rate', label: '重复片段率', lowerIsBetter: true },
  {
    key: 'schema_evidence_valid_rate',
    label: '最新抽取成功率（含超时与限流失败）',
    lowerIsBetter: false,
  },
  { key: 'cross_source_coverage', label: '跨源覆盖率', lowerIsBetter: false },
  {
    key: 'cross_source_field_agreement',
    label: '跨源字段一致率',
    lowerIsBetter: false,
  },
  {
    key: 'repeat_extraction_consistency',
    label: '重复抽取一致率',
    lowerIsBetter: false,
  },
]

/* ---------------------------------------------------------------- 格式化 -- */

function formatInteger(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return EM_DASH
  return value.toLocaleString('zh-CN')
}

function formatScore(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return EM_DASH
  return value.toFixed(1)
}

/** 只在 value 真的是有限数值时输出百分比；null 一律回落到 `—`，不写 0%。 */
function formatPercent(
  value: number | null | undefined,
  digits = 1,
): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return EM_DASH
  return `${(value * 100).toFixed(digits)}%`
}

function formatFraction(ratio: MetricRatio | null | undefined): string {
  if (!ratio) return EM_DASH
  return `${formatInteger(ratio.numerator)} / ${formatInteger(ratio.denominator)}`
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) return EM_DASH
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return EM_DASH
  return parsed.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function formatDayLabel(value: string): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return EM_DASH
  return parsed.toLocaleDateString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
  })
}

function levelLabel(level: string | null | undefined): string {
  if (!level) return EM_DASH
  return LEVEL_LABELS[level] ?? level
}

function textOrDash(value: string | null | undefined): string {
  const trimmed = value?.trim()
  return trimmed ? trimmed : EM_DASH
}

/** 分母为 0 时服务端给不出比率，界面必须说「不可用」而不是 0%。 */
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

function describeApiError(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return error.code
      ? `${error.message}（${error.code}）`
      : error.message
  }
  if (error instanceof Error) return error.message
  return '面板加载失败'
}

/* ------------------------------------------------------------ 面板状态 ---- */

type PanelStatus = 'loading' | 'ready' | 'error'

type PanelResource<T> = {
  status: PanelStatus
  data: T | null
  error: string | null
  reload: () => void
}

type PanelSnapshot<T> = {
  /** 产出这份结果的那一轮请求的输入，用来判断结果是否还对得上当前参数。 */
  load: (signal: AbortSignal) => Promise<T>
  resetKey: number
  retryKey: number
  data: T | null
  error: string | null
}

/**
 * 每个面板一份独立的请求状态：一个接口失败不影响其他面板，筛选变化或卸载时
 * 通过 AbortController 取消上一轮请求。`load` 由调用方用 `useCallback` 固定，
 * `resetKey` 用来响应页面级刷新。
 *
 * 加载态是推导出来的而不是在 effect 里写回去的——只要已有结果对应的输入和当前
 * 输入不一致，这个面板就还在加载，因此筛选一变旧数据立即失效，也不会多出一轮
 * 级联渲染。
 */
function usePanel<T>(
  load: (signal: AbortSignal) => Promise<T>,
  resetKey: number,
): PanelResource<T> {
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
        // 主动取消不是失败，不能把它渲染成错误态。
        if (cancelled || controller.signal.aborted) return
        setSnapshot({
          load,
          resetKey,
          retryKey,
          data: null,
          error: describeApiError(error),
        })
      },
    )

    return () => {
      cancelled = true
      controller.abort()
    }
  }, [load, resetKey, retryKey])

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

/* -------------------------------------------------------------- 原语 ------ */

/**
 * `major` / `minor` 是待关注事项的严重度档位。这套主题里 `--state-warning` 被
 * 刻意做成中性灰，所以中间档改走 `--graph-axis-*` 这组真正的分类色；文字保持
 * 深墨色，颜色只落在圆点和描边上——琥珀做 11px 粗体只有 3.8:1，扛不住正文对比度。
 */
type StatusTone = 'ok' | 'warn' | 'bad' | 'idle' | 'major' | 'minor'

function StatusPill({
  tone,
  children,
}: {
  tone: StatusTone
  children: ReactNode
}) {
  return (
    <span className={`insight-board__status insight-board__status--${tone}`}>
      {children}
    </span>
  )
}

/**
 * 面板级提示。
 *
 * `failure` 用中性灰而不是错误红：看板里的「读取失败」全都是某个端点没应答，
 * 读者当场处理不了，喊到最大声没有价值，还会稀释真正该用红色的东西——真实的
 * 严重待关注事项、失败的采集运行、未达阈值的评测。红色留给「数据在说有问题」，
 * 不给「网络打了个嗝」。降色不等于掩盖：前缀写明「读取失败」，重试按钮照旧。
 */
function PanelNotice({
  tone = 'idle',
  lead,
  children,
  onRetry,
}: {
  tone?: 'idle' | 'failure'
  lead?: string
  children: ReactNode
  onRetry?: () => void
}) {
  return (
    <p
      className={`insight-board__notice insight-board__notice--${tone}`}
      role="status"
    >
      {lead && <strong>{lead}</strong>}
      <span>{children}</span>
      {onRetry && (
        <button className="rw-button" type="button" onClick={onRetry}>
          重试
        </button>
      )}
    </p>
  )
}

type PanelProps = {
  title: string
  headingId: string
  /** 数据来源与口径，图表和指标都必须标出来。 */
  source: string
  meta?: ReactNode
  status: PanelStatus
  error: string | null
  onRetry: () => void
  /**
   * 接口失败时仍然渲染的骨架。用于「这块由哪几项组成」本身就是结构信息的面板：
   * 读不到数值不等于该忘掉有哪三类评测、哪七项清洗指标。骨架只列名称并标注
   * 读取失败，不会替服务端编造任何取值。
   */
  fallback?: ReactNode
  children: ReactNode
}

function Panel({
  title,
  headingId,
  source,
  meta,
  status,
  error,
  onRetry,
  fallback,
  children,
}: PanelProps) {
  return (
    <section className="insight-board__panel" aria-labelledby={headingId}>
      <header className="insight-board__panel-head">
        <h2 id={headingId}>{title}</h2>
        {meta && <div className="insight-board__panel-meta">{meta}</div>}
      </header>
      {status === 'loading' && (
        <p className="insight-board__notice" role="status">
          正在加载…
        </p>
      )}
      {status === 'error' && (
        <>
          <PanelNotice tone="failure" lead="读取失败" onRetry={onRetry}>
            {error ?? '面板加载失败'}
          </PanelNotice>
          {fallback}
        </>
      )}
      {status === 'ready' && children}
      <p className="insight-board__source">数据来源：{source}</p>
    </section>
  )
}

/**
 * 排行条默认中性，只给一根上色。
 *
 * 八根同色是一堵墙——重复八次的颜色不再携带信息，长度本身已经表达了排序。所以
 * 底色留中性，彩色只标出真正要被挑出来的那一根：`lead` 是排第一的，`low` 是一组
 * 里最低的。两者都是可从数据直接读出的事实，不是前端自己定的阈值判断。
 */
function BarRow({
  label,
  caption,
  value,
  max,
  emphasis,
}: {
  label: string
  caption: string
  value: number
  max: number
  emphasis?: 'lead' | 'low'
}) {
  const ratio = max > 0 ? Math.min(1, Math.max(0, value / max)) : 0

  return (
    <li className="insight-board__bar-row">
      <span className="insight-board__bar-label">{label}</span>
      <span
        className={`insight-board__bar${
          emphasis ? ` insight-board__bar--${emphasis}` : ''
        }`}
        aria-hidden="true"
      >
        <span style={{ inlineSize: `${(ratio * 100).toFixed(2)}%` }} />
      </span>
      <span className="insight-board__bar-value">{caption}</span>
    </li>
  )
}

/* ------------------------------------------------------------ 漏斗与堆条 -- */

/**
 * 漏斗的每一级都按同一个基数（发现条目）取宽度，这样「17,174 个新候选只落地
 * 87 个岗位」这类塌缩是看得见的；转化率则按各自的上一级算，写在右侧。
 */
function FunnelRow({
  label,
  value,
  base,
  parentLabel,
  parentValue,
  tone,
  nested = false,
}: {
  label: string
  value: number
  base: number
  parentLabel?: string
  parentValue?: number
  /** 与按日柱状图共用一套语义色：进入下一环节的用强调色，落地成岗位的用图谱岗位色。 */
  tone: 'base' | 'dropped' | 'candidate' | 'job' | 'failed'
  nested?: boolean
}) {
  const width = base > 0 ? Math.min(1, Math.max(0, value / base)) : 0
  const share =
    parentValue !== undefined && parentValue > 0
      ? `占${parentLabel} ${formatPercent(value / parentValue, 1)}`
      : null

  return (
    <li
      className={`insight-board__funnel-row insight-board__funnel-row--${tone}${
        nested ? ' is-nested' : ''
      }`}
    >
      <span className="insight-board__funnel-label">{label}</span>
      <span className="insight-board__funnel-count">{formatInteger(value)}</span>
      <span className="insight-board__funnel-track" aria-hidden="true">
        <span style={{ inlineSize: `${(width * 100).toFixed(3)}%` }} />
      </span>
      <span className="insight-board__funnel-share">{share ?? EM_DASH}</span>
    </li>
  )
}

type StackSegment = {
  key: string
  label: string
  value: number
  /**
   * 语义色，取自 tokens.css 已有的状态色族与图谱类别色，不新造令牌。
   * 图例始终写出真实计数与占比，颜色只是加速扫视，不是唯一信息通道。
   */
  tone: 'ok' | 'info' | 'active' | 'muted' | 'faint' | 'danger' | 'danger-soft'
}

/**
 * 单条水平堆叠条 + 明细图例。图例始终写出真实计数和占比，条本身只是辅助，
 * 因此不依赖颜色也能读。
 */
function StackedBar({
  segments,
  caption,
}: {
  segments: StackSegment[]
  caption: string
}) {
  const total = segments.reduce((sum, segment) => sum + segment.value, 0)
  const visible = segments.filter((segment) => segment.value > 0)

  if (total <= 0) {
    return <p className="insight-board__empty">{caption}</p>
  }

  return (
    <div className="insight-board__stack">
      <div className="insight-board__stack-bar" aria-hidden="true">
        {visible.map((segment) => (
          <span
            key={segment.key}
            className={`insight-board__stack-seg insight-board__stack-seg--${segment.tone}`}
            style={{ inlineSize: `${((segment.value / total) * 100).toFixed(3)}%` }}
          />
        ))}
      </div>
      <ul className="insight-board__stack-legend">
        {visible.map((segment) => (
          <li key={segment.key}>
            <span
              className={`insight-board__swatch insight-board__swatch--${segment.tone}`}
              aria-hidden="true"
            />
            <span className="insight-board__stack-name">{segment.label}</span>
            <strong>{formatInteger(segment.value)}</strong>
            <small>{formatPercent(segment.value / total, 1)}</small>
          </li>
        ))}
      </ul>
    </div>
  )
}

/* ---------------------------------------------------------- 采集柱状图 ---- */

const CHART_WIDTH = 720
const CHART_HEIGHT = 168
const CHART_PAD_X = 4
const CHART_PAD_TOP = 12
const CHART_PAD_BOTTOM = 8
const JOB_STRIP_HEIGHT = 44

/**
 * 按日柱状图。真实数据里采集高度集中在少数几天，折线会退化成一串零点加两个
 * 尖峰，所以这里用离散柱：每根柱按 items_discovered 堆成「首次发现 + 已知去重」
 * 两段，未走完的时间桶画成描边不填充。
 *
 * 新建岗位与发现条目差三个数量级，共用刻度会看不见，因此单独一条带自己的
 * 刻度，并在标题里写明这是独立刻度。
 */
function DiscoveryBarChart({
  buckets,
  titleId,
}: {
  buckets: DashboardDynamicsBucket[]
  titleId: string
}) {
  const count = buckets.length
  const peak = Math.max(0, ...buckets.map((bucket) => bucket.items_discovered))
  const jobPeak = Math.max(0, ...buckets.map((bucket) => bucket.new_jobs_created))
  const baseY = CHART_HEIGHT - CHART_PAD_BOTTOM
  const span = CHART_WIDTH - CHART_PAD_X * 2
  const slot = count > 0 ? span / count : span
  const barWidth = Math.max(1, slot * 0.68)

  const toX = (index: number) =>
    CHART_PAD_X + index * slot + (slot - barWidth) / 2
  const toHeight = (value: number) =>
    peak <= 0 ? 0 : (value / peak) * (baseY - CHART_PAD_TOP)

  return (
    <>
      <svg
        className="insight-board__chart"
        viewBox={`0 0 ${CHART_WIDTH} ${CHART_HEIGHT}`}
        preserveAspectRatio="none"
        role="img"
        aria-labelledby={titleId}
      >
        <title id={titleId}>
          {`按日发现条目堆叠柱状图，共 ${count} 个时间桶，单日峰值 ${peak} 条，每根柱按首次发现与已知去重分段`}
        </title>
        <line
          className="insight-board__chart-axis"
          x1={CHART_PAD_X}
          y1={baseY}
          x2={CHART_WIDTH - CHART_PAD_X}
          y2={baseY}
          vectorEffect="non-scaling-stroke"
        />
        {buckets.map((bucket, index) => {
          const first = Math.max(0, bucket.first_discovered_count)
          const known = Math.max(0, bucket.items_discovered - first)
          const firstHeight = toHeight(first)
          const knownHeight = toHeight(known)
          const x = toX(index)

          if (bucket.items_discovered <= 0) return null

          if (!bucket.complete) {
            return (
              <rect
                key={bucket.start}
                className="insight-board__bar-incomplete"
                x={x}
                y={baseY - firstHeight - knownHeight}
                width={barWidth}
                height={Math.max(1, firstHeight + knownHeight)}
                vectorEffect="non-scaling-stroke"
              />
            )
          }

          return (
            <g key={bucket.start}>
              <rect
                className="insight-board__bar-known"
                x={x}
                y={baseY - firstHeight - knownHeight}
                width={barWidth}
                height={Math.max(0, knownHeight)}
              />
              <rect
                className="insight-board__bar-first"
                x={x}
                y={baseY - firstHeight}
                width={barWidth}
                height={Math.max(0, firstHeight)}
              />
            </g>
          )
        })}
      </svg>

      <svg
        className="insight-board__chart insight-board__chart--strip"
        viewBox={`0 0 ${CHART_WIDTH} ${JOB_STRIP_HEIGHT}`}
        preserveAspectRatio="none"
        role="img"
        aria-label={`按日新建岗位柱状图，独立刻度，单日峰值 ${jobPeak} 个`}
      >
        <line
          className="insight-board__chart-axis"
          x1={CHART_PAD_X}
          y1={JOB_STRIP_HEIGHT - 1}
          x2={CHART_WIDTH - CHART_PAD_X}
          y2={JOB_STRIP_HEIGHT - 1}
          vectorEffect="non-scaling-stroke"
        />
        {buckets.map((bucket, index) => {
          if (bucket.new_jobs_created <= 0 || jobPeak <= 0) return null
          const height = (bucket.new_jobs_created / jobPeak) * (JOB_STRIP_HEIGHT - 6)
          return (
            <rect
              key={bucket.start}
              // 末桶未走完时这一天的新建岗位同样是不完整的，沿用描边表达。
              className={
                bucket.complete
                  ? 'insight-board__bar-job'
                  : 'insight-board__bar-incomplete'
              }
              x={toX(index)}
              y={JOB_STRIP_HEIGHT - 1 - height}
              width={barWidth}
              height={Math.max(1, height)}
              vectorEffect={bucket.complete ? undefined : 'non-scaling-stroke'}
            />
          )
        })}
      </svg>
      <p className="insight-board__axis">
        <span>新建岗位（独立刻度，单日峰值 {formatInteger(jobPeak)}）</span>
      </p>
    </>
  )
}

/* -------------------------------------------------------------- KPI ------- */

function KpiTile({
  label,
  value,
  caption,
  status,
  onRetry,
  kind,
}: {
  label: string
  value: string
  caption: string
  status: PanelStatus
  onRetry: () => void
  /** 与图谱画布同一套节点类别色，让 KPI 和图里的点对得上。 */
  kind: 'job' | 'skill' | 'field' | 'edge' | 'score'
}) {
  return (
    <div className="insight-board__kpi">
      <span className="insight-board__kpi-label">
        <span
          className={`insight-board__kpi-dot insight-board__kpi-dot--${kind}`}
          aria-hidden="true"
        />
        {label}
      </span>
      <strong className="insight-board__kpi-value">
        {status === 'ready' ? value : EM_DASH}
      </strong>
      {status === 'ready' && (
        <span className="insight-board__kpi-caption">{caption}</span>
      )}
      {status === 'loading' && (
        <span className="insight-board__kpi-caption">正在加载…</span>
      )}
      {status === 'error' && (
        <button
          className="insight-board__kpi-retry"
          type="button"
          onClick={onRetry}
        >
          数据暂不可用，重试
        </button>
      )}
    </div>
  )
}

/* ---------------------------------------------------------- 评测卡片 ------ */

function evaluationTone(status: EvaluationStatus): StatusTone {
  if (status === 'certified') return 'ok'
  if (status === 'below_threshold') return 'bad'
  return 'idle'
}

function EvaluationCard({ item }: { item: DashboardEvaluationItem }) {
  const showsValue =
    item.status !== 'unavailable' &&
    hasComputableRatio(item.value, item.denominator)

  return (
    <li className="insight-board__evaluation">
      <div className="insight-board__evaluation-head">
        <strong>{EVALUATION_LABELS[item.evaluation_type]}</strong>
        <StatusPill tone={evaluationTone(item.status)}>
          {EVALUATION_STATUS_LABELS[item.status]}
        </StatusPill>
      </div>
      <p className="insight-board__evaluation-value">
        {showsValue ? (
          <>
            <span>{formatPercent(item.value)}</span>
            <small>{item.primary_metric}</small>
          </>
        ) : (
          <small>尚无可复算评测</small>
        )}
      </p>
      <dl className="insight-board__facts">
        <div>
          <dt>分子 / 分母</dt>
          <dd>
            {item.denominator > 0
              ? `${formatInteger(item.numerator)} / ${formatInteger(item.denominator)}`
              : EM_DASH}
          </dd>
        </div>
        <div>
          <dt>样本量</dt>
          <dd>{formatInteger(item.sample_count)}</dd>
        </div>
        <div>
          <dt>模型版本</dt>
          <dd>{textOrDash(item.model_version)}</dd>
        </div>
        <div>
          <dt>数据集</dt>
          <dd className="insight-board__mono">{textOrDash(item.dataset_id)}</dd>
        </div>
        <div>
          <dt>运行编号</dt>
          <dd className="insight-board__mono">{textOrDash(item.run_id)}</dd>
        </div>
        <div>
          <dt>评测时间</dt>
          <dd>{formatDateTime(item.evaluated_at)}</dd>
        </div>
      </dl>
    </li>
  )
}

/* ------------------------------------------------------ 清洗验证指标 ------ */

function CleaningRow({
  label,
  lowerIsBetter,
  metric,
}: {
  label: string
  lowerIsBetter: boolean
  metric: DashboardCleaningMetric
}) {
  const available =
    metric.status !== 'unavailable' &&
    hasComputableRatio(metric.value, metric.denominator)

  return (
    <tr>
      <th scope="row">
        {label}
        <small>{lowerIsBetter ? '越低越好' : '越高越好'}</small>
      </th>
      <td>
        {available ? (
          formatPercent(metric.value, 2)
        ) : (
          <StatusPill tone="idle">不可用</StatusPill>
        )}
      </td>
      <td className="insight-board__numeric">
        {metric.denominator > 0
          ? `${formatInteger(metric.numerator)} / ${formatInteger(metric.denominator)}`
          : EM_DASH}
      </td>
      <td className="insight-board__mono">{metric.definition_version}</td>
    </tr>
  )
}

/* ---------------------------------------------------------- 岗位增长 ------ */

function growthTrendLabel(item: DashboardRoleGrowthItem): string {
  if (item.trend === 'new') return '新出现'
  if (item.trend === 'growing') return '上升'
  if (item.trend === 'stable') return '稳定'
  if (item.trend === 'declining') return '下降'
  return EM_DASH
}

/**
 * 基期为零的新岗位没有可计算的增长率，服务端会返回 `growth_rate: null` +
 * `trend: 'new'`。这种情况显示「新出现」，不能算成无穷大或 0%。
 */
function growthRateLabel(item: DashboardRoleGrowthItem): string {
  if (
    item.trend === 'new' &&
    (item.growth_rate === null || item.growth_rate === undefined)
  ) {
    return '新出现'
  }
  if (
    typeof item.growth_rate !== 'number' ||
    !Number.isFinite(item.growth_rate)
  ) {
    return EM_DASH
  }
  const percent = item.growth_rate * 100
  return `${percent > 0 ? '+' : ''}${percent.toFixed(1)}%`
}

function shareDeltaLabel(item: DashboardRoleGrowthItem): string {
  if (
    typeof item.share_delta !== 'number' ||
    !Number.isFinite(item.share_delta)
  ) {
    return EM_DASH
  }
  const points = item.share_delta * 100
  return `${points > 0 ? '+' : ''}${points.toFixed(2)} pp`
}

/* ============================================================== 页面 ====== */

export function DashboardPanoramaPage({
  role,
  canRunAgent,
  onNavigate,
  onOpenImportTask,
}: DashboardPanoramaPageProps) {
  const idPrefix = useId()
  const [scope, setScope] = useState<PanoramaScopeFilters>({})
  const [windowDays, setWindowDays] = useState<number>(30)
  const [windowAnchor, setWindowAnchor] = useState<number>(currentWindowAnchor)
  const [refreshToken, setRefreshToken] = useState(0)

  // 半开区间 [from, to)，两端都是带时区的 ISO 8601。
  const timeWindow = useMemo<TimeWindow>(() => {
    const to = new Date(windowAnchor)
    const from = new Date(windowAnchor - windowDays * DAY_MS)
    return { from: from.toISOString(), to: to.toISOString() }
  }, [windowAnchor, windowDays])

  const loadFacets = useCallback(
    (signal: AbortSignal) => getPanoramaOverview({ topN: 1, signal }),
    [],
  )
  const loadOverview = useCallback(
    (signal: AbortSignal) =>
      getPanoramaOverview({ ...scope, topN: TOP_SKILL_COUNT, signal }),
    [scope],
  )
  const loadGraph = useCallback(
    (signal: AbortSignal) =>
      getDashboardGraph({
        ...scope,
        jobLimit: GRAPH_JOB_LIMIT,
        edgeLimit: GRAPH_EDGE_LIMIT,
        signal,
      }),
    [scope],
  )
  const loadDynamics = useCallback(
    (signal: AbortSignal) =>
      getDashboardDynamics({ window: timeWindow, signal }),
    [timeWindow],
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
  const loadAttention = useCallback(
    (signal: AbortSignal) =>
      getDashboardAttentionItems({
        field: scope.field,
        level: scope.level,
        minSeverity: 'minor',
        page: 1,
        pageSize: ATTENTION_PAGE_SIZE,
        signal,
      }),
    [scope.field, scope.level],
  )
  const loadEvaluation = useCallback(
    (signal: AbortSignal) => getDashboardEvaluationSummary({ signal }),
    [],
  )
  const loadGrowth = useCallback(
    (signal: AbortSignal) =>
      getDashboardRoleGrowth({
        window: timeWindow,
        field: scope.field,
        level: scope.level,
        page: 1,
        pageSize: GROWTH_PAGE_SIZE,
        signal,
      }),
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

  const facets = usePanel(loadFacets, refreshToken)
  const overview = usePanel(loadOverview, refreshToken)
  const graph = usePanel(loadGraph, refreshToken)
  const dynamics = usePanel(loadDynamics, refreshToken)
  const quality = usePanel(loadQuality, refreshToken)
  const attention = usePanel(loadAttention, refreshToken)
  const evaluation = usePanel(loadEvaluation, refreshToken)
  const growth = usePanel(loadGrowth, refreshToken)
  const cleaning = usePanel(loadCleaning, refreshToken)
  const jobs = usePanel(loadJobs, refreshToken)

  const graphSnapshot = useMemo(
    () => (graph.data ? adaptDashboardGraph(graph.data) : null),
    [graph.data],
  )

  const serverAsOf =
    dynamics.data?.as_of ?? graph.data?.as_of ?? quality.data?.as_of ?? null

  const hasScopeFilter = Boolean(scope.field || scope.level || scope.category)

  function refreshAll() {
    setWindowAnchor(currentWindowAnchor())
    setRefreshToken((token) => token + 1)
  }

  function updateScope(key: keyof PanoramaScopeFilters, value: string) {
    setScope((previous) => ({ ...previous, [key]: value || undefined }))
  }

  const evaluationItems = evaluation.data
    ? EVALUATION_ORDER.map((type) =>
        evaluation.data?.items.find((item) => item.evaluation_type === type),
      ).filter((item): item is DashboardEvaluationItem => Boolean(item))
    : []

  const topSkills = overview.data?.top_skills ?? []
  const maxSkillDemand = Math.max(
    1,
    ...topSkills.map((skill) => skill.demand_jobs),
  )
  const qualityDimensions = quality.data?.dimensions ?? []

  /*
   * 五个维度里得分最低的那个。这是从返回值直接读出的事实，不涉及达标阈值——
   * 服务端没给阈值，前端不能自己判定「不及格」，但「这五项里它最低」可以说。
   */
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
  const backlogCounts = dynamics.data?.backlog.status_counts ?? {}

  const runStatusSegments: StackSegment[] = RUN_STATUS_ORDER.map((status) => ({
    key: status,
    label: RUN_STATUS_LABELS[status] ?? status,
    value: dynamics.data?.runs.by_status[status] ?? 0,
    tone: RUN_STATUS_TONES[status] ?? 'soft',
  }))

  const recordPipelineSegments: StackSegment[] = RECORD_PIPELINE_ORDER.map(
    (status) => ({
      key: status,
      label: RECORD_STATUS_LABELS[status] ?? status,
      value: dynamics.data?.records.status_counts[status] ?? 0,
      tone: RECORD_STATUS_TONES[status] ?? 'soft',
    }),
  )

  /*
   * 覆盖分段按登记总数拆成三段。服务端理论上满足
   * registered >= crawl_enabled >= collection_ready，但这里仍然夹到 0，
   * 免得口径漂移时画出负宽度的条。
   */
  const sourceSnapshot = dynamics.data?.source_snapshot
  const sourceCoverageSegments: StackSegment[] = sourceSnapshot
    ? [
        {
          key: 'ready',
          label: '可采集',
          value: Math.max(0, sourceSnapshot.collection_ready_count),
          tone: 'info',
        },
        {
          key: 'enabled-not-ready',
          label: '已启用未就绪',
          value: Math.max(
            0,
            sourceSnapshot.crawl_enabled_count -
              sourceSnapshot.collection_ready_count,
          ),
          tone: 'muted',
        },
        {
          key: 'not-enabled',
          label: '未启用爬取',
          value: Math.max(
            0,
            sourceSnapshot.registered_count - sourceSnapshot.crawl_enabled_count,
          ),
          tone: 'faint',
        },
      ]
    : []

  function attentionAction(item: DashboardAttentionItem): ReactNode {
    if (
      item.kind === 'import_review' &&
      item.resource_type === 'import_task' &&
      onOpenImportTask
    ) {
      return (
        <button
          className="rw-button"
          type="button"
          onClick={() => onOpenImportTask(item.resource_id)}
        >
          打开导入批次
          <ArrowUpRight size={14} aria-hidden="true" />
        </button>
      )
    }

    const section = ATTENTION_SECTIONS[item.kind]
    if (!section || !canRoleReachSection(role, section)) return null

    return (
      <button
        className="rw-button"
        type="button"
        onClick={() => onNavigate(section)}
      >
        前往处理
        <ArrowUpRight size={14} aria-hidden="true" />
      </button>
    )
  }

  return (
    <div className="insight-board">
      <header className="insight-board__masthead">
        <div className="insight-board__identity">
          <h1 className="insight-board__title">岗位能力图谱与运营洞察</h1>
          <p className="insight-board__lede">
            当前工作区的岗位—领域—技能结构、采集运营状态与可复算评测结论。
          </p>
          <p className="insight-board__stamp">
            <span>
              服务端时间 {serverAsOf ? formatDateTime(serverAsOf) : EM_DASH}
            </span>
            <span>
              统计窗口 {formatDayLabel(timeWindow.from)} –{' '}
              {formatDayLabel(timeWindow.to)}（最近 {windowDays} 天，半开区间）
            </span>
            <span>时区 Asia/Shanghai</span>
          </p>
        </div>

        <div className="insight-board__controls">
          <label className="insight-board__control">
            <span>领域</span>
            <select
              value={scope.field ?? ''}
              onChange={(event) => updateScope('field', event.target.value)}
            >
              <option value="">全部领域</option>
              {(facets.data?.by_field ?? []).map((entry) => (
                <option key={entry.field} value={entry.field}>
                  {entry.name}
                </option>
              ))}
            </select>
          </label>

          <label className="insight-board__control">
            <span>级别</span>
            <select
              value={scope.level ?? ''}
              onChange={(event) => updateScope('level', event.target.value)}
            >
              <option value="">全部级别</option>
              {(facets.data?.by_level ?? []).map((entry) => (
                <option key={entry.level} value={entry.level}>
                  {levelLabel(entry.level)}
                </option>
              ))}
            </select>
          </label>

          <label className="insight-board__control">
            <span>技术栈</span>
            <select
              value={scope.category ?? ''}
              onChange={(event) => updateScope('category', event.target.value)}
            >
              <option value="">全部技术栈</option>
              {(facets.data?.by_category ?? []).map((entry) => (
                <option key={entry.category} value={entry.category}>
                  {entry.name}
                </option>
              ))}
            </select>
          </label>

          <div
            className="insight-board__control"
            role="group"
            aria-label="统计窗口"
          >
            <span aria-hidden="true">窗口</span>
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
                  {days} 天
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
                重置筛选
              </button>
            )}
            {/* 只读看板没有高强调主操作，刷新与其他入口一样保持中性。 */}
            <button
              className="rw-button"
              type="button"
              onClick={refreshAll}
            >
              <RefreshCw size={14} aria-hidden="true" />
              刷新
            </button>
            {canRunAgent && canRoleReachSection(role, 'agent') && (
              <button
                className="rw-button"
                type="button"
                onClick={() => onNavigate('agent')}
              >
                在任务工作台继续
                <ArrowUpRight size={14} aria-hidden="true" />
              </button>
            )}
          </div>
        </div>
      </header>

      {facets.status === 'error' && (
        <PanelNotice tone="failure" lead="读取失败" onRetry={facets.reload}>
          筛选项读取失败：{facets.error}。可以先按全部范围查看。
        </PanelNotice>
      )}

      <section
        className="insight-board__kpis"
        aria-label="关键指标"
      >
        <KpiTile
          kind="job"
          label="岗位总数"
          value={formatInteger(overview.data?.total_jobs)}
          caption={`覆盖 ${formatInteger(overview.data?.total_fields)} 个领域`}
          status={overview.status}
          onRetry={overview.reload}
        />
        <KpiTile
          kind="skill"
          label="技能点"
          value={formatInteger(overview.data?.total_skills)}
          caption={`${formatInteger(overview.data?.total_levels)} 个岗位级别`}
          status={overview.status}
          onRetry={overview.reload}
        />
        <KpiTile
          kind="field"
          label="领域数"
          value={formatInteger(overview.data?.total_fields)}
          caption={hasScopeFilter ? '已按当前筛选统计' : '全部已发布岗位'}
          status={overview.status}
          onRetry={overview.reload}
        />
        <KpiTile
          kind="job"
          label="窗口内新建岗位"
          value={formatInteger(dynamics.data?.runs.new_jobs_created)}
          caption={`首次发现 ${formatInteger(
            dynamics.data?.records.first_discovered_count,
          )} 条记录`}
          status={dynamics.status}
          onRetry={dynamics.reload}
        />
        <KpiTile
          kind="edge"
          label="图谱关系总数"
          value={formatInteger(graph.data?.stats.total_edge_count)}
          caption={`本次展示 ${formatInteger(
            graph.data?.stats.returned_edge_count,
          )} 条`}
          status={graph.status}
          onRetry={graph.reload}
        />
        <KpiTile
          kind="score"
          label="岗位质量评分"
          value={formatScore(quality.data?.overall_score.mean)}
          caption={`已评分 ${formatInteger(
            quality.data?.overall_score.denominator,
          )} / ${formatInteger(
            quality.data?.population.current_job_versions,
          )} 个岗位版本`}
          status={quality.status}
          onRetry={quality.reload}
        />
      </section>

      <div className="insight-board__stage">
        <Panel
          title="岗位—领域—技能图谱"
          headingId={`${idPrefix}-graph`}
          source="GET /graphs/dashboard"
          status={graph.status}
          error={graph.error}
          onRetry={graph.reload}
          meta={
            graph.data && (
              <span className="insight-board__panel-stats">
                岗位 {formatInteger(graph.data.stats.returned_job_count)} /{' '}
                {formatInteger(graph.data.stats.total_job_count)} · 技能{' '}
                {formatInteger(graph.data.stats.returned_skill_count)} /{' '}
                {formatInteger(graph.data.stats.total_skill_count)} · 关系{' '}
                {formatInteger(graph.data.stats.returned_edge_count)} /{' '}
                {formatInteger(graph.data.stats.total_edge_count)}
              </span>
            )
          }
        >
          {graph.data && graphSnapshot && (
            <>
              {graph.data.truncated ? (
                <PanelNotice>
                  图谱已按 job_limit={graph.data.job_limit}、edge_limit=
                  {graph.data.edge_limit} 截断，当前展示{' '}
                  {formatInteger(graph.data.stats.returned_job_count)} 个岗位与{' '}
                  {formatInteger(graph.data.stats.returned_edge_count)}{' '}
                  条关系，不代表全量图谱。
                </PanelNotice>
              ) : (
                <PanelNotice>
                  当前筛选范围内的关系已全部返回，未发生截断。
                </PanelNotice>
              )}
              {graphSnapshot.nodes.length === 0 ? (
                <p className="insight-board__empty">
                  当前筛选范围内没有可展示的图谱节点。放宽领域、级别或技术栈筛选后再试。
                </p>
              ) : (
                <div className="insight-board__graph">
                  <GraphCanvas
                    snapshot={graphSnapshot}
                    colorMode="technology"
                    progressiveDisclosure
                    allowDisclosureModeSwitch
                    allowColorModeSwitch
                  />
                </div>
              )}
            </>
          )}
        </Panel>

        <Panel
          title="三类真实评测"
          headingId={`${idPrefix}-evaluation`}
          source="GET /dashboard/evaluation-summary"
          status={evaluation.status}
          error={evaluation.error}
          onRetry={evaluation.reload}
          fallback={
            <ul className="insight-board__evaluations">
              {EVALUATION_ORDER.map((type) => (
                <li key={type} className="insight-board__evaluation">
                  <div className="insight-board__evaluation-head">
                    <strong>{EVALUATION_LABELS[type]}</strong>
                    <StatusPill tone="idle">接口暂不可读</StatusPill>
                  </div>
                </li>
              ))}
            </ul>
          }
          meta={
            evaluation.data && (
              <span className="insight-board__panel-stats">
                服务端时间 {formatDateTime(evaluation.data.as_of)}
              </span>
            )
          }
        >
          {evaluationItems.length === 0 ? (
            <p className="insight-board__empty">
              服务端未返回评测条目。
            </p>
          ) : (
            <ul className="insight-board__evaluations">
              {evaluationItems.map((item) => (
                <EvaluationCard key={item.evaluation_type} item={item} />
              ))}
            </ul>
          )}
        </Panel>
      </div>

      <Panel
          title="采集动态与去重漏斗"
          headingId={`${idPrefix}-dynamics`}
          source="GET /dashboard/dynamics（bucket=day，Asia/Shanghai）"
          status={dynamics.status}
          error={dynamics.error}
          onRetry={dynamics.reload}
          meta={
            dynamics.data && (
              <span className="insight-board__panel-stats">
                最近 {windowDays} 天 · 运行{' '}
                {formatInteger(dynamics.data.runs.total)} 次
              </span>
            )
          }
        >
          {dynamics.data && (
            <>
              <div className="insight-board__dynamics-grid">
                <section
                  className="insight-board__subpanel insight-board__subpanel--wide"
                  aria-labelledby={`${idPrefix}-funnel`}
                >
                  <h3 className="insight-board__subhead" id={`${idPrefix}-funnel`}>
                    采集与去重漏斗
                  </h3>
                  <p className="insight-board__source">
                    {formatInteger(dynamics.data.runs.total)} 次运行抓取{' '}
                    {formatInteger(dynamics.data.runs.pages_fetched)} 个页面；
                    条宽按「发现条目」统一取基数，右侧是相对上一级的转化率。
                  </p>
                  {dynamics.data.runs.items_discovered <= 0 ? (
                    <p className="insight-board__empty">
                      该窗口内没有抓取到任何条目。
                    </p>
                  ) : (
                    <ul className="insight-board__funnel">
                      <FunnelRow
                        tone="base"
                        label="发现条目"
                        value={dynamics.data.runs.items_discovered}
                        base={dynamics.data.runs.items_discovered}
                      />
                      <FunnelRow
                        nested
                        tone="dropped"
                        label="已知条目（去重命中）"
                        value={dynamics.data.runs.known_items}
                        base={dynamics.data.runs.items_discovered}
                        parentLabel="发现条目"
                        parentValue={dynamics.data.runs.items_discovered}
                      />
                      <FunnelRow
                        nested
                        tone="candidate"
                        label="新候选"
                        value={dynamics.data.runs.new_candidates}
                        base={dynamics.data.runs.items_discovered}
                        parentLabel="发现条目"
                        parentValue={dynamics.data.runs.items_discovered}
                      />
                      <FunnelRow
                        nested
                        tone="job"
                        label="新建岗位"
                        value={dynamics.data.runs.new_jobs_created}
                        base={dynamics.data.runs.items_discovered}
                        parentLabel="新候选"
                        parentValue={dynamics.data.runs.new_candidates}
                      />
                      <FunnelRow
                        nested
                        tone="failed"
                        label="失败条目"
                        value={dynamics.data.runs.failed_items}
                        base={dynamics.data.runs.items_discovered}
                        parentLabel="发现条目"
                        parentValue={dynamics.data.runs.items_discovered}
                      />
                    </ul>
                  )}
                </section>

                <section
                  className="insight-board__subpanel insight-board__subpanel--wide"
                  aria-labelledby={`${idPrefix}-trend`}
                >
                  <h3 className="insight-board__subhead" id={`${idPrefix}-trend`}>
                    按日发现条目
                  </h3>
                  {dynamics.data.buckets.length === 0 ? (
                    <p className="insight-board__empty">
                      该窗口内没有采集时间桶。
                    </p>
                  ) : (
                    <>
                      <ul className="insight-board__legend">
                        <li>
                          <span
                            className="insight-board__swatch insight-board__swatch--info"
                            aria-hidden="true"
                          />
                          首次发现
                        </li>
                        <li>
                          <span
                            className="insight-board__swatch insight-board__swatch--muted"
                            aria-hidden="true"
                          />
                          已知去重
                        </li>
                        <li>
                          <span
                            className="insight-board__swatch insight-board__swatch--incomplete"
                            aria-hidden="true"
                          />
                          未走完的时间桶
                        </li>
                      </ul>
                      <DiscoveryBarChart
                        buckets={dynamics.data.buckets}
                        titleId={`${idPrefix}-trend-title`}
                      />
                      <p className="insight-board__axis">
                        <span>
                          {formatDayLabel(dynamics.data.buckets[0].start)}
                        </span>
                        <span>
                          {formatDayLabel(
                            dynamics.data.buckets[
                              dynamics.data.buckets.length - 1
                            ].start,
                          )}
                        </span>
                      </p>
                    </>
                  )}
                </section>

                <section
                  className="insight-board__subpanel"
                  aria-labelledby={`${idPrefix}-run-status`}
                >
                  <h3
                    className="insight-board__subhead"
                    id={`${idPrefix}-run-status`}
                  >
                    采集运行状态
                  </h3>
                  <StackedBar
                    caption="该窗口内没有采集运行。"
                    segments={runStatusSegments}
                  />
                </section>

                <section
                  className="insight-board__subpanel"
                  aria-labelledby={`${idPrefix}-pipeline`}
                >
                  <h3
                    className="insight-board__subhead"
                    id={`${idPrefix}-pipeline`}
                  >
                    首次发现记录的去向
                  </h3>
                  <StackedBar
                    caption="该窗口内没有首次发现的候选记录。"
                    segments={recordPipelineSegments}
                  />
                </section>

                <section
                  className="insight-board__subpanel"
                  aria-labelledby={`${idPrefix}-sources`}
                >
                  <h3
                    className="insight-board__subhead"
                    id={`${idPrefix}-sources`}
                  >
                    数据源采集覆盖
                  </h3>
                  <StackedBar
                    caption="尚未登记任何数据源。"
                    segments={sourceCoverageSegments}
                  />
                  <p className="insight-board__source">
                    就绪口径{' '}
                    {
                      dynamics.data.source_snapshot
                        .collection_ready_definition_version
                    }
                  </p>
                </section>
              </div>

              <dl className="insight-board__facts">
                <div>
                  <dt>运行成功率</dt>
                  <dd>
                    {hasComputableRatio(
                      dynamics.data.runs.success_rate.value,
                      dynamics.data.runs.success_rate.denominator,
                    ) ? (
                      `${formatPercent(dynamics.data.runs.success_rate.value)}（${formatFraction(
                        dynamics.data.runs.success_rate,
                      )}）`
                    ) : (
                      <StatusPill tone="idle">窗口内没有采集运行</StatusPill>
                    )}
                  </dd>
                </div>
                <div>
                  <dt>候选关联岗位率</dt>
                  <dd>
                    {hasComputableRatio(
                      dynamics.data.records.link_rate.value,
                      dynamics.data.records.link_rate.denominator,
                    ) ? (
                      `${formatPercent(dynamics.data.records.link_rate.value)}（${formatFraction(
                        dynamics.data.records.link_rate,
                      )}）`
                    ) : (
                      <StatusPill tone="idle">不可用</StatusPill>
                    )}
                  </dd>
                </div>
                <div>
                  <dt>可采集数据源</dt>
                  <dd>
                    {formatInteger(
                      dynamics.data.source_snapshot.collection_ready_count,
                    )}{' '}
                    /{' '}
                    {formatInteger(
                      dynamics.data.source_snapshot.registered_count,
                    )}
                  </dd>
                </div>
                <div>
                  <dt>最近一次发现</dt>
                  <dd>
                    {formatDateTime(
                      dynamics.data.source_snapshot.latest_discovery_at,
                    )}
                  </dd>
                </div>
              </dl>

              <h3 className="insight-board__subhead">
                候选记录积压 · 共 {formatInteger(dynamics.data.backlog.total)} 条
              </h3>
              <ul className="insight-board__chips">
                {BACKLOG_STATUS_ORDER.filter(
                  (status) => (backlogCounts[status] ?? 0) > 0,
                ).map((status) => (
                  <li key={status}>
                    <span>{RECORD_STATUS_LABELS[status] ?? status}</span>
                    <strong>{formatInteger(backlogCounts[status])}</strong>
                  </li>
                ))}
                {BACKLOG_STATUS_ORDER.every(
                  (status) => (backlogCounts[status] ?? 0) === 0,
                ) && <li>当前没有待处理的候选记录</li>}
              </ul>

              <details className="insight-board__table-alt">
                <summary>按日数据表</summary>
                <div className="insight-board__scroller">
                  <table>
                    <caption>
                      采集动态按日明细（{formatDayLabel(timeWindow.from)} –{' '}
                      {formatDayLabel(timeWindow.to)}）
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">日期</th>
                        <th scope="col">运行</th>
                        <th scope="col">成功</th>
                        <th scope="col">失败</th>
                        <th scope="col">首次发现</th>
                        <th scope="col">新建岗位</th>
                        <th scope="col">完整</th>
                      </tr>
                    </thead>
                    <tbody>
                      {dynamics.data.buckets.map((bucket) => (
                        <tr key={bucket.start}>
                          <th scope="row">{formatDayLabel(bucket.start)}</th>
                          <td>{formatInteger(bucket.run_count)}</td>
                          <td>{formatInteger(bucket.succeeded)}</td>
                          <td>{formatInteger(bucket.failed)}</td>
                          <td>{formatInteger(bucket.first_discovered_count)}</td>
                          <td>{formatInteger(bucket.new_jobs_created)}</td>
                          <td>{bucket.complete ? '是' : '否'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </details>
            </>
          )}
        </Panel>

      <div className="insight-board__split">
        <Panel
          title="高需求技能"
          headingId={`${idPrefix}-skills`}
          source="GET /panorama/overview"
          status={overview.status}
          error={overview.error}
          onRetry={overview.reload}
        >
          {topSkills.length === 0 ? (
            <p className="insight-board__empty">
              当前筛选范围内没有技能需求统计。
            </p>
          ) : (
            <ul className="insight-board__bars">
              {topSkills.map((skill, index) => (
                <BarRow
                  key={skill.skill_id}
                  // 服务端已按需求岗位数降序返回，首位就是需求最高的技能。
                  emphasis={index === 0 ? 'lead' : undefined}
                  label={skill.name}
                  value={skill.demand_jobs}
                  max={maxSkillDemand}
                  caption={`${formatInteger(skill.demand_jobs)} 个岗位 · 均权重 ${skill.avg_weight.toFixed(2)}${
                    index === 0 ? ' · 需求最高' : ''
                  }`}
                />
              ))}
            </ul>
          )}
        </Panel>

        <Panel
          title="岗位增长排行"
          headingId={`${idPrefix}-growth`}
          source="GET /dashboard/role-growth"
          status={growth.status}
          error={growth.error}
          onRetry={growth.reload}
          meta={
            growth.data && (
              <span className="insight-board__panel-stats">
                本期 {formatInteger(growth.data.current_total)} · 基期{' '}
                {formatInteger(growth.data.baseline_total)} · 最小样本{' '}
                {formatInteger(growth.data.minimum_window_sample)}
              </span>
            )
          }
        >
          {growth.data && (
            <>
              <p className="insight-board__source">
                本期 {formatDayLabel(growth.data.current_window.from)} –{' '}
                {formatDayLabel(growth.data.current_window.to)}；基期{' '}
                {formatDayLabel(growth.data.baseline_window.from)} –{' '}
                {formatDayLabel(growth.data.baseline_window.to)}
              </p>
              {growth.data.items.length === 0 ? (
                <p className="insight-board__empty">
                  该窗口内没有达到最小样本量（
                  {formatInteger(growth.data.minimum_window_sample)}
                  ）的岗位变化，服务端未返回可比较的条目。
                </p>
              ) : (
                <div className="insight-board__scroller">
                  <table>
                    <caption className="insight-board__visually-hidden">
                      岗位增长排行
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">岗位</th>
                        <th scope="col">状态</th>
                        <th scope="col">本期 / 基期</th>
                        <th scope="col">增长率</th>
                        <th scope="col">份额变化</th>
                        <th scope="col">来源 / 公司</th>
                        <th scope="col">显著性</th>
                      </tr>
                    </thead>
                    <tbody>
                      {growth.data.items.map((item, index) => (
                        <tr key={item.role_key ?? item.name ?? index}>
                          <th scope="row">
                            {textOrDash(item.name ?? item.role_key)}
                            <small>
                              {textOrDash(item.field_name ?? item.field)} ·{' '}
                              {levelLabel(item.level)}
                            </small>
                          </th>
                          <td>
                            <StatusPill
                              tone={
                                item.trend === 'declining' ? 'warn' : 'idle'
                              }
                            >
                              {growthTrendLabel(item)}
                            </StatusPill>
                          </td>
                          <td className="insight-board__numeric">
                            {formatInteger(item.current_count)} /{' '}
                            {formatInteger(item.baseline_count)}
                          </td>
                          <td className="insight-board__numeric">
                            {growthRateLabel(item)}
                          </td>
                          <td className="insight-board__numeric">
                            {shareDeltaLabel(item)}
                          </td>
                          <td className="insight-board__numeric">
                            {formatInteger(item.source_count)} /{' '}
                            {formatInteger(item.company_count)}
                          </td>
                          <td>
                            {item.significant === true
                              ? '显著'
                              : item.significant === false
                                ? '不显著'
                                : EM_DASH}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </Panel>
      </div>

      <div className="insight-board__split">
        <Panel
          title="岗位质量维度"
          headingId={`${idPrefix}-quality`}
          source="GET /dashboard/quality-summary"
          status={quality.status}
          error={quality.error}
          onRetry={quality.reload}
          meta={
            quality.data && (
              <span className="insight-board__panel-stats">
                {quality.data.rubric_version}
              </span>
            )
          }
        >
          {quality.data && (
            <>
              <p className="insight-board__hint">
                这里是岗位内容质量评分（0–100），不是解析准确率。总体均分{' '}
                {formatScore(quality.data.overall_score.mean)}，基于{' '}
                {formatInteger(quality.data.overall_score.denominator)}{' '}
                个已评分岗位版本；评估覆盖{' '}
                {hasComputableRatio(
                  quality.data.evaluation_coverage.value,
                  quality.data.evaluation_coverage.denominator,
                )
                  ? `${formatPercent(quality.data.evaluation_coverage.value)}（${formatFraction(
                      quality.data.evaluation_coverage,
                    )}）`
                  : '不可用'}
                。
              </p>
              {qualityDimensions.length === 0 ? (
                <p className="insight-board__empty">
                  服务端未返回质量维度明细。
                </p>
              ) : (
                <ul className="insight-board__bars">
                  {qualityDimensions.map((dimension) => {
                    const isLowest =
                      lowestQualityKey !== null &&
                      dimension.key === lowestQualityKey
                    const scored =
                      dimension.denominator > 0 &&
                      typeof dimension.mean === 'number'

                    return (
                      <BarRow
                        key={dimension.key}
                        emphasis={isLowest ? 'low' : undefined}
                        label={
                          QUALITY_DIMENSION_LABELS[dimension.key] ??
                          dimension.key
                        }
                        value={dimension.mean ?? 0}
                        max={100}
                        caption={
                          scored
                            ? `${formatScore(dimension.mean)} · ${formatInteger(
                                dimension.denominator,
                              )} 份 · ${formatInteger(
                                dimension.finding_count,
                              )} 项问题`
                            : '不可用'
                        }
                      />
                    )
                  })}
                </ul>
              )}
              <p className="insight-board__source">
                统计口径 {quality.data.population_definition} ·{' '}
                {quality.data.score_policy_version} · 过期{' '}
                {formatInteger(quality.data.population.expired)} 份 · 缺评估{' '}
                {formatInteger(quality.data.population.missing_evaluation)} 份
              </p>
            </>
          )}
        </Panel>

        <Panel
          title="清洗与交叉验证"
          headingId={`${idPrefix}-cleaning`}
          source="GET /dashboard/cleaning-validation"
          status={cleaning.status}
          error={cleaning.error}
          onRetry={cleaning.reload}
          fallback={
            <ul className="insight-board__chips">
              {CLEANING_METRICS.map((metric) => (
                <li key={metric.key}>
                  <span>{metric.label}</span>
                  <strong>{EM_DASH}</strong>
                </li>
              ))}
            </ul>
          }
          meta={
            cleaning.data && (
              <span className="insight-board__panel-stats">
                原始记录 {formatInteger(cleaning.data.raw_record_count)}
              </span>
            )
          }
        >
          {cleaning.data && (
            <div className="insight-board__scroller">
              <table>
                <caption className="insight-board__visually-hidden">
                  清洗与交叉验证指标
                </caption>
                <thead>
                  <tr>
                    <th scope="col">指标</th>
                    <th scope="col">数值</th>
                    <th scope="col">分子 / 分母</th>
                    <th scope="col">口径版本</th>
                  </tr>
                </thead>
                <tbody>
                  {CLEANING_METRICS.map((metric) => (
                    <CleaningRow
                      key={metric.key}
                      label={metric.label}
                      lowerIsBetter={metric.lowerIsBetter}
                      metric={
                        (cleaning.data as DashboardCleaningValidationData)[
                          metric.key
                        ]
                      }
                    />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </div>

      <Panel
        title="待关注事项"
        headingId={`${idPrefix}-attention`}
        source="GET /dashboard/attention-items（min_severity=minor）"
        status={attention.status}
        error={attention.error}
        onRetry={attention.reload}
        meta={
          attention.data && (
            <span className="insight-board__panel-stats">
              共 {formatInteger(attention.data.summary.total)} 项 · 严重{' '}
              {formatInteger(attention.data.summary.by_severity.critical)} · 重要{' '}
              {formatInteger(attention.data.summary.by_severity.major)}
            </span>
          )
        }
      >
        {attention.data &&
          (attention.data.items.length === 0 ? (
            <p className="insight-board__empty">
              当前没有达到「轻微」及以上级别的待关注事项。
            </p>
          ) : (
            <ul className="insight-board__attention">
              {attention.data.items.map((item) => (
                <li key={item.item_id} className={`is-${item.severity}`}>
                  <div className="insight-board__attention-head">
                    <StatusPill tone={SEVERITY_TONES[item.severity]}>
                      {SEVERITY_LABELS[item.severity]}
                    </StatusPill>
                    <strong>{item.title}</strong>
                    <span className="insight-board__attention-kind">
                      {ATTENTION_KIND_LABELS[item.kind] ?? item.kind}
                    </span>
                    <time dateTime={item.observed_at}>
                      {formatDateTime(item.observed_at)}
                    </time>
                  </div>
                  <p>{item.summary}</p>
                  <p className="insight-board__attention-remediation">
                    {item.remediation}
                  </p>
                  <div className="insight-board__attention-foot">
                    <span className="insight-board__mono">
                      {item.rule_code} · {item.resource_type}:
                      {item.resource_id}
                    </span>
                    <span>影响 {formatInteger(item.affected_count)} 项</span>
                    {attentionAction(item)}
                  </div>
                </li>
              ))}
            </ul>
          ))}
      </Panel>

      <Panel
          title="代表岗位"
          headingId={`${idPrefix}-jobs`}
          source="GET /panorama/jobs"
          status={jobs.status}
          error={jobs.error}
          onRetry={jobs.reload}
          meta={
            jobs.data && (
              <span className="insight-board__panel-stats">
                前 {formatInteger(jobs.data.items.length)} 条 · 共{' '}
                {formatInteger(jobs.data.total)} 个岗位
              </span>
            )
          }
        >
          {jobs.data &&
            (jobs.data.items.length === 0 ? (
              <p className="insight-board__empty">
                当前筛选范围内没有岗位。
              </p>
            ) : (
              <ul className="insight-board__jobs">
                {jobs.data.items.map((job) => (
                  <li key={job.job_id}>
                    <div className="insight-board__job-head">
                      <strong>{job.name}</strong>
                      <span>
                        {job.field_name} · {levelLabel(job.level)} ·{' '}
                        {formatInteger(job.skill_count)} 个技能点
                      </span>
                    </div>
                    <p className="insight-board__job-skills">
                      {job.top_skills.slice(0, 4).map((skill) => (
                        <span key={skill.skill_id}>
                          {skill.name}
                          <small>
                            {skill.required ? '必备' : '加分'}{' '}
                            {skill.weight.toFixed(2)}
                          </small>
                        </span>
                      ))}
                    </p>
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
              打开岗位库
              <ArrowUpRight size={14} aria-hidden="true" />
            </button>
          )}
      </Panel>
    </div>
  )
}
