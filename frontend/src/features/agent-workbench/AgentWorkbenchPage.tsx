import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ApiRequestError } from '../../api/client'
import { readStoredTheme, type ThemePreference } from '../../components/shell/theme'
import type { WorkspaceAccessItem } from '../auth/api'
import {
  canPauseAgentRun,
  canResumeAgentRun,
  getAgentRunStatusLabel,
  getAgentStreamStatusLabel,
  isAgentStreamDegraded,
} from '../agent/agentLogic'
import { getAgentRuntimeReadiness, listAgentSessions } from '../agent/api'
import type {
  AgentReasoningEffort,
  AgentRuntimeComponent,
  AgentRuntimeReadiness,
  AgentSessionSummary,
} from '../agent/types'
import { ChatView } from './conversation/ChatView'
import { ChipSelect } from './conversation/ChipSelect'
import {
  ConversationRoot,
  type ConversationTab,
} from './conversation/ConversationRoot'
import { EmptyHero } from './conversation/EmptyHero'
import { focusComposer } from './conversation/composerFocus'
import { InputBar } from './conversation/InputBar'
import { QuestionCard } from './conversation/QuestionCard'
import { ApprovalPanel } from './conversation/ApprovalPanel'
import { DetailsPanel } from './details/DetailsPanel'
import { AppFrame } from './shell/AppFrame'
import { SIDEBAR_AUTO_COLLAPSE } from './shell/columns'
import {
  defaultPanelState,
  togglePanelDetails,
  togglePanelSidebar,
  type PanelState,
} from './shell/panels'
import { Sidebar } from './shell/Sidebar'
import {
  WorkspaceDialog,
  type WorkspaceDialogMode,
} from './shell/WorkspaceDialog'
import { SettingsPanel } from './settings/SettingsPanel'
import {
  effortDescriptions,
  effortLabels,
  readWorkbenchSettings,
  writeWorkbenchSettings,
  type WorkbenchSettings,
} from './settings/workbenchSettings'
import { useWorkbenchSession } from './state/useWorkbenchSession'
import { TrajectoryView } from './trajectory/TrajectoryView'
import { StateDot } from './ui/atoms'
import { useElapsed } from './ui/useElapsed'
import {
  deriveAgentToolCalls,
  formatElapsed,
  getAgentSessionTitle,
} from './workbenchLogic'
import { useAgentConfiguration } from './useAgentConfiguration'
import './styles/tokens.css'
import './AgentWorkbenchPage.css'

export type AgentWorkbenchPageProps = {
  /** 对应服务端在每条 /agent 路由上的 `agent.run` 门禁。 */
  canRunAgent?: boolean
  /** 套接字发不了请求头，工作区 id 随连接一起走。 */
  workspaceId?: string
  /** Harness 的 Workspace 层级标签；只影响会话树展示。 */
  workspaceName?: string
  /** 复用账号上下文已经授权的工作区清单，不另造 Agent 工作区。 */
  workspaces?: WorkspaceAccessItem[]
  switchingWorkspaceId?: string | null
  onSwitchWorkspace?: (workspaceId: string) => Promise<void>
  /** 创建组织后重读 /auth/me，让新工作区进入现有账号上下文。 */
  onWorkspacesChanged?: () => Promise<void>
  initialRunId?: string | null
  onRunChange?: (runId: string | null, options?: { replace?: boolean }) => void
  /** 沉浸式 Harness 壳里的返回入口。 */
  onExit?: () => void
}

/**
 * 这一页只有一种任务：对话。
 *
 * `workflow_name` 是服务端只做格式校验的自由标签——运行时按一份工具目录规划，
 * 不按 workflow 分支。所以这里给一个稳定的常量，而不是让界面伪装成有几条后端
 * 工具链可选。
 */
const chatWorkflowName = 'agent_chat'
const chatWorkflowVersion = '1'

/** 对应服务端 `AgentRuntimeReadinessData.missing_components`。 */
const runtimeComponentLabels: Record<AgentRuntimeComponent, string> = {
  agent_worker: 'Agent worker',
  postgres_checkpointer: 'Postgres Checkpointer',
  run_lease: 'Run 租约',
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

function TakeoverRecovery({
  title,
  description,
  busy,
  onRetry,
}: {
  title: string
  description: string
  busy: boolean
  onRetry: () => void
}) {
  return (
    <div className="dsh-takeover">
      <div
        className="dsh-takeover__card"
        role="status"
        aria-label={title}
      >
        <div className="dsh-takeover__header">
          <div>
            <div className="dsh-takeover__eyebrow">需要人工处理</div>
            <h2 className="dsh-takeover__title">{title}</h2>
          </div>
        </div>
        <div className="dsh-takeover__body">
          <div className="dsh-takeover__feedback">{description}</div>
        </div>
        <div className="dsh-takeover__footer">
          <span />
          <div className="dsh-takeover__footer-actions">
            <button
              type="button"
              className="dsh-btn dsh-btn--outline dsh-btn--sm"
              disabled={busy}
              onClick={onRetry}
            >
              {busy ? '读取中…' : '重新读取'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}

/**
 * Agent 工作台。
 *
 * 三栏：对话列表 / 对话 / 运行详情。视觉与交互复刻 DeepSeek Harness 的 Web 客户端
 * （MIT），数据面完全走本仓库既有的 Agent 契约，一个后端接口都没有改。
 *
 * 这一层只做三件事：把服务端的事实取回来（会话列表、运行时就绪）、把 Run 深链
 * 同步到地址栏、把状态分给三栏。真正的交互都在各自的组件里。
 */
export function AgentWorkbenchPage(props: AgentWorkbenchPageProps) {
  /*
   * A Workspace is a hard privacy boundary, including unsent Composer text.
   * Keying the stateful page makes the first committed render of a switched
   * Workspace start clean; there is no effect-sized frame in which the old
   * draft, open settings form, or panel state can be reused or submitted.
   */
  return (
    <AgentWorkbenchPageContent
      key={props.workspaceId ?? 'workspace-context'}
      {...props}
    />
  )
}

function AgentWorkbenchPageContent({
  canRunAgent = false,
  workspaceId,
  workspaceName = '当前工作区',
  workspaces = [],
  switchingWorkspaceId = null,
  onSwitchWorkspace,
  onWorkspacesChanged,
  initialRunId = null,
  onRunChange,
  onExit,
}: AgentWorkbenchPageProps) {
  const [draft, setDraft] = useState('')
  const [tab, setTab] = useState<ConversationTab>('chat')
  const [panels, setPanels] = useState<PanelState>(defaultPanelState)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [workspaceDialogMode, setWorkspaceDialogMode] =
    useState<WorkspaceDialogMode | null>(null)
  const [settings, setSettings] = useState<WorkbenchSettings>(() =>
    readWorkbenchSettings(),
  )
  const [theme, setTheme] = useState<ThemePreference>(() => readStoredTheme())

  useEffect(() => {
    writeWorkbenchSettings(settings)
  }, [settings])

  const workbench = useWorkbenchSession({
    workflowName: chatWorkflowName,
    workflowVersion: chatWorkflowVersion,
    workspaceId,
    initialRunId,
  })
  const { agent } = workbench

  // ── 对话列表 ──────────────────────────────────────────────
  /**
   * 列表是恢复用的读取，不是实时源：戳里折进可见 Run 的状态，让运行到达新边界
   * 时刷新一次列表；实时进度仍然从 WebSocket 来。
   */
  const runStatus = agent.run?.status ?? null
  const [sessionsToken, setSessionsToken] = useState(0)
  const workspaceStamp = workspaceId ?? 'workspace-context'
  const sessionsStamp = [
    workspaceStamp,
    runStatus ?? '',
    agent.sessionIndexRevision,
    sessionsToken,
  ].join('::')
  const [sessionsState, setSessionsState] = useState<{
    workspaceStamp: string | null
    stamp: string | null
    items: AgentSessionSummary[]
    nextCursor: string | null
    error: string | null
  }>({
    workspaceStamp: null,
    stamp: null,
    items: [],
    nextCursor: null,
    error: null,
  })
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

  const hasCurrentWorkspaceSessions =
    sessionsState.workspaceStamp === workspaceStamp
  const sessions = hasCurrentWorkspaceSessions ? sessionsState.items : []
  const nextCursor = hasCurrentWorkspaceSessions
    ? sessionsState.nextCursor
    : null
  const sessionsError = hasCurrentWorkspaceSessions
    ? sessionsState.error
    : null
  // 同一 Workspace 的刷新保留旧行；切换 Workspace 时立即挡住旧列表。
  const isLoadingSessions =
    !hasCurrentWorkspaceSessions || sessionsState.stamp === null

  const loadMoreSessions = useCallback(() => {
    if (nextCursor === null || isLoadingMore) return
    loadMoreControllerRef.current?.abort()
    const controller = new AbortController()
    const requestWorkspaceStamp = workspaceStamp
    const requestSessionsStamp = sessionsStamp
    const requestCursor = nextCursor
    loadMoreControllerRef.current = controller
    setLoadingMoreStamp(requestSessionsStamp)
    listAgentSessions({
      cursor: requestCursor,
      limit: 30,
      signal: controller.signal,
    })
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
        setSessionsState((current) =>
          current.workspaceStamp === requestWorkspaceStamp
            ? { ...current, error: messageOf(error) }
            : current,
        )
      })
      .finally(() => {
        setLoadingMoreStamp((current) =>
          current === requestSessionsStamp ? null : current,
        )
        if (loadMoreControllerRef.current === controller) {
          loadMoreControllerRef.current = null
        }
      })
  }, [isLoadingMore, nextCursor, sessionsStamp, workspaceStamp])

  useEffect(() => () => loadMoreControllerRef.current?.abort(), [])

  // ── 运行时就绪 ────────────────────────────────────────────
  /**
   * `accepts_runs` 是服务端的活体证明，不是配置：它从 false 开始，Agent worker
   * 退出时会翻回 false。读它是为了让输入区自己说明为什么关着，而不是等用户打完
   * 一整段指令再收一个 503。
   *
   * 读取失败**不冒充「未就绪」**：网络故障不是运行时已停的证据，输入区保持可用，
   * 由服务端用 503 明确拒绝。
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
        setReadinessState({
          workspaceStamp,
          stamp: readinessStamp,
          value,
          error: null,
        })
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

  const hasCurrentWorkspaceReadiness =
    readinessState.workspaceStamp === workspaceStamp
  const readiness = hasCurrentWorkspaceReadiness
    ? readinessState.value
    : null
  const readinessError = hasCurrentWorkspaceReadiness
    ? readinessState.error
    : null
  const runtimeBlockedReason =
    readiness !== null && !readiness.accepts_runs
      ? `Agent 运行时未就绪，暂不接受新任务（缺少 ${readiness.missing_components
          .map((component) => runtimeComponentLabels[component] ?? component)
          .join(' / ')}）。`
      : null

  // ── Run 深链同步 ──────────────────────────────────────────
  const runId = agent.run?.run_id ?? null
  useEffect(() => {
    if (runId === null || runId === initialRunId) return
    let active = true
    queueMicrotask(() => {
      if (active) onRunChange?.(runId, { replace: true })
    })
    return () => {
      active = false
    }
  }, [initialRunId, onRunChange, runId])

  const run = agent.run
  const live = workbench.live
  const elapsedMs = useElapsed(run?.created_at ?? null, live)
  const calls = useMemo(() => deriveAgentToolCalls(agent.events), [agent.events])

  const activeSessionId = workbench.sessionId
  const configuration = useAgentConfiguration(activeSessionId, workspaceId)
  const activeSession = sessions.find(
    (session) => session.session_id === activeSessionId,
  )
  // 标题优先用会话列表里的（和侧栏一致）；列表还没到就先用本次运行的目标。
  const title = activeSession
    ? getAgentSessionTitle(activeSession)
    : (run?.purpose ?? '新对话')

  const configurationBlockedReason = configuration.isLoading
    ? '正在读取 Agent 模型配置。'
    : configuration.value === null
      ? configuration.error ?? 'Agent 模型配置暂不可用。'
      : null
  const canStart =
    canRunAgent &&
    runtimeBlockedReason === null &&
    configurationBlockedReason === null
  const blockedReason = !canRunAgent
    ? '当前角色没有 Agent 运行权限。'
    : runtimeBlockedReason ?? configurationBlockedReason
  const configuredEffort = configuration.value?.reasoning_effort ?? ''
  const configuredModel = configuration.availableModels.find(
    (model) => model.id === configuration.value?.model,
  )
  const availableEfforts: readonly (AgentReasoningEffort | '')[] = [
    '',
    ...(configuredModel?.supported_reasoning_efforts ?? []),
  ]
  const workspaceManagementAvailable =
    onSwitchWorkspace !== undefined && onWorkspacesChanged !== undefined

  function handleSend(): void {
    const text = draft.trim()
    if (!text) return
    void workbench
      .send(text, configuration.value ?? undefined)
      .then((created) => {
        // 被拒的那一刻正是就绪位重要的时候：重读一次证明，而不是等下次挂载
        // 才发现 worker 已经死了。这是一次性重读，不是轮询。
        if (created === null) {
          setReadinessToken((value) => value + 1)
        } else {
          setDraft((current) => (current.trim() === text ? '' : current))
        }
      })
  }

  function handleNewSession(): void {
    if (!workbench.startNewSession()) return
    setDraft('')
    setTab('chat')
    onRunChange?.(null)
    focusComposer()
  }

  function handleSelectSession(session: AgentSessionSummary): void {
    setTab('chat')
    void workbench.openSession(session).then((ok) => {
      if (ok) onRunChange?.(session.latest_run?.run_id ?? null)
    })
  }

  const hasTranscript = workbench.transcript.length > 0
  const phase: 'hero' | 'active' = hasTranscript || live ? 'active' : 'hero'

  // 输入座位上同一时刻只有一个东西等着你回应：追问 > 审批 > 输入卡。
  const pendingInput = agent.pendingInput
  const pendingAction =
    agent.action !== null && agent.action.status === 'waiting_decision'
      ? agent.action
      : null
  const waitingForInput = run?.status === 'waiting_input'
  const waitingForDecision = run?.status === 'waiting_decision'

  /**
   * 输入卡上方的通知区。三种情况会说话，可以同时出现：
   *
   *   - 实时通道降级：页面上的状态可能不是最新的，这件事必须显眼地说，
   *     不能只把它埋在详情栏里——静默停止更新比报错更糟。
   *   - 运行时未就绪：说明缺哪一项，并给「重新检查」。
   *   - 就绪读取失败：这是读取失败，不是「未就绪」，措辞上必须分开。
   */
  const notices: ReactNode[] = []
  if (isAgentStreamDegraded(agent.streamStatus)) {
    notices.push(
      <div className="dsh-notice dsh-notice--error" role="alert" key="stream">
        <span className="dsh-notice__title">
          {getAgentStreamStatusLabel(agent.streamStatus)}
        </span>
        <span>恢复连接前，页面上的状态可能不是最新的。</span>
      </div>,
    )
  }
  if (readinessError !== null || runtimeBlockedReason !== null) {
    notices.push(
      <div
        key="readiness"
        className={
          readinessError !== null
            ? 'dsh-notice dsh-notice--error'
            : 'dsh-notice'
        }
        role={readinessError !== null ? 'alert' : 'status'}
      >
        <span className="dsh-notice__title">
          {readinessError !== null
            ? '运行时状态读取失败'
            : 'Agent 运行时未就绪'}
        </span>
        <span>{readinessError ?? runtimeBlockedReason}</span>
        <span>
          {readinessError !== null
            ? '无法确认 Agent 是否接受新任务；提交仍会由服务端裁决。'
            : '请确认后端已启用 Agent worker 后重试。'}
        </span>
        <div className="dsh-notice__row">
          <button
            type="button"
            className="dsh-btn dsh-btn--outline dsh-btn--sm"
            onClick={() => setReadinessToken((value) => value + 1)}
          >
            重新检查
          </button>
        </div>
      </div>,
    )
  }
  if (!configuration.isLoading && configuration.error !== null) {
    notices.push(
      <div className="dsh-notice dsh-notice--error" role="alert" key="configuration">
        <span className="dsh-notice__title">Agent 配置读取失败</span>
        <span>{configuration.error}</span>
        <span>为避免使用错误模型，配置恢复前不会创建新运行。</span>
        <div className="dsh-notice__row">
          <button
            type="button"
            className="dsh-btn dsh-btn--outline dsh-btn--sm"
            onClick={configuration.reload}
          >
            重新读取
          </button>
        </div>
      </div>,
    )
  }
  const notice = notices.length > 0 ? <>{notices}</> : null

  const effortPicker = (
    <ChipSelect
      label="推理档位"
      value={configuration.isLoading ? '读取中' : effortLabels[configuredEffort]}
      selectedId={configuredEffort}
      disabled={
        live ||
        configuration.isLoading ||
        configuration.isSaving ||
        configuration.value === null
      }
      tooltip={
        live
          ? '运行中不能改档位；下一条消息会用新的档位。'
          : `下一轮使用 ${configuredModel?.label ?? configuration.value?.model ?? '服务端模型'} 的推理档位`
      }
      menuWidth={260}
      sections={[
        {
          heading: '推理档位',
          items: availableEfforts.map((effort) => ({
            id: effort,
            label: effortLabels[effort],
            description: effortDescriptions[effort],
          })),
        },
      ]}
      onSelect={(id) => {
        const current = configuration.value
        if (current === null) return
        void configuration.save({
          ...current,
          reasoning_effort: id === '' ? null : (id as AgentReasoningEffort),
        })
      }}
    />
  )

  const seat =
    pendingInput !== null ? (
      <QuestionCard
        key={`${pendingInput.pending_input_id}:${pendingInput.pending_input_version}`}
        pending={pendingInput}
        errors={agent.answerErrors}
        isSubmitting={agent.isAnswering}
        onSubmit={(answers) => void agent.answer(answers)}
      />
    ) : waitingForInput ? (
      <TakeoverRecovery
        title="正在恢复 Agent 追问"
        description={
          agent.error ??
          '运行已经停在人工输入点，但题面尚未恢复。可以重新读取当前运行。'
        }
        busy={agent.isRestoring}
        onRetry={() => void agent.refreshCurrentRun()}
      />
    ) : pendingAction !== null ? (
      <ApprovalPanel
        action={pendingAction}
        error={agent.actionError}
        isPending={agent.isDecidingAction}
        onDecide={(outcome, reason) =>
          void agent.decideAction(outcome, reason)
        }
      />
    ) : waitingForDecision ? (
      <TakeoverRecovery
        title={agent.isActionLoading ? '正在加载待审批操作' : '待审批操作尚未恢复'}
        description={
          agent.actionError ??
          '运行正在等待人工裁决；重新读取后会恢复经过安全投影的操作摘要。'
        }
        busy={agent.isActionLoading || agent.isRestoring}
        onRetry={() => void agent.refreshCurrentRun()}
      />
    ) : (
      <>
        {phase === 'hero' && (
          <EmptyHero
            workspaceName={workspaceName}
            modelControl={effortPicker}
            onOpenWorkspacePicker={
              workspaceManagementAvailable
                ? () => setWorkspaceDialogMode('pick')
                : undefined
            }
          />
        )}
        <InputBar
          draft={draft}
          onDraftChange={setDraft}
          onSubmit={handleSend}
          onStop={live ? () => void agent.control('cancel') : undefined}
          errorText={workbench.sendError}
          onErrorShown={workbench.dismissSendError}
          placeholder={
            blockedReason ??
            (live
              ? '任务运行中。可以先停止，或等它结束再发下一条。'
              : phase === 'hero'
                ? '描述你想要构建的内容…'
                : '描述你要交给 Agent 的任务，Enter 发送，Shift+Enter 换行')
          }
          running={live}
          busy={workbench.isSending || agent.isRestoring}
          disabled={!canStart || agent.isRestoring}
          variant={phase === 'hero' ? 'hero' : 'docked'}
          notice={notice}
          rightItems={phase === 'active' ? effortPicker : undefined}
        />
      </>
    )

  const runPill =
    run !== null && (live || settings.keepRunPill) ? (
      <span
        className="dsh-conv__runpill"
        role="status"
        data-tone={
          run.status === 'waiting_decision' || run.status === 'waiting_input'
            ? 'waiting'
            : run.status === 'failed' || run.status === 'manual_repair'
              ? 'error'
              : undefined
        }
      >
        <StateDot
          state={
            live
              ? 'ongoing'
              : run.status === 'completed'
                ? 'done'
                : run.status === 'failed' || run.status === 'manual_repair'
                  ? 'error'
                  : 'warning'
          }
          size={live ? 10 : 8}
        />
        {getAgentRunStatusLabel(run.status)}
        {live && elapsedMs !== null ? ` ${formatElapsed(elapsedMs)}` : ''}
      </span>
    ) : null

  // 转录、事件与运行状态任一变化都可能长出新内容，贴底判定跟着它们走。
  const stickToken = `${workbench.transcript.length}:${agent.events.length}:${runStatus ?? ''}:${tab}`

  return (
    <div className="agent-workbench dsh-root">
      <a className="agent-workbench__skip" href="#dsh-composer-input">
        跳至输入框
      </a>

      <div
        className="agent-workbench__frame"
        style={{ fontSize: `${settings.fontSize}px` }}
      >
        <AppFrame
          panels={panels}
          onPanelsChange={setPanels}
          detailsAvailable
          sidebar={({ collapsed, width, expandedWidth }) => (
            <Sidebar
              collapsed={collapsed}
              width={width}
              expandedWidth={expandedWidth}
              workspaceName={workspaceName}
              sessions={sessions}
              activeSessionId={activeSessionId}
              isLoading={isLoadingSessions}
              error={sessionsError}
              hasMore={nextCursor !== null}
              isLoadingMore={isLoadingMore}
              canStartSession={canStart}
              startBlockedReason={blockedReason}
              onToggle={() =>
                setPanels((current) =>
                  togglePanelSidebar(
                    current,
                    window.innerWidth < SIDEBAR_AUTO_COLLAPSE,
                  ),
                )
              }
              onNewSession={handleNewSession}
              onSelectSession={handleSelectSession}
              onLoadMore={loadMoreSessions}
              onRetry={() => setSessionsToken((value) => value + 1)}
              onManageWorkspaces={
                workspaceManagementAvailable
                  ? () => setWorkspaceDialogMode('create')
                  : undefined
              }
              onOpenSettings={() => setSettingsOpen(true)}
              onExit={onExit}
            />
          )}
          center={
            <ConversationRoot
              title={title}
              runPill={runPill}
              activeTab={tab}
              onTabChange={setTab}
              canPause={canPauseAgentRun(run)}
              canResume={canResumeAgentRun(run)}
              isControlPending={agent.isControlPending}
              onPause={() => void agent.control('pause')}
              onResume={() => void agent.control('resume')}
              detailsOpen={panels.details > 0}
              onToggleDetails={() =>
                setPanels((current) => togglePanelDetails(current))
              }
              phase={phase}
              fullBleed={tab === 'trajectory'}
              seat={seat}
              stickToken={stickToken}
            >
              {tab === 'trajectory' ? (
                <TrajectoryView events={agent.events} />
              ) : (
                <ChatView
                  run={run}
                  messages={workbench.transcript}
                  events={agent.events}
                  error={agent.error}
                  onDismissError={agent.dismissError}
                  onInspectCall={() => setTab('trajectory')}
                />
              )}
            </ConversationRoot>
          }
          details={
            <DetailsPanel
              run={run}
              streamStatus={agent.streamStatus}
              toolCallCount={calls.length}
            />
          }
        />

        {settingsOpen && (
          <SettingsPanel
            settings={settings}
            onChange={setSettings}
            theme={theme}
            onThemeChange={setTheme}
            readiness={readiness}
            readinessError={readinessError}
            streamStatus={agent.streamStatus}
            run={run}
            configuration={configuration.value}
            availableModels={configuration.availableModels}
            permissionModes={configuration.permissionModes}
            approvalPolicies={configuration.approvalPolicies}
            isConfigurationLoading={configuration.isLoading}
            isConfigurationSaving={configuration.isSaving}
            configurationError={configuration.error}
            configurationPersisted={activeSessionId !== null}
            canEditConfiguration={!live && canRunAgent}
            onSaveConfiguration={configuration.save}
            onResetLayout={() => setPanels(defaultPanelState)}
            onClose={() => setSettingsOpen(false)}
          />
        )}

        {workspaceDialogMode !== null &&
          onSwitchWorkspace !== undefined &&
          onWorkspacesChanged !== undefined && (
            <WorkspaceDialog
              initialMode={workspaceDialogMode}
              workspaces={workspaces}
              currentWorkspaceId={workspaceId ?? null}
              switchingWorkspaceId={switchingWorkspaceId}
              onSwitchWorkspace={onSwitchWorkspace}
              onWorkspacesChanged={onWorkspacesChanged}
              onClose={() => setWorkspaceDialogMode(null)}
            />
          )}
      </div>
    </div>
  )
}
