import { useEffect, useMemo, useState } from 'react'
import { ApiRequestError } from '../../api/client'
import {
  getImportTasks,
  type ImportTaskPage,
} from '../imports/api'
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
import {
  buildImportDashboardSummary,
  dashboardTaskStatuses,
  dashboardTaskStatusLabels,
  getShare,
} from './importSummary'
import { getSuccessRateBand } from './successRate'
import { SuccessRateGauge } from './SuccessRateGauge'

type ResourceState<T> =
  | { status: 'loading' }
  | { status: 'success'; data: T }
  | { status: 'error'; message: string }

type DashboardState = {
  jobs: ResourceState<DashboardPageData<JobSummary>>
  skills: ResourceState<DashboardPageData<SkillSummary>>
  imports: ResourceState<ImportTaskPage>
}

type DashboardPageProps = {
  onOpenImports: () => void
}

type MetricCardProps = {
  icon: DashboardIconName
  label: string
  value: string
  detail: string
  tone?: 'default' | 'success' | 'warning' | 'danger' | 'info'
  status: ResourceState<unknown>['status']
}

function getSuccessRateMetricTone(
  value: number | null | undefined,
): MetricCardProps['tone'] {
  const band = getSuccessRateBand(value)

  if (band === 'low') {
    return 'danger'
  }

  if (band === 'medium') {
    return 'warning'
  }

  if (band === 'good') {
    return 'info'
  }

  if (band === 'excellent') {
    return 'success'
  }

  return 'default'
}

const initialState: DashboardState = {
  jobs: { status: 'loading' },
  skills: { status: 'loading' },
  imports: { status: 'loading' },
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
    return `${error.message}（${error.code}）`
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

function MetricCard({
  icon,
  label,
  value,
  detail,
  tone = 'default',
  status,
}: MetricCardProps) {
  return (
    <article
      className={`dashboard-metric dashboard-metric--${tone}`}
      aria-busy={status === 'loading'}
    >
      <div className="dashboard-metric__heading">
        <span className="dashboard-metric__icon">
          <DashboardIcon name={icon} />
        </span>
        <span>{label}</span>
      </div>
      <strong>{status === 'loading' ? '…' : value}</strong>
      <p>{status === 'error' ? '数据暂不可用' : detail}</p>
    </article>
  )
}

export function DashboardPage({
  onOpenImports,
}: DashboardPageProps) {
  const [requestVersion, setRequestVersion] = useState(0)
  const [state, setState] = useState<DashboardState>(initialState)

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
    ]).then(([jobs, skills, imports]) => {
      if (controller.signal.aborted) {
        return
      }

      setState({
        jobs: toResourceState(jobs),
        skills: toResourceState(skills),
        imports: toResourceState(imports),
      })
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

  const serviceErrors = [
    ['岗位列表', state.jobs],
    ['技能列表', state.skills],
    ['导入任务', state.imports],
  ].flatMap(([label, resource]) =>
    typeof resource === 'object' &&
    resource.status === 'error'
      ? [{ label: String(label), message: resource.message }]
      : [],
  )

  const itemSuccessRate = importSummary?.itemSuccessRate
  const abnormalCount = importSummary?.abnormalTasks.length ?? 0

  return (
    <section
      className="workspace-page dashboard-page"
      aria-labelledby="dashboard-heading"
    >
      <header className="workspace-page__header dashboard-page__header">
        <div>
          <p>运营概览</p>
          <h2 id="dashboard-heading">Dashboard</h2>
          <p>汇总岗位资产、技能资产与导入链路的实时状态。</p>
        </div>
        <button
          className="dashboard-refresh"
          type="button"
          onClick={reloadDashboard}
        >
          刷新数据
        </button>
      </header>

      <div className="dashboard-metric-grid" aria-label="核心指标">
        <MetricCard
          icon="jobs"
          label="岗位条目"
          value={getMetricValue(state.jobs, (data) => String(data.total))}
          detail="岗位库当前总量"
          status={state.jobs.status}
        />
        <MetricCard
          icon="skills"
          label="技能条目"
          value={getMetricValue(state.skills, (data) => String(data.total))}
          detail="技能库当前总量"
          status={state.skills.status}
        />
        <MetricCard
          icon="quality"
          label="JD 条目成功率"
          value={
            itemSuccessRate === null || itemSuccessRate === undefined
              ? '—'
              : `${itemSuccessRate}%`
          }
          detail={
            importSummary
              ? `已完成任务成功 ${importSummary.completedSuccessfulCount}/${importSummary.completedAcceptedCount} 条`
              : '等待导入任务数据'
          }
          tone={
            getSuccessRateMetricTone(itemSuccessRate)
          }
          status={state.imports.status}
        />
        <MetricCard
          icon="alert"
          label="异常任务"
          value={getMetricValue(state.imports, () => String(abnormalCount))}
          detail="失败状态或含失败、拒绝条目"
          tone={abnormalCount > 0 ? 'danger' : 'success'}
          status={state.imports.status}
        />
      </div>

      {serviceErrors.length > 0 && (
        <div className="dashboard-service-alert" role="alert">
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
          >
            重新加载
          </button>
        </div>
      )}

      <div className="dashboard-content-grid">
        <section className="workspace-panel dashboard-import-health">
          <div className="dashboard-panel-heading">
            <div>
              <h3>导入质量</h3>
              <p>根据最近最多 100 条任务的真实条目计数计算。</p>
            </div>
            <button type="button" onClick={onOpenImports}>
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
              <p>按更新时间展示任务状态与条目处理结果。</p>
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
                {importSummary.recentTasks.map((task) => (
                  <li key={task.task_id}>
                    <div className="dashboard-task-list__identity">
                      <strong>岗位 JD 导入</strong>
                      <code>{task.task_id}</code>
                      <small>
                        数据源：<code>{task.source_id}</code>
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
                ))}
              </ul>
            ))}
        </section>
      </div>

      <section className="workspace-panel dashboard-status-overview">
        <div className="dashboard-panel-heading">
          <div>
            <h3>任务状态分布</h3>
            <p>反映当前加载任务样本中的执行状态。</p>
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

      <section className="workspace-panel dashboard-service-state">
        <div className="dashboard-panel-heading">
          <div>
            <h3>数据服务状态</h3>
            <p>单个服务失败不会影响其余指标。</p>
          </div>
        </div>
        <div className="dashboard-service-list">
          {[
            ['岗位列表', '/jobs', 'jobs', state.jobs.status] as const,
            ['技能列表', '/skills', 'skills', state.skills.status] as const,
            ['导入任务', '/imports', 'imports', state.imports.status] as const,
          ].map(([label, path, icon, status]) => (
            <div className="dashboard-service-item" key={path}>
              <span className="dashboard-service-item__icon">
                <DashboardIcon name={icon} />
              </span>
              <span className="dashboard-service-item__identity">
                <strong>{label}</strong>
                <code>{path}</code>
              </span>
              <span
                className={
                  'dashboard-service-item__state ' +
                  `dashboard-service-item__state--${status}`
                }
              >
                <i aria-hidden="true" />
                {status === 'loading'
                  ? '检查中'
                  : status === 'success'
                    ? '正常'
                    : '异常'}
              </span>
            </div>
          ))}
        </div>
      </section>
    </section>
  )
}
