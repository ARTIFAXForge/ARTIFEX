import { useCallback, useEffect, useRef, useState } from 'react'
import {
  CircleAlert,
  Menu,
  MessageSquare,
  Pause,
  Play,
  Route,
  Square,
} from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import {
  canPauseAgentRun,
  canCancelAgentRun,
  canResumeAgentRun,
  getAgentRunStatusLabel,
} from '../agent/agentLogic'
import { getAgentRuntimeReadiness, listAgentSessions } from '../agent/api'
import type {
  AgentRuntimeComponent,
  AgentRuntimeReadiness,
  AgentSessionSummary,
} from '../agent/types'
import { useAgentRun } from '../agent/useAgentRun'
import { ChatThread } from './ChatThread'
import { AgentSettingsDialog } from './AgentSettingsDialog'
import { Composer } from './Composer'
import { TaskTrack } from './TaskTrack'
import { TrajectoryView } from './TrajectoryView'
import { useAgentConfiguration } from './useAgentConfiguration'
import {
  formatElapsed,
  getAgentSessionTitle,
  isTerminalRunStatus,
} from './workbenchLogic'
import './AgentWorkbenchPage.css'
import './AgentHarnessLayout.css'

export type AgentWorkbenchPageProps = {
  /** Mirrors the server's `agent.run` guard on every /agent route. */
  canRunAgent?: boolean
  /** The socket cannot send a header, so the id travels with the connection. */
  workspaceId?: string
  initialRunId?: string | null
  onRunChange?: (runId: string | null, options?: { replace?: boolean }) => void
}

/**
 * 这一页只有一种任务：对话。
 *
 * `workflow_name` 是服务端只做格式校验的自由标签——运行时按一份工具目录规划，
 * 不按 workflow 分支。所以这里给一个稳定的常量，而不是让界面伪装成有四条后端
 * 工具链可选。
 */
const chatWorkflowName = 'agent_chat'
const chatWorkflowVersion = '1'

type AgentWorkbenchView = 'chat' | 'trajectory'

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
  workspaceId,
  initialRunId = null,
  onRunChange,
}: AgentWorkbenchPageProps) {
  const [draft, setDraft] = useState('')
  const [isTrackOpen, setIsTrackOpen] = useState(false)
  const [activeView, setActiveView] = useState<AgentWorkbenchView>('chat')
  const [isSettingsOpen, setIsSettingsOpen] = useState(false)

  const agent = useAgentRun({
    workflowName: chatWorkflowName,
    workflowVersion: chatWorkflowVersion,
    workspaceId,
    initialRunId,
  })

  // ── 对话列表 ──────────────────────────────────────────────
  /**
   * The list is a recovery read, not a live feed: the stamp folds in the
   * visible run's status so a run reaching a new boundary refreshes the list,
   * while live progress keeps arriving on the WebSocket.
   */
  const runStatus = agent.run?.status ?? null
  const [sessionsToken, setSessionsToken] = useState(0)
  const workspaceStamp = workspaceId ?? 'workspace-context'
  const sessionsStamp = `${workspaceStamp}::${runStatus ?? ''}::${sessionsToken}`
  const [sessionsState, setSessionsState] = useState<{
    workspaceStamp: string | null
    stamp: string | null
    items: AgentSessionSummary[]
    nextCursor: string | null
    error: string | null
  }>({ workspaceStamp: null, stamp: null, items: [], nextCursor: null, error: null })
  const [loadingMoreStamp, setLoadingMoreStamp] = useState<string | null>(null)
  const isLoadingMore = loadingMoreStamp === sessionsStamp
  const loadMoreControllerRef = useRef<AbortController | null>(null)

  useEffect(() => {
    loadMoreControllerRef.current?.abort()
    loadMoreControllerRef.current = null
    const controller = new AbortController()
    listAgentSessions({ limit: 30, signal: controller.signal })
      .then((page) => {
        if (controller.signal.aborted) return
        setSessionsState({
          workspaceStamp,
          stamp: sessionsStamp,
          items: page.items,
          nextCursor: page.has_more ? page.next_cursor : null,
          error: null,
        })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setSessionsState({
          workspaceStamp,
          stamp: sessionsStamp,
          items: [],
          nextCursor: null,
          error: messageOf(error),
        })
      })
    return () => controller.abort()
  }, [sessionsStamp, workspaceStamp])

  const hasCurrentWorkspaceSessions = sessionsState.workspaceStamp === workspaceStamp
  const sessions = hasCurrentWorkspaceSessions ? sessionsState.items : []
  const nextCursor = hasCurrentWorkspaceSessions ? sessionsState.nextCursor : null
  const sessionsError = hasCurrentWorkspaceSessions ? sessionsState.error : null
  // The very first load has never settled; later refreshes keep the old rows
  // from this Workspace on screen instead of leaking rows across Workspaces.
  const isLoadingSessions = !hasCurrentWorkspaceSessions || sessionsState.stamp === null

  const loadMoreSessions = useCallback(() => {
    if (!nextCursor || isLoadingMore) return
    loadMoreControllerRef.current?.abort()
    const controller = new AbortController()
    const requestWorkspaceStamp = workspaceStamp
    const requestSessionsStamp = sessionsStamp
    const requestCursor = nextCursor
    loadMoreControllerRef.current = controller
    setLoadingMoreStamp(requestSessionsStamp)
    listAgentSessions({ cursor: requestCursor, limit: 30, signal: controller.signal })
      .then((page) => {
        if (controller.signal.aborted) return
        setSessionsState((current) => {
          if (current.workspaceStamp !== requestWorkspaceStamp) return current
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
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setSessionsState((current) => (
          current.workspaceStamp === requestWorkspaceStamp
            ? { ...current, error: messageOf(error) }
            : current
        ))
      })
      .finally(() => {
        setLoadingMoreStamp((current) => (
          current === requestSessionsStamp ? null : current
        ))
        if (loadMoreControllerRef.current === controller) {
          loadMoreControllerRef.current = null
        }
      })
  }, [isLoadingMore, nextCursor, sessionsStamp, workspaceStamp])

  useEffect(() => () => loadMoreControllerRef.current?.abort(), [])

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
  const readinessStamp = `${workspaceStamp}::${readinessToken}`
  const [readinessState, setReadinessState] = useState<{
    workspaceStamp: string | null
    stamp: string | null
    value: AgentRuntimeReadiness | null
    error: string | null
  }>({ workspaceStamp: null, stamp: null, value: null, error: null })

  useEffect(() => {
    const controller = new AbortController()
    getAgentRuntimeReadiness(controller.signal)
      .then((value) => {
        if (controller.signal.aborted) return
        setReadinessState({ workspaceStamp, stamp: readinessStamp, value, error: null })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setReadinessState({
          workspaceStamp,
          stamp: readinessStamp,
          value: null,
          error: messageOf(error),
        })
      })
    return () => controller.abort()
  }, [readinessStamp, workspaceStamp])

  const hasCurrentWorkspaceReadiness = readinessState.workspaceStamp === workspaceStamp
  const readiness = hasCurrentWorkspaceReadiness ? readinessState.value : null
  const readinessError = hasCurrentWorkspaceReadiness ? readinessState.error : null
  const runtimeBlockedReason =
    readiness && !readiness.accepts_runs
      ? `Agent 运行时未就绪，暂不接受新任务（缺少 ${readiness.missing_components
          .map((component) => runtimeComponentLabels[component] ?? component)
          .join(' / ')}）。`
      : null

  // ── Run 深链同步 ──────────────────────────────────────────
  const runId = agent.run?.run_id ?? null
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
  const isLive = run !== null && !isTerminalRunStatus(run.status)
  const isFinished = run !== null && isTerminalRunStatus(run.status)
  const elapsed = useRunElapsed(run?.created_at ?? null, isLive)

  const activeSessionId = run?.session_id ?? agent.session?.session_id ?? null
  const configuration = useAgentConfiguration(activeSessionId, workspaceId)
  const activeSession = sessions.find(
    (session) => session.session_id === activeSessionId,
  )
  // 标题优先用会话列表里的标题（和左栏一致）；列表还没到就先用本次运行的目标。
  const conversationTitle = activeSession
    ? getAgentSessionTitle(activeSession)
    : (run?.purpose ?? '新对话')

  function handleSubmit() {
    const text = draft.trim()
    if (!text) return
    // A refused start is the moment readiness matters, so re-read the proof
    // instead of waiting for the next mount to notice a dead worker.
    void agent.submit(text, undefined, configuration.value ?? undefined).then((created) => {
      if (created) {
        setDraft((current) => (current.trim() === text ? '' : current))
      } else {
        setReadinessToken((value) => value + 1)
      }
    })
  }

  function handleNewTask() {
    if (!agent.startNewSession()) return
    setDraft('')
    setIsTrackOpen(false)
    setActiveView('chat')
    onRunChange?.(null)
    window.requestAnimationFrame(() => {
      document.getElementById('aw-composer-input')?.focus()
    })
  }

  function handleSelectSession(session: AgentSessionSummary) {
    setIsTrackOpen(false)
    setActiveView('chat')
    const target = session.latest_run?.run_id
    if (!target) return
    void agent.restoreRun(target)
    onRunChange?.(target)
  }

  return (
    <div
      className={[
        'agent-workbench',
        isTrackOpen ? 'is-track-open' : '',
        run ? 'has-run' : 'is-empty',
        activeView === 'trajectory' ? 'is-trajectory-view' : '',
      ]
        .filter(Boolean)
        .join(' ')}
    >
      <a className="agent-workbench__skip" href="#aw-main">
        跳至 Agent 内容
      </a>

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
          onSelect={handleSelectSession}
          onNewTask={handleNewTask}
          onLoadMore={loadMoreSessions}
          onRetry={() => setSessionsToken((value) => value + 1)}
          onOpenSettings={() => {
            setIsTrackOpen(false)
            setIsSettingsOpen(true)
          }}
          workspaceId={workspaceId}
        />

        <section className="aw-stage" aria-label="Agent 工作区">
          <header className="aw-topbar">
            <button
              className="aw-topbar__icon aw-topbar__menu"
              type="button"
              aria-label={isTrackOpen ? '收起对话列表' : '展开对话列表'}
              aria-expanded={isTrackOpen}
              onClick={() => setIsTrackOpen((value) => !value)}
            >
              <Menu aria-hidden="true" />
            </button>

            <div className="aw-topbar__context">
              <strong className="aw-topbar__title">{conversationTitle}</strong>
              <span>{workspaceId ? `工作区 ${workspaceId}` : 'Agent 对话'}</span>
            </div>

            <div className="aw-view-tabs" role="tablist" aria-label="Agent 视图">
              <button
                type="button"
                role="tab"
                aria-selected={activeView === 'chat'}
                className={activeView === 'chat' ? 'is-selected' : undefined}
                onClick={() => setActiveView('chat')}
              >
                <MessageSquare aria-hidden="true" />
                对话
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={activeView === 'trajectory'}
                className={activeView === 'trajectory' ? 'is-selected' : undefined}
                onClick={() => setActiveView('trajectory')}
              >
                <Route aria-hidden="true" />
                运行轨迹
                {agent.events.length > 0 && <span>{agent.events.length}</span>}
              </button>
            </div>

            <span className="aw-topbar__spacer" />
            {run && (
              <span
                className={`aw-runpill${run.status === 'waiting_decision' || run.status === 'waiting_input' ? ' aw-runpill--waiting' : ''}`}
                role="status"
              >
                {isLive && <span className="aw-runpill__dot" aria-hidden="true" />}
                {getAgentRunStatusLabel(run.status)}
                {elapsed && isLive && <span aria-hidden="true"> · {elapsed}</span>}
              </span>
            )}
            <div className="aw-topbar__controls" aria-label="运行控制">
              <button
                className="aw-topbar__icon"
                type="button"
                aria-label="暂停"
                title="暂停"
                disabled={!canPauseAgentRun(run) || agent.isControlPending}
                onClick={() => void agent.control('pause')}
              >
                <Pause aria-hidden="true" />
              </button>
              <button
                className="aw-topbar__icon"
                type="button"
                aria-label="恢复"
                title="恢复"
                disabled={!canResumeAgentRun(run) || agent.isControlPending}
                onClick={() => void agent.control('resume')}
              >
                <Play aria-hidden="true" />
              </button>
              <button
                className="aw-topbar__icon"
                type="button"
                aria-label="取消运行"
                title="取消运行"
                disabled={!canCancelAgentRun(run) || agent.isControlPending}
                onClick={() => void agent.control('cancel')}
              >
                <Square aria-hidden="true" />
              </button>
            </div>
          </header>

          <main
            className="aw-main"
            id="aw-main"
            aria-label={activeView === 'chat' ? '对话' : '运行轨迹'}
          >
            {activeView === 'chat' ? (
              <div className="aw-chat">
                <ChatThread
                  sessionId={activeSessionId}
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

                <div className="aw-chat__foot">
                  {readinessError && (
                    <div className="aw-notice aw-notice--error" role="alert">
                      <span className="aw-notice__title">运行时状态读取失败</span>
                      <span>{readinessError}</span>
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
                    draft={draft}
                    canRunAgent={canRunAgent}
                    isSubmitting={agent.isSubmitting}
                    isLocked={isLive || agent.isRestoring}
                    isLive={isLive}
                    isFinished={isFinished}
                    isControlPending={agent.isControlPending}
                    model={
                      isLive
                        ? run?.effective_model ?? configuration.value?.model ?? null
                        : configuration.value?.model ?? run?.effective_model ?? null
                    }
                    reasoningEffort={
                      isLive
                        ? run?.effective_reasoning_effort
                          ?? configuration.value?.reasoning_effort
                          ?? null
                        : configuration.value?.reasoning_effort
                          ?? run?.effective_reasoning_effort
                          ?? null
                    }
                    availableModels={configuration.availableModels}
                    isConfigurationLoading={configuration.isLoading}
                    isConfigurationSaving={configuration.isSaving}
                    configurationError={configuration.error}
                    runtimeBlockedReason={runtimeBlockedReason}
                    onDraftChange={setDraft}
                    onSubmit={handleSubmit}
                    onStop={() => void agent.control('cancel')}
                    onModelChange={(model) => void configuration.selectModel(model)}
                  />
                </div>
              </div>
            ) : (
              <div className="aw-trajectory-shell">
                {(run?.status === 'waiting_input' ||
                  run?.status === 'waiting_decision') && (
                  <div className="aw-continuation-banner" role="status">
                    <CircleAlert aria-hidden="true" />
                    <span>
                      {run.status === 'waiting_input'
                        ? 'Agent 正在等待你补充信息。'
                        : 'Agent 正在等待你审批操作。'}
                    </span>
                    <button type="button" onClick={() => setActiveView('chat')}>
                      返回对话处理
                    </button>
                  </div>
                )}
                <TrajectoryView run={run} events={agent.events} />
              </div>
            )}
          </main>
        </section>
      </div>

      <AgentSettingsDialog
        open={isSettingsOpen}
        workspaceId={workspaceId}
        canRunAgent={canRunAgent}
        readiness={readiness}
        run={run}
        configuration={configuration.value}
        availableModels={configuration.availableModels}
        permissionModes={configuration.permissionModes}
        approvalPolicies={configuration.approvalPolicies}
        isConfigurationLoading={configuration.isLoading}
        isConfigurationSaving={configuration.isSaving}
        configurationError={configuration.error}
        canEditConfiguration={canRunAgent && !isLive}
        onSaveConfiguration={configuration.save}
        onClose={() => setIsSettingsOpen(false)}
      />
    </div>
  )
}
