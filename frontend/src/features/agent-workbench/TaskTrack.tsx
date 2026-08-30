import { useMemo, useState } from 'react'
import {
  Folder,
  Plus,
  Search,
  Settings2,
  SlidersHorizontal,
} from 'lucide-react'
import type { AgentSessionSummary } from '../agent/types'
import {
  describeSessionMeta,
  getAgentSessionTitle,
  getAgentTaskDotKind,
  groupAgentSessions,
} from './workbenchLogic'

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
  onSelect: (session: AgentSessionSummary) => void
  onNewTask: () => void
  onLoadMore: () => void
  onRetry: () => void
  onOpenSettings: () => void
  workspaceId?: string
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
  onSelect,
  onNewTask,
  onLoadMore,
  onRetry,
  onOpenSettings,
  workspaceId,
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

  return (
    <aside className="aw-track" aria-label="对话列表">
      <div className="aw-track__brand">
        <span className="aw-track__brand-mark" aria-hidden="true">
          <img src="/artifex-hammer-mark-transparent.png" alt="" />
        </span>
        <span className="aw-track__brand-copy">
          <strong>ARTIFEX</strong>
          <small>AGENT</small>
        </span>
      </div>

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
          <Plus className="aw-track__new-plus" aria-hidden="true" />
          新对话
        </button>

        <div className="aw-track__workspace-head">
          <span>
            <Folder aria-hidden="true" />
            工作区
          </span>
          <div>
            <button
              type="button"
              aria-label="搜索会话"
              title="聚焦搜索框"
              onClick={() => document.getElementById('aw-session-search')?.focus()}
            >
              <Search aria-hidden="true" />
            </button>
            <button
              type="button"
              aria-label="视图选项"
              title="会话已按时间分组"
              disabled
            >
              <SlidersHorizontal aria-hidden="true" />
            </button>
          </div>
        </div>

        <div className="aw-track__search">
          <Search className="aw-track__search-ring" aria-hidden="true" />
          <input
            id="aw-session-search"
            type="search"
            value={query}
            aria-label="搜索对话"
            placeholder="搜索会话…"
            onChange={(event) => setQuery(event.target.value)}
          />
        </div>
        {workspaceId && (
          <span className="aw-track__workspace-id" title={workspaceId}>
            {workspaceId}
          </span>
        )}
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
            <span className="aw-notice__title">对话列表读取失败</span>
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
                ? '还没有对话。下达一条指令即可开始。'
                : '没有匹配的对话。'}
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
            {isLoadingMore ? '加载中…' : '加载更早的对话'}
          </button>
        )}
      </div>

      <div className="aw-track__footer">
        <button type="button" onClick={onOpenSettings}>
          <Settings2 aria-hidden="true" />
          <span>设置</span>
        </button>
        <small>运行有迹可循</small>
      </div>
    </aside>
  )
}
