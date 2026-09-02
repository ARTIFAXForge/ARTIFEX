import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ApiRequestError } from '../../api/client'
import type { WorkspaceAccessItem } from '../auth/api'
import {
  canPauseAgentRun,
  canResumeAgentRun,
  getAgentRunStatusLabel,
  getAgentStreamStatusLabel,
  isAgentStreamDegraded,
} from '../agent/agentLogic'
import {
  archiveAgentSession,
  getAgentRuntimeReadiness,
  getAgentNotificationDeliveryCapabilities,
  listAgentNotifications,
  listAgentSessions,
  markAgentNotificationRead,
  pinAgentSession,
  unarchiveAgentSession,
  unpinAgentSession,
} from '../agent/api'
import type {
  AgentReasoningEffort,
  AgentNotificationDeliveryCapabilities,
  AgentRunStatus,
  AgentRuntimeComponent,
  AgentRuntimeReadiness,
  AgentSessionSummary,
} from '../agent/types'
import { ChatView } from './conversation/ChatView'
import { ChipSelect } from './conversation/ChipSelect'
import { useSmoothStreamingText } from './state/useSmoothStreamingText'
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
import {
  attentionKindForStatus,
  playAgentNotificationTone,
  requestBrowserNotificationPermission,
  showAgentDesktopNotification,
} from './notifications'
import { AppFrame } from './shell/AppFrame'
import { SIDEBAR_AUTO_COLLAPSE } from './shell/columns'
import {
  defaultPanelState,
  togglePanelDetails,
  togglePanelSidebar,
  type PanelState,
} from './shell/panels'
import { Sidebar } from './shell/Sidebar'
import { WorkspaceDialog } from './shell/WorkspaceDialog'
import { SettingsPanel } from './settings/SettingsPanel'
import {
  effortDescriptions,
  effortLabels,
} from './settings/workbenchSettings'
import { useAgentWorkbenchPreferences } from './settings/useAgentWorkbenchPreferences'
import { useWorkbenchSession } from './state/useWorkbenchSession'
import { TrajectoryView } from './trajectory/TrajectoryView'
import { StateDot, Toast } from './ui/atoms'
import { useElapsed } from './ui/useElapsed'
import {
  deriveAgentToolCalls,
  formatElapsed,
  getAgentSessionTitle,
} from './workbenchLogic'
import { useAgentConfiguration } from './useAgentConfiguration'
import {
  agentEffortDescription,
  agentErrorText,
  agentEffortLabel,
  agentRunStatusLabel,
  agentStreamStatusLabel,
  pickAgentText,
  useAgentWorkbenchLanguage,
  type AgentWorkbenchLanguage,
} from './i18n'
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
  /** 创建工作区后重读 /auth/me，让它进入现有账号上下文。 */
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

function messageOf(error: unknown, language: AgentWorkbenchLanguage): string {
  if (error instanceof ApiRequestError) {
    if (error.status === 403) return pickAgentText(language, '当前角色没有 Agent 运行权限。', 'Your role does not have permission to run Agent tasks.')
    if (error.status === 429) {
      const wait = error.retryAfterSeconds
      return wait
        ? pickAgentText(language, `请求过于频繁，请 ${wait} 秒后重试。`, `Too many requests. Try again in ${wait} seconds.`)
        : pickAgentText(language, '请求过于频繁，请稍后重试。', 'Too many requests. Try again later.')
    }
    if (error.status >= 500) return pickAgentText(language, `后端暂时不可用（${error.status}）。`, `The service is temporarily unavailable (${error.status}).`)
    return agentErrorText(error.message, language, `Request failed (${error.status}).`) ?? `Request failed (${error.status}).`
  }
  return error instanceof Error ? error.message : pickAgentText(language, '请求失败', 'Request failed')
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
  const { text } = useAgentWorkbenchLanguage()
  return (
    <div className="dsh-takeover">
      <div
        className="dsh-takeover__card"
        role="status"
        aria-label={title}
      >
        <div className="dsh-takeover__header">
          <div>
            <div className="dsh-takeover__eyebrow">{text('需要人工处理', 'Human action required')}</div>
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
              {busy ? text('读取中…', 'Loading…') : text('重新读取', 'Reload')}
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
 * （MIT），数据面完全走本仓库的 Agent 契约。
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
  workspaceName: workspaceNameProp,
  workspaces = [],
  switchingWorkspaceId = null,
  onSwitchWorkspace,
  onWorkspacesChanged,
  initialRunId = null,
  onRunChange,
  onExit,
}: AgentWorkbenchPageProps) {
  const { language, text } = useAgentWorkbenchLanguage()
  const workspaceName = workspaceNameProp ?? text('当前工作区', 'Current workspace')
  const [draft, setDraft] = useState('')
  const [tab, setTab] = useState<ConversationTab>('chat')
  const [panels, setPanels] = useState<PanelState>(defaultPanelState)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [notificationToast, setNotificationToast] = useState<{
    sequence: number
    text: string
  } | null>(null)
  const notificationToastSequenceRef = useRef(0)
  const deliveredNotificationIdsRef = useRef(new Set<string>())
  const locallyDeliveredBoundaryRef = useRef<string | null>(null)
  const [workspaceDialogOpen, setWorkspaceDialogOpen] = useState(false)
  const workspaceStamp = workspaceId ?? 'workspace-context'
  const {
    settings,
    setSettings,
    sync: preferenceSync,
    refresh: refreshPreferences,
  } = useAgentWorkbenchPreferences(workspaceStamp)
  const [notificationCapabilities, setNotificationCapabilities] = useState<
    AgentNotificationDeliveryCapabilities | null
  >(null)

  useEffect(() => {
    const controller = new AbortController()
    void getAgentNotificationDeliveryCapabilities(controller.signal)
      .then(setNotificationCapabilities)
      .catch(() => {
        if (!controller.signal.aborted) {
          setNotificationCapabilities({
            web_push_enabled: false,
            web_push_public_key: null,
            email_enabled: false,
          })
        }
      })
    return () => controller.abort()
  }, [workspaceStamp])

  const workbench = useWorkbenchSession({
    workflowName: chatWorkflowName,
    workflowVersion: chatWorkflowVersion,
    workspaceId,
    initialRunId,
  })
  const { agent } = workbench
  // 事件流按段到达，直接渲染会一块一块地蹦；这里摊成连续的打字机节奏。
  const smoothStreamingText = useSmoothStreamingText(workbench.streamingText)

  // ── 对话列表 ──────────────────────────────────────────────
  /**
   * 列表是恢复用的读取，不是实时源：戳里折进可见 Run 的状态，让运行到达新边界
   * 时刷新一次列表；实时进度仍然从 WebSocket 来。
   */
  const runStatus = agent.run?.status ?? null
  const [sessionsToken, setSessionsToken] = useState(0)
  const [showArchivedSessions, setShowArchivedSessions] = useState(false)
  const [sessionMutationId, setSessionMutationId] = useState<string | null>(null)
  const sessionsStamp = [
    workspaceStamp,
    showArchivedSessions ? 'archived' : 'active',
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
    listAgentSessions({
      limit: 30,
      archived: showArchivedSessions,
      signal: controller.signal,
    })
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
          error: messageOf(error, language),
        })
      })
    return () => controller.abort()
  }, [language, sessionsStamp, showArchivedSessions, workspaceStamp])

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
      archived: showArchivedSessions,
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
            ? { ...current, error: messageOf(error, language) }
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
  }, [isLoadingMore, language, nextCursor, sessionsStamp, showArchivedSessions, workspaceStamp])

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
    checkedAt: string | null
  }>({
    workspaceStamp: null,
    stamp: null,
    value: null,
    error: null,
    checkedAt: null,
  })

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
          checkedAt: new Date().toISOString(),
        })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setReadinessState({
          workspaceStamp,
          stamp: readinessStamp,
          value: null,
          error: messageOf(error, language),
          checkedAt: new Date().toISOString(),
        })
      })
    return () => controller.abort()
  }, [language, readinessStamp, workspaceStamp])

  const hasCurrentWorkspaceReadiness =
    readinessState.workspaceStamp === workspaceStamp
  const readiness = hasCurrentWorkspaceReadiness
    ? readinessState.value
    : null
  const readinessError = hasCurrentWorkspaceReadiness
    ? readinessState.error
    : null
  const readinessCheckedAt = hasCurrentWorkspaceReadiness
    ? readinessState.checkedAt
    : null
  const runtimeBlockedReason =
    readiness !== null && !readiness.accepts_runs
      ? text(
          `Agent 运行时未就绪，暂不接受新任务（缺少 ${readiness.missing_components
          .map((component) => runtimeComponentLabels[component] ?? component)
          .join(' / ')}）。`,
          `Agent runtime is not ready and cannot accept new tasks (missing ${readiness.missing_components.join(' / ')}).`,
        )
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
  const calls = useMemo(
    () => deriveAgentToolCalls(agent.events, language),
    [agent.events, language],
  )

  const activeSessionId = workbench.sessionId
  const configuration = useAgentConfiguration(activeSessionId, workspaceId)
  const activeSession = sessions.find(
    (session) => session.session_id === activeSessionId,
  )
  // 标题优先用会话列表里的（和侧栏一致）；列表还没到就先用本次运行的目标。
  const title = activeSession
    ? getAgentSessionTitle(activeSession, language)
    : (run?.purpose ?? text('新对话', 'New chat'))

  const previousRunStatusRef = useRef<{
    runId: string
    status: AgentRunStatus
  } | null>(null)
  const baseDocumentTitleRef = useRef(document.title.replace(/^●\s*/, ''))

  useEffect(() => {
    const baseTitle = baseDocumentTitleRef.current
    const clearAttention = (): void => {
      if (document.visibilityState === 'visible') {
        document.title = baseTitle
      }
    }
    document.addEventListener('visibilitychange', clearAttention)
    return () => {
      document.removeEventListener('visibilitychange', clearAttention)
      document.title = baseTitle
    }
  }, [])

  useEffect(() => {
    if (run === null) {
      previousRunStatusRef.current = null
      return
    }
    const previous = previousRunStatusRef.current
    previousRunStatusRef.current = { runId: run.run_id, status: run.status }
    if (
      previous === null
      || previous.runId !== run.run_id
      || previous.status === run.status
    ) return

    const kind = attentionKindForStatus(run.status)
    if (kind === null) return
    const notificationEnabled = {
      waiting_input: settings.notifications.waitingInput,
      waiting_approval: settings.notifications.waitingApproval,
      completed: settings.notifications.completed,
      failed: settings.notifications.failed,
    }[kind]
    if (!notificationEnabled) return

    const copy = {
      waiting_input: {
        title: text('Agent 需要你的回答', 'Agent needs your input'),
        body: text(`“${title}”正在等待补充信息。`, `“${title}” is waiting for more information.`),
      },
      waiting_approval: {
        title: text('Agent 等待审批', 'Agent is waiting for approval'),
        body: text(`“${title}”有一项操作需要确认。`, `“${title}” has an action to review.`),
      },
      completed: {
        title: text('Agent 运行完成', 'Agent run completed'),
        body: text(`“${title}”已经完成。`, `“${title}” has completed.`),
      },
      failed: {
        title: text('Agent 运行需要处理', 'Agent run needs attention'),
        body: text(`“${title}”运行失败或需要人工修复。`, `“${title}” failed or needs manual repair.`),
      },
    }[kind]

    locallyDeliveredBoundaryRef.current = `${run.run_id}:${kind}`
    notificationToastSequenceRef.current += 1
    setNotificationToast({
      sequence: notificationToastSequenceRef.current,
      text: `${copy.title}：${copy.body}`,
    })
    if (settings.notifications.sound) playAgentNotificationTone()
    if (document.visibilityState !== 'visible') {
      if (settings.notifications.tabBadge) {
        document.title = `● ${baseDocumentTitleRef.current}`
      }
      if (settings.notifications.desktop) {
        showAgentDesktopNotification(copy.title, copy.body)
      }
    }
  }, [language, run, settings.notifications, text, title])

  useEffect(() => {
    let disposed = false
    let timer: number | null = null
    let inFlight = false

    const scheduleNext = (): void => {
      if (disposed) return
      if (timer !== null) window.clearTimeout(timer)
      timer = window.setTimeout(() => {
        timer = null
        void poll()
      }, 30_000)
    }

    const poll = async (): Promise<void> => {
      // 同一时刻只允许一条 30 秒定时链：切回前台只是提前跑这一轮，不再叠加新链。
      if (disposed || inFlight) return
      inFlight = true
      try {
        const page = await listAgentNotifications({ unreadOnly: true, limit: 50 })
        if (disposed) return
        const unseen = page.items.filter(
          (item) => !deliveredNotificationIdsRef.current.has(item.notification_id),
        )
        // 一轮只呈现最新一条，也只把这一条标记已读；其余留在未读队列里，下一轮继续
        // 呈现，而不是整页标记已读后静默丢掉。
        const latest = unseen[0]
        if (latest) {
          deliveredNotificationIdsRef.current.add(latest.notification_id)
          void markAgentNotificationRead(latest.notification_id).catch(() => undefined)
          const boundary = `${latest.run_id}:${latest.kind}`
          if (boundary !== locallyDeliveredBoundaryRef.current) {
            const enabled = {
              waiting_input: settings.notifications.waitingInput,
              waiting_approval: settings.notifications.waitingApproval,
              completed: settings.notifications.completed,
              failed: settings.notifications.failed,
            }[latest.kind]
            if (enabled) {
              notificationToastSequenceRef.current += 1
              setNotificationToast({
                sequence: notificationToastSequenceRef.current,
                text: `${latest.title}：${latest.body}`,
              })
              if (settings.notifications.sound) playAgentNotificationTone()
              if (document.visibilityState !== 'visible') {
                if (settings.notifications.tabBadge) {
                  document.title = `● ${baseDocumentTitleRef.current}`
                }
                if (settings.notifications.desktop) {
                  showAgentDesktopNotification(latest.title, latest.body)
                }
              }
            }
          }
        }
      } catch {
        // Notification delivery is best-effort and must never block the workbench.
      } finally {
        inFlight = false
        scheduleNext()
      }
    }

    const pollWhenVisible = (): void => {
      if (document.visibilityState !== 'visible' || inFlight) return
      // 取消排队中的那一轮，改为立刻跑：链还是同一条。
      if (timer !== null) {
        window.clearTimeout(timer)
        timer = null
      }
      void poll()
    }
    void poll()
    document.addEventListener('visibilitychange', pollWhenVisible)
    return () => {
      disposed = true
      if (timer !== null) window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', pollWhenVisible)
    }
  }, [settings.notifications, workspaceStamp])

  const configurationBlockedReason = configuration.isLoading
    ? text('正在读取 Agent 模型配置。', 'Loading Agent model configuration.')
    : configuration.value === null
      ? configuration.error ?? text('Agent 模型配置暂不可用。', 'Agent model configuration is unavailable.')
      : null
  const archivedSessionBlockedReason = activeSession?.archived_at
    ? text('该对话已归档，恢复后才能继续发送。', 'This chat is archived. Restore it to continue.')
    : null
  const canStart =
    canRunAgent &&
    runtimeBlockedReason === null &&
    configurationBlockedReason === null
  const blockedReason = !canRunAgent
    ? text('当前角色没有 Agent 运行权限。', 'Your role does not have permission to run Agent tasks.')
    : runtimeBlockedReason ?? configurationBlockedReason
  const composerBlockedReason = archivedSessionBlockedReason ?? blockedReason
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
    if (archivedSessionBlockedReason !== null) return
    const text = draft.trim()
    if (!text) return
    void workbench
      .send(
        text,
        configuration.value ?? undefined,
      )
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

  function showSessionActionToast(message: string): void {
    notificationToastSequenceRef.current += 1
    setNotificationToast({
      sequence: notificationToastSequenceRef.current,
      text: message,
    })
  }

  function handleToggleArchivedSessions(): void {
    if (showArchivedSessions && activeSession?.archived_at) {
      handleNewSession()
    }
    setShowArchivedSessions((current) => !current)
  }

  async function handleToggleSessionPin(
    session: AgentSessionSummary,
  ): Promise<void> {
    if (sessionMutationId !== null || session.archived_at) return
    setSessionMutationId(session.session_id)
    try {
      const updated = session.pinned_at
        ? await unpinAgentSession(session.session_id)
        : await pinAgentSession(session.session_id)
      setSessionsState((current) => ({
        ...current,
        items: current.items
          .map((item) => item.session_id === session.session_id
            ? {
                ...item,
                pinned_at: updated.pinned_at,
                archived_at: updated.archived_at,
              }
            : item)
          .sort((left, right) => {
            const pinOrder = Number(Boolean(right.pinned_at)) - Number(Boolean(left.pinned_at))
            if (pinOrder !== 0) return pinOrder
            return Date.parse(right.updated_at) - Date.parse(left.updated_at)
          }),
      }))
      showSessionActionToast(updated.pinned_at
        ? text('对话已置顶', 'Chat pinned')
        : text('已取消置顶', 'Chat unpinned'))
    } catch (error) {
      showSessionActionToast(messageOf(error, language))
    } finally {
      setSessionMutationId(null)
    }
  }

  async function handleToggleSessionArchive(
    session: AgentSessionSummary,
  ): Promise<void> {
    if (sessionMutationId !== null) return
    setSessionMutationId(session.session_id)
    const restoring = Boolean(session.archived_at)
    try {
      if (restoring) await unarchiveAgentSession(session.session_id)
      else await archiveAgentSession(session.session_id)
      setSessionsState((current) => ({
        ...current,
        items: current.items.filter(
          (item) => item.session_id !== session.session_id,
        ),
      }))
      if (!restoring && session.session_id === activeSessionId) {
        handleNewSession()
      }
      showSessionActionToast(restoring
        ? text('对话已恢复', 'Chat restored')
        : text('对话已归档', 'Chat archived'))
    } catch (error) {
      showSessionActionToast(messageOf(error, language))
    } finally {
      setSessionMutationId(null)
    }
  }

  const hasTranscript = workbench.transcript.length > 0
  const conversationStarted = hasTranscript || run !== null || workbench.isSending
  const phase: 'hero' | 'active' = conversationStarted ? 'active' : 'hero'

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
          {agentStreamStatusLabel(
            agent.streamStatus,
            language,
            getAgentStreamStatusLabel(agent.streamStatus),
          )}
        </span>
        <span>{text('恢复连接前，页面上的状态可能不是最新的。', 'Page status may be stale until the connection recovers.')}</span>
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
            ? text('运行时状态读取失败', 'Could not read runtime status')
            : text('Agent 运行时未就绪', 'Agent runtime is not ready')}
        </span>
        <span>{readinessError ?? runtimeBlockedReason}</span>
        <span>
          {readinessError !== null
            ? text('无法确认 Agent 是否接受新任务；提交仍会由服务端裁决。', 'Could not confirm whether Agent accepts new tasks. The service still makes the final decision.')
            : text('请确认后端已启用 Agent worker 后重试。', 'Make sure the Agent worker is enabled, then try again.')}
        </span>
        <div className="dsh-notice__row">
          <button
            type="button"
            className="dsh-btn dsh-btn--outline dsh-btn--sm"
            onClick={() => setReadinessToken((value) => value + 1)}
          >
            {text('重新检查', 'Check again')}
          </button>
        </div>
      </div>,
    )
  }
  if (!configuration.isLoading && configuration.error !== null) {
    notices.push(
      <div className="dsh-notice dsh-notice--error" role="alert" key="configuration">
        <span className="dsh-notice__title">{text('Agent 配置读取失败', 'Could not load Agent configuration')}</span>
        <span>{configuration.error}</span>
        <span>{text('为避免使用错误模型，配置恢复前不会创建新运行。', 'New runs are disabled until configuration is restored, preventing use of the wrong model.')}</span>
        <div className="dsh-notice__row">
          <button
            type="button"
            className="dsh-btn dsh-btn--outline dsh-btn--sm"
            onClick={configuration.reload}
          >
            {text('重新读取', 'Reload')}
          </button>
        </div>
      </div>,
    )
  }
  const notice = notices.length > 0 ? <>{notices}</> : null

  const effortPicker = (
    <ChipSelect
      label={text('推理档位', 'Reasoning effort')}
      value={configuration.isLoading
        ? text('读取中', 'Loading')
        : agentEffortLabel(configuredEffort, language, effortLabels[configuredEffort])}
      selectedId={configuredEffort}
      disabled={
        live ||
        configuration.isLoading ||
        configuration.isSaving ||
        configuration.value === null
      }
      tooltip={
        live
          ? text('运行中不能改档位；下一条消息会用新的档位。', 'Reasoning effort cannot change during a run. The next message will use the new setting.')
          : language === 'en-US'
            ? `Reasoning effort for the next run with ${configuredModel?.label ?? configuration.value?.model ?? 'the service model'}`
            : `下一轮使用 ${configuredModel?.label ?? configuration.value?.model ?? '服务端模型'} 的推理档位`
      }
      menuWidth={260}
      sections={[
        {
          heading: text('推理档位', 'Reasoning effort'),
          items: availableEfforts.map((effort) => ({
            id: effort,
            label: agentEffortLabel(effort, language, effortLabels[effort]),
            description: agentEffortDescription(effort, language, effortDescriptions[effort]),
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
        title={text('正在恢复 Agent 追问', 'Restoring Agent follow-up')}
        description={
          agentErrorText(agent.error, language, 'Could not restore the follow-up questions.') ??
          text('运行已经停在人工输入点，但题面尚未恢复。可以重新读取当前运行。', 'The run is waiting for human input, but the questions have not been restored. Reload the current run.')
        }
        busy={agent.isRestoring}
        onRetry={() => void agent.refreshCurrentRun()}
      />
    ) : pendingAction !== null ? (
      <ApprovalPanel
        action={pendingAction}
        error={agentErrorText(agent.actionError, language, 'Could not submit the approval decision.')}
        isPending={agent.isDecidingAction}
        onDecide={(outcome, reason) =>
          void agent.decideAction(outcome, reason)
        }
      />
    ) : waitingForDecision ? (
      <TakeoverRecovery
        title={agent.isActionLoading
          ? text('正在加载待审批操作', 'Loading pending approval')
          : text('待审批操作尚未恢复', 'Pending approval not restored')}
        description={
          agentErrorText(agent.actionError, language, 'Could not restore the pending approval.') ??
          text('运行正在等待人工裁决；重新读取后会恢复经过安全投影的操作摘要。', 'The run is waiting for a human decision. Reload to restore the safely projected action summary.')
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
                ? () => setWorkspaceDialogOpen(true)
                : undefined
            }
          />
        )}
        <InputBar
          draft={draft}
          onDraftChange={setDraft}
          onSubmit={handleSend}
          onStop={live ? () => void agent.control('cancel') : undefined}
          errorText={agentErrorText(workbench.sendError, language, 'Could not send the message.')}
          onErrorShown={workbench.dismissSendError}
          placeholder={
            composerBlockedReason ??
            (live
              ? text('任务运行中。可以先停止，或等它结束再发下一条。', 'A task is running. Stop it or wait for it to finish before sending another message.')
              : phase === 'hero'
                ? text('描述你想要构建的内容…', 'Describe what you want to build…')
                : text('描述你要交给 Agent 的任务，Enter 发送，Shift+Enter 换行', 'Describe the task for Agent. Enter to send, Shift+Enter for a new line'))
          }
          running={live}
          busy={workbench.isSending || agent.isRestoring}
          disabled={!canStart || archivedSessionBlockedReason !== null || agent.isRestoring}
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
        {agentRunStatusLabel(run.status, language, getAgentRunStatusLabel(run.status))}
        {live && elapsedMs !== null ? ` ${formatElapsed(elapsedMs)}` : ''}
      </span>
    ) : null

  // 转录、事件、流式回答与运行状态任一变化都可能长出新内容，贴底判定跟着它们走。
  const stickToken = `${workbench.transcript.length}:${agent.events.length}:${runStatus ?? ''}:${tab}:${(smoothStreamingText ?? '').length}`

  return (
    <div className="agent-workbench dsh-root">
      <a className="agent-workbench__skip" href="#dsh-composer-input">
        {text('跳至输入框', 'Skip to prompt input')}
      </a>

      <div className="agent-workbench__frame">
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
              showingArchived={showArchivedSessions}
              mutationSessionId={sessionMutationId}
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
              onToggleArchived={handleToggleArchivedSessions}
              onToggleSessionPin={(session) => void handleToggleSessionPin(session)}
              onToggleSessionArchive={(session) => void handleToggleSessionArchive(session)}
              onLoadMore={loadMoreSessions}
              onRetry={() => setSessionsToken((value) => value + 1)}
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
                  streamingText={smoothStreamingText}
                  error={agentErrorText(agent.error, language, 'The Agent request failed.')}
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
            readiness={readiness}
            readinessError={readinessError}
            readinessCheckedAt={readinessCheckedAt}
            streamStatus={agent.streamStatus}
            run={run}
            configuration={configuration.value}
            availableModels={configuration.availableModels}
            preferenceSync={preferenceSync}
            onRefreshPreferences={refreshPreferences}
            isConfigurationLoading={configuration.isLoading}
            isConfigurationSaving={configuration.isSaving}
            configurationError={configuration.error}
            configurationPersisted={activeSessionId !== null}
            canEditConfiguration={!live && canRunAgent && archivedSessionBlockedReason === null}
            onSaveConfiguration={configuration.save}
            onRefreshReadiness={() => setReadinessToken((value) => value + 1)}
            onRequestNotificationPermission={requestBrowserNotificationPermission}
            notificationCapabilities={notificationCapabilities}
            canStartFreshSession={!live}
            onStartFreshSession={() => {
              handleNewSession()
              setSettingsOpen(false)
            }}
            onResetLayout={() => setPanels(defaultPanelState)}
            onClose={() => setSettingsOpen(false)}
          />
        )}

        {workspaceDialogOpen &&
          onSwitchWorkspace !== undefined &&
          onWorkspacesChanged !== undefined && (
            <WorkspaceDialog
              workspaces={workspaces}
              currentWorkspaceId={workspaceId ?? null}
              switchingWorkspaceId={switchingWorkspaceId}
              onSwitchWorkspace={onSwitchWorkspace}
              onWorkspacesChanged={onWorkspacesChanged}
              onClose={() => setWorkspaceDialogOpen(false)}
            />
          )}
        {notificationToast && (
          <Toast
            key={notificationToast.sequence}
            text={notificationToast.text}
            holdMs={5_000}
            onDone={() => setNotificationToast(null)}
          />
        )}
      </div>
    </div>
  )
}
