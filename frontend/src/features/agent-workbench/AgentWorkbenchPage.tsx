import { useCallback, useEffect, useMemo, useState } from 'react'
import { ApiRequestError } from '../../api/client'
import {
  canCancelAgentRun,
  canPauseAgentRun,
  canResumeAgentRun,
  getAgentRunStatusLabel,
} from '../agent/agentLogic'
import {
  getAgentRuntimeReadiness,
  listAgentRunArtifacts,
  listAgentSessions,
} from '../agent/api'
import type {
  AgentRunArtifact,
  AgentRuntimeComponent,
  AgentRuntimeReadiness,
  AgentSessionSummary,
} from '../agent/types'
import { useAgentRun } from '../agent/useAgentRun'
import { getDataSources } from '../data-sources/api'
import { ArtifactPanel } from './ArtifactPanel'
import { analyzeJobEvolution, approveJobEvolution } from './artifactApi'
import { Composer } from './Composer'
import { agentIntents, type AgentIntent } from './intents'
import { ExecutionStream } from './ExecutionStream'
import { TaskTrack, type DataSourceHealth } from './TaskTrack'
import {
  buildDefaultEvolutionWindows,
  formatElapsed,
  getAvailableArtifactTabs,
  isTerminalRunStatus,
  type AgentArtifactTab,
} from './workbenchLogic'
import './AgentWorkbenchPage.css'

export type AgentWorkbenchPageProps = {
  /** Mirrors the server's `agent.run` guard on every /agent route. */
  canRunAgent?: boolean
  /** Whether the signed-in role may commit an adjudication to the graph. */
  canDecide?: boolean
  /** The socket cannot send a header, so the id travels with the connection. */
  workspaceId?: string
  reviewer?: string
  initialRunId?: string | null
  onRunChange?: (runId: string | null, options?: { replace?: boolean }) => void
}

function messageOf(error: unknown): string {
  if (error instanceof ApiRequestError) {
    if (error.status === 403) return '当前角色没有 Agent 运行权限。'
    if (error.status === 429) {
      const wait = error.retryAfterSeconds
      return wait ? `请求过于频繁，请 ${wait} 秒后重试。` : '请求过于频繁，请稍后重试。'
    }
    if (error.status >= 500) return `后端暂时不可用（${error.status}）。`
    return error.message
  }
  return error instanceof Error ? error.message : '请求失败'
}

/** Mirrors `AgentRuntimeReadinessData.missing_components` on the server. */
const runtimeComponentLabels: Record<AgentRuntimeComponent, string> = {
  agent_worker: 'Agent worker',
  postgres_checkpointer: 'Postgres Checkpointer',
  run_lease: 'Run 租约',
}

/** Live clock for the top bar's run pill; ticks only while a run is live. */
function useRunElapsed(startedAt: string | null, isLive: boolean): string | null {
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    if (!isLive) return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [isLive])

  if (!startedAt) return null
  const started = Date.parse(startedAt)
  if (!Number.isFinite(started)) return null
  return formatElapsed(now - started)
}

export function AgentWorkbenchPage({
  canRunAgent = false,
  canDecide = false,
  workspaceId,
  reviewer = '当前用户',
  initialRunId = null,
  onRunChange,
}: AgentWorkbenchPageProps) {
  const [intent, setIntent] = useState<AgentIntent>(agentIntents[0])
  const [draft, setDraft] = useState('')
  const [pickedTab, setPickedTab] = useState<AgentArtifactTab | null>(null)
  const [isTrackOpen, setIsTrackOpen] = useState(false)
  const [isArtifactOpen, setIsArtifactOpen] = useState(false)
  const [wantsStreamCollapsed, setWantsStreamCollapsed] = useState(false)

  const agent = useAgentRun({
    workflowName: intent.workflowName,
    workflowVersion: intent.workflowVersion,
    workspaceId,
    initialRunId,
  })

  // ── 任务轨道 ──────────────────────────────────────────────
  /**
   * The track is a recovery read, not a live feed: the stamp folds in the
   * visible run's status so a run reaching a new boundary refreshes the list,
   * while live progress keeps arriving on the WebSocket.
   */
  const runStatus = agent.run?.status ?? null
  const [sessionsToken, setSessionsToken] = useState(0)
  const sessionsStamp = `${workspaceId ?? ''}::${runStatus ?? ''}::${sessionsToken}`
  const [sessionsState, setSessionsState] = useState<{
    stamp: string | null
    items: AgentSessionSummary[]
    nextCursor: string | null
    error: string | null
  }>({ stamp: null, items: [], nextCursor: null, error: null })
  const [isLoadingMore, setIsLoadingMore] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    listAgentSessions({ limit: 30, signal: controller.signal })
      .then((page) => {
        if (controller.signal.aborted) return
        setSessionsState({
          stamp: sessionsStamp,
          items: page.items,
          nextCursor: page.has_more ? page.next_cursor : null,
          error: null,
        })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setSessionsState({
          stamp: sessionsStamp,
          items: [],
          nextCursor: null,
          error: messageOf(error),
        })
      })
    return () => controller.abort()
  }, [sessionsStamp])

  const sessions = sessionsState.items
  const nextCursor = sessionsState.nextCursor
  const sessionsError = sessionsState.error
  // The very first load has never settled; later refreshes keep the old rows
  // on screen instead of blanking the rail.
  const isLoadingSessions = sessionsState.stamp === null

  const loadMoreSessions = useCallback(() => {
    if (!nextCursor || isLoadingMore) return
    setIsLoadingMore(true)
    listAgentSessions({ cursor: nextCursor, limit: 30 })
      .then((page) => {
        setSessionsState((current) => {
          const seen = new Set(current.items.map((item) => item.session_id))
          return {
            ...current,
            items: [
              ...current.items,
              ...page.items.filter((item) => !seen.has(item.session_id)),
            ],
            nextCursor: page.has_more ? page.next_cursor : null,
          }
        })
      })
      .catch((error: unknown) =>
        setSessionsState((current) => ({
          ...current,
          error: messageOf(error),
        })),
      )
      .finally(() => setIsLoadingMore(false))
  }, [isLoadingMore, nextCursor])

  // ── 数据源健康度 ──────────────────────────────────────────
  const [dataSources, setDataSources] = useState<DataSourceHealth | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    getDataSources({ page: 1, pageSize: 50, signal: controller.signal })
      .then((page) => {
        if (controller.signal.aborted) return
        const active = page.items.filter((item) => item.status === 'active')
        const syncTimes = page.items
          .map((item) => item.last_success_at ?? item.last_probe_at ?? null)
          .filter((value): value is string => Boolean(value))
          .sort()
        setDataSources({
          total: page.items.length,
          active: active.length,
          lastSyncedAt: syncTimes.at(-1) ?? null,
          samples: page.items
            .slice(0, 10)
            .map((item) => item.health_score ?? 0),
        })
      })
      .catch(() => {
        // The rail's footer is ambient; a failure here must not break the page.
        if (!controller.signal.aborted) setDataSources(null)
      })
    return () => controller.abort()
  }, [workspaceId])

  // ── 运行时就绪 ────────────────────────────────────────────
  /**
   * `accepts_runs` is a live server-owned proof, not configuration: it starts
   * false and flips back to false if the Agent worker exits. Reading it lets
   * the composer say why it is closed instead of handing the user a 503 after
   * they have typed an instruction.
   *
   * A failed read is shown as a retryable error and does NOT disable the
   * composer: a network failure is not evidence that the runtime is down, and
   * the server still rejects an unavailable Run with a clear 503.
   */
  const [readinessToken, setReadinessToken] = useState(0)
  const readinessStamp = `${workspaceId ?? ''}::${readinessToken}`
  const [readinessState, setReadinessState] = useState<{
    stamp: string | null
    value: AgentRuntimeReadiness | null
    error: string | null
  }>({ stamp: null, value: null, error: null })

  useEffect(() => {
    const controller = new AbortController()
    getAgentRuntimeReadiness(controller.signal)
      .then((value) => {
        if (controller.signal.aborted) return
        setReadinessState({ stamp: readinessStamp, value, error: null })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setReadinessState({
          stamp: readinessStamp,
          value: null,
          error: messageOf(error),
        })
      })
    return () => controller.abort()
  }, [readinessStamp])

  const readiness = readinessState.value
  const runtimeBlockedReason =
    readiness && !readiness.accepts_runs
      ? `Agent 运行时未就绪，暂不接受新任务（缺少 ${readiness.missing_components
          .map((component) => runtimeComponentLabels[component] ?? component)
          .join(' / ')}）。`
      : null

  // ── 工件引用 ──────────────────────────────────────────────
  const [artifactToken, setArtifactToken] = useState(0)
  const runId = agent.run?.run_id ?? null
  const lastEventSequence = agent.run?.last_event_sequence ?? 0
  // A new event may have produced an artifact, so the sequence is part of the
  // stamp; a settled result older than the stamp reads as still loading.
  const artifactStamp = runId
    ? `${runId}::${lastEventSequence}::${artifactToken}`
    : null
  const [artifactState, setArtifactState] = useState<{
    stamp: string | null
    items: AgentRunArtifact[]
    error: string | null
  }>({ stamp: null, items: [], error: null })

  useEffect(() => {
    if (artifactStamp === null || runId === null) return
    const controller = new AbortController()
    listAgentRunArtifacts(runId, { signal: controller.signal })
      .then((list) => {
        if (controller.signal.aborted) return
        setArtifactState({ stamp: artifactStamp, items: list.items, error: null })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setArtifactState({
          stamp: artifactStamp,
          items: [],
          error: messageOf(error),
        })
      })
    return () => controller.abort()
  }, [artifactStamp, runId])

  const isArtifactStampSettled = artifactState.stamp === artifactStamp
  // Stale-while-revalidate. A live run advances last_event_sequence on every
  // boundary event, which re-stamps this read; showing [] until it settles
  // would collapse the tab row, reset the active tab and disable the
  // write-to-graph buttons once per event. Any settled result for the SAME run
  // stays on screen while the next read is in flight.
  const hasArtifactsForRun = Boolean(
    runId && artifactState.stamp?.startsWith(`${runId}::`),
  )
  const artifacts = useMemo(
    () => (hasArtifactsForRun ? artifactState.items : []),
    [artifactState.items, hasArtifactsForRun],
  )
  const artifactError = hasArtifactsForRun ? artifactState.error : null
  // Only the first read for a run shows a skeleton; a re-read keeps the panel.
  const isLoadingArtifacts =
    runId !== null && !isArtifactStampSettled && !hasArtifactsForRun

  const availableTabs = useMemo(
    () => getAvailableArtifactTabs(artifacts),
    [artifacts],
  )

  /**
   * The panel follows the run into whichever tab its artifact belongs to,
   * unless the operator has picked one that is still available.
   */
  const activeTab: AgentArtifactTab =
    pickedTab && availableTabs.includes(pickedTab)
      ? pickedTab
      : availableTabs.includes(intent.defaultTab)
        ? intent.defaultTab
        : (availableTabs[0] ?? 'definition')

  // ── Run 深链同步 ──────────────────────────────────────────
  useEffect(() => {
    if (!runId || runId === initialRunId) return
    let active = true
    queueMicrotask(() => {
      if (active) onRunChange?.(runId, { replace: true })
    })
    return () => {
      active = false
    }
  }, [initialRunId, onRunChange, runId])

  const run = agent.run
  /**
   * A run parked on a human gate must never be hidden: the approval card and
   * the follow-up form live in this column, and under ask_me supervision the
   * run cannot advance without them.
   *
   * Collapsing is therefore a *preference* that an open gate overrides, derived
   * rather than stored — an open gate re-expands a column the operator had
   * already collapsed, and it collapses again once the gate closes.
   */
  const needsHumanGate =
    run?.status === 'waiting_decision' || run?.status === 'waiting_input'
  const isStreamCollapsed = wantsStreamCollapsed && !needsHumanGate

  const isLive = run !== null && !isTerminalRunStatus(run.status)
  const elapsed = useRunElapsed(run?.created_at ?? null, isLive)

  function handleSubmit() {
    const text = draft.trim()
    if (!text) return
    // A refused start is the moment readiness matters, so re-read the proof
    // instead of waiting for the next mount to notice a dead worker.
    void agent.submit(text, intent.purpose).then((created) => {
      if (!created) setReadinessToken((value) => value + 1)
    })
    setDraft('')
  }

  function handleNewTask() {
    if (!agent.startNewSession()) return
    setDraft('')
    setPickedTab(null)
    setIsTrackOpen(false)
    onRunChange?.(null)
    window.requestAnimationFrame(() => {
      document.getElementById('aw-composer-input')?.focus()
    })
  }

  function handleSelectSession(session: AgentSessionSummary) {
    setIsTrackOpen(false)
    const target = session.latest_run?.run_id
    if (!target) return
    setPickedTab(null)
    void agent.restoreRun(target)
    onRunChange?.(target)
  }

  const activeSessionId = run?.session_id ?? null

  return (
    <div
      className={[
        'agent-workbench',
        isTrackOpen ? 'is-track-open' : '',
        isArtifactOpen ? 'is-artifact-open' : '',
      ]
        .filter(Boolean)
        .join(' ')}
    >
      <a className="agent-workbench__skip" href="#aw-stream">
        跳至执行流
      </a>

      <header className="aw-topbar">
        <button
          className="aw-topbar__icon"
          type="button"
          aria-label={isTrackOpen ? '收起任务轨道' : '展开任务轨道'}
          aria-expanded={isTrackOpen}
          onClick={() => setIsTrackOpen((value) => !value)}
        >
          ☰
        </button>
        <div className="aw-topbar__brand">
          <span className="aw-topbar__mark" aria-hidden="true" />
          <span className="aw-topbar__brand-name">岗位能力大脑</span>
        </div>
        <span className="aw-topbar__divider" aria-hidden="true" />
        <div className="aw-topbar__crumbs">
          <span>{intent.label}</span>
          <span className="aw-topbar__crumb-sep" aria-hidden="true">
            /
          </span>
          <span className="aw-topbar__crumb-current">
            {run ? run.purpose : '尚未开始'}
          </span>
        </div>
        {run && (
          <span
            className={`aw-runpill${run.status === 'waiting_decision' || run.status === 'waiting_input' ? ' aw-runpill--waiting' : ''}`}
            role="status"
          >
            {isLive && (
              <span
                style={{
                  width: 5,
                  height: 5,
                  borderRadius: '50%',
                  background: 'var(--aw-text)',
                  animation: 'aw-pulse-dot 1.6s ease-in-out infinite',
                }}
                aria-hidden="true"
              />
            )}
            {getAgentRunStatusLabel(run.status)}
            {elapsed && isLive ? ` ${elapsed}` : ''}
          </span>
        )}
        <span className="aw-topbar__spacer" />
        {run && (
          <span className="aw-topbar__meta">
            {run.effective_mode} · {run.workflow_name}@{run.workflow_version}
          </span>
        )}
        <button
          className="aw-topbar__icon"
          type="button"
          aria-label="暂停"
          title="暂停"
          disabled={!canPauseAgentRun(run) || agent.isControlPending}
          onClick={() => void agent.control('pause')}
        >
          ‖
        </button>
        <button
          className="aw-topbar__icon"
          type="button"
          aria-label="恢复"
          title="恢复"
          disabled={!canResumeAgentRun(run) || agent.isControlPending}
          onClick={() => void agent.control('resume')}
        >
          ▷
        </button>
        <button
          className="aw-topbar__icon"
          type="button"
          aria-label="取消"
          title="取消"
          disabled={!canCancelAgentRun(run) || agent.isControlPending}
          onClick={() => void agent.control('cancel')}
        >
          ✕
        </button>
        <button
          className="aw-topbar__icon"
          type="button"
          aria-label={isArtifactOpen ? '返回执行流' : '查看工件面板'}
          onClick={() => setIsArtifactOpen((value) => !value)}
        >
          ◫
        </button>
      </header>

      <div className="aw-body">
        <div
          className="agent-workbench__scrim"
          role="presentation"
          onClick={() => setIsTrackOpen(false)}
        />

        <TaskTrack
          sessions={sessions}
          activeSessionId={activeSessionId}
          isLoading={isLoadingSessions}
          error={sessionsError}
          hasMore={nextCursor !== null}
          isLoadingMore={isLoadingMore}
          canRunAgent={canRunAgent}
          runtimeBlockedReason={runtimeBlockedReason}
          dataSources={dataSources}
          onSelect={handleSelectSession}
          onNewTask={handleNewTask}
          onLoadMore={loadMoreSessions}
          onRetry={() => setSessionsToken((value) => value + 1)}
        />

        {isStreamCollapsed ? (
          <section
            className="aw-stream aw-stream--collapsed"
            id="aw-stream"
            aria-label="执行流（已收起）"
          >
            <button
              className="aw-collapsed__toggle"
              type="button"
              aria-label="展开执行流"
              aria-expanded={false}
              aria-controls="aw-stream"
              onClick={() => setWantsStreamCollapsed(false)}
            >
              ›
            </button>
            <span className="aw-collapsed__label">
              执行流{run ? ` · ${getAgentRunStatusLabel(run.status)}` : ''}
            </span>
          </section>
        ) : (
        <section className="aw-stream" id="aw-stream" aria-label="执行流">
          <div className="aw-stream__head">
            <span className="aw-stream__head-label">执行流</span>
            <button
              className="aw-collapsed__toggle"
              type="button"
              aria-label="收起执行流"
              aria-expanded
              aria-controls="aw-stream"
              disabled={needsHumanGate}
              title={
                needsHumanGate
                  ? '当前运行正在等待人工确认，收起会藏起审批卡片'
                  : '收起对话，把宽度让给工件面板'
              }
              onClick={() => setWantsStreamCollapsed(true)}
            >
              ‹
            </button>
            <div
              className="aw-modeswitch"
              role="group"
              aria-label="执行模式"
              title="后端当前只开放逐步确认：每个高风险操作都要人工审批。"
            >
              <button
                className="aw-modeswitch__option"
                type="button"
                disabled
                title="后端当前不支持自动执行（监督模式硬约束为 ask_me）"
              >
                自动执行
              </button>
              <span className="aw-modeswitch__option is-selected">逐步确认</span>
            </div>
          </div>

          <ExecutionStream
            run={run}
            events={agent.events}
            messages={agent.messages}
            pendingInput={agent.pendingInput}
            action={agent.action}
            answerErrors={agent.answerErrors}
            actionError={agent.actionError}
            error={agent.error}
            streamStatus={agent.streamStatus}
            isRestoring={agent.isRestoring}
            isAnswering={agent.isAnswering}
            isActionLoading={agent.isActionLoading}
            isDecidingAction={agent.isDecidingAction}
            onAnswer={(answers) => void agent.answer(answers)}
            onDecideAction={(outcome, reason) =>
              void agent.decideAction(outcome, reason)
            }
            onDismissError={agent.dismissError}
          />

          {readinessState.error && (
            <div className="aw-notice aw-notice--error" role="alert">
              <span className="aw-notice__title">运行时状态读取失败</span>
              <span>{readinessState.error}</span>
              <span>无法确认 Agent 是否接受新任务；提交仍会由服务端裁决。</span>
              <div className="aw-actionrow">
                <button
                  className="aw-btn aw-btn--small"
                  type="button"
                  onClick={() => setReadinessToken((value) => value + 1)}
                >
                  重试
                </button>
              </div>
            </div>
          )}

          {runtimeBlockedReason && (
            <div className="aw-notice" role="status">
              <span className="aw-notice__title">Agent 运行时未就绪</span>
              <span>{runtimeBlockedReason}</span>
              <span>请确认后端已启用 Agent worker 后重试。</span>
              <div className="aw-actionrow">
                <button
                  className="aw-btn aw-btn--small"
                  type="button"
                  onClick={() => setReadinessToken((value) => value + 1)}
                >
                  重新检查
                </button>
              </div>
            </div>
          )}

          <Composer
            intent={intent}
            draft={draft}
            canRunAgent={canRunAgent}
            isSubmitting={agent.isSubmitting}
            isLocked={Boolean(run) || agent.isRestoring}
            runtimeBlockedReason={runtimeBlockedReason}
            executionModeNote="逐步确认 · 高风险操作需人工审批"
            onIntentChange={(next) => {
              setIntent(next)
              setPickedTab(null)
            }}
            onDraftChange={setDraft}
            onSubmit={handleSubmit}
          />
        </section>
        )}

        <ArtifactPanel
          artifacts={artifacts}
          isLoadingArtifacts={isLoadingArtifacts}
          artifactError={artifactError}
          activeTab={activeTab}
          hasRun={Boolean(run)}
          reviewer={reviewer}
          canDecide={canDecide}
          onTabChange={setPickedTab}
          onRetryArtifacts={() => setArtifactToken((value) => value + 1)}
          onAnalyzeEvolution={async (jobId) => {
            await analyzeJobEvolution(jobId, {
              ...buildDefaultEvolutionWindows(),
              // Empty means "every source"; the server reads it as no filter.
              source_ids: [],
            })
          }}
          onApproveEvolution={async (input) => {
            await approveJobEvolution(input.jobId, input.evolutionId, {
              reviewer,
              approved_candidate_ids: input.approvedCandidateIds,
              rejected_candidate_ids: input.rejectedCandidateIds,
              review_note: input.reviewNote,
            })
          }}
        />
      </div>
    </div>
  )
}
