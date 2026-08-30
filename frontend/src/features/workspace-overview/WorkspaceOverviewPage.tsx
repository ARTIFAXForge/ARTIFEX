import {
  useEffect,
  useMemo,
  useState,
  type ChangeEvent,
  type ReactNode,
} from 'react'
import {
  ArrowRight,
  RefreshCw,
} from 'lucide-react'
import type { WorkspaceSection } from '../../components/navigation/navigationConfig'
import type { WorkspaceRole } from '../auth/api'
import {
  getPanoramaJobs,
  getPanoramaOverview,
  type PanoramaCategoryCount,
  type PanoramaJobListData,
  type PanoramaLevelCount,
  type PanoramaOverviewData,
  type PanoramaTopSkill,
} from './api'
import './WorkspaceOverviewPage.css'

type Loadable<T> =
  | { status: 'loading' }
  | { status: 'success'; value: T }
  | { status: 'error'; message: string }

type DashboardFilters = {
  field: string
  level: string
  category: string
}

type WorkspaceOverviewPageProps = {
  role: WorkspaceRole
  canRunAgent: boolean
  onNavigate: (section: WorkspaceSection) => void
  onOpenImportTask?: (taskId: string) => void
}

type BarDatum = {
  key: string
  label: string
  value: number
}

const emptyFilters: DashboardFilters = {
  field: '',
  level: '',
  category: '',
}

const numberFormatter = new Intl.NumberFormat('zh-CN')

const levelColors = [
  'var(--workspace-overview-accent)',
  'var(--n-700)',
  'var(--n-500)',
  'var(--n-300)',
  'var(--n-150)',
]

const levelLabels: Record<string, string> = {
  intern: '实习',
  junior: '初级',
  intermediate: '中级',
  senior: '高级',
  expert: '专家',
}

function formatNumber(value: number): string {
  return numberFormatter.format(value)
}

function formatLevel(level: string): string {
  return levelLabels[level] ?? level
}

function toPercent(value: number, total: number): number {
  if (!Number.isFinite(value) || !Number.isFinite(total) || total <= 0) {
    return 0
  }

  return Math.min(100, Math.max(0, Math.round((value / total) * 100)))
}

function isUnfiltered(filters: DashboardFilters): boolean {
  return !filters.field && !filters.level && !filters.category
}

function errorMessage(error: unknown): string {
  return error instanceof Error && error.message.trim()
    ? error.message
    : '暂时无法读取岗位全景，请稍后重试'
}

function Fact({
  label,
  state,
  select,
}: {
  label: string
  state: Loadable<PanoramaOverviewData>
  select: (value: PanoramaOverviewData) => number
}) {
  const value = state.status === 'success'
    ? formatNumber(select(state.value))
    : state.status === 'loading'
      ? '读取中'
      : '暂不可用'

  return (
    <div className="workspace-overview__fact" role="listitem">
      <span>{label}</span>
      <strong className={`workspace-overview__fact-value workspace-overview__fact-value--${state.status}`}>
        {value}
      </strong>
    </div>
  )
}

function PanelHeader({
  title,
  description,
  action,
  headingId,
}: {
  title: string
  description?: string
  action?: ReactNode
  headingId?: string
}) {
  return (
    <header className="workspace-overview__panel-header">
      <div>
        <h2 id={headingId}>{title}</h2>
        {description && <p>{description}</p>}
      </div>
      {action}
    </header>
  )
}

function PanelLoading({ label = '正在读取数据' }: { label?: string }) {
  return (
    <div className="workspace-overview__panel-loading" role="status">
      <span className="workspace-overview__skeleton workspace-overview__skeleton--wide" />
      <span className="workspace-overview__skeleton workspace-overview__skeleton--medium" />
      <span className="workspace-overview__skeleton workspace-overview__skeleton--short" />
      <span className="workspace-overview__sr-only">{label}</span>
    </div>
  )
}

function PanelError({
  message,
  onRetry,
}: {
  message: string
  onRetry: () => void
}) {
  return (
    <div className="workspace-overview__panel-message" role="alert">
      <p>{message}</p>
      <button type="button" onClick={onRetry}>
        <RefreshCw size={14} aria-hidden="true" />
        重试
      </button>
    </div>
  )
}

function PanelEmpty({ children }: { children: ReactNode }) {
  return <p className="workspace-overview__panel-empty">{children}</p>
}

function BarList({
  items,
  total,
  accentFirst = false,
  valueSuffix = '',
}: {
  items: BarDatum[]
  total: number
  accentFirst?: boolean
  valueSuffix?: string
}) {
  const maximum = Math.max(1, total, ...items.map((item) => item.value))

  return (
    <ol className="workspace-overview__bar-list">
      {items.map((item, index) => (
        <li key={item.key}>
          <span className="workspace-overview__bar-label">{item.label}</span>
          <span className="workspace-overview__bar-line" aria-hidden="true">
            <i
              className={accentFirst && index === 0 ? 'is-accent' : undefined}
              style={{ width: `${toPercent(item.value, maximum)}%` }}
            />
          </span>
          <strong>{formatNumber(item.value)}{valueSuffix}</strong>
        </li>
      ))}
    </ol>
  )
}

function LevelDistribution({ items }: { items: PanoramaLevelCount[] }) {
  const total = items.reduce((sum, item) => sum + item.job_count, 0)
  const slices = items.map((item, index) => {
    const share = total > 0 ? (item.job_count / total) * 100 : 0
    const sliceStart = total > 0
      ? (items
        .slice(0, index)
        .reduce((sum, previous) => sum + previous.job_count, 0) / total) * 100
      : 0
    return { item, index, share, start: sliceStart }
  })

  return (
    <div className="workspace-overview__level-layout">
      <div className="workspace-overview__donut" aria-hidden="true">
        <svg viewBox="0 0 42 42" focusable="false">
          <circle
            className="workspace-overview__donut-track"
            cx="21"
            cy="21"
            r="15"
            pathLength="100"
          />
          {slices.map(({ item, index, share, start: sliceStart }) => (
            <circle
              className="workspace-overview__donut-segment"
              key={item.level}
              cx="21"
              cy="21"
              r="15"
              pathLength="100"
              stroke={levelColors[index % levelColors.length]}
              strokeDasharray={`${share} ${100 - share}`}
              strokeDashoffset={-sliceStart}
            />
          ))}
        </svg>
      </div>
      <ul className="workspace-overview__legend" aria-label="岗位级别占比">
        {items.map((item, index) => (
          <li key={item.level}>
            <i
              style={{ background: levelColors[index % levelColors.length] }}
              aria-hidden="true"
            />
            <span>{formatLevel(item.level)}</span>
            <strong>{toPercent(item.job_count, total)}%</strong>
          </li>
        ))}
      </ul>
    </div>
  )
}

function TopSkillList({ items }: { items: PanoramaTopSkill[] }) {
  const maximum = Math.max(1, ...items.map((item) => item.demand_jobs))

  return (
    <ol className="workspace-overview__skill-list">
      {items.map((item, index) => (
        <li key={item.skill_id}>
          <span className="workspace-overview__rank">{index + 1}</span>
          <strong>{item.name}</strong>
          <span className="workspace-overview__skill-bar" aria-hidden="true">
            <i
              className={index === 0 ? 'is-accent' : undefined}
              style={{ width: `${toPercent(item.demand_jobs, maximum)}%` }}
            />
          </span>
          <span>{formatNumber(item.demand_jobs)} 岗位</span>
          <small>{item.avg_weight.toFixed(2)}</small>
        </li>
      ))}
    </ol>
  )
}

function TechnologyCoverage({
  items,
  totalJobs,
}: {
  items: PanoramaCategoryCount[]
  totalJobs: number
}) {
  return (
    <ol className="workspace-overview__coverage-list">
      {items.map((item, index) => {
        const percent = toPercent(item.job_count, totalJobs)
        return (
          <li key={item.category}>
            <span>{item.name}</span>
            <span className="workspace-overview__coverage-bar" aria-hidden="true">
              <i
                className={index === 0 ? 'is-accent' : undefined}
                style={{ width: `${percent}%` }}
              />
            </span>
            <strong>{percent}%</strong>
          </li>
        )
      })}
    </ol>
  )
}

export function WorkspaceOverviewPage({
  onNavigate,
}: WorkspaceOverviewPageProps) {
  const [filters, setFilters] = useState<DashboardFilters>(emptyFilters)
  const [filterOptions, setFilterOptions] = useState<PanoramaOverviewData | null>(null)
  const [overview, setOverview] = useState<Loadable<PanoramaOverviewData>>({
    status: 'loading',
  })
  const [jobs, setJobs] = useState<Loadable<PanoramaJobListData>>({
    status: 'loading',
  })
  const [loadVersion, setLoadVersion] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const requestFilters = {
      field: filters.field || undefined,
      level: filters.level || undefined,
      category: filters.category || undefined,
      signal: controller.signal,
    }

    void Promise.allSettled([
      getPanoramaOverview({ ...requestFilters, topN: 5 }),
      getPanoramaJobs({ ...requestFilters, page: 1, pageSize: 3 }),
    ]).then(([overviewResult, jobsResult]) => {
      if (controller.signal.aborted) return

      if (overviewResult.status === 'fulfilled') {
        setOverview({ status: 'success', value: overviewResult.value })
        if (isUnfiltered(filters)) {
          setFilterOptions(overviewResult.value)
        }
      } else {
        setOverview({
          status: 'error',
          message: errorMessage(overviewResult.reason),
        })
      }

      if (jobsResult.status === 'fulfilled') {
        setJobs({ status: 'success', value: jobsResult.value })
      } else {
        setJobs({
          status: 'error',
          message: errorMessage(jobsResult.reason),
        })
      }
    })

    return () => controller.abort()
  }, [filters, loadVersion])

  const overviewData = overview.status === 'success' ? overview.value : null
  const fieldBars = useMemo<BarDatum[]>(
    () => overviewData?.by_field.slice(0, 5).map((item) => ({
      key: item.field,
      label: item.name,
      value: item.job_count,
    })) ?? [],
    [overviewData],
  )

  const markLoading = () => {
    setOverview({ status: 'loading' })
    setJobs({ status: 'loading' })
  }

  const retry = () => {
    markLoading()
    setLoadVersion((version) => version + 1)
  }

  const updateFilter = (
    key: keyof DashboardFilters,
    event: ChangeEvent<HTMLSelectElement>,
  ) => {
    markLoading()
    setFilters((current) => ({ ...current, [key]: event.target.value }))
  }

  const resetFilters = () => {
    markLoading()
    setFilters(emptyFilters)
  }

  return (
    <section className="workspace-overview" aria-labelledby="workspace-overview-title">
      <header className="workspace-overview__hero">
        <div>
          <span className="workspace-overview__eyebrow">PANORAMA</span>
          <h1 id="workspace-overview-title">新一代信息技术岗位全景</h1>
          <p>从已发布岗位关系中观察领域、级别与技术栈需求</p>
        </div>
        <div className="workspace-overview__hero-actions">
          <span className="workspace-overview__read-only">只读聚合</span>
          <button
            className="workspace-overview__primary-action"
            type="button"
            onClick={() => onNavigate('jobs')}
          >
            查看岗位库
            <ArrowRight size={16} aria-hidden="true" />
          </button>
        </div>
      </header>

      <div className="workspace-overview__filters" aria-label="岗位全景筛选">
        <label>
          <span>领域</span>
          <select
            value={filters.field}
            disabled={!filterOptions}
            onChange={(event) => updateFilter('field', event)}
          >
            <option value="">全部领域</option>
            {filterOptions?.by_field.map((item) => (
              <option key={item.field} value={item.field}>{item.name}</option>
            ))}
          </select>
        </label>
        <label>
          <span>岗位级别</span>
          <select
            value={filters.level}
            disabled={!filterOptions}
            onChange={(event) => updateFilter('level', event)}
          >
            <option value="">全部级别</option>
            {filterOptions?.by_level.map((item) => (
              <option key={item.level} value={item.level}>{formatLevel(item.level)}</option>
            ))}
          </select>
        </label>
        <label>
          <span>技术栈</span>
          <select
            value={filters.category}
            disabled={!filterOptions}
            onChange={(event) => updateFilter('category', event)}
          >
            <option value="">全部技术栈</option>
            {filterOptions?.by_category.map((item) => (
              <option key={item.category} value={item.category}>{item.name}</option>
            ))}
          </select>
        </label>
        <button
          className="workspace-overview__reset"
          type="button"
          disabled={isUnfiltered(filters)}
          onClick={resetFilters}
        >
          重置筛选
        </button>
        <span className="workspace-overview__source-note">数据来自已发布岗位</span>
      </div>

      <div className="workspace-overview__facts" role="list" aria-label="岗位全景概况">
        <Fact label="岗位总量" state={overview} select={(value) => value.total_jobs} />
        <Fact label="技能点" state={overview} select={(value) => value.total_skills} />
        <Fact label="覆盖领域" state={overview} select={(value) => value.total_fields} />
        <Fact label="岗位级别" state={overview} select={(value) => value.total_levels} />
      </div>

      <div className="workspace-overview__analytics">
        <section className="workspace-overview__analysis-panel workspace-overview__analysis-panel--field">
          <PanelHeader title="岗位领域分布" description="按已发布岗位数排序" />
          {overview.status === 'loading' && <PanelLoading />}
          {overview.status === 'error' && <PanelError message={overview.message} onRetry={retry} />}
          {overviewData && fieldBars.length === 0 && <PanelEmpty>当前筛选下没有领域分布数据</PanelEmpty>}
          {fieldBars.length > 0 && (
            <BarList
              items={fieldBars}
              total={Math.max(...fieldBars.map((item) => item.value))}
              accentFirst
            />
          )}
        </section>

        <section className="workspace-overview__analysis-panel workspace-overview__analysis-panel--level">
          <PanelHeader title="岗位级别分布" />
          {overview.status === 'loading' && <PanelLoading />}
          {overview.status === 'error' && <PanelError message={overview.message} onRetry={retry} />}
          {overviewData && overviewData.by_level.length === 0 && <PanelEmpty>当前筛选下没有级别分布数据</PanelEmpty>}
          {overviewData && overviewData.by_level.length > 0 && (
            <LevelDistribution items={overviewData.by_level} />
          )}
        </section>

        <section className="workspace-overview__analysis-panel workspace-overview__analysis-panel--skills">
          <PanelHeader title="热门技能点" description="按需求岗位数排序" />
          {overview.status === 'loading' && <PanelLoading />}
          {overview.status === 'error' && <PanelError message={overview.message} onRetry={retry} />}
          {overviewData && overviewData.top_skills.length === 0 && <PanelEmpty>当前筛选下没有热门技能数据</PanelEmpty>}
          {overviewData && overviewData.top_skills.length > 0 && (
            <TopSkillList items={overviewData.top_skills.slice(0, 5)} />
          )}
        </section>

        <section className="workspace-overview__analysis-panel workspace-overview__analysis-panel--coverage">
          <PanelHeader title="技术栈覆盖" />
          {overview.status === 'loading' && <PanelLoading />}
          {overview.status === 'error' && <PanelError message={overview.message} onRetry={retry} />}
          {overviewData && overviewData.by_category.length === 0 && <PanelEmpty>当前筛选下没有技术栈覆盖数据</PanelEmpty>}
          {overviewData && overviewData.by_category.length > 0 && (
            <TechnologyCoverage
              items={overviewData.by_category.slice(0, 5)}
              totalJobs={overviewData.total_jobs}
            />
          )}
        </section>
      </div>

      {/*
        这块曾经是「岗位动态监测」的空壳：三个写死「待配置」的 disabled 控件、
        一张假图和三行「未接入」，一次请求都不发。它承诺的能力现在已经真实存在
        ——`/app/insights/job-dynamics` 读 `/dashboard/dynamics`、`/dashboard/posting-trend`
        与 `/dashboard/role-growth-by-source`，`/app/resources/data-sources` 管采集来源。
        首页只保留指路，真实数据留在各自的页面上，避免落地页多打三个聚合请求。
      */}
      <section className="workspace-overview__trend" aria-labelledby="workspace-overview-trend-title">
        <PanelHeader
          headingId="workspace-overview-trend-title"
          title="岗位动态"
          description="按时间窗观察岗位到达量、标准岗位招聘份额与各来源的贡献"
          action={(
            <button
              className="workspace-overview__text-action"
              type="button"
              onClick={() => onNavigate('job-dynamics')}
            >
              打开岗位动态
              <ArrowRight size={14} aria-hidden="true" />
            </button>
          )}
        />
        <div className="workspace-overview__trend-layout">
          <p className="workspace-overview__trend-lead">
            全景页只做已发布岗位的静态聚合。需求随时间怎么变、哪些来源在贡献增量、
            某一次发现运行拉到了什么，都在岗位动态页上按窗口和来源筛选查看。
          </p>
          <div className="workspace-overview__trend-actions">
            <button
              className="workspace-overview__text-action"
              type="button"
              onClick={() => onNavigate('data-sources')}
            >
              管理采集来源
              <ArrowRight size={14} aria-hidden="true" />
            </button>
            <button
              className="workspace-overview__text-action"
              type="button"
              onClick={() => onNavigate('discovery-records')}
            >
              查看发现岗位记录
              <ArrowRight size={14} aria-hidden="true" />
            </button>
          </div>
        </div>
      </section>

      <section className="workspace-overview__jobs" aria-labelledby="workspace-overview-jobs-title">
        <PanelHeader
          headingId="workspace-overview-jobs-title"
          title="代表岗位"
          action={(
            <button
              className="workspace-overview__text-action"
              type="button"
              onClick={() => onNavigate('jobs')}
            >
              查看全部岗位
              <ArrowRight size={14} aria-hidden="true" />
            </button>
          )}
        />
        {jobs.status === 'loading' && <PanelLoading label="正在读取代表岗位" />}
        {jobs.status === 'error' && <PanelError message={jobs.message} onRetry={retry} />}
        {jobs.status === 'success' && jobs.value.items.length === 0 && (
          <PanelEmpty>当前筛选下没有代表岗位</PanelEmpty>
        )}
        {jobs.status === 'success' && jobs.value.items.length > 0 && (
          <div className="workspace-overview__table-wrap">
            <table>
              <thead>
                <tr>
                  <th>岗位</th>
                  <th>领域</th>
                  <th>级别</th>
                  <th>核心技能</th>
                  <th>技能数</th>
                </tr>
              </thead>
              <tbody>
                {jobs.value.items.map((job) => (
                  <tr key={job.job_id}>
                    <td data-label="岗位"><strong>{job.name}</strong></td>
                    <td data-label="领域">{job.field_name}</td>
                    <td data-label="级别">{formatLevel(job.level)}</td>
                    <td data-label="核心技能">
                      <div className="workspace-overview__skill-tags">
                        {job.top_skills.slice(0, 3).map((skill) => (
                          <span key={skill.skill_id}>{skill.name}</span>
                        ))}
                      </div>
                    </td>
                    <td data-label="技能数">{formatNumber(job.skill_count)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </section>
  )
}
