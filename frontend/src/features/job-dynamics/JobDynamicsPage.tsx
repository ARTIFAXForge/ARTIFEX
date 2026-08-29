import { ArrowUpRight, RefreshCw } from 'lucide-react'
import { useCallback, useId, useMemo, useState } from 'react'
import {
  EM_DASH,
  Panel,
  PanelNotice,
  StatusPill,
  TimeSeriesChart,
  formatDateTime,
  formatDayLabel,
  formatFraction,
  formatInteger,
  formatPercent,
  textOrDash,
  usePanel,
  type TimeSeriesTrack,
} from '../../components/data-display/index.ts'
import {
  jobDynamicsWindowChoices,
  type JobDynamicsWindowDays,
} from '../../components/navigation/workspaceLocation.ts'
import {
  getAllDataSources,
  getDashboardDynamics,
  getDashboardPostingTrend,
  getDashboardRoleGrowth,
  getDashboardRoleGrowthBySource,
  getDiscoveryRecords,
  getPanoramaOverview,
  type DiscoveryRecordStatus,
  type PostingTimeBasis,
  type RoleGrowthTrend,
  type TimeWindow,
} from './api.ts'
import type {
  DashboardRoleGrowthBySourceData,
  DashboardRoleGrowthItem,
  DashboardRoleGrowthSourceCell,
} from './api.ts'
import './JobDynamicsPage.css'

export type JobDynamicsPageProps = {
  windowDays: JobDynamicsWindowDays
  sourceId?: string
  /**
   * 筛选状态住在 WorkspaceRoute 里，页面自己不改地址栏：WorkbenchRoute 每次路由
   * 变化都会重写 URL，页面私自 pushState 会被下一次 replaceState 抹掉。
   */
  onFiltersChange: (next: {
    windowDays: JobDynamicsWindowDays
    sourceId?: string
  }) => void
  onOpenJob?: (jobId: string) => void
  onOpenDataSource?: (sourceId: string) => void
  onOpenDiscoveryRecords?: () => void
}

/* ------------------------------------------------------------ 常量与词表 -- */

const DAY_MS = 24 * 60 * 60 * 1000
const WINDOW_ANCHOR_MS = 60 * 1000

const GROWTH_PAGE_SIZE_CHOICES = [10, 25, 50] as const
const RECORD_PAGE_SIZE = 20

const LEVEL_LABELS: Record<string, string> = {
  intern: '实习',
  junior: '初级',
  intermediate: '中级',
  senior: '高级',
  expert: '专家',
}

const TREND_LABELS: Record<RoleGrowthTrend, string> = {
  new: '新出现',
  growing: '上升',
  stable: '稳定',
  declining: '下降',
}

const TIME_BASIS_VIEWS = [
  { key: 'published', label: '按发布时间' },
  { key: 'collected', label: '按采集时间' },
] as const

const TREND_VIEWS = [
  { key: 'all', label: '全部' },
  { key: 'new', label: '新出现' },
  { key: 'growing', label: '上升' },
  { key: 'declining', label: '下降' },
] as const

type TrendView = (typeof TREND_VIEWS)[number]['key']

const RECORD_STATUS_LABELS: Record<DiscoveryRecordStatus, string> = {
  discovered: '已发现',
  pending_review: '待审核',
  approved: '已通过',
  queued: '排队中',
  fetching: '抓取中',
  ingested: '已入库',
  known: '已知重复',
  dismissed: '已忽略',
  retryable_failed: '可重试失败',
  permanent_failed: '永久失败',
}

function currentWindowAnchor(): number {
  // 向上取整到分钟，让并发访问共用一个缓存键，同时不排除本分钟内落库的记录。
  return Math.ceil(Date.now() / WINDOW_ANCHOR_MS) * WINDOW_ANCHOR_MS
}

function levelLabel(level: string | null | undefined): string {
  if (!level) return EM_DASH
  return LEVEL_LABELS[level] ?? level
}

function growthRateLabel(item: DashboardRoleGrowthItem): string {
  if (item.trend === 'new' && item.growth_rate === null) return '新出现'
  if (
    typeof item.growth_rate !== 'number' ||
    !Number.isFinite(item.growth_rate)
  ) {
    return EM_DASH
  }
  const percent = item.growth_rate * 100
  return `${percent > 0 ? '+' : ''}${percent.toFixed(1)}%`
}

/** `delta_pp` 是 0..1 的份额差，渲染成百分点要乘 100。 */
function deltaPpLabel(item: { delta_pp: number }): string {
  if (typeof item.delta_pp !== 'number' || !Number.isFinite(item.delta_pp)) {
    return EM_DASH
  }
  const points = item.delta_pp * 100
  return `${points > 0 ? '+' : ''}${points.toFixed(2)} pp`
}

type PivotedRow = {
  job_id: string
  job_name: string
  field: string
  level: string
  bySource: Record<string, DashboardRoleGrowthSourceCell>
}

/**
 * 把扁平的 (来源, 岗位) 单元格转成透视行。
 *
 * 服务端返回扁平列表而不是嵌套结构，是因为大部分格子是空的——某个岗位只在两个
 * 站上出现过，其余站没有对应的行。透视留给前端做，空格子渲染成 `—`，
 * 而不是伪造一个 0：0 意味着「这个站这段时间一条都没登」，缺失意味着「不知道」。
 */
function pivotBySourceCells(
  cells: DashboardRoleGrowthSourceCell[],
): PivotedRow[] {
  const rows = new Map<string, PivotedRow>()
  for (const cell of cells) {
    const existing = rows.get(cell.job_id)
    if (existing) {
      existing.bySource[cell.source_id] = cell
      continue
    }
    rows.set(cell.job_id, {
      job_id: cell.job_id,
      job_name: cell.job_name,
      field: cell.field,
      level: cell.level,
      bySource: { [cell.source_id]: cell },
    })
  }
  return [...rows.values()]
}

function changePValueLabel(item: DashboardRoleGrowthItem): string | null {
  if (
    typeof item.change_p_value !== 'number' ||
    !Number.isFinite(item.change_p_value)
  ) {
    return null
  }
  return item.change_p_value < 0.001
    ? 'p<0.001'
    : `p=${item.change_p_value.toFixed(3)}`
}

/**
 * 「按来源对比」的透视表。
 *
 * 抽成独立组件不是为了复用，是为了让 TypeScript 能把 `data` 收窄一次就够：
 * 这张表在 sources.map 里再嵌一层 cells 查找，写在页面里的话每一层闭包都要
 * 重新判空。
 */
function SourceComparison({
  data,
  onOpenJob,
  onOpenDataSource,
}: {
  data: DashboardRoleGrowthBySourceData
  onOpenJob?: (jobId: string) => void
  onOpenDataSource?: (sourceId: string) => void
}) {
  return (
    <>
          {/*
            两个接口两个去重口径，这一句必须在。主口径按跨来源 canonical 帖去重，
            这里按 (来源, 帖) 计数——数字不能相加，也不能互相校验。
          */}
          <PanelNotice lead="口径与上表不同">
            每个来源的份额分母是<strong>该来源自己</strong>在同窗口内的帖数，
            不是全体来源的合计——各站抓取覆盖差得很远，用同一个分母读出来的只是
            「谁被我们抓得多」。去重口径为 <code>{data.dedupe_basis}</code>，
            与上面「岗位增长排行」的跨来源去重不是一回事，两张表的数字不能相加。
          </PanelNotice>

          {data.truncated && (
            <p className="insight-board__source">
              共 {formatInteger(data.total_jobs)} 个岗位，
              这里按跨来源合计的份额变化取前 {data.job_limit} 个。
            </p>
          )}

          {data.cells.length === 0 ? (
            <p className="insight-board__empty">
              该时间范围内没有可比较的来源数据。
            </p>
          ) : (
            <div className="insight-board__scroller">
              <table>
                <caption className="insight-board__visually-hidden">
                  各来源的岗位份额变化
                </caption>
                <thead>
                  <tr>
                    <th scope="col">岗位</th>
                    {data.sources.map((source) => (
                      <th key={source.source_id} scope="col">
                        {source.source_name}
                        <small>
                          本期 {formatInteger(source.current_total)} 帖 · 发布时间{' '}
                          {source.published_at_coverage.denominator > 0
                            ? formatPercent(source.published_at_coverage.value)
                            : EM_DASH}
                        </small>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {pivotBySourceCells(data.cells).map((row) => (
                    <tr key={row.job_id}>
                      <th scope="row">
                        {onOpenJob ? (
                          <button
                            className="job-dynamics__link"
                            type="button"
                            onClick={() => onOpenJob(row.job_id)}
                          >
                            {textOrDash(row.job_name)}
                          </button>
                        ) : (
                          textOrDash(row.job_name)
                        )}
                        <small>
                          {textOrDash(row.field)} · {levelLabel(row.level)}
                        </small>
                      </th>
                      {data.sources.map((source) => {
                        const cell = row.bySource[source.source_id]
                        return (
                          <td
                            key={source.source_id}
                            className="insight-board__numeric"
                          >
                            {cell ? (
                              <>
                                {deltaPpLabel(cell)}
                                <small>
                                  {formatInteger(cell.current_count)} /{' '}
                                  {formatInteger(cell.baseline_count)}
                                  {cell.change_significant ? ' · 显著' : ''}
                                </small>
                              </>
                            ) : (
                              EM_DASH
                            )}
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {onOpenDataSource && (
            <ul className="insight-board__chips">
              {data.sources.map((source) => (
                <li key={source.source_id}>
                  <button
                    className="job-dynamics__link"
                    type="button"
                    onClick={() => onOpenDataSource(source.source_id)}
                  >
                    {source.source_name}
                  </button>
                  <strong>
                    {formatFraction(source.published_at_coverage)} 带发布时间
                  </strong>
                </li>
              ))}
            </ul>
          )}
        
    </>
  )
}

/* ============================================================== 页面 ====== */

export function JobDynamicsPage({
  windowDays,
  sourceId,
  onFiltersChange,
  onOpenJob,
  onOpenDataSource,
  onOpenDiscoveryRecords,
}: JobDynamicsPageProps) {
  const idPrefix = useId()
  const [windowAnchor, setWindowAnchor] = useState<number>(currentWindowAnchor)
  const [refreshToken, setRefreshToken] = useState(0)
  const [field, setField] = useState('')
  const [level, setLevel] = useState('')
  const [growthPage, setGrowthPage] = useState(1)
  const [growthPageSize, setGrowthPageSize] = useState<number>(
    GROWTH_PAGE_SIZE_CHOICES[0],
  )
  const [trendView, setTrendView] = useState<TrendView>('all')
  const [timeBasis, setTimeBasis] = useState<PostingTimeBasis>('published')
  const [recordPage, setRecordPage] = useState(1)
  const [keywordDraft, setKeywordDraft] = useState('')
  const [keyword, setKeyword] = useState('')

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
  const loadSources = useCallback(
    (signal: AbortSignal) => getAllDataSources(signal),
    [],
  )
  const loadDynamics = useCallback(
    (signal: AbortSignal) =>
      getDashboardDynamics({ window: timeWindow, sourceId, signal }),
    [timeWindow, sourceId],
  )
  const loadGrowth = useCallback(
    (signal: AbortSignal) =>
      getDashboardRoleGrowth({
        window: timeWindow,
        field: field || undefined,
        level: level || undefined,
        page: growthPage,
        pageSize: growthPageSize,
        signal,
      }),
    [timeWindow, field, level, growthPage, growthPageSize],
  )
  const loadPostings = useCallback(
    (signal: AbortSignal) =>
      getDashboardPostingTrend({
        window: timeWindow,
        field: field || undefined,
        level: level || undefined,
        timeBasis,
        signal,
      }),
    [timeWindow, field, level, timeBasis],
  )
  const loadBySource = useCallback(
    (signal: AbortSignal) =>
      getDashboardRoleGrowthBySource({
        window: timeWindow,
        field: field || undefined,
        level: level || undefined,
        signal,
      }),
    [timeWindow, field, level],
  )
  const loadRecords = useCallback(
    (signal: AbortSignal) =>
      getDiscoveryRecords({
        page: recordPage,
        pageSize: RECORD_PAGE_SIZE,
        sourceId,
        keyword: keyword || undefined,
        firstDiscoveredFrom: timeWindow.from,
        firstDiscoveredTo: timeWindow.to,
        signal,
      }),
    [recordPage, sourceId, keyword, timeWindow],
  )

  const facets = usePanel(loadFacets, refreshToken)
  const sources = usePanel(loadSources, refreshToken)
  const dynamics = usePanel(loadDynamics, refreshToken)
  const growth = usePanel(loadGrowth, refreshToken)
  const postings = usePanel(loadPostings, refreshToken)
  const bySource = usePanel(loadBySource, refreshToken)
  const records = usePanel(loadRecords, refreshToken)

  const scope = dynamics.data?.scope ?? null
  /*
   * `?? []` 每次渲染都会新建一个数组，直接喂给下面的 useMemo 会让依赖每次都变，
   * 等于白做记忆化。稳住引用身份。
   */
  const buckets = useMemo(
    () => dynamics.data?.buckets ?? [],
    [dynamics.data],
  )

  const sourceName = useMemo(() => {
    if (!sourceId) return null
    return (
      sources.data?.find((item) => item.source_id === sourceId)?.name ?? sourceId
    )
  }, [sourceId, sources.data])

  const tracks = useMemo<TimeSeriesTrack[]>(
    () => [
      {
        key: 'first-discovered',
        label: '首次发现记录',
        tone: 'primary',
        values: buckets.map((bucket) => bucket.first_discovered_count),
        caption:
          '这一天我们第一次见到的岗位帖数量。时间轴锚点是候选记录的 first_discovered_at，也就是「我们何时抓到」，不是站点的发布时间。',
        height: 116,
      },
      {
        key: 'new-jobs',
        label: '落地为标准岗位',
        tone: 'job',
        values: buckets.map((bucket) => bucket.new_jobs_created),
        caption:
          '首次发现的记录里最终建成标准岗位的数量。和上一轨差三个数量级是常态，所以两轨各用各的刻度。',
        height: 84,
      },
      {
        key: 'runs',
        label: '采集运行次数（运维口径）',
        tone: 'muted',
        values: buckets.map((bucket) => bucket.run_count),
        caption:
          '放在这里只为解释上面两轨的空档：没跑采集的那天当然是零。这一轨衡量的是我们自己的调度，不是市场。',
        height: 64,
      },
    ],
    [buckets],
  )

  /*
   * 招聘帖到达量的轨道：一条来源一条轨。这里用的是 /dashboard/posting-trend，
   * 时间轴由 timeBasis 决定，和上面那张按采集运行分桶的图不是同一个口径。
   */
  const postingTracks = useMemo<TimeSeriesTrack[]>(() => {
    const data = postings.data
    if (!data) return []
    /*
     * 所有来源用同一个色。
     *
     * 这几条轨道量的是**同一件事**（每天多少条帖），只是按来源拆开——这是 small
     * multiples，身份由每条轨道自己的标题承担，不需要也不该再用颜色区分一遍。
     * 之前按 index 发色，第三、四个来源会拿到同一个灰，等于用颜色撒谎说它们是一类。
     */
    return data.sources.slice(0, 4).map((source) => ({
      key: source.source_id,
      label: source.source_name,
      tone: 'primary' as const,
      values: data.buckets.map((bucket) => bucket.by_source[source.source_id] ?? 0),
      caption: `窗口内共 ${formatInteger(source.total)} 条`,
      height: 84,
    }))
  }, [postings.data])

  const growthItems = useMemo(
    () => growth.data?.items ?? [],
    [growth.data],
  )
  const visibleGrowthItems = useMemo(
    () =>
      trendView === 'all'
        ? growthItems
        : growthItems.filter((item) => item.trend === trendView),
    [growthItems, trendView],
  )

  const growthLastPage = growth.data
    ? Math.max(1, Math.ceil(growth.data.total / growth.data.page_size))
    : 1

  function refreshAll() {
    setWindowAnchor(currentWindowAnchor())
    setRefreshToken((token) => token + 1)
  }

  function changeWindow(days: JobDynamicsWindowDays) {
    setWindowAnchor(currentWindowAnchor())
    setGrowthPage(1)
    setRecordPage(1)
    onFiltersChange({ windowDays: days, sourceId })
  }

  function changeSource(nextSourceId: string) {
    setGrowthPage(1)
    setRecordPage(1)
    onFiltersChange({ windowDays, sourceId: nextSourceId || undefined })
  }

  return (
    <div className="insight-board job-dynamics">
      <header className="insight-board__masthead">
        <div className="insight-board__identity">
          <h1 className="insight-board__title">岗位动态</h1>
          <p className="insight-board__lede">
            按时间窗观察岗位到达量、标准岗位的招聘份额变化，以及窗口内的跨站发现明细。
          </p>
          <p className="insight-board__stamp">
            <span>
              数据时间{' '}
              {dynamics.data ? formatDateTime(dynamics.data.as_of) : EM_DASH}
            </span>
            <span>
              时间窗 {formatDayLabel(timeWindow.from)} –{' '}
              {formatDayLabel(timeWindow.to)}（最近 {windowDays} 天）
            </span>
            <span>来源 {sourceName ?? '全部来源'}</span>
          </p>
        </div>

        <div className="insight-board__controls">
          <div
            className="insight-board__control"
            role="group"
            aria-label="统计窗口"
          >
            <span aria-hidden="true">窗口</span>
            <div className="insight-board__segmented">
              {jobDynamicsWindowChoices.map((days) => (
                <button
                  key={days}
                  type="button"
                  aria-pressed={windowDays === days}
                  onClick={() => changeWindow(days)}
                >
                  {days} 天
                </button>
              ))}
            </div>
          </div>

          <label className="insight-board__control">
            <span>来源</span>
            <select
              value={sourceId ?? ''}
              onChange={(event) => changeSource(event.target.value)}
            >
              <option value="">全部来源</option>
              {(sources.data ?? []).map((source) => (
                <option key={source.source_id} value={source.source_id}>
                  {source.name}
                </option>
              ))}
            </select>
          </label>

          <label className="insight-board__control">
            <span>领域</span>
            <select
              value={field}
              onChange={(event) => {
                setField(event.target.value)
                setGrowthPage(1)
              }}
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
              value={level}
              onChange={(event) => {
                setLevel(event.target.value)
                setGrowthPage(1)
              }}
            >
              <option value="">全部级别</option>
              {(facets.data?.by_level ?? []).map((entry) => (
                <option key={entry.level} value={entry.level}>
                  {levelLabel(entry.level)}
                </option>
              ))}
            </select>
          </label>

          <div className="insight-board__control-actions">
            <button className="rw-button" type="button" onClick={refreshAll}>
              <RefreshCw size={14} aria-hidden="true" />
              刷新
            </button>
            {onOpenDiscoveryRecords && (
              <button
                className="rw-button"
                type="button"
                onClick={onOpenDiscoveryRecords}
              >
                查看采集运行状况
                <ArrowUpRight size={14} aria-hidden="true" />
              </button>
            )}
          </div>
        </div>
      </header>

      {/*
        口径披露条。dynamics.scope 的七个字段过去一个都没被读过，页面却在标题下
        宣称「时区 Asia/Shanghai」——那是前端常量，不是服务端回执。这里把服务端
        真正用的分桶参数原样摆出来，读者才有办法判断图上的一根柱代表什么。
      */}
      <section
        className="job-dynamics__scope"
        aria-labelledby={`${idPrefix}-scope`}
      >
        <h2 className="insight-board__subhead" id={`${idPrefix}-scope`}>
          本页口径
        </h2>
        {dynamics.status === 'error' && (
          <PanelNotice tone="failure" lead="读取失败" onRetry={dynamics.reload}>
            {dynamics.error ?? '口径信息读取失败'}
          </PanelNotice>
        )}
        <dl className="insight-board__facts">
          <div>
            <dt>服务端窗口</dt>
            <dd>
              {scope
                ? `${formatDateTime(scope.from)} – ${formatDateTime(scope.to)}`
                : EM_DASH}
            </dd>
          </div>
          <div>
            <dt>分桶粒度 / 时区</dt>
            <dd>{scope ? `${scope.bucket} · ${scope.timezone}` : EM_DASH}</dd>
          </div>
          <div>
            <dt>来源筛选</dt>
            <dd>{scope ? (scope.source_id ?? '未限定（全部来源）') : EM_DASH}</dd>
          </div>
          <div>
            <dt>维护类运行</dt>
            <dd>
              {scope
                ? scope.include_maintenance
                  ? '已计入'
                  : '已排除'
                : EM_DASH}
            </dd>
          </div>
          <div>
            <dt>计入的运行类型</dt>
            <dd>
              {scope && scope.included_run_types.length > 0
                ? scope.included_run_types.join('、')
                : EM_DASH}
            </dd>
          </div>
        </dl>
        {/*
          本页有三条互不相同的时间轴，混起来读会得出相反的结论，所以在顶部一次性
          说清哪块用哪条。「按来源对比」用的是服务端的分组接口，不是前端逐个来源
          循环取数——那样每个来源的分母都不一样，拼出来的表看着像对比，实际不可比。
        */}
        <PanelNotice lead="本页有三条时间轴">
          <strong>岗位到达量</strong>按 <code>first_discovered_at</code> 分桶，
          是<strong>采集时间</strong>——我们何时抓到，不是站点何时发布。
          <strong>招聘帖到达量</strong>可以在「按发布时间」和「按采集时间」之间切换，
          前者只统计站点真的给了发布时间的帖子，覆盖率就写在那一节里。
          <strong>岗位增长</strong>按 <code>coalesce(published_at, collected_at)</code>
          取事件时间，站点不给发布时间时退化成我们的调度节奏。
          顶部的「来源」筛选是<strong>单选</strong>，只作用于到达量与明细流；
          跨来源比较请看下面的「按来源对比」，它由服务端按来源分组，各来源用自己的分母。
        </PanelNotice>
      </section>

      <Panel
        title="岗位到达量趋势"
        headingId={`${idPrefix}-arrivals`}
        source="GET /dashboard/dynamics（bucket=day，三条轨道各自独立刻度）"
        status={dynamics.status}
        error={dynamics.error}
        onRetry={dynamics.reload}
        meta={
          dynamics.data && (
            <span className="insight-board__panel-stats">
              首次发现{' '}
              {formatInteger(dynamics.data.records.first_discovered_count)} 条 ·
              新建岗位 {formatInteger(dynamics.data.runs.new_jobs_created)} 个 ·
              运行 {formatInteger(dynamics.data.runs.total)} 次
            </span>
          )
        }
      >
        {dynamics.data && (
          <TimeSeriesChart
            buckets={buckets}
            tracks={tracks}
            titleId={`${idPrefix}-arrivals-chart`}
          />
        )}
      </Panel>

      <Panel
        title="岗位增长排行"
        headingId={`${idPrefix}-growth`}
        source="GET /dashboard/role-growth（份额口径，等长基期对比）"
        status={growth.status}
        error={growth.error}
        onRetry={growth.reload}
        meta={
          growth.data && (
            <span className="insight-board__panel-stats">
              共 {formatInteger(growth.data.total)} 个岗位 · 本期{' '}
              {formatInteger(growth.data.current_total)} · 基期{' '}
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
              {formatDayLabel(growth.data.baseline_window.to)}。
              服务端按<strong>份额变化降序</strong>排列，所以涨得最多的在第一页、
              退潮最明显的在最后一页。
            </p>
            {/*
              红线：page_size 放开的同时必须把显著性口径摆出来。服务端做的是标准
              双比例 z 检验 + p<0.05，且没有多重比较校正——一次看 50 行时，纯靠
              运气越过 0.05 的行数会明显多于看 6 行时。
            */}
            <PanelNotice lead="读之前">
              统计的是<strong>招聘份额</strong>而不是绝对招聘量：分母是同筛选条件下的
              全体去重帖数，采集覆盖翻倍时份额不变。显著性未做多重比较校正，
              每行都独立跑一次 p&lt;0.05，一次列出的行数越多、假阳性越多，
              所以每行都带上了自己的 p 值。
            </PanelNotice>

            <div className="job-dynamics__toolbar">
              <div
                className="insight-board__control"
                role="group"
                aria-label="趋势切面"
              >
                <span aria-hidden="true">切面</span>
                <div className="insight-board__segmented">
                  {TREND_VIEWS.map((view) => (
                    <button
                      key={view.key}
                      type="button"
                      aria-pressed={trendView === view.key}
                      onClick={() => setTrendView(view.key)}
                    >
                      {view.label}
                    </button>
                  ))}
                </div>
              </div>

              <label className="insight-board__control">
                <span>每页</span>
                <select
                  value={growthPageSize}
                  onChange={(event) => {
                    setGrowthPageSize(Number(event.target.value))
                    setGrowthPage(1)
                  }}
                >
                  {GROWTH_PAGE_SIZE_CHOICES.map((size) => (
                    <option key={size} value={size}>
                      {size} 行
                    </option>
                  ))}
                </select>
              </label>

              <div className="insight-board__control-actions">
                <button
                  className="rw-button"
                  type="button"
                  disabled={growthPage <= 1}
                  onClick={() => setGrowthPage(1)}
                >
                  涨幅最大
                </button>
                <button
                  className="rw-button"
                  type="button"
                  disabled={growthPage >= growthLastPage}
                  onClick={() => setGrowthPage(growthLastPage)}
                >
                  跌幅最大
                </button>
              </div>
            </div>

            {trendView !== 'all' && (
              <p className="insight-board__source">
                切面只筛<strong>当前这一页已加载的 {growthItems.length} 行</strong>，
                不是全量统计——服务端没有按趋势筛选的参数，用分页结果反推全量会得出错误的总数。
              </p>
            )}

            {visibleGrowthItems.length === 0 ? (
              <p className="insight-board__empty">
                {growthItems.length === 0
                  ? '该时间范围内暂无可比较的岗位变化。'
                  : '当前页里没有属于该切面的岗位，换一页或切回「全部」。'}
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
                    {visibleGrowthItems.map((item) => {
                      const pValue = changePValueLabel(item)
                      return (
                        <tr key={item.job_id}>
                          <th scope="row">
                            {onOpenJob ? (
                              <button
                                className="job-dynamics__link"
                                type="button"
                                onClick={() => onOpenJob(item.job_id)}
                              >
                                {textOrDash(item.job_name)}
                              </button>
                            ) : (
                              textOrDash(item.job_name)
                            )}
                            <small>
                              {textOrDash(item.field)} · {levelLabel(item.level)}
                            </small>
                          </th>
                          <td>
                            <StatusPill
                              tone={item.trend === 'declining' ? 'warn' : 'idle'}
                            >
                              {TREND_LABELS[item.trend]}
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
                            {deltaPpLabel(item)}
                          </td>
                          <td className="insight-board__numeric">
                            {formatInteger(item.support_source_count)} /{' '}
                            {formatInteger(item.support_company_count)}
                          </td>
                          <td className="insight-board__numeric">
                            {item.change_significant ? '显著' : '不显著'}
                            {pValue && <small>{pValue}</small>}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}

            <div className="job-dynamics__pager">
              <button
                className="rw-button"
                type="button"
                disabled={growthPage <= 1}
                onClick={() => setGrowthPage((page) => Math.max(1, page - 1))}
              >
                上一页
              </button>
              <span>
                第 {growth.data.page} / {growthLastPage} 页
              </span>
              <button
                className="rw-button"
                type="button"
                disabled={!growth.data.has_next}
                onClick={() => setGrowthPage((page) => page + 1)}
              >
                下一页
              </button>
            </div>
          </>
        )}
      </Panel>

      <Panel
        title="跨站岗位明细流"
        headingId={`${idPrefix}-records`}
        source="GET /discovery-records（按 first_discovered_at 落在时间窗内）"
        status={records.status}
        error={records.error}
        onRetry={records.reload}
        meta={
          records.data && (
            <span className="insight-board__panel-stats">
              共 {formatInteger(records.data.total)} 条 · 每页{' '}
              {records.data.page_size}
            </span>
          )
        }
      >
        {records.data && (
          <>
            <form
              className="job-dynamics__toolbar"
              onSubmit={(event) => {
                event.preventDefault()
                setKeyword(keywordDraft.trim())
                setRecordPage(1)
              }}
            >
              <label className="insight-board__control">
                <span>岗位关键词</span>
                <input
                  type="search"
                  value={keywordDraft}
                  placeholder="按岗位标题筛选历史发现结果"
                  onChange={(event) => setKeywordDraft(event.target.value)}
                />
              </label>
              <div className="insight-board__control-actions">
                <button className="rw-button" type="submit">
                  筛选
                </button>
                {keyword && (
                  <button
                    className="rw-button"
                    type="button"
                    onClick={() => {
                      setKeywordDraft('')
                      setKeyword('')
                      setRecordPage(1)
                    }}
                  >
                    清除关键词
                  </button>
                )}
              </div>
            </form>
            {/* 红线：分页结果不得反推全量统计。 */}
            <p className="insight-board__source">
              这是逐条明细，不是统计口径：下面看到的是当前页的 {records.data.items.length}{' '}
              条记录，不要用它们去算「哪个站点占比最高」。关键词只筛历史发现结果，
              不是采集配置。
            </p>

            {records.data.items.length === 0 ? (
              <p className="insight-board__empty">
                该时间窗内没有符合条件的发现记录。
              </p>
            ) : (
              <div className="insight-board__scroller">
                <table>
                  <caption className="insight-board__visually-hidden">
                    窗口内的跨站发现记录
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">岗位</th>
                      <th scope="col">来源</th>
                      <th scope="col">状态</th>
                      <th scope="col">首次发现</th>
                      <th scope="col">站点发布时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    {records.data.items.map((record) => (
                      <tr key={record.candidate_id}>
                        <th scope="row">
                          {onOpenJob && record.job_id ? (
                            <button
                              className="job-dynamics__link"
                              type="button"
                              onClick={() => onOpenJob(record.job_id as string)}
                            >
                              {textOrDash(record.job_title)}
                            </button>
                          ) : (
                            textOrDash(record.job_title)
                          )}
                          <small>{textOrDash(record.location)}</small>
                        </th>
                        <td>{textOrDash(record.source_name)}</td>
                        <td>
                          <StatusPill
                            tone={
                              record.status === 'permanent_failed' ||
                              record.status === 'retryable_failed'
                                ? 'warn'
                                : 'idle'
                            }
                          >
                            {RECORD_STATUS_LABELS[record.status] ??
                              record.status}
                          </StatusPill>
                        </td>
                        <td className="insight-board__numeric">
                          {formatDateTime(record.first_discovered_at)}
                        </td>
                        <td className="insight-board__numeric">
                          {record.date_posted
                            ? formatDateTime(record.date_posted)
                            : '站点未提供'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <div className="job-dynamics__pager">
              <button
                className="rw-button"
                type="button"
                disabled={recordPage <= 1}
                onClick={() => setRecordPage((page) => Math.max(1, page - 1))}
              >
                上一页
              </button>
              <span>第 {records.data.page} 页</span>
              <button
                className="rw-button"
                type="button"
                disabled={!records.data.has_next}
                onClick={() => setRecordPage((page) => page + 1)}
              >
                下一页
              </button>
            </div>
          </>
        )}
      </Panel>

      <Panel
        title="招聘帖到达量（按来源）"
        headingId={`${idPrefix}-postings`}
        source="GET /dashboard/posting-trend"
        status={postings.status}
        error={postings.error}
        onRetry={postings.reload}
        meta={
          postings.data && (
            <div className="insight-board__control" role="group" aria-label="时间轴口径">
              <span aria-hidden="true">时间轴</span>
              <div className="insight-board__segmented">
                {TIME_BASIS_VIEWS.map((view) => (
                  <button
                    key={view.key}
                    type="button"
                    aria-pressed={timeBasis === view.key}
                    onClick={() => setTimeBasis(view.key)}
                  >
                    {view.label}
                  </button>
                ))}
              </div>
            </div>
          )
        }
      >
        {postings.data && (
          <>
            {/*
              口径披露从免责声明升级成覆盖率：读者现在能看到「按发布时间」这条轴
              到底丢掉了多少帖子，而不是只被告知「可能不准」。
            */}
            <PanelNotice
              lead={
                timeBasis === 'published' ? '按站点发布时间' : '按我们的采集时间'
              }
            >
              {timeBasis === 'published' ? (
                <>
                  只统计站点自己给了发布时间的帖子：窗口内{' '}
                  {formatFraction(postings.data.published_at_coverage)} 条，覆盖率{' '}
                  {postings.data.published_at_coverage.denominator > 0
                    ? formatPercent(postings.data.published_at_coverage.value)
                    : '不可用'}
                  。缺发布时间的那部分不在这条轴上，且未必是随机缺失。
                </>
              ) : (
                <>
                  按 <code>collected_at</code> 分桶，衡量的是我们何时抓到，不是站点何时发布。
                  同一批岗位在两条轴上的形状可以完全不同。
                </>
              )}
            </PanelNotice>
            {postingTracks.length === 0 ? (
              <p className="insight-board__empty">
                该时间窗内没有符合条件的招聘帖。
              </p>
            ) : (
              <TimeSeriesChart
                buckets={postings.data.buckets}
                tracks={postingTracks}
                titleId={`${idPrefix}-postings-chart`}
              />
            )}
            {postings.data.sources.length > 4 && (
              <p className="insight-board__source">
                共 {formatInteger(postings.data.sources.length)} 个来源，
                这里只画帖数最多的 4 个；其余来源的数字在下面的按来源对比表里。
              </p>
            )}
          </>
        )}
      </Panel>

      <Panel
        title="按来源对比"
        headingId={`${idPrefix}-by-source`}
        source="GET /dashboard/role-growth-by-source（各来源用自己的分母）"
        status={bySource.status}
        error={bySource.error}
        onRetry={bySource.reload}
        meta={
          bySource.data && (
            <span className="insight-board__panel-stats">
              {formatInteger(bySource.data.sources.length)} 个来源 ·{' '}
              {formatInteger(bySource.data.total_jobs)} 个可比较岗位
            </span>
          )
        }
      >
        {bySource.data && (
          <SourceComparison
            data={bySource.data}
            onOpenJob={onOpenJob}
            onOpenDataSource={onOpenDataSource}
          />
        )}
      </Panel>

      {facets.status === 'error' && (
        <PanelNotice tone="failure" lead="读取失败" onRetry={facets.reload}>
          领域与级别筛选项读取失败：{facets.error}。可以先按全部范围查看。
        </PanelNotice>
      )}
      {sources.status === 'error' && (
        <PanelNotice tone="failure" lead="读取失败" onRetry={sources.reload}>
          数据源列表读取失败：{sources.error}
          。来源筛选暂不可用，其余面板按全部来源统计。
        </PanelNotice>
      )}
      {dynamics.data && dynamics.data.buckets.length > 0 && (
        <p className="insight-board__source">
          窗口内共 {formatInteger(dynamics.data.buckets.length)} 个时间桶，
          采集运行成功率{' '}
          {dynamics.data.runs.success_rate.denominator > 0
            ? formatPercent(dynamics.data.runs.success_rate.value)
            : '不可用（窗口内没有采集运行）'}
          。运维口径的完整视图在「发现岗位记录」页。
        </p>
      )}
    </div>
  )
}
