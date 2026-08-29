import { useMemo, useState } from 'react'
import type { AgentSessionSummary } from '../agent/types'
import {
  describeSessionMeta,
  getAgentSessionTitle,
  getAgentTaskDotKind,
  groupAgentSessions,
} from './workbenchLogic'

export type DataSourceHealth = {
  total: number
  active: number
  lastSyncedAt: string | null
  /** Newest-last activity samples; drives the collection bar chart. */
  samples: number[]
}

export type TaskTrackProps = {
  sessions: AgentSessionSummary[]
  activeSessionId: string | null
  isLoading: boolean
  error: string | null
  hasMore: boolean
  isLoadingMore: boolean
  canRunAgent: boolean
  /** Server-owned reason new Runs are refused right now, if any. */
  runtimeBlockedReason: string | null
  dataSources: DataSourceHealth | null
  onSelect: (session: AgentSessionSummary) => void
  onNewTask: () => void
  onLoadMore: () => void
  onRetry: () => void
}

function formatSyncedAt(value: string | null): string {
  if (!value) return '尚未同步'
  const parsed = Date.parse(value)
  if (!Number.isFinite(parsed)) return '尚未同步'
  const minutes = Math.floor((Date.now() - parsed) / 60_000)
  if (minutes < 1) return '刚刚同步'
  if (minutes < 60) return `${minutes} 分钟前同步`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} 小时前同步`
  return `${Math.floor(hours / 24)} 天前同步`
}

/**
 * The design draws ten bars. With fewer real samples we draw fewer bars rather
 * than padding the chart with invented activity.
 */
function barHeights(samples: number[]): number[] {
  if (samples.length === 0) return []
  const peak = Math.max(...samples, 1)
  return samples
    .slice(-10)
    .map((value) => Math.max(2, Math.round((value / peak) * 14)))
}

function barTone(height: number): string {
  if (height >= 12) return 'var(--aw-g4)'
  if (height >= 8) return 'var(--aw-border-accent)'
  return 'var(--aw-g1)'
}

export function TaskTrack({
  sessions,
  activeSessionId,
  isLoading,
  error,
  hasMore,
  isLoadingMore,
  canRunAgent,
  runtimeBlockedReason,
  dataSources,
  onSelect,
  onNewTask,
  onLoadMore,
  onRetry,
}: TaskTrackProps) {
  const [query, setQuery] = useState('')

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase()
    if (!needle) return sessions
    return sessions.filter((session) =>
      getAgentSessionTitle(session).toLowerCase().includes(needle),
    )
  }, [query, sessions])

  const groups = useMemo(() => groupAgentSessions(filtered), [filtered])
  const bars = dataSources ? barHeights(dataSources.samples) : []

  return (
    <aside className="aw-track" aria-label="任务轨道">
      <div className="aw-track__head">
        <button
          className="aw-track__new"
          type="button"
          disabled={!canRunAgent || runtimeBlockedReason !== null}
          title={
            !canRunAgent
              ? '当前角色没有 Agent 运行权限'
              : (runtimeBlockedReason ?? undefined)
          }
          onClick={onNewTask}
        >
          <span className="aw-track__new-plus" aria-hidden="true">
            ＋
          </span>
          新建任务
        </button>
        <div className="aw-track__search">
          <span className="aw-track__search-ring" aria-hidden="true" />
          <input
            type="search"
            value={query}
            aria-label="搜索任务"
            placeholder="搜索任务 / 岗位 / 技能点"
            onChange={(event) => setQuery(event.target.value)}
          />
          <span className="aw-track__search-key" aria-hidden="true">
            ⌘K
          </span>
        </div>
      </div>

      <div className="aw-track__list">
        {isLoading && (
          <div className="aw-skeleton__stack" aria-hidden="true">
            <div className="aw-skeleton aw-skeleton--line" />
            <div className="aw-skeleton aw-skeleton--line" />
            <div className="aw-skeleton aw-skeleton--line" />
          </div>
        )}

        {!isLoading && error && (
          <div className="aw-notice aw-notice--error" role="alert">
            <span className="aw-notice__title">任务列表读取失败</span>
            <span>{error}</span>
            <div className="aw-actionrow">
              <button className="aw-btn aw-btn--small" type="button" onClick={onRetry}>
                重试
              </button>
            </div>
          </div>
        )}

        {!isLoading && !error && groups.length === 0 && (
          <div className="aw-empty">
            <span className="aw-empty__text">
              {sessions.length === 0
                ? '还没有任务。下达一条指令即可开始。'
                : '没有匹配的任务。'}
            </span>
          </div>
        )}

        {groups.map((group) => (
          <div className="aw-track__group" key={group.id}>
            <div className="aw-track__group-title">{group.label}</div>
            {group.sessions.map((session) => {
              const dot = getAgentTaskDotKind(session.latest_run?.status ?? null)
              const isSelected = session.session_id === activeSessionId
              return (
                <button
                  key={session.session_id}
                  type="button"
                  className={[
                    'aw-task',
                    isSelected ? 'is-selected' : '',
                    session.active_run_count > 0 ? 'is-active' : '',
                  ]
                    .filter(Boolean)
                    .join(' ')}
                  aria-current={isSelected ? 'true' : undefined}
                  onClick={() => onSelect(session)}
                >
                  <span
                    className={`aw-task__dot aw-task__dot--${dot}`}
                    aria-hidden="true"
                  />
                  <span className="aw-task__body">
                    <span className="aw-task__title">
                      {getAgentSessionTitle(session)}
                    </span>
                    <span className="aw-task__meta">
                      {describeSessionMeta(session)}
                    </span>
                  </span>
                </button>
              )
            })}
          </div>
        ))}

        {hasMore && !error && (
          <button
            className="aw-btn aw-btn--small"
            type="button"
            disabled={isLoadingMore}
            onClick={onLoadMore}
          >
            {isLoadingMore ? '加载中…' : '加载更早的任务'}
          </button>
        )}
      </div>

      <div className="aw-track__foot">
        <div className="aw-track__foot-row">
          <span className="aw-track__foot-label">
            {dataSources
              ? `数据源 ${dataSources.active} / ${dataSources.total}`
              : '数据源 —'}
          </span>
          <span className="aw-track__foot-time">
            {dataSources ? formatSyncedAt(dataSources.lastSyncedAt) : ''}
          </span>
        </div>
        {bars.length > 0 && (
          <div className="aw-track__bars" aria-hidden="true">
            {bars.map((height, index) => (
              <span
                className="aw-track__bar"
                key={index}
                style={{ height: `${height}px`, background: barTone(height) }}
              />
            ))}
          </div>
        )}
      </div>
    </aside>
  )
}
