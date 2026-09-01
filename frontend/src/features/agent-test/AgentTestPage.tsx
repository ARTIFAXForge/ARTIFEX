import { ThemedSelect } from '../../components/forms/ThemedSelect'
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'

import {
  Activity,
  AlertCircle,
  ArrowUp,
  Bot,
  CheckCircle2,
  CirclePause,
  CirclePlay,
  CircleStop,
  Clock3,
  Code2,
  FileJson,
  History,
  Info,
  LoaderCircle,
  MessageSquare,
  PanelRight,
  Plus,
  RefreshCcw,
  RotateCcw,
  SendHorizontal,
  Settings2,
  ShieldAlert,
  Sparkles,
  Terminal,
  Wifi,
  X,
} from 'lucide-react'

import { ApiRequestError, apiRequest } from '../../api/client'
import { useUiLanguage } from '../../i18n/uiLanguage'
import type { CurrentUser, WorkspaceAccessItem } from '../auth/api'
import {
  getAgentEventLabel,
  getAgentRunStatusClassName,
  getAgentRunStatusLabel,
} from '../agent/agentLogic'
import {
  buildAgentWebSocketUrl,
  buildAgentRunRequest,
  createAgentId,
  formatJson,
  REASONING_EFFORTS,
  readInputQuestions,
  toIntegerAtLeast,
  updatePendingMessagesByRun,
  type AgentInputQuestion,
  type ReasoningEffort,
} from './agentTestUtils'
import './AgentTestPage.css'

type JsonObject = Record<string, unknown>

type AgentSession = {
  session_id: string
  workspace_id: string
  created_by_actor_id: string
  title: string | null
  created_at: string
  updated_at: string
}

type AgentRun = {
  run_id: string
  session_id: string
  supervision_session_id?: string
  workspace_id?: string
  created_by_actor_id?: string
  workflow_name: string
  workflow_version: string
  purpose: string
  mode?: string
  requested_mode?: string
  effective_mode?: string
  requested_reasoning_effort?: ReasoningEffort | null
  effective_reasoning_effort?: ReasoningEffort | null
  status: string
  revision: number
  command_sequence: number
  last_event_sequence: number
  pending_input_id: string | null
  pending_input_version: number | null
  pending_action_id: string | null
  pending_action_version: number | null
  checkpoint_version: number | null
  budget_limits: JsonObject
  budget_usage: JsonObject
  terminal_reason: string | null
  error_code: string | null
  created_at: string
  updated_at: string
}

type AgentAction = {
  action_id: string
  run_id: string
  invocation_id: string
  tool_name: string
  tool_version: string
  action_version: number
  action_digest: string
  input_digest: string
  risk_level: number
  status: string
  summary: JsonObject
  current_decision_id: string | null
  current_decision_source: string | null
  current_decision_outcome: string | null
  created_at: string
  updated_at: string
}

type AgentMessage = {
  message_id: string
  session_id: string
  run_id: string | null
  sequence: number
  role: string
  message_type: string
  content_schema_version: string
  content: JsonObject
  pending_input_id: string | null
  created_at: string
}

type AgentRunEventSummary = {
  run_id: string
  session_id: string
  status: string
  revision: number
  last_event_sequence: number
}

type AgentEvent = {
  event_id: string
  stream_sequence: number
  session_id: string
  run_id: string | null
  run_sequence: number
  event_type: string
  run: AgentRunEventSummary | null
  message: AgentMessage | null
  payload: JsonObject
  occurred_at: string
}

type SessionMessagePage = {
  items: AgentMessage[]
  after_sequence: number
  next_after_sequence: number
  has_more: boolean
}

type RunEventPage = {
  items: AgentEvent[]
  after_sequence: number
  next_after_sequence: number
  has_more: boolean
}

type WorkspaceEventPage = {
  items: AgentEvent[]
  after_sequence: number
  next_after_sequence: number
  has_more: boolean
  head_sequence: number
}

type RequestLogEntry = {
  id: string
  createdAt: string
  label: string
  method: 'GET' | 'POST'
  path: string
  expectedStatus: number
  body: unknown
  state: 'pending' | 'success' | 'error'
  actualStatus?: number
  response?: unknown
  error?: unknown
}

type SocketFrameLog = {
  id: string
  receivedAt: string
  frame: unknown
}

type SocketState =
  | 'idle'
  | 'connecting'
  | 'open'
  | 'closed'
  | 'error'
  | 'resync-required'

type InspectorTab = 'config' | 'run' | 'events' | 'network'

type ConversationItem =
  | { kind: 'message'; order: number; message: AgentMessage }
  | { kind: 'event'; order: number; event: AgentEvent }

type ContextPreviewItem = {
  sequence: number
  role: string
  text: string
  tokenCount: number
  compacted?: boolean
}

type AgentTestPageProps = {
  user: CurrentUser
  currentWorkspace: WorkspaceAccessItem
}

const API_BASE_URL = (
  import.meta.env?.VITE_API_BASE_URL ?? '/api/v1'
).replace(/\/+$/, '')

const socketStateLabels: Record<SocketState, string> = {
  idle: '未连接',
  connecting: '连接中',
  open: '已连接',
  closed: '已关闭',
  error: '连接错误',
  'resync-required': '需要恢复',
}

const socketStateLabelsEnglish: Record<SocketState, string> = {
  idle: 'Disconnected',
  connecting: 'Connecting',
  open: 'Connected',
  closed: 'Closed',
  error: 'Connection error',
  'resync-required': 'Recovery required',
}

const terminalEventTypes = new Set([
  'run.input_received',
  'run.completed',
  'run.failed',
  'run.cancelled',
  'run.manual_repair',
  'run.manual_repair_summary',
])

const runStatusLabels: Record<string, string> = {
  queued: '排队中',
  running: '执行中',
  waiting_input: '等待补充信息',
  waiting_decision: '等待执行审批',
  paused: '已暂停',
  cancelling: '取消中',
  cancelled: '已取消',
  completed: '已完成',
  failed: '已失败',
  manual_repair: '需人工修复',
}

const runStatusLabelsEnglish: Record<string, string> = {
  queued: 'Queued',
  running: 'Running',
  waiting_input: 'Awaiting input',
  waiting_decision: 'Awaiting approval',
  paused: 'Paused',
  cancelling: 'Cancelling',
  cancelled: 'Cancelled',
  completed: 'Completed',
  failed: 'Failed',
  manual_repair: 'Manual repair required',
}

function getRunStatusLabel(status: string, english = false): string {
  return (english ? runStatusLabelsEnglish : runStatusLabels)[status]
    ?? getAgentRunStatusLabel(status, english ? 'en-US' : 'zh-CN')
}

function readStringValue(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value.trim() : null
}

function getMessageText(message: AgentMessage): string | null {
  const directText = [
    message.content.text,
    message.content.message,
    message.content.summary,
  ].map(readStringValue).find((value): value is string => value !== null)
  if (directText) return directText

  const blocks = message.content.blocks
  if (Array.isArray(blocks)) {
    const blockText = blocks
      .flatMap((block) => {
        if (typeof block === 'string') return [block]
        if (!block || typeof block !== 'object') return []
        const value = (block as JsonObject).text
        return typeof value === 'string' ? [value] : []
      })
      .join('\n')
      .trim()
    if (blockText) return blockText
  }
  return null
}

const contextMessageTypes = new Set(['user_message', 'assistant_message', 'system_message'])
const contextTokenBudget = 12_000

function buildContextPreview(
  messages: AgentMessage[],
  run: AgentRun | null,
  english = false,
): ContextPreviewItem[] {
  const ordered = [...messages]
    .filter((message) => contextMessageTypes.has(message.message_type))
    .sort((left, right) => left.sequence - right.sequence)
  const currentUser = run
    ? ordered.find((message) => message.run_id === run.run_id && message.message_type === 'user_message')
    : null
  const history = currentUser
    ? ordered.filter((message) => message.sequence < currentUser.sequence)
    : ordered
  const selected: ContextPreviewItem[] = []
  let used = 0
  for (let index = history.length - 1; index >= 0; index -= 1) {
    const message = history[index]
    const text = getMessageText(message) ?? (english ? '[Structured message]' : '[结构化消息]')
    const tokenCount = Math.max(1, Math.ceil(text.length / 4))
    if (used + tokenCount > contextTokenBudget) break
    selected.unshift({ sequence: message.sequence, role: message.role, text, tokenCount })
    used += tokenCount
  }
  if (history.length > selected.length) {
    selected.unshift({
      sequence: history[0]?.sequence ?? 0,
      role: 'system',
      text: `[Earlier conversation compacted: ${history.length - selected.length} messages omitted]`,
      tokenCount: 1,
      compacted: true,
    })
  }
  if (currentUser) {
    const text = getMessageText(currentUser) ?? (english ? '[Current user message]' : '[当前用户消息]')
    selected.push({
      sequence: currentUser.sequence,
      role: currentUser.role,
      text,
      tokenCount: Math.max(1, Math.ceil(text.length / 4)),
    })
  }
  return selected
}

function getMessageRoleLabel(role: string, english = false): string {
  if (role === 'user') return english ? 'You' : '你'
  if (role === 'assistant') return 'Agent'
  if (role === 'system') return english ? 'System' : '系统'
  return role || (english ? 'Unknown role' : '未知角色')
}

function getEventTone(eventType: string): 'neutral' | 'active' | 'success' | 'warning' | 'error' {
  if (eventType.endsWith('completed') || eventType.endsWith('succeeded')) return 'success'
  if (eventType.endsWith('failed') || eventType.includes('manual_repair')) return 'error'
  if (eventType.includes('requested') || eventType.includes('retry') || eventType.endsWith('paused')) return 'warning'
  if (eventType.endsWith('started') || eventType.endsWith('progress') || eventType.endsWith('called')) return 'active'
  return 'neutral'
}

function getEventSummary(event: AgentEvent, english = false): string {
  const payload = event.payload
  const summary = readStringValue(payload.summary)
  if (summary) return summary

  const toolName = readStringValue(payload.tool_name) ?? readStringValue(payload.tool)
  const toolVersion = readStringValue(payload.tool_version)
  const status = readStringValue(payload.status)
  const reason = readStringValue(payload.reason)
  const errorCode = readStringValue(payload.error_code)
  const terminalReason = readStringValue(payload.terminal_reason)
  const outcome = readStringValue(payload.outcome)
  const phase = readStringValue(payload.phase)
  const details = [
    toolName && `${toolName}${toolVersion ? `@${toolVersion}` : ''}`,
    phase,
    status,
    outcome,
    reason,
    errorCode,
    terminalReason,
  ].filter((value): value is string => Boolean(value))

  return details.join(' · ') || (english
    ? `${getAgentEventLabel(event.event_type, event.payload, 'en-US')} received`
    : `${getAgentEventLabel(event.event_type)}已收到`)
}

function getEventDate(value: string): number {
  const timestamp = Date.parse(value)
  return Number.isFinite(timestamp) ? timestamp : 0
}

function getBudgetNumber(value: unknown): number {
  const parsed = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(parsed) ? Math.max(0, parsed) : 0
}

function getBudgetProgress(usage: unknown, limit: unknown): number {
  const used = getBudgetNumber(usage)
  const maximum = getBudgetNumber(limit)
  if (maximum <= 0) return 0
  return Math.min(100, (used / maximum) * 100)
}

function formatDateTime(value: string, locale = 'zh-CN'): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(locale, {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

function EventCard({
  event,
  compact = false,
}: {
  event: AgentEvent
  compact?: boolean
}) {
  const { english, locale, text } = useUiLanguage()
  const tone = getEventTone(event.event_type)
  const title = getAgentEventLabel(event.event_type, event.payload, locale)
  const summary = getEventSummary(event, english)
  return (
    <article className={`agent-chat-event agent-chat-event--${tone}${compact ? ' agent-chat-event--compact' : ''}`}>
      <span className="agent-chat-event__icon" aria-hidden="true">
        <Activity size={compact ? 14 : 16} strokeWidth={1.8} />
      </span>
      <div className="agent-chat-event__body">
        <div className="agent-chat-event__head">
          <strong>{title}</strong>
          <code>run #{event.run_sequence}</code>
        </div>
        {summary !== title && <p>{summary}</p>}
        <div className="agent-chat-event__meta">
          <span>stream #{event.stream_sequence}</span>
          <time dateTime={event.occurred_at}>{formatDateTime(event.occurred_at, locale)}</time>
        </div>
        <details className="agent-chat-event__details">
          <summary>{text('查看原始事件', 'View raw event')}</summary>
          <pre>{formatJson(event)}</pre>
        </details>
      </div>
    </article>
  )
}

function encodePathPart(value: string): string {
  return encodeURIComponent(value)
}

function toInteger(value: unknown, fallback = 0): number {
  const parsed = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(parsed) ? Math.trunc(parsed) : fallback
}

function getErrorDescription(error: unknown): JsonObject {
  if (error instanceof ApiRequestError) {
    return {
      name: error.name,
      status: error.status,
      code: error.code,
      message: error.message,
      details: error.details,
      retry_after_seconds: error.retryAfterSeconds,
    }
  }
  if (error instanceof Error) {
    return { name: error.name, message: error.message }
  }
  return { message: String(error) }
}

function isAgentEvent(value: unknown): value is AgentEvent {
  return (
    typeof value === 'object' &&
    value !== null &&
    typeof (value as JsonObject).event_id === 'string' &&
    typeof (value as JsonObject).event_type === 'string' &&
    typeof (value as JsonObject).stream_sequence === 'number'
  )
}

function mergeEvents(events: AgentEvent[], incoming: AgentEvent[]): AgentEvent[] {
  if (incoming.length === 0) return events
  const byId = new Map(events.map((event) => [event.event_id, event]))
  for (const event of incoming) byId.set(event.event_id, event)
  return [...byId.values()]
    .sort((left, right) => left.stream_sequence - right.stream_sequence)
    .slice(-300)
}

function mergeMessages(
  messages: AgentMessage[],
  incoming: AgentMessage[],
): AgentMessage[] {
  if (incoming.length === 0) return messages
  const byId = new Map(messages.map((message) => [message.message_id, message]))
  for (const message of incoming) byId.set(message.message_id, message)
  return [...byId.values()]
    .sort((left, right) => left.sequence - right.sequence)
    .slice(-300)
}

function getPendingInputId(
  message: AgentMessage | null,
  run: AgentRun | null,
): string | null {
  const fromContent = message?.content.pending_input_id
  return (
    message?.pending_input_id ??
    (typeof fromContent === 'string' ? fromContent : null) ??
    run?.pending_input_id ??
    null
  )
}

function getPendingInputVersion(message: AgentMessage | null): number | null {
  const version = message?.content.pending_input_version
  return typeof version === 'number' ? version : null
}

function getCheckpointVersion(
  message: AgentMessage | null,
  run: AgentRun | null,
): number | null {
  const version = message?.content.checkpoint_version
  return typeof version === 'number'
    ? version
    : run?.checkpoint_version ?? null
}

export function AgentTestPage({
  user,
  currentWorkspace,
}: AgentTestPageProps) {
  const { english, locale, text } = useUiLanguage()
  const [workspaceId, setWorkspaceId] = useState(currentWorkspace.workspace_id)
  const [sessionTitle, setSessionTitle] = useState(
    text('Agent API 一次性测试', 'One-time Agent API test'),
  )
  const [workflowName, setWorkflowName] = useState('person_job_matching')
  const [workflowVersion, setWorkflowVersion] = useState('1')
  const [purpose, setPurpose] = useState(
    text(
      '验证 ask_me 的创建、事件推送和追问恢复',
      'Validate ask_me creation, event delivery, and question recovery',
    ),
  )
  const [userMessage, setUserMessage] = useState(
    text(
      '请分析这个候选人是否适合该岗位',
      'Assess whether this candidate is a good fit for the role',
    ),
  )
  const [reasoningEffort, setReasoningEffort] = useState<
    ReasoningEffort | ''
  >('')
  const [maxTurns, setMaxTurns] = useState(8)
  const [maxLlmRequests, setMaxLlmRequests] = useState(12)
  const [maxToolCalls, setMaxToolCalls] = useState(16)
  const [maxRepeatedAction, setMaxRepeatedAction] = useState(2)

  const [session, setSession] = useState<AgentSession | null>(null)
  const [run, setRun] = useState<AgentRun | null>(null)
  const [pendingMessage, setPendingMessage] = useState<AgentMessage | null>(
    null,
  )
  const [pendingAction, setPendingAction] = useState<AgentAction | null>(null)
  const [decisionReason, setDecisionReason] = useState('')
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [controlReason, setControlReason] = useState(
    text('用户主动操作', 'User-initiated operation'),
  )
  const [messages, setMessages] = useState<AgentMessage[]>([])
  const [events, setEvents] = useState<AgentEvent[]>([])
  const [requestLogs, setRequestLogs] = useState<RequestLogEntry[]>([])
  const [socketFrames, setSocketFrames] = useState<SocketFrameLog[]>([])
  const [socketState, setSocketState] = useState<SocketState>('idle')
  const [connectionId, setConnectionId] = useState<string | null>(null)
  const [headSequence, setHeadSequence] = useState(0)
  const [lastStreamSequence, setLastStreamSequence] = useState(0)
  const [busyAction, setBusyAction] = useState<string | null>(null)
  const [actionError, setActionError] = useState<JsonObject | null>(null)
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('config')
  const [inspectorOpen, setInspectorOpen] = useState(true)

  const cursorRef = useRef(0)
  const socketRef = useRef<WebSocket | null>(null)
  const socketWorkspaceIdRef = useRef<string | null>(null)
  const socketConnectPromiseRef = useRef<Promise<void> | null>(null)
  const activeRunIdRef = useRef<string | null>(null)
  const pendingMessagesByRunRef = useRef<Map<string, AgentMessage>>(new Map())
  const decisionRequestKeysRef = useRef<Map<string, string>>(new Map())

  const pendingActionId = useMemo(() => {
    if (!run || run.status !== 'waiting_decision') return null
    if (run.pending_action_id) return run.pending_action_id
    for (let index = events.length - 1; index >= 0; index -= 1) {
      const event = events[index]
      if (event.run_id !== run.run_id) continue
      if (event.event_type === 'run.action_decided') return null
      if (event.event_type === 'run.action_requested') {
        return readStringValue(event.payload.action_id)
      }
    }
    return null
  }, [events, run])

  const pendingQuestions = useMemo<AgentInputQuestion[]>(
    () => readInputQuestions(pendingMessage?.content),
    [pendingMessage],
  )
  const pendingQuestionKey = pendingQuestions
    .map((question) => question.questionId)
    .join('|')

  useEffect(() => {
    setAnswers((current) => {
      const next: Record<string, string> = {}
      for (const question of pendingQuestions) {
        next[question.questionId] = current[question.questionId] ?? ''
      }
      return next
    })
  }, [pendingQuestionKey, pendingQuestions])

  useEffect(() => {
    const runId = run?.run_id ?? null
    activeRunIdRef.current = runId
    setPendingMessage(
      runId ? (pendingMessagesByRunRef.current.get(runId) ?? null) : null,
    )
  }, [run?.run_id])

  const appendSocketFrame = useCallback((frame: unknown) => {
    setSocketFrames((current) => [
      {
        id: createAgentId('wsframe'),
        receivedAt: new Date().toISOString(),
        frame,
      },
      ...current,
    ].slice(0, 200))
  }, [])

  const applyEvents = useCallback((incoming: AgentEvent[]) => {
    if (incoming.length === 0) return
    const orderedIncoming = incoming.length === 1
      ? incoming
      : [...incoming].sort(
        (left, right) => left.stream_sequence - right.stream_sequence,
      )
    const highestSequence = orderedIncoming.reduce(
      (highest, event) => Math.max(highest, event.stream_sequence),
      cursorRef.current,
    )
    if (highestSequence > cursorRef.current) {
      cursorRef.current = highestSequence
      setLastStreamSequence(highestSequence)
    }
    setEvents((current) => mergeEvents(current, orderedIncoming))
    const incomingMessages = orderedIncoming
      .map((event) => event.message)
      .filter((message): message is AgentMessage => message !== null)
    if (incomingMessages.length > 0) {
      setMessages((current) => mergeMessages(current, incomingMessages))
    }
    let pendingByRun = pendingMessagesByRunRef.current
    for (const event of orderedIncoming) {
      pendingByRun = updatePendingMessagesByRun(
        pendingByRun,
        event,
        terminalEventTypes,
      )
    }
    pendingMessagesByRunRef.current = pendingByRun
    const activeRunId = activeRunIdRef.current
    if (activeRunId && orderedIncoming.some((event) => event.run_id === activeRunId)) {
      setPendingMessage(pendingByRun.get(activeRunId) ?? null)
    }
    if (orderedIncoming.some((event) => event.run)) {
      setRun((current) => {
        let next = current
        for (const event of orderedIncoming) {
          if (!event.run) continue
          const runProjection = event.run
          const requestedActionId = event.event_type === 'run.action_requested'
            ? readStringValue(event.payload.action_id)
            : null
          const requestedActionVersion = event.event_type === 'run.action_requested' &&
            typeof event.payload.action_version === 'number' &&
            Number.isInteger(event.payload.action_version) &&
            event.payload.action_version > 0
            ? event.payload.action_version
            : null
          const actionDecided = event.event_type === 'run.action_decided'
          if (
            !next ||
            next.run_id !== runProjection.run_id ||
            runProjection.revision < next.revision
          ) continue
          next = {
            ...next,
            status: runProjection.status,
            revision: Math.max(next.revision, runProjection.revision),
            last_event_sequence: Math.max(
              next.last_event_sequence,
              runProjection.last_event_sequence,
            ),
            pending_action_id: requestedActionId ?? (
              actionDecided ? null : next.pending_action_id
            ),
            pending_action_version: requestedActionVersion ?? (
              actionDecided ? null : next.pending_action_version
            ),
          }
        }
        return next
      })
    }
  }, [])

  const applyEvent = useCallback(
    (event: AgentEvent) => applyEvents([event]),
    [applyEvents],
  )

  const handleSocketFrame = useCallback(
    (frame: JsonObject) => {
      appendSocketFrame(frame)
      const type = typeof frame.type === 'string' ? frame.type : 'unknown'

      if (type === 'connection.ready') {
        setSocketState('open')
        setConnectionId(
          typeof frame.connection_id === 'string' ? frame.connection_id : null,
        )
        setHeadSequence(toInteger(frame.head_sequence))
        return
      }

      if (type === 'connection.heartbeat') {
        const heartbeatHead = toInteger(frame.head_sequence, headSequence)
        setHeadSequence((current) => Math.max(current, heartbeatHead))
        return
      }

      if (type === 'connection.resync_required') {
        setSocketState('resync-required')
        setHeadSequence(toInteger(frame.head_sequence))
        const socket = socketRef.current
        socketRef.current = null
        socketWorkspaceIdRef.current = null
        if (socket && socket.readyState !== WebSocket.CLOSED) {
          socket.close(1008, 'cursor resync required')
        }
        return
      }

      if (type === 'agent.event' && isAgentEvent(frame.event)) {
        applyEvent(frame.event)
      }
    },
    [appendSocketFrame, applyEvent, headSequence],
  )

  const appendRequestLog = useCallback((entry: RequestLogEntry) => {
    setRequestLogs((current) => [entry, ...current].slice(0, 200))
  }, [])

  const executeRequest = useCallback(
    async <T,>(
      label: string,
      method: 'GET' | 'POST',
      path: string,
      expectedStatus: number,
      body?: unknown,
      extraHeaders: Record<string, string> = {},
    ): Promise<T> => {
      const id = createAgentId('http')
      appendRequestLog({
        id,
        createdAt: new Date().toISOString(),
        label,
        method,
        path,
        expectedStatus,
        body: body ?? null,
        state: 'pending',
      })

      try {
        const data = await apiRequest<T>(path, {
          method,
          body: body === undefined ? undefined : JSON.stringify(body),
          headers: {
            'X-Workspace-ID': workspaceId,
            ...extraHeaders,
          },
        })
        setRequestLogs((current) =>
          current.map((entry) =>
            entry.id === id
              ? { ...entry, state: 'success', response: data }
              : entry,
          ),
        )
        return data
      } catch (error) {
        setRequestLogs((current) =>
          current.map((entry) =>
            entry.id === id
              ? {
                  ...entry,
                  state: 'error',
                  actualStatus:
                    error instanceof ApiRequestError ? error.status : undefined,
                  error: getErrorDescription(error),
                }
              : entry,
          ),
        )
        throw error
      }
    },
    [appendRequestLog, workspaceId],
  )

  const pendingActionRunId = run?.run_id ?? null
  const pendingActionVersion = run?.pending_action_version ?? null

  useEffect(() => {
    if (!pendingActionId || !pendingActionRunId) {
      setPendingAction(null)
      return
    }

    let active = true
    void executeRequest<AgentAction>(
      text('加载待审批 Action 脱敏摘要', 'Load redacted pending action summary'),
      'GET',
      `/agent/actions/${encodePathPart(pendingActionId)}`,
      200,
    ).then((action) => {
      if (!active) return
      if (
        action.action_id !== pendingActionId ||
        action.run_id !== pendingActionRunId ||
        (
          pendingActionVersion !== null &&
          action.action_version !== pendingActionVersion
        )
      ) {
        throw new Error(text('待审批 Action 与当前 Run、Action ID 或版本不一致', 'Pending action does not match the current run, action ID, or version'))
      }
      setPendingAction(action)
    }).catch((error) => {
      if (!active) return
      setPendingAction(null)
      setActionError(getErrorDescription(error))
    })

    return () => {
      active = false
    }
  }, [executeRequest, pendingActionId, pendingActionRunId, pendingActionVersion, text])

  const connectSocket = useCallback((): Promise<void> => {
    const requestedWorkspaceId = workspaceId.trim()
    if (!requestedWorkspaceId) {
      return Promise.reject(new Error(text('Workspace ID 不能为空', 'Workspace ID is required')))
    }
    if (
      socketRef.current?.readyState === WebSocket.OPEN &&
      socketWorkspaceIdRef.current === requestedWorkspaceId
    ) {
      return Promise.resolve()
    }
    if (
      socketConnectPromiseRef.current &&
      socketWorkspaceIdRef.current === requestedWorkspaceId
    ) {
      return socketConnectPromiseRef.current
    }

    const previousSocket = socketRef.current
    socketRef.current = null
    socketConnectPromiseRef.current = null
    socketWorkspaceIdRef.current = null
    if (previousSocket && previousSocket.readyState !== WebSocket.CLOSED) {
      previousSocket.close()
    }

    setSocketState('connecting')
    const promise = new Promise<void>((resolve, reject) => {
      let settled = false
      const socket = new WebSocket(
        buildAgentWebSocketUrl(
          API_BASE_URL,
          window.location.origin,
          requestedWorkspaceId,
          cursorRef.current,
        ),
      )
      socketRef.current = socket
      socketWorkspaceIdRef.current = requestedWorkspaceId

      socket.onopen = () => {
        if (socketRef.current !== socket) {
          socket.close()
          return
        }
        settled = true
        setSocketState('open')
        resolve()
      }
      socket.onmessage = (message) => {
        try {
          const frame = JSON.parse(String(message.data)) as JsonObject
          handleSocketFrame(frame)
        } catch (error) {
          appendSocketFrame({
            type: 'client.parse_error',
            raw: String(message.data),
            error: getErrorDescription(error),
          })
        }
      }
      socket.onerror = () => {
        if (socketRef.current === socket) setSocketState('error')
        if (!settled) {
          settled = true
          reject(new Error(text('WebSocket 连接失败', 'WebSocket connection failed')))
        }
      }
      socket.onclose = (event) => {
        if (socketRef.current === socket) {
          setSocketState('closed')
          socketRef.current = null
          socketWorkspaceIdRef.current = null
        }
        if (!settled) {
          settled = true
          reject(
            new Error(
              text(
                `WebSocket 在连接完成前关闭（code=${event.code || 'unknown'}）`,
                `WebSocket closed before connecting (code=${event.code || 'unknown'})`,
              ),
            ),
          )
        }
      }
    })
    socketConnectPromiseRef.current = promise
    promise.then(
      () => {
        if (socketConnectPromiseRef.current === promise) {
          socketConnectPromiseRef.current = null
        }
      },
      () => {
        if (socketConnectPromiseRef.current === promise) {
          socketConnectPromiseRef.current = null
        }
      },
    )
    return promise
  }, [appendSocketFrame, handleSocketFrame, text, workspaceId])

  const closeSocket = useCallback(() => {
    socketConnectPromiseRef.current = null
    socketWorkspaceIdRef.current = null
    const socket = socketRef.current
    socketRef.current = null
    if (socket && socket.readyState !== WebSocket.CLOSED) socket.close()
    setSocketState('closed')
  }, [])

  useEffect(() => {
    return () => {
      const socket = socketRef.current
      socketRef.current = null
      socketWorkspaceIdRef.current = null
      socketConnectPromiseRef.current = null
      if (socket && socket.readyState !== WebSocket.CLOSED) socket.close()
    }
  }, [])

  const loadSessionMessages = useCallback(async () => {
    if (!session) throw new Error(text('请先创建或选择会话', 'Create or select a session first'))
    let afterSequence = 0
    let latestPendingMessage: AgentMessage | null = null
    const loadedMessages: AgentMessage[] = []
    for (let pageNumber = 0; pageNumber < 20; pageNumber += 1) {
      const query = new URLSearchParams({
        after_sequence: String(afterSequence),
        limit: '100',
      })
      const page = await executeRequest<SessionMessagePage>(
        text('加载会话消息', 'Load session messages'),
        'GET',
        `/agent/sessions/${encodePathPart(session.session_id)}/messages?${query}`,
        200,
      )
      for (const message of page.items) {
        loadedMessages.push(message)
        if (message.run_id !== run?.run_id) continue
        if (message.message_type === 'input_request') {
          latestPendingMessage = message
        } else if (message.message_type === 'input_response') {
          latestPendingMessage = null
        }
      }
      const nextAfter = toInteger(page.next_after_sequence, afterSequence)
      if (!page.has_more || nextAfter <= afterSequence) break
      afterSequence = nextAfter
    }
    setMessages((current) => mergeMessages(current, loadedMessages))
    if (run) {
      if (run.status === 'waiting_input' && latestPendingMessage) {
        pendingMessagesByRunRef.current.set(run.run_id, latestPendingMessage)
        setPendingMessage(latestPendingMessage)
      } else {
        pendingMessagesByRunRef.current.delete(run.run_id)
        setPendingMessage(null)
      }
    }
  }, [executeRequest, run, session, text])

  const loadRunEvents = useCallback(async () => {
    if (!run) throw new Error(text('请先创建 Run', 'Create a run first'))
    let afterSequence = 0
    const loadedEvents: AgentEvent[] = []
    for (let pageNumber = 0; pageNumber < 20; pageNumber += 1) {
      const query = new URLSearchParams({
        after_sequence: String(afterSequence),
        limit: '100',
      })
      const page = await executeRequest<RunEventPage>(
        text('加载 Run 事件历史', 'Load run event history'),
        'GET',
        `/agent/runs/${encodePathPart(run.run_id)}/events?${query}`,
        200,
      )
      loadedEvents.push(...page.items)
      const nextAfter = toInteger(page.next_after_sequence, afterSequence)
      if (!page.has_more || nextAfter <= afterSequence) break
      afterSequence = nextAfter
    }
    applyEvents(loadedEvents)
  }, [applyEvents, executeRequest, run, text])

  const recoverWorkspaceEvents = useCallback(async () => {
    let afterSequence = cursorRef.current
    let finalHead = headSequence
    const loadedEvents: AgentEvent[] = []
    for (let pageNumber = 0; pageNumber < 20; pageNumber += 1) {
      const query = new URLSearchParams({
        after_sequence: String(afterSequence),
        limit: '100',
      })
      const page = await executeRequest<WorkspaceEventPage>(
        text('恢复 Workspace 事件', 'Recover workspace events'),
        'GET',
        `/agent/events?${query}`,
        200,
      )
      finalHead = page.head_sequence
      loadedEvents.push(...page.items)
      const nextAfter = toInteger(page.next_after_sequence, afterSequence)
      if (nextAfter > cursorRef.current) {
        cursorRef.current = nextAfter
        setLastStreamSequence(nextAfter)
      }
      if (!page.has_more || nextAfter <= afterSequence) break
      afterSequence = nextAfter
    }
    applyEvents(loadedEvents)
    setHeadSequence(finalHead)
    setSocketState('closed')
  }, [applyEvents, executeRequest, headSequence, text])

  const refreshRun = useCallback(async () => {
    if (!run) throw new Error(text('请先创建 Run', 'Create a run first'))
    const data = await executeRequest<AgentRun>(
      text('加载 Run 快照', 'Load run snapshot'),
      'GET',
      `/agent/runs/${encodePathPart(run.run_id)}`,
      200,
    )
    setRun(data)
  }, [executeRequest, run, text])

  const runBusyAction = useCallback(
    async (action: string, task: () => Promise<void>) => {
      if (busyAction) return
      setBusyAction(action)
      setActionError(null)
      try {
        await task()
      } catch (error) {
        setActionError(getErrorDescription(error))
      } finally {
        setBusyAction(null)
      }
    },
    [busyAction],
  )

  const handleDecideAction = useCallback(
    (outcome: 'approve' | 'deny') => {
      void runBusyAction(`${outcome}-action`, async () => {
        if (!run || !pendingAction || run.status !== 'waiting_decision') {
          throw new Error(text('当前没有可提交审批的 Agent Action', 'No Agent action is available for approval'))
        }
        if (
          pendingAction.run_id !== run.run_id ||
          pendingAction.action_id !== pendingActionId ||
          pendingAction.status !== 'waiting_decision'
        ) {
          throw new Error(text('待审批 Action 已变化，请先刷新最新状态', 'The pending action changed; refresh the latest state first'))
        }
        if (
          run.pending_action_version !== null &&
          pendingAction.action_version !== run.pending_action_version
        ) {
          throw new Error(text('待审批 Action 版本已变化，请先刷新最新状态', 'The pending action version changed; refresh the latest state first'))
        }
        const reason = decisionReason.trim()
        const requestSignature = [
          pendingAction.action_id,
          pendingAction.action_version,
          pendingAction.action_digest,
          outcome,
          reason,
        ].join('|')
        let idempotencyKey = decisionRequestKeysRef.current.get(requestSignature)
        if (!idempotencyKey) {
          idempotencyKey = createAgentId('decision')
          decisionRequestKeysRef.current.set(requestSignature, idempotencyKey)
        }
        const action = await executeRequest<AgentAction>(
          outcome === 'approve' ? text('批准 Agent Action', 'Approve Agent action') : text('拒绝 Agent Action', 'Deny Agent action'),
          'POST',
          `/agent/actions/${encodePathPart(pendingAction.action_id)}/decision`,
          202,
          {
            outcome,
            expected_action_digest: pendingAction.action_digest,
            expected_action_version: pendingAction.action_version,
            ...(reason ? { reason } : {}),
          },
          { 'Idempotency-Key': idempotencyKey },
        )
        if (action.action_id !== pendingAction.action_id || action.run_id !== run.run_id) {
          throw new Error(text('审批接口返回了与当前请求不匹配的 Action', 'The approval API returned an action that does not match the current request'))
        }
        setPendingAction(action)
        setDecisionReason('')
        await refreshRun()
      })
    },
    [
      decisionReason,
      executeRequest,
      pendingAction,
      pendingActionId,
      refreshRun,
      run,
      runBusyAction,
      text,
    ],
  )

  const handleCreateSession = useCallback(() => {
    void runBusyAction('create-session', async () => {
      const data = await executeRequest<AgentSession>(
        text('创建会话', 'Create session'),
        'POST',
        '/agent/sessions',
        201,
        sessionTitle.trim() ? { title: sessionTitle.trim() } : {},
      )
      setSession(data)
      setRun(null)
      setPendingMessage(null)
      setPendingAction(null)
      setDecisionReason('')
      activeRunIdRef.current = null
      pendingMessagesByRunRef.current = new Map()
      decisionRequestKeysRef.current = new Map()
      setMessages([])
      setEvents([])
      cursorRef.current = 0
      setLastStreamSequence(0)
    })
  }, [executeRequest, runBusyAction, sessionTitle, text])

  const handleCreateRun = useCallback(() => {
    void runBusyAction('create-run', async () => {
      let activeSession = session
      if (!activeSession) {
        activeSession = await executeRequest<AgentSession>(
          text('创建会话（Run 前置）', 'Create session before run'),
          'POST',
          '/agent/sessions',
          201,
          sessionTitle.trim() ? { title: sessionTitle.trim() } : {},
        )
        setSession(activeSession)
      }

      await connectSocket()
      const data = await executeRequest<AgentRun>(
        text('创建并排队 Run', 'Create and queue run'),
        'POST',
        `/agent/sessions/${encodePathPart(activeSession.session_id)}/runs`,
        202,
        buildAgentRunRequest({
          workflowName: workflowName.trim(),
          workflowVersion: workflowVersion.trim(),
          purpose: purpose.trim(),
          reasoningEffort,
          userMessage,
          budget: {
            max_turns: maxTurns,
            max_llm_requests: maxLlmRequests,
            max_tool_calls: maxToolCalls,
            max_repeated_action: maxRepeatedAction,
          },
        }),
        { 'Idempotency-Key': createAgentId('run') },
      )
      setPendingAction(null)
      setDecisionReason('')
      decisionRequestKeysRef.current = new Map()
      setRun(data)
    })
  }, [
    connectSocket,
    executeRequest,
    maxLlmRequests,
    maxRepeatedAction,
    maxToolCalls,
    maxTurns,
    purpose,
    reasoningEffort,
    runBusyAction,
    session,
    sessionTitle,
    text,
    userMessage,
    workflowName,
    workflowVersion,
  ])

  const handleSubmitAnswers = useCallback(() => {
    void runBusyAction('submit-answer', async () => {
      if (!run || !pendingMessage) throw new Error(text('当前没有可提交的追问', 'No follow-up question is available to submit'))
      const pendingInputId = getPendingInputId(pendingMessage, run)
      const pendingInputVersion =
        getPendingInputVersion(pendingMessage) ?? run.pending_input_version
      const expectedCheckpointVersion = getCheckpointVersion(
        pendingMessage,
        run,
      )
      if (!pendingInputId || pendingInputVersion === null) {
        throw new Error(text('追问缺少 pending_input_id 或 pending_input_version', 'The follow-up question is missing pending_input_id or pending_input_version'))
      }
      if (expectedCheckpointVersion === null) {
        throw new Error(text('追问缺少 expected_checkpoint_version', 'The follow-up question is missing expected_checkpoint_version'))
      }

      const normalizedAnswers = Object.fromEntries(
        Object.entries(answers).map(([key, value]) => [key, value.trim()]),
      )
      const missingQuestion = pendingQuestions.find(
        (question) => !normalizedAnswers[question.questionId],
      )
      if (missingQuestion) {
        throw new Error(text(`请先回答：${missingQuestion.prompt}`, `Answer first: ${missingQuestion.prompt}`))
      }

      const data = await executeRequest<AgentRun>(
        text('提交追问答案', 'Submit follow-up answers'),
        'POST',
        `/agent/runs/${encodePathPart(run.run_id)}/messages`,
        202,
        {
          pending_input_id: pendingInputId,
          pending_input_version: pendingInputVersion,
          expected_checkpoint_version: expectedCheckpointVersion,
          answers: normalizedAnswers,
        },
        { 'Idempotency-Key': createAgentId('answer') },
      )
      const currentPending = pendingMessagesByRunRef.current.get(run.run_id)
      if (currentPending?.message_id === pendingMessage.message_id) {
        pendingMessagesByRunRef.current.delete(run.run_id)
      }
      setPendingMessage(
        pendingMessagesByRunRef.current.get(run.run_id) ?? null,
      )
      setRun(data)
    })
  }, [answers, executeRequest, pendingMessage, pendingQuestions, run, runBusyAction, text])

  const handleControl = useCallback(
    (action: 'pause' | 'resume' | 'cancel') => {
      void runBusyAction(action, async () => {
        if (!run) throw new Error(text('请先创建 Run', 'Create a run first'))
        const data = await executeRequest<AgentRun>(
          `${action} Run`,
          'POST',
          `/agent/runs/${encodePathPart(run.run_id)}/${action}`,
          202,
          controlReason.trim() ? { reason: controlReason.trim() } : {},
          { 'Idempotency-Key': createAgentId('control') },
        )
        setRun(data)
      })
    },
    [controlReason, executeRequest, run, runBusyAction, text],
  )

  const handleLoadEverything = useCallback(() => {
    void runBusyAction('load-everything', async () => {
      await refreshRun()
      await loadSessionMessages()
      await loadRunEvents()
      await recoverWorkspaceEvents()
    })
  }, [loadRunEvents, loadSessionMessages, recoverWorkspaceEvents, refreshRun, runBusyAction])

  const handleReset = useCallback(() => {
    closeSocket()
    setSession(null)
    setRun(null)
    setPendingMessage(null)
    setPendingAction(null)
    setDecisionReason('')
    activeRunIdRef.current = null
    pendingMessagesByRunRef.current = new Map()
    decisionRequestKeysRef.current = new Map()
    setAnswers({})
    setMessages([])
    setEvents([])
    setRequestLogs([])
    setSocketFrames([])
    setConnectionId(null)
    setHeadSequence(0)
    setLastStreamSequence(0)
    cursorRef.current = 0
    setActionError(null)
  }, [closeSocket])

  const handleWorkspaceChange = useCallback(
    (nextWorkspaceId: string) => {
      if (nextWorkspaceId === workspaceId) return
      closeSocket()
      setWorkspaceId(nextWorkspaceId)
      setSession(null)
      setRun(null)
      setPendingMessage(null)
      setPendingAction(null)
      setDecisionReason('')
      activeRunIdRef.current = null
      pendingMessagesByRunRef.current = new Map()
      decisionRequestKeysRef.current = new Map()
      setAnswers({})
      setMessages([])
      setEvents([])
      setRequestLogs([])
      setSocketFrames([])
      setConnectionId(null)
      setHeadSequence(0)
      setLastStreamSequence(0)
      cursorRef.current = 0
      setActionError(null)
    },
    [closeSocket, workspaceId],
  )

  const sortedEvents = useMemo(
    () => [...events].sort(
      (left, right) => right.stream_sequence - left.stream_sequence,
    ),
    [events],
  )
  const sortedMessages = useMemo(
    () => [...messages].sort(
      (left, right) => right.sequence - left.sequence,
    ),
    [messages],
  )
  const conversationItems = useMemo<ConversationItem[]>(() => {
    const sessionMessages = session
      ? messages.filter((message) => message.session_id === session.session_id)
      : messages
    const runEvents = run
      ? events.filter((event) => event.run_id === run.run_id)
      : []

    return [
      ...sessionMessages.map((message) => ({
        kind: 'message' as const,
        order: getEventDate(message.created_at),
        message,
      })),
      ...runEvents.map((event) => ({
        kind: 'event' as const,
        order: getEventDate(event.occurred_at),
        event,
      })),
    ].sort((left, right) => {
      if (left.order !== right.order) return left.order - right.order
      if (left.kind === 'message' && right.kind === 'message') {
        return left.message.sequence - right.message.sequence
      }
      if (left.kind === 'event' && right.kind === 'event') {
        return left.event.run_sequence - right.event.run_sequence
      }
      return left.kind === 'message' ? -1 : 1
    })
  }, [events, messages, run, session])

  const activeRunStatus = run
    ? getRunStatusLabel(run.status, english)
    : text('尚未创建运行', 'No run created')
  const isRunActive = run?.status === 'queued' || run?.status === 'running'
  const latestProgressEvent = run
    ? sortedEvents.find(
        (event) =>
          event.run_id === run.run_id &&
          (event.event_type === 'run.progress' ||
            event.event_type === 'run.tool_called' ||
            event.event_type === 'run.tool_result') &&
          Boolean(readStringValue(event.payload.summary)),
      )
    : undefined
  const latestProgressSummary = latestProgressEvent
    ? getAgentEventLabel(latestProgressEvent.event_type, latestProgressEvent.payload, locale)
    : run?.status === 'queued'
      ? text('任务已经进入队列，正在等待 Agent 开始处理', 'The task is queued and waiting for Agent processing')
      : text('Agent 已开始处理任务，正在等待第一条实时进度', 'Agent processing has started; waiting for the first live update')
  const isRunTerminal = Boolean(
    run && ['completed', 'failed', 'manual_repair', 'cancelled'].includes(run.status),
  )
  const isWaitingForInput = run?.status === 'waiting_input' && pendingMessage
  const isWaitingForDecision = run?.status === 'waiting_decision'
  const contextPreview = useMemo(
    () => buildContextPreview(messages, run, english),
    [english, messages, run],
  )
  const contextTokenCount = contextPreview.reduce((total, item) => total + item.tokenCount, 0)

  return (
    <main className="agent-test-page">
      <header className="agent-chat-topbar">
        <div className="agent-chat-topbar__brand">
          <span className="agent-chat-topbar__mark" aria-hidden="true">
            <Bot size={18} strokeWidth={1.8} />
          </span>
          <div>
            <strong>ARTIFEX</strong>
            <span>Agent Test</span>
          </div>
        </div>
        <div className="agent-chat-topbar__context">
          <span>{session?.title ?? text('新建 Agent 测试', 'New Agent test')}</span>
          <code>{workspaceId || text('未选择工作区', 'No workspace selected')}</code>
        </div>
        <div className="agent-chat-topbar__actions">
          <span className={`agent-chat-connection agent-chat-connection--${socketState}`} role="status" aria-live="polite">
            <Wifi size={14} aria-hidden="true" />
            <span>{(english ? socketStateLabelsEnglish : socketStateLabels)[socketState]}</span>
          </span>
          <span className="agent-chat-cursor">{text('游标', 'Cursor')} {lastStreamSequence} / head {headSequence}</span>
          {connectionId && <code className="agent-chat-connection-id">{connectionId}</code>}
          <button
            type="button"
            className="agent-chat-icon-button agent-chat-icon-button--inspector"
            aria-label={inspectorOpen ? text('关闭调试检查器', 'Close debug inspector') : text('打开调试检查器', 'Open debug inspector')}
            title={inspectorOpen ? text('关闭调试检查器', 'Close debug inspector') : text('打开调试检查器', 'Open debug inspector')}
            onClick={() => setInspectorOpen((current) => !current)}
          >
            <PanelRight size={17} aria-hidden="true" />
          </button>
        </div>
      </header>

      <div className="agent-chat-layout">
        <aside className="agent-chat-sidebar" aria-label={text('Agent 测试导航', 'Agent test navigation')}>
          <button
            type="button"
            className="agent-chat-new-button"
            disabled={busyAction !== null}
            onClick={handleReset}
          >
            <Plus size={16} aria-hidden="true" />
            <span>{text('新建测试', 'New test')}</span>
          </button>

          <div className="agent-chat-sidebar__section">
            <span className="agent-chat-sidebar__label">{text('当前会话', 'Current session')}</span>
            <div className="agent-chat-session-item agent-chat-session-item--active">
              <MessageSquare size={15} aria-hidden="true" />
              <span>
                <strong>{session?.title ?? text('尚未创建会话', 'No session created')}</strong>
                <small>{session ? session.session_id : text('发送第一条消息后创建', 'Created after the first message')}</small>
              </span>
            </div>
          </div>

          <nav className="agent-chat-sidebar__nav" aria-label={text('测试视图', 'Test views')}>
            <button type="button" className="is-active" onClick={() => setInspectorOpen(false)}>
              <MessageSquare size={15} aria-hidden="true" />
              <span>{text('对话', 'Conversation')}</span>
            </button>
            <button
              type="button"
              onClick={() => {
                setInspectorTab('events')
                setInspectorOpen(true)
              }}
            >
              <Activity size={15} aria-hidden="true" />
              <span>{text('事件', 'Events')}</span>
              <em>{events.length}</em>
            </button>
            <button
              type="button"
              onClick={() => {
                setInspectorTab('network')
                setInspectorOpen(true)
              }}
            >
              <Terminal size={15} aria-hidden="true" />
              <span>{text('网络日志', 'Network log')}</span>
              <em>{requestLogs.length + socketFrames.length}</em>
            </button>
            <button
              type="button"
              onClick={() => {
                setInspectorTab('config')
                setInspectorOpen(true)
              }}
            >
              <Settings2 size={15} aria-hidden="true" />
              <span>{text('运行配置', 'Run configuration')}</span>
            </button>
          </nav>

          <div className="agent-chat-sidebar__status">
            <div className="agent-chat-sidebar__status-head">
              <span className={`agent-chat-status-dot agent-chat-status-dot--${socketState}`} aria-hidden="true" />
              <span>{text('连接状态', 'Connection status')}</span>
              <strong>{(english ? socketStateLabelsEnglish : socketStateLabels)[socketState]}</strong>
            </div>
            <dl>
              <div>
                <dt>Workspace</dt>
                <dd>{workspaceId || '—'}</dd>
              </div>
              <div>
                <dt>Run</dt>
                <dd>{run ? getRunStatusLabel(run.status, english) : '—'}</dd>
              </div>
            </dl>
          </div>

          <div className="agent-chat-sidebar__identity">
            <span className="agent-chat-avatar agent-chat-avatar--user" aria-hidden="true">
              {(user.display_name || user.email || user.user_id).slice(0, 1).toUpperCase()}
            </span>
            <span>
              <strong>{user.display_name || user.email || user.user_id}</strong>
              <small>{currentWorkspace.workspace_name}</small>
            </span>
          </div>
        </aside>

        <section className="agent-chat-main" aria-labelledby="agent-chat-title">
          <div className="agent-chat-thread" id="agent-chat-transcript">
            <div className="agent-chat-thread__inner">
              <header className="agent-chat-thread__header">
                <div>
                  <p className="agent-chat-eyebrow"><Sparkles size={13} aria-hidden="true" /> {text('Agent 调试会话', 'Agent debug session')}</p>
                  <h1 id="agent-chat-title">{session?.title ?? text('让 Agent 开始工作', 'Start working with Agent')}</h1>
                  <p>
                    {run?.purpose ?? text(
                      '用自然语言发起一次真实 Run。服务端事件、持久化消息和原始响应会在这条对话中同步呈现。',
                      'Start a real run in natural language. Server events, persisted messages, and raw responses appear in this conversation.',
                    )}
                  </p>
                  <div className="agent-chat-context-badge" role="status" aria-label={text('单上下文状态', 'Single-context status')}>
                    <History size={14} aria-hidden="true" />
                    <span>
                      {english
                        ? `${contextPreview.length} in current context · ${messages.length} total session records · about ${contextTokenCount.toLocaleString(locale)} tokens`
                        : `当前上下文 ${contextPreview.length} 条 · Session 总记录 ${messages.length} 条 · 约 ${contextTokenCount.toLocaleString(locale)} tokens`}
                    </span>
                  </div>
                </div>
                {run && (
                  <span className={`agent-chat-run-status agent-chat-run-status--${getAgentRunStatusClassName(run.status)}`}>
                    <span aria-hidden="true" />
                    {activeRunStatus}
                  </span>
                )}
              </header>

              {actionError && (
                <section className="agent-chat-alert" role="alert">
                  <AlertCircle size={17} aria-hidden="true" />
                  <div>
                    <strong>{text('最近操作失败', 'Latest operation failed')}</strong>
                    <pre>{formatJson(actionError)}</pre>
                  </div>
                </section>
              )}

              {conversationItems.length === 0 ? (
                <section className="agent-chat-empty" aria-label={text('开始测试', 'Start test')}>
                  <span className="agent-chat-empty__icon" aria-hidden="true"><Bot size={24} strokeWidth={1.6} /></span>
                  <h2>{text('从一条消息开始', 'Start with a message')}</h2>
                  <p>{text(
                    '输入任务后，页面会先建立 Session 和 WebSocket，再提交 Run；不会用本地假消息替代服务端结果。',
                    'After you enter a task, the page creates a session and WebSocket before submitting the run; server results are never replaced by local mock messages.',
                  )}</p>
                  <div className="agent-chat-suggestions" aria-label={text('示例任务', 'Example tasks')}>
                    {(english ? [
                      'Assess whether this candidate is a good fit for the role',
                      'Summarize the core skill requirements for backend engineers',
                      'Check the actual progress and failure count of recent job imports',
                      'Review capability evolution and technology trends for AI roles',
                    ] : [
                      '分析这个候选人是否适合该岗位',
                      '梳理后端工程师岗位的核心技能要求',
                      '查询最近岗位导入任务的实际进度和失败数量',
                      '查看人工智能岗位的能力演化和技术趋势',
                    ]).map((suggestion) => (
                      <button key={suggestion} type="button" onClick={() => setUserMessage(suggestion)}>
                        <span>{suggestion}</span>
                        <ArrowUp size={14} aria-hidden="true" />
                      </button>
                    ))}
                  </div>
                </section>
              ) : (
                <div className="agent-chat-conversation" aria-label={text('会话记录', 'Conversation history')}>
                  {conversationItems.map((item) => {
                    if (item.kind === 'event') {
                      return <EventCard key={`event-${item.event.event_id}`} event={item.event} />
                    }

                    const message = item.message
                    const messageText = getMessageText(message)
                    const questions = readInputQuestions(message.content)
                    const isCurrentPending = pendingMessage?.message_id === message.message_id
                    const messageAnswers = message.content.answers
                    const answerEntries = messageAnswers && typeof messageAnswers === 'object'
                      ? Object.entries(messageAnswers as JsonObject).filter(([, value]) => typeof value === 'string')
                      : []

                    return (
                      <article key={`message-${message.message_id}`} className={`agent-chat-message agent-chat-message--${message.role}`}>
                        <span className={`agent-chat-avatar agent-chat-avatar--${message.role}`} aria-hidden="true">
                          {message.role === 'assistant' ? <Bot size={16} strokeWidth={1.7} /> : message.role === 'system' ? <Info size={15} /> : <span>{(user.display_name || user.email || text('你', 'You')).slice(0, 1).toUpperCase()}</span>}
                        </span>
                        <div className="agent-chat-message__content">
                          <div className="agent-chat-message__head">
                            <strong>{getMessageRoleLabel(message.role, english)}</strong>
                            <span>
                              <code>{message.message_type}</code>
                              <time dateTime={message.created_at}>{formatDateTime(message.created_at, locale)}</time>
                            </span>
                          </div>
                          {messageText ? <p className="agent-chat-message__text">{messageText}</p> : null}
                          {message.message_type === 'input_request' && (
                            <div className={`agent-chat-question-card${isCurrentPending ? ' agent-chat-question-card--pending' : ''}`}>
                              <div className="agent-chat-question-card__head">
                                <div>
                                  <strong>{isCurrentPending ? text('Agent 需要你补充信息', 'Agent needs more information') : text('曾请求补充信息', 'Previously requested information')}</strong>
                                  <span>{isCurrentPending ? text('回答后 Run 会从当前 checkpoint 继续', 'The run resumes from the current checkpoint after your response') : text('这条追问已经处理或不再是当前挂起点', 'This question has been handled or is no longer pending')}</span>
                                </div>
                                <code>{getPendingInputId(message, run) ?? text('pending_input_id 缺失', 'pending_input_id missing')}</code>
                              </div>
                              {isCurrentPending ? (
                                <form
                                  className="agent-chat-answer-form"
                                  aria-label={text('Agent 追问', 'Agent follow-up question')}
                                  onSubmit={(event) => {
                                    event.preventDefault()
                                    handleSubmitAnswers()
                                  }}
                                >
                                  <div className="agent-chat-answer-meta">
                                    <span>message {message.message_id}</span>
                                    <span>input version {getPendingInputVersion(message) ?? '—'}</span>
                                    <span>checkpoint {getCheckpointVersion(message, run) ?? '—'}</span>
                                  </div>
                                  {pendingQuestions.length === 0 ? (
                                    <label className="agent-chat-field">
                                      <span>{text('answers（JSON 或文本）', 'answers (JSON or text)')}</span>
                                      <textarea
                                        rows={3}
                                        value={answers.answers ?? ''}
                                        onChange={(event) => setAnswers((current) => ({ ...current, answers: event.target.value }))}
                                      />
                                    </label>
                                  ) : (
                                    <div className="agent-chat-question-list">
                                      {pendingQuestions.map((question) => (
                                        <label key={question.questionId} className="agent-chat-field">
                                          <span>{question.prompt}</span>
                                          {question.options.length > 0 ? (
                                            <ThemedSelect
                                              value={answers[question.questionId] ?? ''}
                                              onChange={(event) => setAnswers((current) => ({ ...current, [question.questionId]: event.target.value }))}
                                            >
                                              <option value="">{text('请选择', 'Select')}</option>
                                              {question.options.map((option) => (
                                                <option key={option.label} value={option.label}>{option.label}{option.description ? ` · ${option.description}` : ''}</option>
                                              ))}
                                            </ThemedSelect>
                                          ) : (
                                            <input
                                              value={answers[question.questionId] ?? ''}
                                              onChange={(event) => setAnswers((current) => ({ ...current, [question.questionId]: event.target.value }))}
                                            />
                                          )}
                                        </label>
                                      ))}
                                    </div>
                                  )}
                                  <button type="submit" className="agent-chat-button agent-chat-button--primary" disabled={busyAction !== null}>
                                    {busyAction === 'submit-answer' ? <LoaderCircle size={15} className="is-spinning" aria-hidden="true" /> : <SendHorizontal size={15} aria-hidden="true" />}
                                    {busyAction === 'submit-answer' ? text('提交中…', 'Submitting…') : text('提交回答', 'Submit response')}
                                  </button>
                                </form>
                              ) : questions.length > 0 ? (
                                <ul className="agent-chat-question-preview">
                                  {questions.map((question) => <li key={question.questionId}>{question.prompt}</li>)}
                                </ul>
                              ) : null}
                            </div>
                          )}
                          {message.message_type === 'input_response' && answerEntries.length > 0 && (
                            <dl className="agent-chat-answers">
                              {answerEntries.map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{String(value)}</dd></div>)}
                            </dl>
                          )}
                          {!messageText && message.message_type !== 'input_request' && answerEntries.length === 0 && (
                            <p className="agent-chat-message__empty">{text('这条消息没有可展示的 text 字段。', 'This message has no displayable text field.')}</p>
                          )}
                          <details className="agent-chat-message__raw">
                            <summary>{text('查看原始消息', 'View raw message')}</summary>
                            <pre>{formatJson(message)}</pre>
                          </details>
                        </div>
                      </article>
                    )
                  })}
                </div>
              )}

              {isRunActive && (
                <div className="agent-chat-live-note" role="status" aria-live="polite">
                  <LoaderCircle size={16} className="is-spinning" aria-hidden="true" />
                  <span>{latestProgressSummary}</span>
                  <code>{run?.run_id}</code>
                </div>
              )}
              {isWaitingForDecision && (
                <section
                  className="agent-chat-question-card agent-chat-question-card--pending"
                  aria-label={text('Agent 执行审批', 'Agent action approval')}
                >
                  <div className="agent-chat-question-card__head">
                    <div>
                      <strong><ShieldAlert size={16} aria-hidden="true" /> {text('Agent 需要你审批业务操作', 'Agent needs approval for a business operation')}</strong>
                      <span>
                        {latestProgressEvent
                          ? latestProgressSummary
                          : text('确认下方服务端脱敏摘要后，选择批准或拒绝。', 'Review the redacted server summary below, then approve or deny.')}
                      </span>
                    </div>
                    <code>{pendingActionId ?? text('等待 Action 标识', 'Waiting for action identifier')}</code>
                  </div>
                  {!pendingAction ? (
                    <div className="agent-chat-inline-notice" role="status" aria-live="polite">
                      <LoaderCircle size={16} className="is-spinning" aria-hidden="true" />
                      <span>
                        {pendingActionId
                          ? text('正在读取服务端保存的审批摘要与 Action 版本…', 'Loading the saved approval summary and action version…')
                          : text('正在等待待审批 Action 事件送达…', 'Waiting for the pending action event…')}
                      </span>
                    </div>
                  ) : (
                    <div className="agent-chat-answer-form">
                      <div className="agent-chat-answer-meta">
                        <span>Tool {pendingAction.tool_name}@{pendingAction.tool_version}</span>
                        <span>{text('风险', 'Risk')} R{pendingAction.risk_level}</span>
                        <span>Action version {pendingAction.action_version}</span>
                        <span>{text('状态', 'Status')} {pendingAction.status}</span>
                      </div>
                      <details className="agent-chat-disclosure" open>
                        <summary><span>{text('服务端审批摘要', 'Server approval summary')}</span><span>{text('不包含原始输入', 'Raw input excluded')}</span></summary>
                        <pre>{formatJson(pendingAction.summary)}</pre>
                      </details>
                      <label className="agent-chat-field">
                        <span>{text('审批备注（可选）', 'Approval note (optional)')}</span>
                        <textarea
                          rows={2}
                          maxLength={1000}
                          value={decisionReason}
                          onChange={(event) => setDecisionReason(event.target.value)}
                        />
                      </label>
                      <div className="agent-chat-button-row">
                        <button
                          type="button"
                          className="agent-chat-button agent-chat-button--primary"
                          disabled={busyAction !== null || pendingAction.status !== 'waiting_decision'}
                          onClick={() => handleDecideAction('approve')}
                        >
                          {busyAction === 'approve-action'
                            ? <LoaderCircle size={15} className="is-spinning" aria-hidden="true" />
                            : <CheckCircle2 size={15} aria-hidden="true" />}
                          {busyAction === 'approve-action' ? text('正在提交批准…', 'Submitting approval…') : text('批准并继续执行', 'Approve and continue')}
                        </button>
                        <button
                          type="button"
                          className="agent-chat-button agent-chat-button--danger"
                          disabled={busyAction !== null || pendingAction.status !== 'waiting_decision'}
                          onClick={() => handleDecideAction('deny')}
                        >
                          {busyAction === 'deny-action'
                            ? <LoaderCircle size={15} className="is-spinning" aria-hidden="true" />
                            : <CircleStop size={15} aria-hidden="true" />}
                          {busyAction === 'deny-action' ? text('正在提交拒绝…', 'Submitting denial…') : text('拒绝执行', 'Deny execution')}
                        </button>
                      </div>
                      <p className="agent-chat-help">
                        {text(
                          '审批绑定当前 Action 的精确版本和 SHA-256 摘要；批准仅恢复 Run，实际执行结果以服务端后续事件为准。',
                          'Approval is bound to the exact action version and SHA-256 digest. Approval only resumes the run; subsequent server events determine the actual result.',
                        )}
                      </p>
                    </div>
                  )}
                </section>
              )}
              {run?.status === 'waiting_input' && !pendingMessage && (
                <div className="agent-chat-inline-notice" role="status">
                  <Clock3 size={16} aria-hidden="true" />
                  <span>{text('Run 正在等待补充信息，但问题消息尚未送达；请在“网络日志”执行全量 GET 校准。', 'The run is waiting for input, but the question has not arrived. Run a full GET reconciliation in Network log.')}</span>
                </div>
              )}
              {isRunTerminal && run?.terminal_reason && (
                <div className="agent-chat-inline-notice" role="status">
                  <CheckCircle2 size={16} aria-hidden="true" />
                  <span>{text('结束原因：', 'Terminal reason: ')}{run.terminal_reason}{run.error_code ? ` (${run.error_code})` : ''}</span>
                </div>
              )}
            </div>
          </div>

          <div className="agent-chat-composer-wrap">
            <form
              className="agent-chat-composer"
              aria-label={text('发送 Agent 任务', 'Send Agent task')}
              onSubmit={(event) => {
                event.preventDefault()
                if (
                  !userMessage.trim() ||
                  busyAction !== null ||
                  isWaitingForInput ||
                  isWaitingForDecision
                ) return
                handleCreateRun()
              }}
            >
              <label className="sr-only" htmlFor="agent-test-composer">{text('任务消息', 'Task message')}</label>
              <textarea
                id="agent-test-composer"
                rows={3}
                value={userMessage}
                disabled={busyAction !== null || Boolean(isWaitingForInput) || isWaitingForDecision}
                placeholder={isWaitingForInput
                  ? text('请先完成上方追问，再继续运行。', 'Answer the question above before continuing.')
                  : isWaitingForDecision
                    ? text('请先批准或拒绝上方待执行操作。', 'Approve or deny the pending operation above first.')
                    : text('给 Agent 发送消息…', 'Send a message to Agent…')}
                onChange={(event) => setUserMessage(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
                    event.currentTarget.form?.requestSubmit()
                  }
                }}
              />
              <div className="agent-chat-composer__bottom">
                <div className="agent-chat-composer__tools">
                  <button type="button" className="agent-chat-tool-button" onClick={() => { setInspectorTab('config'); setInspectorOpen(true) }}>
                    <Settings2 size={14} aria-hidden="true" />
                    <span>{reasoningEffort || 'profile default'}</span>
                  </button>
                  <span className="agent-chat-composer__hint">{run ? text('再次运行', 'Run again') : text('创建 Session + Run', 'Create session + run')} · ⌘/Ctrl + Enter</span>
                </div>
                <button
                  type="submit"
                  className="agent-chat-send-button"
                  disabled={
                    busyAction !== null ||
                    !userMessage.trim() ||
                    Boolean(isWaitingForInput) ||
                    isWaitingForDecision
                  }
                  aria-label={busyAction === 'create-run' ? text('正在创建 Run', 'Creating run') : run ? text('再次运行', 'Run again') : text('开始运行', 'Start run')}
                  title={run ? text('再次运行', 'Run again') : text('开始运行', 'Start run')}
                >
                  {busyAction === 'create-run' ? <LoaderCircle size={17} className="is-spinning" aria-hidden="true" /> : <ArrowUp size={18} aria-hidden="true" />}
                </button>
              </div>
            </form>
            <p className="agent-chat-composer__footnote">{text('所有写操作通过 HTTP 完成；WebSocket 仅接收事件。原始请求、响应和游标保留在右侧检查器。', 'All writes use HTTP; WebSocket only receives events. Raw requests, responses, and cursors remain available in the inspector.')}</p>
          </div>
        </section>

        {inspectorOpen && (
          <aside className="agent-chat-inspector" aria-label={text('Agent 调试检查器', 'Agent debug inspector')}>
            <header className="agent-chat-inspector__head">
              <div>
                <span className="agent-chat-eyebrow"><Code2 size={13} aria-hidden="true" /> {text('可验证状态', 'Verifiable state')}</span>
                <h2>{text('调试检查器', 'Debug inspector')}</h2>
              </div>
              <button type="button" className="agent-chat-icon-button" aria-label={text('关闭调试检查器', 'Close debug inspector')} onClick={() => setInspectorOpen(false)}>
                <X size={17} aria-hidden="true" />
              </button>
            </header>
            <div className="agent-chat-inspector__tabs" role="tablist" aria-label={text('调试信息', 'Debug information')}>
              {([
                ['config', text('配置', 'Configuration'), Settings2],
                ['run', 'Run', Activity],
                ['events', text('事件', 'Events'), History],
                ['network', text('网络', 'Network'), Terminal],
              ] as const).map(([tab, label, Icon]) => (
                <button
                  key={tab}
                  type="button"
                  role="tab"
                  aria-selected={inspectorTab === tab}
                  className={inspectorTab === tab ? 'is-active' : ''}
                  onClick={() => setInspectorTab(tab)}
                >
                  <Icon size={14} aria-hidden="true" />
                  <span>{label}</span>
                </button>
              ))}
            </div>

            <div className="agent-chat-inspector__body">
              {inspectorTab === 'config' && (
                <div className="agent-chat-inspector__section-stack">
                  <section className="agent-chat-inspector__section">
                    <div className="agent-chat-inspector__section-head">
                      <div><span className="agent-chat-section-kicker">STREAM</span><h3>{text('连接与恢复', 'Connection and recovery')}</h3></div>
                      <span className={`agent-chat-mini-status agent-chat-mini-status--${socketState}`}><span aria-hidden="true" />{(english ? socketStateLabelsEnglish : socketStateLabels)[socketState]}</span>
                    </div>
                    <label className="agent-chat-field">
                      <span>Workspace ID</span>
                      <input
                        list="agent-test-workspaces"
                        value={workspaceId}
                        onChange={(event) => handleWorkspaceChange(event.target.value)}
                        spellCheck={false}
                      />
                      <datalist id="agent-test-workspaces">
                        {user.workspaces.map((workspace) => <option key={workspace.workspace_id} value={workspace.workspace_id}>{workspace.workspace_name}</option>)}
                      </datalist>
                    </label>
                    <div className="agent-chat-readout">
                      <span>WebSocket URL</span>
                      <code>{buildAgentWebSocketUrl(API_BASE_URL, window.location.origin, workspaceId || 'workspace_id', cursorRef.current)}</code>
                    </div>
                    <div className="agent-chat-button-row">
                      <button type="button" className="agent-chat-button agent-chat-button--primary" disabled={busyAction !== null || socketState === 'open'} onClick={() => void runBusyAction('connect', async () => { await connectSocket() })}>
                        <Wifi size={14} aria-hidden="true" />{text('连接', 'Connect')}
                      </button>
                      <button type="button" className="agent-chat-button" disabled={busyAction !== null} onClick={() => void runBusyAction('recover', async () => { closeSocket(); await recoverWorkspaceEvents(); await connectSocket() })}>
                        <RefreshCcw size={14} aria-hidden="true" />{text('恢复后重连', 'Recover and reconnect')}
                      </button>
                      <button type="button" className="agent-chat-button" disabled={busyAction !== null || socketState === 'closed'} onClick={closeSocket}>
                        <X size={14} aria-hidden="true" />{text('关闭', 'Close')}
                      </button>
                    </div>
                    <p className="agent-chat-help">{text('收到', 'When receiving')} <code>connection.resync_required</code> {text('时，先用当前游标 GET 恢复，再重新建立连接；心跳 head 不会推进已应用游标。', 'first recover with GET at the current cursor, then reconnect. Heartbeat head values do not advance the applied cursor.')}</p>
                  </section>

                  <section className="agent-chat-inspector__section">
                    <div className="agent-chat-inspector__section-head">
                      <div><span className="agent-chat-section-kicker">SESSION</span><h3>{text('会话与运行参数', 'Session and run parameters')}</h3></div>
                      <span className="agent-chat-inspector__hint">{text('创建 Run 前自动连接', 'Connect automatically before creating a run')}</span>
                    </div>
                    <label className="agent-chat-field">
                      <span>{text('会话标题', 'Session title')}</span>
                      <input value={sessionTitle} onChange={(event) => setSessionTitle(event.target.value)} />
                    </label>
                    <div className="agent-chat-readout"><span>{text('会话 ID', 'Session ID')}</span><code>{session?.session_id ?? text('尚未创建', 'Not created')}</code></div>
                    <div className="agent-chat-button-row">
                      <button type="button" className="agent-chat-button" disabled={busyAction !== null} onClick={handleCreateSession}><Plus size={14} aria-hidden="true" />{text('创建会话', 'Create session')}</button>
                      <button type="button" className="agent-chat-button agent-chat-button--primary" disabled={busyAction !== null} onClick={handleCreateRun}><ArrowUp size={14} aria-hidden="true" />{text('创建 Run', 'Create run')}</button>
                    </div>
                  </section>

                  <details className="agent-chat-disclosure" open>
                    <summary><span><Settings2 size={14} aria-hidden="true" />{text('高级 Run 参数', 'Advanced run parameters')}</span><span>workflow / budget</span></summary>
                    <div className="agent-chat-field-grid">
                      <label className="agent-chat-field"><span>workflow_name</span><input value={workflowName} onChange={(event) => setWorkflowName(event.target.value)} /></label>
                      <label className="agent-chat-field"><span>workflow_version</span><input value={workflowVersion} onChange={(event) => setWorkflowVersion(event.target.value)} /></label>
                      <label className="agent-chat-field agent-chat-field--full"><span>purpose</span><input value={purpose} onChange={(event) => setPurpose(event.target.value)} /></label>
                      <label className="agent-chat-field agent-chat-field--full"><span>user_message</span><textarea rows={4} value={userMessage} onChange={(event) => setUserMessage(event.target.value)} /></label>
                      <label className="agent-chat-field agent-chat-field--full"><span>reasoning_effort</span><ThemedSelect value={reasoningEffort} onChange={(event) => setReasoningEffort(event.target.value as ReasoningEffort | '')}><option value="">profile default</option>{REASONING_EFFORTS.map((effort) => <option key={effort} value={effort}>{effort}</option>)}</ThemedSelect><small>{text('显式档位必须由模型原生支持，不会自动降档。', 'An explicit effort level must be supported by the model; it will not be downgraded automatically.')}</small></label>
                    </div>
                    <div className="agent-chat-budget-grid">
                      <label className="agent-chat-field"><span>max_turns</span><input type="number" min={1} value={maxTurns} onChange={(event) => setMaxTurns(toIntegerAtLeast(event.target.value, 1, 1))} /></label>
                      <label className="agent-chat-field"><span>max_llm_requests</span><input type="number" min={1} value={maxLlmRequests} onChange={(event) => setMaxLlmRequests(toIntegerAtLeast(event.target.value, 1, 1))} /></label>
                      <label className="agent-chat-field"><span>max_tool_calls</span><input type="number" min={0} value={maxToolCalls} onChange={(event) => setMaxToolCalls(toIntegerAtLeast(event.target.value, 0, 0))} /></label>
                      <label className="agent-chat-field"><span>max_repeated_action</span><input type="number" min={1} value={maxRepeatedAction} onChange={(event) => setMaxRepeatedAction(toIntegerAtLeast(event.target.value, 1, 1))} /></label>
                    </div>
                  </details>
                </div>
              )}

              {inspectorTab === 'run' && (
                <div className="agent-chat-inspector__section-stack">
                  {!run ? (
                    <section className="agent-chat-inspector__empty"><Activity size={20} aria-hidden="true" /><strong>{text('还没有 Run', 'No run yet')}</strong><p>{text('在对话框发送任务，或先在“配置”中创建 Run。', 'Send a task in the conversation, or create a run under Configuration first.')}</p></section>
                  ) : (
                    <>
                      <section className="agent-chat-run-card">
                        <div className="agent-chat-run-card__head"><div><span className="agent-chat-section-kicker">CURRENT RUN</span><h3>{activeRunStatus}</h3></div><span className={`agent-chat-run-status agent-chat-run-status--${getAgentRunStatusClassName(run.status)}`}><span aria-hidden="true" />{activeRunStatus}</span></div>
                        <p>{run.purpose}</p>
                        <code className="agent-chat-run-id">{run.run_id}</code>
                        <dl className="agent-chat-metric-grid">
                          <div><dt>revision</dt><dd>{run.revision}</dd></div>
                          <div><dt>run event seq</dt><dd>{run.last_event_sequence}</dd></div>
                          <div><dt>command seq</dt><dd>{run.command_sequence}</dd></div>
                          <div><dt>mode</dt><dd>{run.effective_mode ?? run.mode ?? 'ask_me'}</dd></div>
                        </dl>
                      </section>

                      {pendingAction && (
                        <section className="agent-chat-inspector__section">
                          <div className="agent-chat-inspector__section-head">
                            <div><span className="agent-chat-section-kicker">ACTION</span><h3>{text('当前审批状态', 'Current approval status')}</h3></div>
                            <span className="agent-chat-inspector__hint">{text('服务端持久化快照', 'Persisted server snapshot')}</span>
                          </div>
                          <div className="agent-chat-readout"><span>Tool</span><code>{pendingAction.tool_name}@{pendingAction.tool_version}</code></div>
                          <div className="agent-chat-readout"><span>{text('Action / 风险', 'Action / risk')}</span><code>{pendingAction.action_id} · R{pendingAction.risk_level}</code></div>
                          <div className="agent-chat-readout"><span>{text('版本 / 状态', 'Version / status')}</span><code>v{pendingAction.action_version} · {pendingAction.status}</code></div>
                          <details className="agent-chat-disclosure"><summary><span>{text('Action 安全摘要', 'Action safety summary')}</span><span>JSON</span></summary><pre>{formatJson(pendingAction)}</pre></details>
                        </section>
                      )}

                      <section className="agent-chat-inspector__section">
                        <div className="agent-chat-inspector__section-head"><div><span className="agent-chat-section-kicker">BUDGET</span><h3>{text('运行用量', 'Run usage')}</h3></div><span className="agent-chat-inspector__hint">{text('服务端快照', 'Server snapshot')}</span></div>
                        {([
                          ['turns', text('轮次', 'Turns'), 'max_turns'],
                          ['llm_requests', text('模型调用', 'Model calls'), 'max_llm_requests'],
                          ['tool_calls', text('工具调用', 'Tool calls'), 'max_tool_calls'],
                        ] as const).map(([key, label, limitKey]) => {
                          const usage = run.budget_usage[key]
                          const limit = run.budget_limits[limitKey]
                          return <div key={key} className="agent-chat-budget-row"><div><span>{label}</span><strong>{getBudgetNumber(usage)} / {getBudgetNumber(limit)}</strong></div><div className="agent-chat-progress"><span style={{ width: `${getBudgetProgress(usage, limit)}%` }} /></div></div>
                        })}
                      </section>

                      <section className="agent-chat-inspector__section">
                        <div className="agent-chat-inspector__section-head"><div><span className="agent-chat-section-kicker">CONTROL</span><h3>{text('Run 控制', 'Run controls')}</h3></div><span className="agent-chat-inspector__hint">{text('写操作走 HTTP', 'Writes use HTTP')}</span></div>
                        <label className="agent-chat-field"><span>reason</span><input value={controlReason} onChange={(event) => setControlReason(event.target.value)} /></label>
                        <div className="agent-chat-button-row agent-chat-button-row--controls">
                          <button type="button" className="agent-chat-button" disabled={busyAction !== null} onClick={() => void runBusyAction('refresh-run', refreshRun)}><RefreshCcw size={14} aria-hidden="true" />{text('刷新快照', 'Refresh snapshot')}</button>
                          <button type="button" className="agent-chat-button" disabled={busyAction !== null} onClick={() => handleControl('pause')}><CirclePause size={14} aria-hidden="true" />{text('暂停', 'Pause')}</button>
                          <button type="button" className="agent-chat-button" disabled={busyAction !== null} onClick={() => handleControl('resume')}><CirclePlay size={14} aria-hidden="true" />{text('恢复', 'Resume')}</button>
                          <button type="button" className="agent-chat-button agent-chat-button--danger" disabled={busyAction !== null} onClick={() => handleControl('cancel')}><CircleStop size={14} aria-hidden="true" />{text('取消', 'Cancel')}</button>
                        </div>
                      </section>

                      <details className="agent-chat-disclosure"><summary><span><FileJson size={14} aria-hidden="true" />{text('当前 Run 原始快照', 'Current raw run snapshot')}</span><span>JSON</span></summary><pre>{formatJson(run)}</pre></details>
                    </>
                  )}
                </div>
              )}

              {inspectorTab === 'events' && (
                <div className="agent-chat-inspector__section-stack">
                  <section className="agent-chat-inspector__section">
                    <div className="agent-chat-inspector__section-head"><div><span className="agent-chat-section-kicker">EVENT STREAM</span><h3>{text('事件时间线', 'Event timeline')}</h3></div><strong>{events.length}</strong></div>
                    <p className="agent-chat-help">{text('Workspace 游标使用', 'Workspace cursors use')} <code>stream_sequence</code>{text('；Run 内顺序使用', '; run ordering uses')} <code>run_sequence</code>{text('，两者不会混用。未知 event_type 也会保留。', '. They are never mixed, and unknown event_type values are preserved.')}</p>
                    <div className="agent-chat-button-row"><button type="button" className="agent-chat-button" disabled={busyAction !== null || !run} onClick={() => void runBusyAction('load-events', loadRunEvents)}><History size={14} aria-hidden="true" />GET Run {text('事件', 'events')}</button><button type="button" className="agent-chat-button" disabled={busyAction !== null} onClick={() => void runBusyAction('load-workspace-events', recoverWorkspaceEvents)}><RefreshCcw size={14} aria-hidden="true" />GET Workspace {text('事件', 'events')}</button></div>
                  </section>
                  {sortedEvents.length === 0 ? <section className="agent-chat-inspector__empty"><Activity size={20} aria-hidden="true" /><strong>{text('暂无事件', 'No events')}</strong><p>{text('连接后创建 Run，事件会通过 WebSocket 实时追加。', 'Connect and create a run; events will then be appended live over WebSocket.')}</p></section> : <div className="agent-chat-event-list">{sortedEvents.map((event) => <EventCard key={event.event_id} event={event} compact />)}</div>}
                </div>
              )}

              {inspectorTab === 'network' && (
                <div className="agent-chat-inspector__section-stack">
                  <section className="agent-chat-inspector__section">
                    <div className="agent-chat-inspector__section-head"><div><span className="agent-chat-section-kicker">RECOVERY</span><h3>{text('GET 校准', 'GET reconciliation')}</h3></div><span className="agent-chat-inspector__hint">{text('持久化日志', 'Persisted logs')}</span></div>
                    <div className="agent-chat-button-row"><button type="button" className="agent-chat-button" disabled={busyAction !== null || !session} onClick={() => void runBusyAction('load-messages', loadSessionMessages)}><MessageSquare size={14} aria-hidden="true" />{text('会话消息', 'Session messages')}</button><button type="button" className="agent-chat-button" disabled={busyAction !== null || !run} onClick={() => void runBusyAction('load-events', loadRunEvents)}><History size={14} aria-hidden="true" />Run {text('事件', 'events')}</button><button type="button" className="agent-chat-button agent-chat-button--primary" disabled={busyAction !== null || !session || !run} onClick={() => void handleLoadEverything()}><RefreshCcw size={14} aria-hidden="true" />{text('全量校准', 'Full reconciliation')}</button></div>
                  </section>

                   <section className="agent-chat-inspector__section"><div className="agent-chat-inspector__section-head"><div><span className="agent-chat-section-kicker">MESSAGES</span><h3>{text('持久化消息', 'Persisted messages')}</h3></div><strong>{messages.length}</strong></div>{sortedMessages.length === 0 ? <p className="agent-chat-empty-copy">{text('暂无消息。创建 Run 后，用户、Agent、系统和追问消息会保留在这里。', 'No messages. After a run is created, user, Agent, system, and follow-up messages are retained here.')}</p> : <div className="agent-chat-record-list">{sortedMessages.map((message) => <details key={message.message_id}><summary><span>#{message.sequence} {message.message_type}</span><code>{message.role}</code></summary><pre>{formatJson(message)}</pre></details>)}</div>}</section>
                   <section className="agent-chat-inspector__section"><div className="agent-chat-inspector__section-head"><div><span className="agent-chat-section-kicker">PLANNER CONTEXT</span><h3>{text('当前上下文内容', 'Current context')}</h3></div><strong>{contextPreview.length}</strong></div><p className="agent-chat-help">{text('仅展示当前 Planner 会看到的用户、Agent、系统消息；工具观察与追问状态属于 Run 上下文。', 'Only the user, Agent, and system messages visible to the current planner are shown; tool observations and follow-up state belong to the run context.')}</p>{contextPreview.length === 0 ? <p className="agent-chat-empty-copy">{text('当前没有可展示的上下文。', 'No context is available to display.')}</p> : <div className="agent-chat-record-list">{contextPreview.map((item, index) => <details key={`${item.sequence}-${index}`} open={item.compacted}><summary><span>{item.compacted ? text('压缩标记', 'Compaction marker') : `#${item.sequence} ${item.role}`}</span><code>{item.tokenCount} tokens</code></summary><pre>{item.text}</pre></details>)}</div>}</section>

                   <section className="agent-chat-inspector__section"><div className="agent-chat-inspector__section-head"><div><span className="agent-chat-section-kicker">HTTP LOG</span><h3>{text('请求与响应', 'Requests and responses')}</h3></div><strong>{requestLogs.length}</strong></div>{requestLogs.length === 0 ? <p className="agent-chat-empty-copy">{text('暂无 HTTP 请求。', 'No HTTP requests.')}</p> : <div className="agent-chat-record-list">{requestLogs.map((log) => <details key={log.id}><summary><span>{log.method} {log.path}</span><code>{log.state === 'error' ? `ERR ${log.actualStatus ?? ''}` : log.state === 'pending' ? 'PENDING' : `OK / ${log.expectedStatus}`}</code></summary><small>{log.label} · {log.createdAt}</small><pre>{formatJson({ expected_status: log.expectedStatus, request_body: log.body, response: log.response, error: log.error })}</pre></details>)}</div>}</section>

                  <section className="agent-chat-inspector__section"><div className="agent-chat-inspector__section-head"><div><span className="agent-chat-section-kicker">WS FRAMES</span><h3>{text('原始 WebSocket 帧', 'Raw WebSocket frames')}</h3></div><strong>{socketFrames.length}</strong></div>{socketFrames.length === 0 ? <p className="agent-chat-empty-copy">{text('暂无 WebSocket 帧。', 'No WebSocket frames.')}</p> : <div className="agent-chat-record-list">{socketFrames.map((frame) => <details key={frame.id}><summary>{frame.receivedAt}</summary><pre>{formatJson(frame.frame)}</pre></details>)}</div>}</section>
                </div>
              )}
            </div>
            <footer className="agent-chat-inspector__footer">
              <button type="button" className="agent-chat-button agent-chat-button--full" disabled={busyAction !== null} onClick={handleReset}><RotateCcw size={14} aria-hidden="true" />{text('清空本地测试状态', 'Clear local test state')}</button>
            </footer>
          </aside>
        )}
      </div>
    </main>
  )
}
