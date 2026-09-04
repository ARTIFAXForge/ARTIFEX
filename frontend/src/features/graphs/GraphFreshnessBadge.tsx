/**
 * 图谱新鲜度徽标。
 *
 * 它回答的是一个用户永远问不出口、但答错就会误判全局的问题：**我现在看的这张图，
 * 落后事实源（PostgreSQL）多少？** 图谱是 Neo4j 的投影，投影落后是常态，
 * 不说出来的话，用户会把「岗位改了但图上没改」读成「图上是对的」。
 *
 * 三态取自服务端：`fresh`（同版本）/ `lagging`（有待同步）/ `degraded`（有失败）。
 * `degraded` 时可以展开失败岗位清单 —— 那一刻用户需要的是「哪些岗位缺内容」，
 * 而不是一个只说「出错了」的红点。
 */

import { AlertTriangle, ChevronDown, ChevronRight } from 'lucide-react'
import { useState } from 'react'
import { useResource } from '../../api/resource.ts'
import { getGraphFreshness } from './api'
import { GraphApiErrorNotice } from './GraphApiErrorNotice.tsx'
import {
  describeFreshness,
  formatAbsoluteTime,
  formatCount,
  formatRelativeTime,
  freshnessLabels,
  freshnessPillModifiers,
} from './graphFormatting.ts'
import type { GraphFreshness, GraphProjectionFailure } from './types'
import './GraphFreshnessBadge.css'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'

export type GraphFreshnessBadgeProps = {
  /** 关掉自动取数（例如所在页面还没决定要不要显示它）。 */
  enabled?: boolean
  failureLimit?: number
  /** 可注入的“现在”，让相对时间在测试里可复现。 */
  now?: Date
}

export function GraphFreshnessBadge({
  enabled = true,
  failureLimit = 10,
  now,
}: GraphFreshnessBadgeProps) {
  const { english, locale, text } = useUiLanguage()
  const [expanded, setExpanded] = useState(false)

  const freshness = useResource(
    ['graphs', 'freshness', 'summary'],
    ({ signal }) => getGraphFreshness({}, signal),
    { enabled, staleTime: 30_000 },
  )

  /*
   * 失败清单是**另一个** query，而不是把 includeFailures 塞进上面那个 key：
   * 同一个 key 换参数会把条目重置成 undefined，展开的那一瞬间整块徽标会塌回
   * 「读取中」。分成两个条件查询之后，摘要一直在，清单单独加载。
   */
  const failures = useResource(
    ['graphs', 'freshness', 'failures', failureLimit],
    ({ signal }) => getGraphFreshness(
      { includeFailures: true, failureLimit },
      signal,
    ),
    { enabled: enabled && expanded, staleTime: 30_000 },
  )

  if (freshness.error !== undefined) {
    return (
      <GraphApiErrorNotice
        error={freshness.error}
        classifyOptions={{ resource: text('图谱新鲜度', 'graph freshness') }}
        onRetry={() => void freshness.refetch()}
      />
    )
  }

  const data = freshness.data

  if (data === undefined) {
    return (
      <p className="graph-freshness" aria-busy="true">
        <span className="rw-pill">{text('新鲜度读取中…', 'Loading freshness…')}</span>
      </p>
    )
  }

  const canExpand = data.overall === 'degraded' && data.failed_count > 0

  return (
    <section className="graph-freshness" aria-label={text('图谱新鲜度', 'Graph freshness')}>
      <p className="graph-freshness__summary">
        <span className={`rw-pill ${freshnessPillModifiers[data.overall]}`}>
          {english
            ? ({ fresh: 'Graph is in sync', lagging: 'Graph is behind', degraded: 'Sync failed' } as const)[data.overall]
            : freshnessLabels[data.overall]}
        </span>
        <span className="graph-freshness__detail">{describeFreshness(data, locale)}</span>
      </p>

      <dl className="graph-freshness__metrics">
        <FreshnessMetric label={text('最大版本落后', 'Maximum revision lag')} value={formatCount(data.max_revision_lag, locale)} />
        <FreshnessMetric
          label={text('最早待同步', 'Oldest pending')}
          value={formatRelativeTime(data.oldest_pending_since, now, locale)}
          title={formatAbsoluteTime(data.oldest_pending_since, locale)}
        />
        <FreshnessMetric
          label={text('最近同步', 'Last synced')}
          value={formatRelativeTime(data.last_synced_at, now, locale)}
          title={formatAbsoluteTime(data.last_synced_at, locale)}
        />
      </dl>

      {canExpand && (
        <button
          className="rw-button rw-button--quiet"
          type="button"
          aria-expanded={expanded}
          onClick={() => setExpanded((current) => !current)}
        >
          {expanded
            ? <ChevronDown size={15} aria-hidden="true" />
            : <ChevronRight size={15} aria-hidden="true" />}
          {expanded
            ? text('收起失败岗位', 'Hide failed jobs')
            : text(`查看 ${formatCount(data.failed_count)} 个同步失败的岗位`, `View ${formatCount(data.failed_count, locale)} failed jobs`)}
        </button>
      )}

      {expanded && (
        <FreshnessFailureDetails
          data={failures.data}
          error={failures.error}
          onRetry={() => void failures.refetch()}
        />
      )}

      {data.latest_snapshot && (
        <p className="graph-freshness__snapshot">
          {text('最近一份快照', 'Latest snapshot')} <code>{data.latest_snapshot.snapshot_id}</code>
          {text(`（${formatRelativeTime(data.latest_snapshot.created_at, now, locale)}）冻结的是那一刻的图，不会随本次同步变化。`, ` (${formatRelativeTime(data.latest_snapshot.created_at, now, locale)}) preserves the graph at that point and will not change with this sync.`)}
        </p>
      )}
    </section>
  )
}

function FreshnessFailureDetails({
  data,
  error,
  onRetry,
}: {
  data: GraphFreshness | undefined
  error: unknown
  onRetry: () => void
}) {
  const { text } = useUiLanguage()
  if (error === undefined) return <FreshnessFailureList failures={data?.failures} />
  return (
    <>
      <GraphApiErrorNotice
        error={error}
        classifyOptions={{ resource: text('失败岗位清单', 'failed job list') }}
        onRetry={onRetry}
      />
      {data !== undefined && <FreshnessFailureList failures={data.failures} />}
    </>
  )
}

type FreshnessMetricProps = {
  label: string
  value: string
  /** 相对时间旁边挂的绝对时刻，鼠标停留即可看到。 */
  title?: string
}

function FreshnessMetric({ label, value, title }: FreshnessMetricProps) {
  return (
    <div>
      <dt>{label}</dt>
      <dd title={title}>{value}</dd>
    </div>
  )
}

type FreshnessFailureListProps = {
  /** undefined 表示清单还在路上，空数组表示确实没有失败记录了。 */
  failures: GraphProjectionFailure[] | undefined
}

/**
 * 失败清单要给的是「哪个岗位、落后到第几版、还会不会自己好」，
 * 而不是一句「同步失败」。运维和用户据此判断要不要人工介入。
 */
function FreshnessFailureList({ failures }: FreshnessFailureListProps) {
  const { locale, text } = useUiLanguage()
  if (failures === undefined) {
    return (
      <ul className="graph-freshness__failures">
        <li className="graph-freshness__empty">{text('正在读取失败岗位清单……', 'Loading failed jobs…')}</li>
      </ul>
    )
  }

  if (failures.length === 0) {
    return (
      <ul className="graph-freshness__failures">
        <li className="graph-freshness__empty">
          {text('失败记录已经不在了 —— 多半是重试成功后被清掉的。', 'No failed records remain. They were likely cleared after a successful retry.')}
        </li>
      </ul>
    )
  }

  return (
    <ul className="graph-freshness__failures">
      {failures.map((failure) => (
        <li key={failure.resource_id}>
          <AlertTriangle size={14} aria-hidden="true" />
          <div>
            <code>{failure.resource_id}</code>
            <small>
              {text(
                `图上是第 ${formatCount(failure.synced_revision_no)} 版，事实源已到第 ${formatCount(failure.desired_revision_no)} 版 · 已重试 ${formatCount(failure.retry_count)} 次`,
                `Graph revision ${formatCount(failure.synced_revision_no, locale)}; source revision ${formatCount(failure.desired_revision_no, locale)} · ${formatCount(failure.retry_count, locale)} retries`,
              )}
              {/* 下次重试在未来，相对时间会算成「刚刚」，只能给绝对时刻。 */}
              {failure.next_retry_at
                ? text(` · 下次重试 ${formatAbsoluteTime(failure.next_retry_at, locale)}`, ` · Next retry ${formatAbsoluteTime(failure.next_retry_at, locale)}`)
                : ''}
            </small>
            {failure.last_error && <small>{failure.last_error}</small>}
          </div>
        </li>
      ))}
    </ul>
  )
}
