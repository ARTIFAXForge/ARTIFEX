import { useCallback, useId, useMemo, useState } from 'react'
import {
  FunnelRow,
  Panel,
  StackedBar,
  StatusPill,
  formatDateTime,
  formatFraction,
  formatInteger,
  formatPercent,
  hasComputableRatio,
  usePanel,
  type StackSegment,
} from '../../components/data-display/index.ts'
import {
  jobDynamicsWindowChoices,
  type JobDynamicsWindowDays,
} from '../../components/navigation/workspaceLocation.ts'
import { getDashboardDynamics } from '../dashboard-panorama/api.ts'
import './DiscoveryRecordsPage.css'

/*
 * 运维口径的汇总，从工作区概览搬下来。
 *
 * 搬迁理由：这些数字回答的是「我们自己的采集管线好不好」，和概览上「岗位总数」
 * 「质量评分」不是同一个口径，也和「岗位动态」页回答的「外部市场在发生什么」
 * 不是同一件事。它们的正确归宿是运行记录页——看完汇总，下面就是逐条运行。
 */

const DAY_MS = 24 * 60 * 60 * 1000
const WINDOW_ANCHOR_MS = 60 * 1000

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

function currentWindowAnchor(): number {
  return Math.ceil(Date.now() / WINDOW_ANCHOR_MS) * WINDOW_ANCHOR_MS
}

export type CollectionHealthSectionProps = {
  windowDays: JobDynamicsWindowDays
  sourceId?: string
  onWindowChange: (windowDays: JobDynamicsWindowDays) => void
}

export function CollectionHealthSection({
  windowDays,
  sourceId,
  onWindowChange,
}: CollectionHealthSectionProps) {
  const idPrefix = useId()
  const [windowAnchor, setWindowAnchor] = useState<number>(currentWindowAnchor)

  const timeWindow = useMemo(() => {
    const to = new Date(windowAnchor)
    const from = new Date(windowAnchor - windowDays * DAY_MS)
    return { from: from.toISOString(), to: to.toISOString() }
  }, [windowAnchor, windowDays])

  const load = useCallback(
    (signal: AbortSignal) =>
      getDashboardDynamics({ window: timeWindow, sourceId, signal }),
    [timeWindow, sourceId],
  )

  const dynamics = usePanel(load, windowAnchor)

  const backlogCounts = dynamics.data?.backlog.status_counts ?? {}

  const runStatusSegments: StackSegment[] = RUN_STATUS_ORDER.map((status) => ({
    key: status,
    label: RUN_STATUS_LABELS[status] ?? status,
    value: dynamics.data?.runs.by_status[status] ?? 0,
    tone: RUN_STATUS_TONES[status] ?? 'muted',
  }))

  const recordPipelineSegments: StackSegment[] = RECORD_PIPELINE_ORDER.map(
    (status) => ({
      key: status,
      label: RECORD_STATUS_LABELS[status] ?? status,
      value: dynamics.data?.records.status_counts[status] ?? 0,
      tone: RECORD_STATUS_TONES[status] ?? 'muted',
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

  return (
    <div className="insight-board collection-health">
      <Panel
        title="采集运行状况"
        headingId={`${idPrefix}-collection-health`}
        source="GET /dashboard/dynamics（bucket=day）"
        status={dynamics.status}
        error={dynamics.error}
        onRetry={dynamics.reload}
        meta={
          <div className="insight-board__control" role="group" aria-label="统计窗口">
            <span aria-hidden="true">窗口</span>
            <div className="insight-board__segmented">
              {jobDynamicsWindowChoices.map((days) => (
                <button
                  key={days}
                  type="button"
                  aria-pressed={windowDays === days}
                  onClick={() => {
                    setWindowAnchor(currentWindowAnchor())
                    onWindowChange(days)
                  }}
                >
                  {days} 天
                </button>
              ))}
            </div>
          </div>
        }
      >
        {dynamics.data && (
          <>
            <p className="insight-board__source">
              最近 {windowDays} 天 · 运行{' '}
              {formatInteger(dynamics.data.runs.total)} 次 · 分桶时区{' '}
              {dynamics.data.scope.timezone}（服务端）
              {dynamics.data.scope.include_maintenance
                ? ' · 已计入维护类运行'
                : ' · 已排除维护类运行'}
              {sourceId ? ' · 已限定单一来源' : ' · 全部来源'}
            </p>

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
                <h3 className="insight-board__subhead" id={`${idPrefix}-sources`}>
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
                  {formatInteger(dynamics.data.source_snapshot.registered_count)}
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

            {/*
              红线：快照与时间窗指标不混排。backlog 与 source_snapshot 都是截至
              as_of 的当前状态，不受 from/to 限制，所以必须单独标出来。
            */}
            <h3 className="insight-board__subhead">
              候选记录积压 · 共 {formatInteger(dynamics.data.backlog.total)} 条
            </h3>
            <p className="insight-board__source">
              积压与数据源覆盖是<strong>截至当前</strong>的快照，不受上面的时间窗限制。
            </p>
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
          </>
        )}
      </Panel>
    </div>
  )
}
