import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from 'react'

import { ApiRequestError, apiRequest } from '../../api/client'
import type { CurrentUser, WorkspaceAccessItem } from '../auth/api'
import { roleHasPermission } from '../auth/permissions'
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
  workflow_name: string
  workflow_version: string
  purpose: string
  mode: string
  requested_reasoning_effort: ReasoningEffort | null
  effective_reasoning_effort: ReasoningEffort | null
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

type AgentActionStatus =
  | 'waiting_decision'
  | 'approved'
  | 'denied'
  | 'executing'
  | 'succeeded'
  | 'failed'
  | 'invalidated'
  | 'manual_repair'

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
  status: AgentActionStatus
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

const terminalEventTypes = new Set([
  'run.input_received',
  'run.completed',
  'run.failed',
  'run.cancelled',
])

function encodePathPart(value: string): string {
  return encodeURIComponent(value)
}

function toInteger(value: unknown, fallback = 0): number {
  const parsed = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(parsed) ? Math.trunc(parsed) : fallback
}

function readPayloadString(payload: JsonObject, key: string): string | null {
  const value = payload[key]
  return typeof value === 'string' && value.trim() ? value : null
}

function readPayloadInteger(payload: JsonObject, key: string): number | null {
  const value = payload[key]
  return typeof value === 'number' && Number.isInteger(value) ? value : null
}

function actionStatusForEvent(
  eventType: string,
  payload: JsonObject,
): AgentActionStatus | null {
  const status = readPayloadString(payload, 'status')
  if (
    status === 'waiting_decision' ||
    status === 'approved' ||
    status === 'denied' ||
    status === 'executing' ||
    status === 'succeeded' ||
    status === 'failed' ||
    status === 'invalidated' ||
    status === 'manual_repair'
  ) return status
  if (eventType === 'run.tool_succeeded') return 'succeeded'
  if (eventType === 'run.tool_failed') return 'failed'
  if (eventType === 'run.action_decided') {
    return readPayloadString(payload, 'decision_outcome') === 'approve'
      ? 'approved'
      : 'denied'
  }
  return null
}

const actionStatusLabels: Record<AgentActionStatus, string> = {
  waiting_decision: '等待决策',
  approved: '已批准，等待执行',
  denied: '已拒绝',
  executing: '执行中',
  succeeded: '执行成功',
  failed: '执行失败',
  invalidated: '已失效',
  manual_repair: '需人工修复',
}

function actionRiskLabel(level: number): string {
  return `R${level} ${level === 0 ? '只读' : level === 1 ? '低副作用' : level === 2 ? '外部副作用' : '高风险'}`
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

function mergeEvent(events: AgentEvent[], nextEvent: AgentEvent): AgentEvent[] {
  const withoutCurrent = events.filter(
    (event) => event.event_id !== nextEvent.event_id,
  )
  return [...withoutCurrent, nextEvent]
    .sort((left, right) => left.stream_sequence - right.stream_sequence)
    .slice(-300)
}

function mergeMessage(
  messages: AgentMessage[],
  nextMessage: AgentMessage,
): AgentMessage[] {
  const withoutCurrent = messages.filter(
    (message) => message.message_id !== nextMessage.message_id,
  )
  return [...withoutCurrent, nextMessage]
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
  const [workspaceId, setWorkspaceId] = useState(currentWorkspace.workspace_id)
  const selectedWorkspace = user.workspaces.find(
    (workspace) => workspace.workspace_id === workspaceId,
  )
  const canDecideAction = roleHasPermission(
    selectedWorkspace?.role,
    'data.manage',
  )
  const [sessionTitle, setSessionTitle] = useState('Agent API 一次性测试')
  const [workflowName, setWorkflowName] = useState('person_job_matching')
  const [workflowVersion, setWorkflowVersion] = useState('1')
  const [purpose, setPurpose] = useState('验证 ask_me 的创建、事件推送和追问恢复')
  const [userMessage, setUserMessage] = useState(
    '请分析这个候选人是否适合该岗位',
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
  const [agentAction, setAgentAction] = useState<AgentAction | null>(null)
  const [pendingMessage, setPendingMessage] = useState<AgentMessage | null>(
    null,
  )
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [controlReason, setControlReason] = useState('用户主动操作')
  const [decisionReason, setDecisionReason] = useState('测试台人工审批')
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

  const cursorRef = useRef(0)
  const socketRef = useRef<WebSocket | null>(null)
  const socketWorkspaceIdRef = useRef<string | null>(null)
  const socketConnectPromiseRef = useRef<Promise<void> | null>(null)
  const activeRunIdRef = useRef<string | null>(null)
  const pendingMessagesByRunRef = useRef<Map<string, AgentMessage>>(new Map())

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

  const applyEvent = useCallback((event: AgentEvent) => {
    if (event.stream_sequence > cursorRef.current) {
      cursorRef.current = event.stream_sequence
      setLastStreamSequence(event.stream_sequence)
    }
    setEvents((current) => mergeEvent(current, event))
    if (event.message) {
      setMessages((current) => mergeMessage(current, event.message as AgentMessage))
    }
    const pendingByRun = updatePendingMessagesByRun(
      pendingMessagesByRunRef.current,
      event,
      terminalEventTypes,
    )
    pendingMessagesByRunRef.current = pendingByRun
    const activeRunId = activeRunIdRef.current
    if (activeRunId && event.run_id === activeRunId) {
      setPendingMessage(pendingByRun.get(activeRunId) ?? null)
    }
    if (event.run) {
      setRun((current) => {
        if (!current || current.run_id !== event.run?.run_id) return current
        return {
          ...current,
          status: event.run.status,
          revision: event.run.revision,
          last_event_sequence: event.run.last_event_sequence,
        }
      })
    }
    const eventActionId = readPayloadString(event.payload, 'action_id')
    if (activeRunId && event.run_id === activeRunId && eventActionId) {
      if (event.event_type === 'run.action_requested') {
        const actionVersion = readPayloadInteger(event.payload, 'action_version')
        setRun((current) => {
          if (!current || current.run_id !== activeRunId) return current
          if (event.run && event.run.revision < current.revision) return current
          return {
            ...current,
            status: 'waiting_decision',
            pending_action_id: eventActionId,
            pending_action_version: actionVersion,
          }
        })
        setAgentAction((current) => (
          current?.action_id === eventActionId ? current : null
        ))
      } else {
        const nextStatus = actionStatusForEvent(event.event_type, event.payload)
        if (nextStatus) {
          setAgentAction((current) => (
            current && current.action_id === eventActionId
              ? {
                  ...current,
                  status: nextStatus,
                  current_decision_id:
                    readPayloadString(event.payload, 'decision_id') ??
                    current.current_decision_id,
                  current_decision_source:
                    readPayloadString(event.payload, 'decision_source') ??
                    current.current_decision_source,
                  current_decision_outcome:
                    readPayloadString(event.payload, 'decision_outcome') ??
                    current.current_decision_outcome,
                }
              : current
          ))
        }
        if (
          event.event_type === 'run.action_decided' ||
          event.event_type === 'run.tool_succeeded' ||
          event.event_type === 'run.tool_failed'
        ) {
          setRun((current) => (
            current && current.run_id === activeRunId &&
            current.pending_action_id === eventActionId
              ? { ...current, pending_action_id: null, pending_action_version: null }
              : current
          ))
        }
      }
    }
  }, [])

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
        const heartbeatHead = toInteger(
          frame.head_sequence,
          cursorRef.current,
        )
        setHeadSequence((current) => Math.max(current, heartbeatHead))
        if (heartbeatHead > cursorRef.current) {
          cursorRef.current = heartbeatHead
          setLastStreamSequence(heartbeatHead)
        }
        return
      }

      if (type === 'connection.resync_required') {
        setSocketState('resync-required')
        setHeadSequence(toInteger(frame.head_sequence))
        return
      }

      if (type === 'agent.event' && isAgentEvent(frame.event)) {
        applyEvent(frame.event)
      }
    },
    [appendSocketFrame, applyEvent],
  )

  const appendRequestLog = useCallback((entry: RequestLogEntry) => {
    setRequestLogs((current) => [entry, ...current])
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

  const loadAgentAction = useCallback(
    (actionId: string) => executeRequest<AgentAction>(
        '加载待决策 Action',
        'GET',
        `/agent/actions/${encodePathPart(actionId)}`,
        200,
      ),
    [executeRequest],
  )

  useEffect(() => {
    const actionId = run?.pending_action_id
    if (!actionId || run.status !== 'waiting_decision') return
    if (agentAction?.action_id === actionId) return
    let cancelled = false
    void loadAgentAction(actionId)
      .then((data) => {
        if (!cancelled) setAgentAction(data)
      })
      .catch((error) => {
        if (!cancelled) setActionError(getErrorDescription(error))
      })
    return () => {
      cancelled = true
    }
  }, [agentAction?.action_id, loadAgentAction, run])

  const connectSocket = useCallback((): Promise<void> => {
    const requestedWorkspaceId = workspaceId.trim()
    if (!requestedWorkspaceId) {
      return Promise.reject(new Error('Workspace ID 不能为空'))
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
          reject(new Error('WebSocket 连接失败'))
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
              `WebSocket 在连接完成前关闭（code=${event.code || 'unknown'}）`,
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
  }, [appendSocketFrame, handleSocketFrame, workspaceId])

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
    if (!session) throw new Error('请先创建或选择会话')
    let afterSequence = 0
    let latestPendingMessage: AgentMessage | null = null
    for (let pageNumber = 0; pageNumber < 20; pageNumber += 1) {
      const query = new URLSearchParams({
        after_sequence: String(afterSequence),
        limit: '100',
      })
      const page = await executeRequest<SessionMessagePage>(
        '加载会话消息',
        'GET',
        `/agent/sessions/${encodePathPart(session.session_id)}/messages?${query}`,
        200,
      )
      for (const message of page.items) {
        setMessages((current) => mergeMessage(current, message))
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
    if (run) {
      if (run.status === 'waiting_input' && latestPendingMessage) {
        pendingMessagesByRunRef.current.set(run.run_id, latestPendingMessage)
        setPendingMessage(latestPendingMessage)
      } else {
        pendingMessagesByRunRef.current.delete(run.run_id)
        setPendingMessage(null)
      }
    }
  }, [executeRequest, run, session])

  const loadRunEvents = useCallback(async () => {
    if (!run) throw new Error('请先创建 Run')
    let afterSequence = 0
    for (let pageNumber = 0; pageNumber < 20; pageNumber += 1) {
      const query = new URLSearchParams({
        after_sequence: String(afterSequence),
        limit: '100',
      })
      const page = await executeRequest<RunEventPage>(
        '加载 Run 事件历史',
        'GET',
        `/agent/runs/${encodePathPart(run.run_id)}/events?${query}`,
        200,
      )
      for (const event of page.items) applyEvent(event)
      const nextAfter = toInteger(page.next_after_sequence, afterSequence)
      if (!page.has_more || nextAfter <= afterSequence) break
      afterSequence = nextAfter
    }
  }, [applyEvent, executeRequest, run])

  const recoverWorkspaceEvents = useCallback(async () => {
    let afterSequence = cursorRef.current
    let finalHead = headSequence
    for (let pageNumber = 0; pageNumber < 20; pageNumber += 1) {
      const query = new URLSearchParams({
        after_sequence: String(afterSequence),
        limit: '100',
      })
      const page = await executeRequest<WorkspaceEventPage>(
        '恢复 Workspace 事件',
        'GET',
        `/agent/events?${query}`,
        200,
      )
      finalHead = page.head_sequence
      for (const event of page.items) applyEvent(event)
      const nextAfter = toInteger(page.next_after_sequence, afterSequence)
      if (nextAfter > cursorRef.current) {
        cursorRef.current = nextAfter
        setLastStreamSequence(nextAfter)
      }
      if (!page.has_more || nextAfter <= afterSequence) break
      afterSequence = nextAfter
    }
    setHeadSequence(finalHead)
    setSocketState('closed')
  }, [applyEvent, executeRequest, headSequence])

  const refreshRun = useCallback(async () => {
    if (!run) throw new Error('请先创建 Run')
    const data = await executeRequest<AgentRun>(
      '加载 Run 快照',
      'GET',
      `/agent/runs/${encodePathPart(run.run_id)}`,
      200,
    )
    setRun(data)
  }, [executeRequest, run])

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

  const handleCreateSession = useCallback(() => {
    void runBusyAction('create-session', async () => {
      const data = await executeRequest<AgentSession>(
        '创建会话',
        'POST',
        '/agent/sessions',
        201,
        sessionTitle.trim() ? { title: sessionTitle.trim() } : {},
      )
      setSession(data)
      setRun(null)
      setAgentAction(null)
      setPendingMessage(null)
      activeRunIdRef.current = null
      pendingMessagesByRunRef.current = new Map()
      setMessages([])
      setEvents([])
      cursorRef.current = 0
      setLastStreamSequence(0)
    })
  }, [executeRequest, runBusyAction, sessionTitle])

  const handleCreateRun = useCallback(() => {
    void runBusyAction('create-run', async () => {
      let activeSession = session
      if (!activeSession) {
        activeSession = await executeRequest<AgentSession>(
          '创建会话（Run 前置）',
          'POST',
          '/agent/sessions',
          201,
          sessionTitle.trim() ? { title: sessionTitle.trim() } : {},
        )
        setSession(activeSession)
      }

      await connectSocket()
      const data = await executeRequest<AgentRun>(
        '创建并排队 Run',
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
      setRun(data)
      setAgentAction(null)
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
    userMessage,
    workflowName,
    workflowVersion,
  ])

  const handleSubmitAnswers = useCallback(() => {
    void runBusyAction('submit-answer', async () => {
      if (!run || !pendingMessage) throw new Error('当前没有可提交的追问')
      const pendingInputId = getPendingInputId(pendingMessage, run)
      const pendingInputVersion =
        getPendingInputVersion(pendingMessage) ?? run.pending_input_version
      const expectedCheckpointVersion = getCheckpointVersion(
        pendingMessage,
        run,
      )
      if (!pendingInputId || pendingInputVersion === null) {
        throw new Error('追问缺少 pending_input_id 或 pending_input_version')
      }
      if (expectedCheckpointVersion === null) {
        throw new Error('追问缺少 expected_checkpoint_version')
      }

      const normalizedAnswers = Object.fromEntries(
        Object.entries(answers).map(([key, value]) => [key, value.trim()]),
      )
      const missingQuestion = pendingQuestions.find(
        (question) => !normalizedAnswers[question.questionId],
      )
      if (missingQuestion) {
        throw new Error(`请先回答：${missingQuestion.prompt}`)
      }

      const data = await executeRequest<AgentRun>(
        '提交追问答案',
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
  }, [answers, executeRequest, pendingMessage, pendingQuestions, run, runBusyAction])

  const handleActionDecision = useCallback(
    (outcome: 'approve' | 'deny') => {
      void runBusyAction(`action-${outcome}`, async () => {
        if (!run || !agentAction) throw new Error('当前没有待决策 Action')
        if (agentAction.status !== 'waiting_decision') {
          throw new Error('该 Action 已经有决策，不能重复提交')
        }
        const data = await executeRequest<AgentAction>(
          outcome === 'approve' ? '批准 Agent Action' : '拒绝 Agent Action',
          'POST',
          `/agent/actions/${encodePathPart(agentAction.action_id)}/decision`,
          202,
          {
            outcome,
            expected_action_digest: agentAction.action_digest,
            expected_action_version: agentAction.action_version,
            ...(decisionReason.trim() ? { reason: decisionReason.trim() } : {}),
          },
          { 'Idempotency-Key': createAgentId('decision') },
        )
        setAgentAction(data)
        const refreshed = await executeRequest<AgentRun>(
          '刷新决策后的 Run',
          'GET',
          `/agent/runs/${encodePathPart(run.run_id)}`,
          200,
        )
        setRun(refreshed)
      })
    },
    [agentAction, decisionReason, executeRequest, run, runBusyAction],
  )

  const handleControl = useCallback(
    (action: 'pause' | 'resume' | 'cancel') => {
      void runBusyAction(action, async () => {
        if (!run) throw new Error('请先创建 Run')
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
    [controlReason, executeRequest, run, runBusyAction],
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
    setAgentAction(null)
    setPendingMessage(null)
    activeRunIdRef.current = null
    pendingMessagesByRunRef.current = new Map()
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
      setAgentAction(null)
      setPendingMessage(null)
      activeRunIdRef.current = null
      pendingMessagesByRunRef.current = new Map()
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

  function preventSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
  }

  const sortedEvents = [...events].sort(
    (left, right) => right.stream_sequence - left.stream_sequence,
  )
  const sortedMessages = [...messages].sort(
    (left, right) => right.sequence - left.sequence,
  )

  return (
    <main className="agent-test-page">
      <div className="agent-test-page__header">
        <div>
          <p className="agent-test-page__eyebrow">ARTIFEX / AGENT API</p>
          <h1>Agent 一次性测试台</h1>
          <p className="agent-test-page__lede">
            直接检查 HTTP upstream、WebSocket downlink、事件游标、Run 快照和追问恢复。
            页面不隐藏原始请求与响应，适合联调后端。
          </p>
        </div>
        <div className="agent-test-page__identity">
          <strong>{user.display_name || user.email || user.user_id}</strong>
          <span>{user.email || user.user_id}</span>
          <span>当前工作区：{currentWorkspace.workspace_name}</span>
        </div>
      </div>

      <div className="agent-test-page__notice" role="status" aria-live="polite">
        <span className={`agent-test-page__dot agent-test-page__dot--${socketState}`} />
        <strong>WebSocket：{socketStateLabels[socketState]}</strong>
        <span>游标 {lastStreamSequence}</span>
        <span>服务端 head {headSequence}</span>
        {connectionId && <code>{connectionId}</code>}
      </div>

      {actionError && (
        <section className="agent-test-page__error" role="alert">
          <strong>最近操作失败</strong>
          <pre>{formatJson(actionError)}</pre>
        </section>
      )}

      <div className="agent-test-page__layout">
        <div className="agent-test-page__main-column">
          <section className="agent-test-panel">
            <div className="agent-test-panel__heading">
              <div>
                <p className="agent-test-panel__kicker">01 / STREAM</p>
                <h2>连接与断线恢复</h2>
              </div>
              <span className="agent-test-panel__hint">只下行，不通过 WS 发送业务命令</span>
            </div>
            <div className="agent-test-form-grid">
              <label className="agent-test-field agent-test-field--wide">
                <span>Workspace ID</span>
                <input
                  list="agent-test-workspaces"
                  value={workspaceId}
                  onChange={(event) => handleWorkspaceChange(event.target.value)}
                  spellCheck={false}
                />
                <datalist id="agent-test-workspaces">
                  {user.workspaces.map((workspace) => (
                    <option
                      key={workspace.workspace_id}
                      value={workspace.workspace_id}
                    >
                      {workspace.workspace_name}
                    </option>
                  ))}
                </datalist>
              </label>
              <div className="agent-test-field agent-test-field--readout">
                <span>WS 地址</span>
                <code>
                  {buildAgentWebSocketUrl(
                    API_BASE_URL,
                    window.location.origin,
                    workspaceId || 'workspace_id',
                    cursorRef.current,
                  )}
                </code>
              </div>
            </div>
            <div className="agent-test-button-row">
              <button
                type="button"
                className="agent-test-button agent-test-button--primary"
                disabled={busyAction !== null || socketState === 'open'}
                onClick={() =>
                  void runBusyAction('connect', async () => {
                    await connectSocket()
                  })
                }
              >
                连接 WebSocket
              </button>
              <button
                type="button"
                className="agent-test-button"
                disabled={busyAction !== null}
                onClick={() =>
                  void runBusyAction('recover', async () => {
                    closeSocket()
                    await recoverWorkspaceEvents()
                    await connectSocket()
                  })
                }
              >
                GET 恢复后重连
              </button>
              <button
                type="button"
                className="agent-test-button"
                disabled={busyAction !== null || socketState === 'closed'}
                onClick={closeSocket}
              >
                关闭连接
              </button>
            </div>
            <p className="agent-test-panel__note">
              重连从当前 <code>stream_sequence</code> 开始；收到
              <code>connection.resync_required</code> 后应先执行 GET 恢复，再重新连接。
            </p>
          </section>

          <section className="agent-test-panel">
            <div className="agent-test-panel__heading">
              <div>
                <p className="agent-test-panel__kicker">02 / SESSION</p>
                <h2>会话与 Run 创建</h2>
              </div>
              <span className="agent-test-panel__hint">创建 Run 前自动确保 WebSocket 已连接</span>
            </div>
            <form onSubmit={preventSubmit}>
              <div className="agent-test-form-grid">
                <label className="agent-test-field agent-test-field--wide">
                  <span>会话标题</span>
                  <input
                    value={sessionTitle}
                    onChange={(event) => setSessionTitle(event.target.value)}
                  />
                </label>
                <div className="agent-test-field agent-test-field--readout">
                  <span>会话 ID</span>
                  <code>{session?.session_id ?? '尚未创建'}</code>
                </div>
              </div>
              <div className="agent-test-button-row">
                <button
                  type="button"
                  className="agent-test-button"
                  disabled={busyAction !== null}
                  onClick={handleCreateSession}
                >
                  POST 创建会话
                </button>
                <button
                  type="button"
                  className="agent-test-button agent-test-button--primary"
                  disabled={busyAction !== null}
                  onClick={handleCreateRun}
                >
                  POST 创建 Run
                </button>
              </div>
            </form>

            <details className="agent-test-disclosure" open>
              <summary>Run 请求参数</summary>
              <div className="agent-test-form-grid">
                <label className="agent-test-field">
                  <span>workflow_name</span>
                  <input
                    value={workflowName}
                    onChange={(event) => setWorkflowName(event.target.value)}
                  />
                </label>
                <label className="agent-test-field">
                  <span>workflow_version</span>
                  <input
                    value={workflowVersion}
                    onChange={(event) => setWorkflowVersion(event.target.value)}
                  />
                </label>
                <label className="agent-test-field agent-test-field--wide">
                  <span>purpose</span>
                  <input
                    value={purpose}
                    onChange={(event) => setPurpose(event.target.value)}
                  />
                </label>
                <label className="agent-test-field agent-test-field--wide">
                  <span>user_message</span>
                  <textarea
                    rows={3}
                    value={userMessage}
                    onChange={(event) => setUserMessage(event.target.value)}
                  />
                </label>
                <label className="agent-test-field">
                  <span>reasoning_effort</span>
                  <select
                    value={reasoningEffort}
                    onChange={(event) =>
                      setReasoningEffort(
                        event.target.value as ReasoningEffort | '',
                      )
                    }
                  >
                    <option value="">profile default</option>
                    {REASONING_EFFORTS.map((effort) => (
                      <option key={effort} value={effort}>
                        {effort}
                      </option>
                    ))}
                  </select>
                  <small>
                    留空使用 Agent profile 默认值；显式档位必须由模型原生支持，且不会自动降档。
                  </small>
                </label>
              </div>
              <div className="agent-test-budget-grid">
                <label className="agent-test-field">
                  <span>max_turns</span>
                  <input
                    type="number"
                    min={1}
                    value={maxTurns}
                    onChange={(event) =>
                      setMaxTurns(toIntegerAtLeast(event.target.value, 1, 1))
                    }
                  />
                </label>
                <label className="agent-test-field">
                  <span>max_llm_requests</span>
                  <input
                    type="number"
                    min={1}
                    value={maxLlmRequests}
                    onChange={(event) =>
                      setMaxLlmRequests(
                        toIntegerAtLeast(event.target.value, 1, 1),
                      )
                    }
                  />
                </label>
                <label className="agent-test-field">
                  <span>max_tool_calls</span>
                  <input
                    type="number"
                    min={0}
                    value={maxToolCalls}
                    onChange={(event) =>
                      setMaxToolCalls(toIntegerAtLeast(event.target.value, 0, 0))
                    }
                  />
                </label>
                <label className="agent-test-field">
                  <span>max_repeated_action</span>
                  <input
                    type="number"
                    min={1}
                    value={maxRepeatedAction}
                    onChange={(event) =>
                      setMaxRepeatedAction(
                        toIntegerAtLeast(event.target.value, 1, 1),
                      )
                    }
                  />
                </label>
              </div>
            </details>
          </section>

          <section className="agent-test-panel">
            <div className="agent-test-panel__heading">
              <div>
                <p className="agent-test-panel__kicker">03 / RUN</p>
                <h2>Run 控制与追问</h2>
              </div>
              <span className="agent-test-panel__hint">所有写操作都走 HTTP</span>
            </div>
            <div className="agent-test-run-summary">
              <div>
                <span>run_id</span>
                <code>{run?.run_id ?? '尚未创建'}</code>
              </div>
              <div>
                <span>status</span>
                <strong>{run?.status ?? '—'}</strong>
              </div>
              <div>
                <span>revision</span>
                <strong>{run?.revision ?? '—'}</strong>
              </div>
              <div>
                <span>run event seq</span>
                <strong>{run?.last_event_sequence ?? '—'}</strong>
              </div>
              <div>
                <span>reasoning effort</span>
                <strong>{run?.effective_reasoning_effort ?? 'provider default'}</strong>
              </div>
            </div>
            <div className="agent-test-button-row">
              <button
                type="button"
                className="agent-test-button"
                disabled={busyAction !== null || !run}
                onClick={() =>
                  void runBusyAction('refresh-run', refreshRun)
                }
              >
                GET Run 快照
              </button>
              <button
                type="button"
                className="agent-test-button"
                disabled={busyAction !== null || !run}
                onClick={() => handleControl('pause')}
              >
                POST pause
              </button>
              <button
                type="button"
                className="agent-test-button"
                disabled={busyAction !== null || !run}
                onClick={() => handleControl('resume')}
              >
                POST resume
              </button>
              <button
                type="button"
                className="agent-test-button agent-test-button--danger"
                disabled={busyAction !== null || !run}
                onClick={() => handleControl('cancel')}
              >
                POST cancel
              </button>
            </div>
            <label className="agent-test-field agent-test-field--wide">
              <span>控制 reason</span>
              <input
                value={controlReason}
                onChange={(event) => setControlReason(event.target.value)}
              />
            </label>

            <div className="agent-test-input-box">
              <div className="agent-test-input-box__heading">
                <div>
                  <span className="agent-test-panel__kicker">PENDING INPUT</span>
                  <h3>{pendingMessage ? '等待提交追问答案' : '当前没有待回答问题'}</h3>
                </div>
                {pendingMessage && (
                  <code>{getPendingInputId(pendingMessage, run) ?? '缺少 ID'}</code>
                )}
              </div>
              {pendingMessage ? (
                <form
                  onSubmit={(event) => {
                    event.preventDefault()
                    handleSubmitAnswers()
                  }}
                >
                  <div className="agent-test-input-meta">
                    <span>message {pendingMessage.message_id}</span>
                    <span>input version {getPendingInputVersion(pendingMessage) ?? '—'}</span>
                    <span>checkpoint {getCheckpointVersion(pendingMessage, run) ?? '—'}</span>
                  </div>
                  {pendingQuestions.length === 0 ? (
                    <label className="agent-test-field">
                      <span>answers（JSON）</span>
                      <textarea
                        rows={4}
                        value={answers.answers ?? ''}
                        onChange={(event) =>
                          setAnswers((current) => ({
                            ...current,
                            answers: event.target.value,
                          }))
                        }
                      />
                    </label>
                  ) : (
                    <div className="agent-test-question-list">
                      {pendingQuestions.map((question) => (
                        <label
                          className="agent-test-field"
                          key={question.questionId}
                        >
                          <span>{question.prompt}</span>
                          {question.options.length > 0 ? (
                            <select
                              value={answers[question.questionId] ?? ''}
                              onChange={(event) =>
                                setAnswers((current) => ({
                                  ...current,
                                  [question.questionId]: event.target.value,
                                }))
                              }
                            >
                              <option value="">请选择</option>
                              {question.options.map((option) => (
                                <option key={option.label} value={option.label}>
                                  {option.label}
                                  {option.description ? ` · ${option.description}` : ''}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <input
                              value={answers[question.questionId] ?? ''}
                              onChange={(event) =>
                                setAnswers((current) => ({
                                  ...current,
                                  [question.questionId]: event.target.value,
                                }))
                              }
                            />
                          )}
                        </label>
                      ))}
                    </div>
                  )}
                  <button
                    type="submit"
                    className="agent-test-button agent-test-button--primary"
                    disabled={busyAction !== null}
                  >
                    POST 提交答案
                  </button>
                </form>
              ) : (
                <p className="agent-test-empty">
                  收到 <code>run.input_requested</code> 后，追问会在这里出现。
                </p>
              )}
            </div>

            <div
              className={`agent-test-action-box${agentAction?.status ? ` agent-test-action-box--${agentAction.status}` : ''}`}
              aria-live="polite"
            >
              <div className="agent-test-action-box__heading">
                <div>
                  <span className="agent-test-panel__kicker">ACTION / DECISION</span>
                  <h3>
                    {run?.status === 'waiting_decision'
                      ? agentAction
                        ? '等待下一步行为'
                        : '正在加载待决策 Action…'
                      : agentAction
                        ? '最近一次 Action'
                        : '当前没有待决策 Action'}
                  </h3>
                </div>
                {agentAction && (
                  <strong>{actionStatusLabels[agentAction.status]}</strong>
                )}
              </div>
              {agentAction ? (
                <>
                  <div className="agent-test-action-meta">
                    <span>
                      工具 <code>{agentAction.tool_name}@{agentAction.tool_version}</code>
                    </span>
                    <span>风险 {actionRiskLabel(agentAction.risk_level)}</span>
                    <span>版本 <code>v{agentAction.action_version}</code></span>
                    <span className="agent-test-action-meta__digest">
                      digest <code>{agentAction.action_digest}</code>
                    </span>
                  </div>
                  <pre className="agent-test-action-summary">
                    {formatJson(agentAction.summary)}
                  </pre>
                  {agentAction.status === 'waiting_decision' ? (
                    <>
                      <label className="agent-test-field agent-test-field--wide">
                        <span>决策 reason（可选）</span>
                        <input
                          value={decisionReason}
                          maxLength={1000}
                          onChange={(event) => setDecisionReason(event.target.value)}
                        />
                      </label>
                      <div className="agent-test-button-row">
                        {!canDecideAction && (
                          <p className="agent-test-panel__note">
                            当前角色没有 data.manage，服务端不会接受 Action 决策。
                          </p>
                        )}
                        <button
                          type="button"
                          className="agent-test-button agent-test-button--danger"
                          disabled={busyAction !== null || !canDecideAction}
                          onClick={() => handleActionDecision('deny')}
                        >
                          拒绝 Action
                        </button>
                        <button
                          type="button"
                          className="agent-test-button agent-test-button--primary"
                          disabled={busyAction !== null || !canDecideAction}
                          onClick={() => handleActionDecision('approve')}
                        >
                          批准并继续执行
                        </button>
                      </div>
                    </>
                  ) : (
                    <p className="agent-test-panel__note">
                      当前决策：{agentAction.current_decision_outcome ?? agentAction.status}
                      {agentAction.current_decision_source
                        ? `（${agentAction.current_decision_source}）`
                        : ''}
                    </p>
                  )}
                </>
              ) : (
                <p className="agent-test-empty">
                  收到 <code>run.action_requested</code> 后会在这里加载安全摘要，并提供批准或拒绝按钮。
                </p>
              )}
            </div>

            <details className="agent-test-disclosure">
              <summary>当前 Run 原始快照</summary>
              <pre>{run ? formatJson(run) : '暂无'}</pre>
            </details>
          </section>

          <section className="agent-test-panel">
            <div className="agent-test-panel__heading">
              <div>
                <p className="agent-test-panel__kicker">04 / RECOVERY</p>
                <h2>GET 首次加载与恢复</h2>
              </div>
              <span className="agent-test-panel__hint">可单独验证持久化日志是否可重放</span>
            </div>
            <div className="agent-test-button-row">
              <button
                type="button"
                className="agent-test-button"
                disabled={busyAction !== null || !session}
                onClick={() =>
                  void runBusyAction('load-messages', loadSessionMessages)
                }
              >
                GET 会话消息
              </button>
              <button
                type="button"
                className="agent-test-button"
                disabled={busyAction !== null || !run}
                onClick={() => void runBusyAction('load-events', loadRunEvents)}
              >
                GET Run 事件
              </button>
              <button
                type="button"
                className="agent-test-button"
                disabled={busyAction !== null}
                onClick={() =>
                  void runBusyAction('load-workspace-events', recoverWorkspaceEvents)
                }
              >
                GET Workspace 事件
              </button>
              <button
                type="button"
                className="agent-test-button agent-test-button--primary"
                disabled={busyAction !== null || !session || !run}
                onClick={() => void handleLoadEverything()}
              >
                全量 GET 校准
              </button>
            </div>
          </section>
        </div>

        <aside className="agent-test-page__side-column">
          <section className="agent-test-panel agent-test-panel--sticky">
            <div className="agent-test-panel__heading">
              <div>
                <p className="agent-test-panel__kicker">LIVE DATA</p>
                <h2>事件流</h2>
              </div>
              <strong>{events.length}</strong>
            </div>
            {sortedEvents.length === 0 ? (
              <p className="agent-test-empty">暂无事件。创建 Run 后事件会实时追加。</p>
            ) : (
              <ol className="agent-test-timeline">
                {sortedEvents.map((event) => (
                  <li key={event.event_id}>
                    <div className="agent-test-timeline__summary">
                      <strong>{event.event_type}</strong>
                      <code>#{event.stream_sequence}</code>
                    </div>
                    <small>
                      run seq {event.run_sequence} · {event.occurred_at}
                    </small>
                    <details>
                      <summary>查看事件载荷</summary>
                      <pre>{formatJson(event)}</pre>
                    </details>
                  </li>
                ))}
              </ol>
            )}
          </section>

          <section className="agent-test-panel">
            <div className="agent-test-panel__heading">
              <div>
                <p className="agent-test-panel__kicker">MESSAGES</p>
                <h2>持久化消息</h2>
              </div>
              <strong>{messages.length}</strong>
            </div>
            {sortedMessages.length === 0 ? (
              <p className="agent-test-empty">暂无消息。</p>
            ) : (
              <div className="agent-test-record-list">
                {sortedMessages.map((message) => (
                  <details key={message.message_id}>
                    <summary>
                      <span>#{message.sequence} {message.message_type}</span>
                      <code>{message.role}</code>
                    </summary>
                    <pre>{formatJson(message)}</pre>
                  </details>
                ))}
              </div>
            )}
          </section>

          <section className="agent-test-panel">
            <div className="agent-test-panel__heading">
              <div>
                <p className="agent-test-panel__kicker">HTTP LOG</p>
                <h2>请求与响应</h2>
              </div>
              <strong>{requestLogs.length}</strong>
            </div>
            {requestLogs.length === 0 ? (
              <p className="agent-test-empty">暂无 HTTP 请求。</p>
            ) : (
              <div className="agent-test-record-list">
                {requestLogs.map((log) => (
                  <details key={log.id}>
                    <summary>
                      <span>{log.method} {log.path}</span>
                      <code>
                        {log.state === 'error'
                          ? `ERR ${log.actualStatus ?? ''}`
                          : log.state === 'pending'
                            ? 'PENDING'
                            : `OK / ${log.expectedStatus}`}
                      </code>
                    </summary>
                    <small>{log.label} · {log.createdAt}</small>
                    <pre>
                      {formatJson({
                        expected_status: log.expectedStatus,
                        request_body: log.body,
                        response: log.response,
                        error: log.error,
                      })}
                    </pre>
                  </details>
                ))}
              </div>
            )}
          </section>

          <section className="agent-test-panel">
            <div className="agent-test-panel__heading">
              <div>
                <p className="agent-test-panel__kicker">WS FRAMES</p>
                <h2>原始 WebSocket 帧</h2>
              </div>
              <strong>{socketFrames.length}</strong>
            </div>
            {socketFrames.length === 0 ? (
              <p className="agent-test-empty">暂无 WebSocket 帧。</p>
            ) : (
              <div className="agent-test-record-list">
                {socketFrames.map((frame) => (
                  <details key={frame.id}>
                    <summary>{frame.receivedAt}</summary>
                    <pre>{formatJson(frame.frame)}</pre>
                  </details>
                ))}
              </div>
            )}
          </section>

          <button
            type="button"
            className="agent-test-button agent-test-button--full"
            disabled={busyAction !== null}
            onClick={handleReset}
          >
            清空本地测试状态
          </button>
        </aside>
      </div>
    </main>
  )
}
