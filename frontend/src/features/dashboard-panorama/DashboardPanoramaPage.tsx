import {
  ArrowUpRight,
  RefreshCw,
} from 'lucide-react'
import {
  useCallback,
  useId,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import {
  BarRow,
  EM_DASH,
  Panel,
  PanelNotice,
  StatusPill,
  formatDateTime,
  formatDayLabel,
  formatFraction,
  formatInteger,
  formatPercent,
  formatScore,
  hasComputableRatio,
  textOrDash,
  usePanel,
  type PanelStatus,
  type StatusTone,
} from '../../components/data-display/index.ts'
import {
  canRoleReachSection,
  type WorkspaceSection,
} from '../../components/navigation/navigationConfig.ts'
import {
  jobDynamicsWindowChoices,
  type JobDynamicsWindowDays,
  type WorkspaceRoute,
} from '../../components/navigation/workspaceLocation.ts'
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
  DashboardEvaluationItem,
  DashboardRoleGrowthItem,
  EvaluationStatus,
  EvaluationType,
} from './types.ts'
import './DashboardPanoramaPage.css'

export type DashboardPanoramaPageProps = {
  role: WorkspaceRole
  canRunAgent: boolean
  /**
   * 跳转带完整路由而不是只带 section：待关注事项、增长排行都拿得到具体资源 ID，
   * 只传 section 等于把这个 ID 丢掉，让用户落到列表页首屏自己再搜一遍。
   */
  onNavigate: (route: WorkspaceRoute) => void
  onOpenImportTask?: (taskId: string) => void
}

/* ------------------------------------------------------------ 常量与词表 -- */

/*
 * 概览的窗口档位和岗位动态页共用同一份白名单，这样「查看岗位动态」把当前窗口带
 * 过去时，一定是一个 getWorkspaceRoute 认得的值，不会被判成 notFound。
 */
const WINDOW_CHOICES = jobDynamicsWindowChoices

const DAY_MS = 24 * 60 * 60 * 1000
const WINDOW_ANCHOR_MS = 60 * 1000

const GRAPH_JOB_LIMIT = 80
const GRAPH_EDGE_LIMIT = 400
const ATTENTION_PAGE_SIZE = 6
const GROWTH_PAGE_SIZE = 1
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

function levelLabel(level: string | null | undefined): string {
  if (!level) return EM_DASH
  return LEVEL_LABELS[level] ?? level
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

/**
 * `delta_pp` 是 0..1 的份额差，不是已经换算好的百分点，所以要乘 100 再标 pp。
 * 份额的分母是同筛选条件下的全体去重帖数：抓取覆盖翻倍时份额不变，这是服务端
 * 刻意的设计，避免采集吞吐伪装成需求增长。
 */
function deltaPpLabel(item: DashboardRoleGrowthItem): string {
  if (typeof item.delta_pp !== 'number' || !Number.isFinite(item.delta_pp)) {
    return EM_DASH
  }
  const points = item.delta_pp * 100
  return `${points > 0 ? '+' : ''}${points.toFixed(2)} pp`
}

/**
 * 一种口径一行：名字、它回答什么问题、三个数字、一个状态、一个入口。
 *
 * 「它回答什么问题」不是装饰。这一页最容易被误读的地方就是把三种口径的数字
 * 横向比较——比如拿采集成功率去解释岗位质量评分。把问题写在数字旁边，
 * 是最省事也最有效的防误读手段。
 */
function LensSummaryRow({
  lens,
  question,
  source,
  status,
  error,
  onRetry,
  facts,
  statusNode,
  action,
}: {
  lens: string
  question: string
  source: string
  status: PanelStatus
  error: string | null
  onRetry: () => void
  facts: { label: string, value: string }[]
  statusNode: ReactNode
  action: ReactNode
}) {
  return (
    <section className="insight-board__lens" aria-label={`${lens}口径摘要`}>
      <header className="insight-board__lens-head">
        <h2>
          <span className="insight-board__lens-name">{lens}</span>
          <span className="insight-board__lens-question">{question}</span>
        </h2>
        <p className="insight-board__panel-source">{source}</p>
      </header>
      {status === 'loading' && (
        <p className="insight-board__notice" role="status">
          正在加载…
        </p>
      )}
      {status === 'error' && (
        <PanelNotice tone="failure" lead="读取失败" onRetry={onRetry}>
          {error ?? '摘要加载失败'}
        </PanelNotice>
      )}
      {status === 'ready' && (
        <>
          <dl className="insight-board__facts">
            {facts.map((fact) => (
              <div key={fact.label}>
                <dt>{fact.label}</dt>
                <dd>{fact.value}</dd>
              </div>
            ))}
          </dl>
          <div className="insight-board__lens-foot">
            {statusNode}
            {action}
          </div>
        </>
      )}
    </section>
  )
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
  const [windowDays, setWindowDays] = useState<JobDynamicsWindowDays>(30)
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
  /*
   * 与后端 `dashboard/service.py` 的 `has_job_dimension_filter` 同义：只有 field
   * 与 level 会让服务端跳过四类运维事项，category 不参与 attention 请求。
   */
  const hasJobDimensionFilter = Boolean(scope.field || scope.level)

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
  /*
   * 服务端按 delta_pp 降序排列全量结果后才分页，所以第一页第一行就是全量的
   * 份额涨幅第一——这是从服务端排序直接读出的事实，不是拿分页结果反推全量统计。
   */
  const topGrowthItem = growth.data?.items[0] ?? null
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

    /*
     * 每类事项都带上自己的资源 ID。过去只有 import_review 用了 resource_id，
     * 其余六类把 ID 丢掉直接跳列表页——用户到了首屏还得自己再搜一遍。
     * discovery-records 与 extraction-runs 的路由目前没有条目级参数，
     * 只能先跳列表页；这两处等第 3 期给 discovery-records 加下钻参数后补齐。
     */
    const target: WorkspaceRoute =
      section === 'data-sources' && item.source_id
        ? { section, sourceId: item.source_id }
        : section === 'jobs' && item.job_id
          ? { section, jobId: item.job_id }
          : section === 'imports' && item.resource_type === 'import_task'
            ? { section, importTaskId: item.resource_id }
            : { section }

    return (
      <button
        className="rw-button"
        type="button"
        onClick={() => onNavigate(target)}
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
          {/*
            时间窗只作用于三个接口（dynamics / role-growth / cleaning-validation），
            另外六个数据源根本不带 from/to。旧文案把「统计窗口 最近 N 天」当成全页
            口径打在标题下，等于宣称岗位总数、图谱、质量评分也是窗口内的——它们不是。
            时区同理：以前是前端常量，现在从服务端 `dynamics.scope.timezone` 读回来对账。
          */}
          <p className="insight-board__stamp">
            <span>
              数据时间 {serverAsOf ? formatDateTime(serverAsOf) : EM_DASH}
            </span>
            <span>
              时间窗 {formatDayLabel(timeWindow.from)} –{' '}
              {formatDayLabel(timeWindow.to)}（最近 {windowDays} 天）
              ，仅作用于采集动态、岗位增长与清洗验证
            </span>
            <span>
              分桶时区{' '}
              {dynamics.data
                ? `${dynamics.data.scope.timezone}（服务端）`
                : EM_DASH}
            </span>
          </p>
          <p className="insight-board__stamp insight-board__stamp--muted">
            <span>
              岗位总数、技能点、领域数、图谱与质量评分是<strong>当前快照</strong>
              ，不受时间窗限制；领域 / 级别 / 技术栈筛选也只作用于其中一部分面板，
              各面板标题下已分别标注自己的接口与口径。
            </span>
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
                onClick={() => onNavigate({ section: 'agent' })}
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
        {/*
          这六块分属四种口径：三块是 panorama 快照、一块是窗口内的采集运维、
          一块是图谱投影、一块是质量评分。以前只有「领域数」带 caption，
          读者没法知道哪块受筛选影响、哪块受时间窗影响，只能凭标题猜。
        */}
        <KpiTile
          kind="job"
          label="岗位总数"
          value={formatInteger(overview.data?.total_jobs)}
          caption={`当前快照 · 覆盖 ${formatInteger(
            overview.data?.total_fields,
          )} 个领域${hasScopeFilter ? ' · 已按筛选统计' : ''}`}
          status={overview.status}
          onRetry={overview.reload}
        />
        <KpiTile
          kind="skill"
          label="技能点"
          value={formatInteger(overview.data?.total_skills)}
          caption={`当前快照 · ${formatInteger(
            overview.data?.total_levels,
          )} 个岗位级别${hasScopeFilter ? ' · 已按筛选统计' : ''}`}
          status={overview.status}
          onRetry={overview.reload}
        />
        <KpiTile
          kind="field"
          label="领域数"
          value={formatInteger(overview.data?.total_fields)}
          caption={
            hasScopeFilter
              ? '当前快照 · 已按筛选统计'
              : '当前快照 · 全部已发布岗位'
          }
          status={overview.status}
          onRetry={overview.reload}
        />
        <KpiTile
          kind="job"
          label="窗口内新建岗位"
          value={formatInteger(dynamics.data?.runs.new_jobs_created)}
          caption={`最近 ${windowDays} 天采集 · 首次发现 ${formatInteger(
            dynamics.data?.records.first_discovered_count,
          )} 条记录 · 不受领域筛选影响`}
          status={dynamics.status}
          onRetry={dynamics.reload}
        />
        <KpiTile
          kind="edge"
          label="图谱关系总数"
          value={formatInteger(graph.data?.stats.total_edge_count)}
          caption={`当前快照 · 本次展示 ${formatInteger(
            graph.data?.stats.returned_edge_count,
          )} 条${hasScopeFilter ? ' · 已按筛选统计' : ''}`}
          status={graph.status}
          onRetry={graph.reload}
        />
        <KpiTile
          kind="score"
          label="岗位质量评分"
          value={formatScore(quality.data?.overall_score.mean)}
          caption={`当前快照 · 已评分 ${formatInteger(
            quality.data?.overall_score.denominator,
          )} / ${formatInteger(
            quality.data?.population.current_job_versions,
          )} 个岗位版本`}
          status={quality.status}
          onRetry={quality.reload}
        />
      </section>

      {/*
        三行口径摘要。
        这一页同屏放着三种回答不同问题的数字，过去它们混在十几块面板里，读者只能
        靠面板标题猜哪块回答哪个问题。摘要行把三种口径各自的定义写在前面，
        深度视图交给各自的专页。
      */}
      <section className="insight-board__lenses" aria-label="三种口径的摘要">
        <LensSummaryRow
          lens="市场"
          question="外部招聘市场在发生什么"
          source="GET /dashboard/role-growth"
          status={growth.status}
          error={growth.error}
          onRetry={growth.reload}
          facts={
            growth.data
              ? [
                  {
                    label: '可比较的标准岗位',
                    value: `${formatInteger(growth.data.total)} 个`,
                  },
                  {
                    label: `本期帖数（最近 ${windowDays} 天）`,
                    value: formatInteger(growth.data.current_total),
                  },
                  {
                    label: '份额涨幅第一',
                    value: topGrowthItem
                      ? `${textOrDash(topGrowthItem.job_name)} ${deltaPpLabel(topGrowthItem)}`
                      : EM_DASH,
                  },
                ]
              : []
          }
          statusNode={
            growth.data && !topGrowthItem ? (
              <StatusPill tone="idle">窗口内没有可比较的变化</StatusPill>
            ) : growth.data ? (
              <StatusPill tone="idle">
                份额口径 · 显著性最小样本{' '}
                {formatInteger(growth.data.minimum_window_sample)}
              </StatusPill>
            ) : null
          }
          action={
            canRoleReachSection(role, 'job-dynamics') ? (
              <button
                className="rw-button"
                type="button"
                onClick={() =>
                  onNavigate({
                    section: 'job-dynamics',
                    dynamicsWindowDays: windowDays,
                  })
                }
              >
                查看岗位动态
                <ArrowUpRight size={14} aria-hidden="true" />
              </button>
            ) : null
          }
        />

        <LensSummaryRow
          lens="运维"
          question="我们的采集管线自己好不好"
          source="GET /dashboard/dynamics"
          status={dynamics.status}
          error={dynamics.error}
          onRetry={dynamics.reload}
          facts={
            dynamics.data
              ? [
                  {
                    label: `采集运行（最近 ${windowDays} 天）`,
                    value: `${formatInteger(dynamics.data.runs.total)} 次`,
                  },
                  {
                    label: '运行成功率',
                    value: hasComputableRatio(
                      dynamics.data.runs.success_rate.value,
                      dynamics.data.runs.success_rate.denominator,
                    )
                      ? `${formatPercent(dynamics.data.runs.success_rate.value)}（${formatFraction(
                          dynamics.data.runs.success_rate,
                        )}）`
                      : EM_DASH,
                  },
                  {
                    label: '候选记录积压（截至当前）',
                    value: `${formatInteger(dynamics.data.backlog.total)} 条`,
                  },
                ]
              : []
          }
          statusNode={
            dynamics.data ? (
              hasComputableRatio(
                dynamics.data.runs.success_rate.value,
                dynamics.data.runs.success_rate.denominator,
              ) ? null : (
                <StatusPill tone="idle">窗口内没有采集运行</StatusPill>
              )
            ) : null
          }
          action={
            canRoleReachSection(role, 'discovery-records') ? (
              <button
                className="rw-button"
                type="button"
                onClick={() =>
                  onNavigate({
                    section: 'discovery-records',
                    discoveryWindowDays: windowDays,
                  })
                }
              >
                查看采集运行状况
                <ArrowUpRight size={14} aria-hidden="true" />
              </button>
            ) : null
          }
        />

        <LensSummaryRow
          lens="质量"
          question="我们产出的数据可不可信"
          source="GET /dashboard/quality-summary"
          status={quality.status}
          error={quality.error}
          onRetry={quality.reload}
          facts={
            quality.data
              ? [
                  {
                    label: '岗位内容质量评分',
                    value: formatScore(quality.data.overall_score.mean),
                  },
                  {
                    label: '已评分岗位版本',
                    value: formatFraction({
                      numerator: quality.data.overall_score.denominator,
                      denominator: quality.data.population.current_job_versions,
                    }),
                  },
                  {
                    label: '评估覆盖',
                    value: hasComputableRatio(
                      quality.data.evaluation_coverage.value,
                      quality.data.evaluation_coverage.denominator,
                    )
                      ? formatPercent(quality.data.evaluation_coverage.value)
                      : EM_DASH,
                  },
                ]
              : []
          }
          statusNode={
            quality.data ? (
              <StatusPill tone="idle">
                内容质量评分，不是解析准确率
              </StatusPill>
            ) : null
          }
          action={null}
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
                    <StatusPill tone="idle">暂不可用</StatusPill>
                  </div>
                </li>
              ))}
            </ul>
          }
          meta={
            evaluation.data && (
              <span className="insight-board__panel-stats">
                数据时间 {formatDateTime(evaluation.data.as_of)}
              </span>
            )
          }
        >
          {evaluationItems.length === 0 ? (
            <p className="insight-board__empty">
              暂无评测结果。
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
                  暂无质量维度数据。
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
                过期 {formatInteger(quality.data.population.expired)} 份 · 缺少评估{' '}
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
        {/*
          服务端在 dashboard/service.py 里对四类运维事项做了
          `and not has_job_dimension_filter` 跳过：只要传了 field 或 level，
          七类就只剩三类。页面不说明的话，读者会把「筛了个领域，告警就少了」
          误读成运维状况变好了。
        */}
        {hasJobDimensionFilter && (
          <PanelNotice lead="已按岗位维度筛选">
            数据源健康、采集运行失败、导入待审核、候选岗位失败这四类不带岗位领域或级别，
            服务端在有领域/级别筛选时会整类跳过，因此当前只统计抽取失败、质量评估与质量问题三类。
            要看完整的七类，请清除领域与级别筛选。
          </PanelNotice>
        )}
        {attention.data &&
          (attention.data.items.length === 0 ? (
            <p className="insight-board__empty">
              {hasJobDimensionFilter
                ? '当前筛选下的三类事项里没有达到「轻微」及以上级别的条目。'
                : '当前没有达到「轻微」及以上级别的待关注事项。'}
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
              onClick={() => onNavigate({ section: 'jobs' })}
            >
              打开岗位库
              <ArrowUpRight size={14} aria-hidden="true" />
            </button>
          )}
      </Panel>
    </div>
  )
}
