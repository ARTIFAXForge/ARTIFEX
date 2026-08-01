import { useEffect, useMemo, useState } from 'react'
import {
  ApiRequestError,
  formatApiRequestError,
} from '../../api/client'
import {
  getAllDataSources,
  type DataSource,
} from '../data-sources/api'
import {
  buildDataSourceNameMap,
  resolveDataSourceName,
} from '../data-sources/dataSourceNames'
import {
  getDependencyHealth,
  type DependencyHealthData,
} from '../health/api'
import {
  getImportTasks,
  type ImportTaskPage,
} from '../imports/api'
import {
  canContinueTaskPolling,
  getTaskPollingDelay,
  hasActiveImportTasks,
} from '../imports/polling'
import {
  getDashboardJobs,
  getDashboardSkills,
  type DashboardPageData,
  type JobSummary,
  type SkillSummary,
} from './api'
import {
  DashboardIcon,
  type DashboardIconName,
} from './DashboardIcon'
import { DashboardOrbitalBackdrop } from './DashboardOrbitalBackdrop'
import { DashboardServiceState } from './DashboardServiceState'
import {
  buildImportDashboardSummary,
  dashboardTaskStatuses,
  dashboardTaskStatusLabels,
  getShare,
} from './importSummary'
import { SuccessRateGauge } from './SuccessRateGauge'
import type { ResourceState } from './types'
import './DashboardPage.css'

type DashboardState = {
  jobs: ResourceState<DashboardPageData<JobSummary>>
  skills: ResourceState<DashboardPageData<SkillSummary>>
  imports: ResourceState<ImportTaskPage>
  dependencies: ResourceState<DependencyHealthData>
  dataSources: ResourceState<DataSource[]>
}

type DashboardPageProps = {
  onNavigate: (destination: DashboardDestination) => void
}

type DashboardDestination =
  | 'data-sources'
  | 'fields'
  | 'imports'
  | 'jobs'
  | 'reviews'

type DashboardGuideStep = {
  label: string
  eyebrow: string
  title: string
  description: string
  actionLabel: string
  destination: DashboardDestination
  icon: DashboardIconName
}

const dashboardGuideSteps: DashboardGuideStep[] = [
  {
    label: '接入数据源',
    eyebrow: 'DATA FOUNDATION',
    title: '连接可信的岗位数据源',
    description:
      '配置来源、信任等级与使用范围，为岗位数据治理建立可追溯的起点。',
    actionLabel: '管理数据源',
    destination: 'data-sources',
    icon: 'jobs',
  },
  {
    label: '导入岗位 JD',
    eyebrow: 'IMPORT PIPELINE',
    title: '创建岗位 JD 导入任务',
    description:
      '统一接收多源岗位描述，持续跟踪任务状态、处理进度与异常条目。',
    actionLabel: '创建导入任务',
    destination: 'imports',
    icon: 'imports',
  },
  {
    label: '沉淀技能证据',
    eyebrow: 'SKILL EVIDENCE',
    title: '把岗位语言转化为技能证据',
    description:
      '通过领域归一和证据追踪，让每一项技能都能回到真实岗位语境。',
    actionLabel: '查看领域字典',
    destination: 'fields',
    icon: 'skills',
  },
  {
    label: '审核与发布',
    eyebrow: 'QUALITY REVIEW',
    title: '完成人工复核与质量闭环',
    description:
      '集中处理待确认内容与异常结果，让发布后的岗位和技能数据更可信。',
    actionLabel: '进入审核中心',
    destination: 'reviews',
    icon: 'quality',
  },
]

const initialState: DashboardState = {
  jobs: { status: 'loading' },
  skills: { status: 'loading' },
  imports: { status: 'loading' },
  dependencies: { status: 'loading' },
  dataSources: { status: 'loading' },
}

const dashboardStatusIcons = {
  pending: 'pending',
  running: 'running',
  succeeded: 'succeeded',
  failed: 'failed',
  cancelled: 'cancelled',
} satisfies Record<
  (typeof dashboardTaskStatuses)[number],
  DashboardIconName
>

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return formatApiRequestError(error)
  }

  if (error instanceof TypeError) {
    return '无法连接服务，请确认共享 Mock 或后端已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '加载数据时发生未知错误'
}

function toResourceState<T>(
  result: PromiseSettledResult<T>,
): ResourceState<T> {
  if (result.status === 'fulfilled') {
    return { status: 'success', data: result.value }
  }

  return {
    status: 'error',
    message: getErrorMessage(result.reason),
  }
}

function formatDateTime(value: string): string {
  const date = new Date(value)

  if (Number.isNaN(date.getTime())) {
    return value
  }

  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

function getMetricValue<T>(
  state: ResourceState<T>,
  value: (data: T) => string,
): string {
  return state.status === 'success' ? value(state.data) : '—'
}

export function DashboardPage({
  onNavigate,
}: DashboardPageProps) {
  const [requestVersion, setRequestVersion] = useState(0)
  const [state, setState] = useState<DashboardState>(initialState)
  const [activeGuideStep, setActiveGuideStep] = useState(0)

  function reloadDashboard() {
    setState(initialState)
    setRequestVersion((version) => version + 1)
  }

  useEffect(() => {
    const controller = new AbortController()

    void Promise.allSettled([
      getDashboardJobs(controller.signal),
      getDashboardSkills(controller.signal),
      getImportTasks({
        page: 1,
        pageSize: 100,
        signal: controller.signal,
      }),
      getDependencyHealth(controller.signal),
    ]).then(([jobs, skills, imports, dependencies]) => {
      if (controller.signal.aborted) {
        return
      }

      setState((currentState) => ({
        ...currentState,
        jobs: toResourceState(jobs),
        skills: toResourceState(skills),
        imports: toResourceState(imports),
        dependencies: toResourceState(dependencies),
      }))
    })

    void getAllDataSources(controller.signal)
      .then((dataSources) => {
        if (controller.signal.aborted) {
          return
        }

        setState((currentState) => ({
          ...currentState,
          dataSources: { status: 'success', data: dataSources },
        }))
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return
        }

        setState((currentState) => ({
          ...currentState,
          dataSources: {
            status: 'error',
            message: getErrorMessage(error),
          },
        }))
      })

    return () => {
      controller.abort()
    }
  }, [requestVersion])

  const importSummary = useMemo(() => {
    if (state.imports.status !== 'success') {
      return null
    }

    return buildImportDashboardSummary(state.imports.data.items)
  }, [state.imports])

  const shouldPollImports =
    state.imports.status === 'success' &&
    hasActiveImportTasks(state.imports.data.items)

  useEffect(() => {
    if (!shouldPollImports) {
      return
    }

    const controller = new AbortController()
    let timerId: number | null = null
    let failureCount = 0
    let refreshInProgress = false

    const clearScheduledRefresh = () => {
      if (timerId !== null) {
        window.clearTimeout(timerId)
        timerId = null
      }
    }

    const scheduleRefresh = () => {
      clearScheduledRefresh()

      if (
        controller.signal.aborted ||
        document.visibilityState !== 'visible' ||
        !canContinueTaskPolling(failureCount)
      ) {
        return
      }

      timerId = window.setTimeout(() => {
        timerId = null
        void refreshImports()
      }, getTaskPollingDelay(failureCount))
    }

    async function refreshImports() {
      if (
        controller.signal.aborted ||
        refreshInProgress ||
        document.visibilityState !== 'visible'
      ) {
        return
      }

      refreshInProgress = true
      let shouldScheduleNext = false

      try {
        const imports = await getImportTasks({
          page: 1,
          pageSize: 100,
          signal: controller.signal,
        })

        if (controller.signal.aborted) {
          return
        }

        failureCount = 0
        shouldScheduleNext = hasActiveImportTasks(imports.items)
        setState((currentState) => ({
          ...currentState,
          imports: { status: 'success', data: imports },
        }))
      } catch (error: unknown) {
        if (controller.signal.aborted) {
          return
        }

        failureCount += 1
        shouldScheduleNext = canContinueTaskPolling(failureCount)

        if (!shouldScheduleNext) {
          setState((currentState) => ({
            ...currentState,
            imports: {
              status: 'error',
              message: `自动刷新已暂停：${getErrorMessage(error)}`,
            },
          }))
        }
      } finally {
        refreshInProgress = false

        if (shouldScheduleNext) {
          scheduleRefresh()
        }
      }
    }

    const handleVisibilityChange = () => {
      if (document.visibilityState !== 'visible') {
        clearScheduledRefresh()
        return
      }

      if (!refreshInProgress) {
        clearScheduledRefresh()
        void refreshImports()
      }
    }

    scheduleRefresh()
    document.addEventListener(
      'visibilitychange',
      handleVisibilityChange,
    )

    return () => {
      clearScheduledRefresh()
      controller.abort()
      document.removeEventListener(
        'visibilitychange',
        handleVisibilityChange,
      )
    }
  }, [shouldPollImports])

  const dataSourceNames = useMemo(
    () =>
      state.dataSources.status === 'success'
        ? buildDataSourceNameMap(state.dataSources.data)
        : new Map<string, string>(),
    [state.dataSources],
  )

  const serviceErrors = [
    ['岗位列表', state.jobs],
    ['技能列表', state.skills],
    ['导入任务', state.imports],
    ['依赖健康', state.dependencies],
    ['数据源列表', state.dataSources],
  ].flatMap(([label, resource]) =>
    typeof resource === 'object' &&
    resource.status === 'error'
      ? [{ label: String(label), message: resource.message }]
      : [],
  )

  const itemSuccessRate = importSummary?.itemSuccessRate
  const abnormalCount = importSummary?.abnormalTasks.length ?? 0
  const activeGuide = dashboardGuideSteps[activeGuideStep]
  const isDashboardLoading = Object.values(state).some(
    (resource) => resource.status === 'loading',
  )
  const dataSourceTotal = getMetricValue(
    state.dataSources,
    (data) => String(data.length),
  )
  const jobTotal = getMetricValue(
    state.jobs,
    (data) => String(data.total),
  )
  const skillTotal = getMetricValue(
    state.skills,
    (data) => String(data.total),
  )
  const successRateLabel =
    itemSuccessRate === null || itemSuccessRate === undefined
      ? '—'
      : `${itemSuccessRate}%`
  const importStatusLabel =
    state.imports.status === 'loading'
      ? '正在加载'
      : state.imports.status === 'error'
        ? '数据暂不可用'
        : shouldPollImports
          ? '自动刷新中'
          : '最近已同步'

  return (
    <section
      className="workspace-page dashboard-page"
      aria-labelledby="dashboard-heading"
    >
      <DashboardOrbitalBackdrop />

      <header className="dashboard-welcome-heading">
        <div>
          <p lang="en">ARTIFEX WORKSPACE</p>
          <h1 id="dashboard-heading">欢迎使用 ARTIFEX 工作台</h1>
          <span>
            统一接入岗位 JD，沉淀可追溯的技能证据，并持续完成质量审核。
          </span>
        </div>
        <button
          className="dashboard-welcome-heading__refresh"
          type="button"
          onClick={reloadDashboard}
          disabled={isDashboardLoading}
          aria-busy={isDashboardLoading}
        >
          <DashboardIcon name="running" />
          {isDashboardLoading ? '刷新中…' : '刷新实时数据'}
        </button>
      </header>

      <section
        className="dashboard-guide-card"
        aria-labelledby="dashboard-guide-heading"
      >
        <header className="dashboard-guide-card__heading">
          <div>
            <p>快速开始</p>
            <h2 id="dashboard-guide-heading">四步构建能力图谱</h2>
          </div>
          <small>
            {String(activeGuideStep + 1).padStart(2, '0')} / 04
          </small>
        </header>

        <ol className="dashboard-guide-stepper">
          {dashboardGuideSteps.map((step, index) => (
            <li
              key={step.label}
              data-state={
                activeGuideStep === index ? 'active' : 'idle'
              }
            >
              <button
                type="button"
                aria-current={
                  activeGuideStep === index ? 'step' : undefined
                }
                aria-controls="dashboard-guide-active-detail"
                onClick={() => {
                  setActiveGuideStep(index)
                }}
              >
                <span className="dashboard-guide-stepper__icon">
                  <DashboardIcon name={step.icon} />
                </span>
                <span className="dashboard-guide-stepper__copy">
                  <small>
                    STEP {String(index + 1).padStart(2, '0')}
                  </small>
                  <strong>{step.label}</strong>
                </span>
              </button>
            </li>
          ))}
        </ol>

        <div
          className="dashboard-guide-detail"
          id="dashboard-guide-active-detail"
        >
          <span className="dashboard-guide-detail__icon">
            <DashboardIcon name={activeGuide.icon} />
          </span>
          <div
            className="dashboard-guide-detail__copy"
            aria-live="polite"
            aria-atomic="true"
          >
            <p>{activeGuide.eyebrow}</p>
            <h3 id="dashboard-guide-active-title">
              {activeGuide.title}
            </h3>
            <span>{activeGuide.description}</span>
          </div>
          <button
            type="button"
            onClick={() => {
              onNavigate(activeGuide.destination)
            }}
          >
            {activeGuide.actionLabel}
            <span aria-hidden="true">→</span>
          </button>
        </div>
      </section>

      <section
        className="dashboard-core-section"
        aria-labelledby="dashboard-core-heading"
        aria-busy={isDashboardLoading}
      >
        <header className="dashboard-section-heading">
          <div>
            <p>实时概览</p>
            <h2 id="dashboard-core-heading">核心业务</h2>
          </div>
          <button
            type="button"
            onClick={() => {
              onNavigate('imports')
            }}
          >
            查看所有任务
            <span aria-hidden="true">→</span>
          </button>
        </header>

        <div className="dashboard-business-grid">
          <article className="dashboard-business-card dashboard-business-card--data">
            <div className="dashboard-business-card__visual">
              <span>
                <DashboardIcon name="jobs" />
              </span>
              <small>DATA FOUNDATION</small>
            </div>
            <div className="dashboard-business-card__body">
              <div className="dashboard-business-card__title">
                <div>
                  <p>岗位数据接入</p>
                  <h3>岗位数据资产</h3>
                </div>
                <span data-state={state.jobs.status}>
                  {state.jobs.status === 'loading'
                    ? '正在加载'
                    : state.jobs.status === 'error'
                      ? '暂不可用'
                      : '已同步'}
                </span>
              </div>
              <p>
                统一接入招聘网站、企业站点与人工数据，保留来源和信任等级。
              </p>
              <dl>
                <div>
                  <dt>岗位条目</dt>
                  <dd>{jobTotal}</dd>
                </div>
                <div>
                  <dt>数据源</dt>
                  <dd>{dataSourceTotal}</dd>
                </div>
              </dl>
              <button
                type="button"
                onClick={() => {
                  onNavigate('jobs')
                }}
              >
                查看岗位库
                <span aria-hidden="true">→</span>
              </button>
            </div>
          </article>

          <article className="dashboard-business-card dashboard-business-card--skills">
            <div className="dashboard-business-card__visual">
              <span>
                <DashboardIcon name="skills" />
              </span>
              <small>SKILL EVIDENCE</small>
            </div>
            <div className="dashboard-business-card__body">
              <div className="dashboard-business-card__title">
                <div>
                  <p>技能证据沉淀</p>
                  <h3>技能证据库</h3>
                </div>
                <span data-state={state.skills.status}>
                  {state.skills.status === 'loading'
                    ? '正在加载'
                    : state.skills.status === 'error'
                      ? '暂不可用'
                      : '已同步'}
                </span>
              </div>
              <p>
                从岗位 JD 中提取技能信号，完成领域归一并保留可解释证据。
              </p>
              <dl>
                <div>
                  <dt>技能条目</dt>
                  <dd>{skillTotal}</dd>
                </div>
                <div>
                  <dt>JD 成功率</dt>
                  <dd>{successRateLabel}</dd>
                </div>
              </dl>
              <button
                type="button"
                onClick={() => {
                  onNavigate('fields')
                }}
              >
                查看领域字典
                <span aria-hidden="true">→</span>
              </button>
            </div>
          </article>

          <article className="dashboard-business-card dashboard-business-card--quality">
            <div className="dashboard-business-card__visual">
              <span>
                <DashboardIcon name="quality" />
              </span>
              <small>QUALITY REVIEW</small>
            </div>
            <div className="dashboard-business-card__body">
              <div className="dashboard-business-card__title">
                <div>
                  <p>质量与审核</p>
                  <h3>数据质量运行</h3>
                </div>
                <span data-state={state.imports.status}>
                  {importStatusLabel}
                </span>
              </div>
              <p>
                跟踪任务异常、失败条目与人工复核，让发布结果持续可信。
              </p>
              <dl>
                <div>
                  <dt>JD 成功率</dt>
                  <dd>{successRateLabel}</dd>
                </div>
                <div>
                  <dt>异常任务</dt>
                  <dd>
                    {state.imports.status === 'success'
                      ? abnormalCount
                      : '—'}
                  </dd>
                </div>
              </dl>
              <button
                type="button"
                onClick={() => {
                  onNavigate('reviews')
                }}
              >
                进入审核中心
                <span aria-hidden="true">→</span>
              </button>
            </div>
          </article>
        </div>
      </section>

      {serviceErrors.length > 0 && (
        <div
          className="dashboard-service-alert"
          role="status"
          aria-live="polite"
        >
          <div>
            <strong>部分指标加载失败</strong>
            <ul>
              {serviceErrors.map((error) => (
                <li key={error.label}>
                  {error.label}：{error.message}
                </li>
              ))}
            </ul>
          </div>
          <button
            type="button"
            onClick={reloadDashboard}
            disabled={isDashboardLoading}
          >
            重新加载 Dashboard 数据
          </button>
        </div>
      )}

      <div className="dashboard-content-grid">
        <section className="workspace-panel dashboard-import-health">
          <div className="dashboard-panel-heading">
            <div>
              <h3>导入质量</h3>
              <p>根据最近最多 100 个任务的真实条目计数计算。</p>
            </div>
            <button
              type="button"
              onClick={() => {
                onNavigate('imports')
              }}
            >
              查看任务
            </button>
          </div>

          {state.imports.status === 'loading' && (
            <p role="status">正在加载导入质量……</p>
          )}

          {state.imports.status === 'error' && (
            <p className="dashboard-inline-error">
              导入任务服务不可用，暂时无法计算成功率。
            </p>
          )}

          {state.imports.status === 'success' && importSummary && (
            <>
              <div className="dashboard-rate">
                <SuccessRateGauge value={importSummary.itemSuccessRate} />
                <div className="dashboard-rate__detail">
                  <div>
                    <span>JD 条目成功率</span>
                    <small>仅统计已完成或失败任务中的已接收条目</small>
                  </div>
                  <ul className="dashboard-rate__legend" aria-label="成功率等级">
                    <li className="is-low"><i aria-hidden="true" />偏低 0–59%</li>
                    <li className="is-medium"><i aria-hidden="true" />一般 60–79%</li>
                    <li className="is-good"><i aria-hidden="true" />良好 80–89%</li>
                    <li className="is-excellent"><i aria-hidden="true" />优秀 90–100%</li>
                  </ul>
                  <p>
                    成功 {importSummary.completedSuccessfulCount} 条 / 已接收{' '}
                    {importSummary.completedAcceptedCount} 条；失败条目从分子中扣除。
                  </p>
                </div>
              </div>

              <dl className="dashboard-quality-metrics">
                <div>
                  <dt>任务样本</dt>
                  <dd>{importSummary.sampleSize}</dd>
                </div>
                <div>
                  <dt>已完成任务</dt>
                  <dd>{importSummary.completedTaskCount}</dd>
                </div>
                <div>
                  <dt>活动任务</dt>
                  <dd>{importSummary.activeCount}</dd>
                </div>
                <div>
                  <dt>累计接收 JD</dt>
                  <dd>{importSummary.acceptedCount}</dd>
                </div>
                <div>
                  <dt>失败条目</dt>
                  <dd>{importSummary.failedCount}</dd>
                </div>
                <div>
                  <dt>拒绝条目</dt>
                  <dd>{importSummary.rejectedCount}</dd>
                </div>
              </dl>

              <div className="dashboard-processing-overview">
                <div className="dashboard-processing-overview__heading">
                  <div>
                    <strong>已接收 JD 处理构成</strong>
                    <span>
                      已处理 {importSummary.processedCount} / 已接收{' '}
                      {importSummary.acceptedCount}
                    </span>
                  </div>
                  <strong>
                    {importSummary.acceptedCount === 0
                      ? '—'
                      : `${Math.round(
                          getShare(
                            importSummary.processedCount,
                            importSummary.acceptedCount,
                          ),
                        )}%`}
                  </strong>
                </div>
                <div
                  className="dashboard-processing-bar"
                  role="img"
                  aria-label={`成功处理 ${importSummary.successfulProcessedCount} 条，失败 ${importSummary.failedCount} 条，等待处理 ${importSummary.waitingItemCount} 条`}
                >
                  <span
                    className="dashboard-processing-bar__success"
                    style={{
                      width: `${getShare(
                        importSummary.successfulProcessedCount,
                        importSummary.acceptedCount,
                      )}%`,
                    }}
                  />
                  <span
                    className="dashboard-processing-bar__failed"
                    style={{
                      width: `${getShare(
                        importSummary.failedCount,
                        importSummary.acceptedCount,
                      )}%`,
                    }}
                  />
                  <span
                    className="dashboard-processing-bar__waiting"
                    style={{
                      width: `${getShare(
                        importSummary.waitingItemCount,
                        importSummary.acceptedCount,
                      )}%`,
                    }}
                  />
                </div>
                <ul className="dashboard-processing-legend">
                  <li>
                    <i className="is-success" aria-hidden="true" />
                    成功处理
                    <strong>{importSummary.successfulProcessedCount}</strong>
                  </li>
                  <li>
                    <i className="is-failed" aria-hidden="true" />
                    处理失败
                    <strong>{importSummary.failedCount}</strong>
                  </li>
                  <li>
                    <i className="is-waiting" aria-hidden="true" />
                    等待处理
                    <strong>{importSummary.waitingItemCount}</strong>
                  </li>
                </ul>
              </div>
            </>
          )}
        </section>

        <section className="workspace-panel dashboard-recent-tasks">
          <div className="dashboard-panel-heading">
            <div>
              <h3>最近导入任务</h3>
              <p>从最近最多 100 个任务中，按更新时间展示 5 项。</p>
            </div>
          </div>

          {state.imports.status === 'loading' && (
            <p role="status">正在加载最近任务……</p>
          )}

          {state.imports.status === 'error' && (
            <p className="dashboard-inline-error">
              最近任务暂不可用。
            </p>
          )}

          {state.imports.status === 'success' && importSummary &&
            (importSummary.recentTasks.length === 0 ? (
              <div className="dashboard-task-empty">
                <strong>暂无导入任务</strong>
                <span>创建 JD 导入任务后将在这里显示。</span>
              </div>
            ) : (
              <ul className="dashboard-task-list">
                {importSummary.recentTasks.map((task) => {
                  const sourceName = resolveDataSourceName(
                    dataSourceNames,
                    task.source_id,
                  )

                  return (
                    <li key={task.task_id}>
                      <div className="dashboard-task-list__identity">
                        <strong>岗位 JD 导入</strong>
                        <small>
                          数据源：{sourceName ?? '名称暂不可用'}
                        </small>
                      </div>
                      <div className="dashboard-task-list__state">
                        <span
                          className={
                            'import-task-status ' +
                            `import-task-status--${task.status}`
                          }
                        >
                          {dashboardTaskStatusLabels[task.status]}
                        </span>
                        <small>{formatDateTime(task.updated_at)}</small>
                        <small>
                          接收 {task.accepted_count} · 处理{' '}
                          {task.processed_count} · 失败 {task.failed_count}
                        </small>
                      </div>
                    </li>
                  )
                })}
              </ul>
            ))}
        </section>
      </div>

      <section className="workspace-panel dashboard-status-overview">
        <div className="dashboard-panel-heading">
          <div>
            <h3>任务状态分布</h3>
            <p>反映最近最多 100 个任务的执行状态。</p>
          </div>
        </div>

        {state.imports.status === 'loading' && (
          <p role="status">正在加载任务状态……</p>
        )}

        {state.imports.status === 'error' && (
          <p className="dashboard-inline-error">任务状态暂不可用。</p>
        )}

        {state.imports.status === 'success' && importSummary && (
          <ul className="dashboard-status-list" aria-label="导入任务状态统计">
            {dashboardTaskStatuses.map((status) => {
              const count = importSummary.statusCounts[status]
              const share = Math.round(
                getShare(count, importSummary.sampleSize),
              )

              return (
                <li
                  className={`dashboard-status-item dashboard-status-item--${status}`}
                  key={status}
                >
                  <span className="dashboard-status-item__icon">
                    <DashboardIcon name={dashboardStatusIcons[status]} />
                  </span>
                  <span className="dashboard-status-item__label">
                    <strong>{dashboardTaskStatusLabels[status]}</strong>
                    <small>占比 {share}%</small>
                  </span>
                  <span className="dashboard-status-item__count">
                    <strong>{count}</strong>
                    <small>项</small>
                  </span>
                </li>
              )
            })}
          </ul>
        )}
      </section>

      <DashboardServiceState
        businessServices={[
          { label: '岗位列表', path: '/jobs', icon: 'jobs', status: state.jobs.status },
          { label: '技能列表', path: '/skills', icon: 'skills', status: state.skills.status },
          { label: '导入任务', path: '/imports', icon: 'imports', status: state.imports.status },
        ]}
        dependencies={state.dependencies}
      />
    </section>
  )
}
