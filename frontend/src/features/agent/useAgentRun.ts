import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { ApiRequestError, getApiRequestContext } from '../../api/client'
import {
  cancelAgentRun,
  createAgentRun,
  createAgentSession,
  decideAgentAction,
  getAgentAction,
  getAgentRun,
  listAgentRunEvents,
  listAgentSessionMessages,
  listAgentWorkspaceEvents,
  pauseAgentRun,
  resumeAgentRun,
  submitAgentAnswers,
} from './api'
import {
  createIdempotencyKey,
  derivePendingActionRef,
  derivePendingInput,
  getNextMessageCursor,
  getNextRunEventCursor,
  isAgentRunTerminal,
  mergeAgentMessages,
  mergeAgentTimelineEvents,
  mergeWorkspaceEventRun,
  selectRunMessages,
  toTimelineEvent,
  toTimelineEventFromWorkspace,
  validateAgentAnswers,
  validateAgentSubmission,
} from './agentLogic'
import {
  AgentEventStream,
  readAgentStreamCursor,
  writeAgentStreamCursor,
} from './agentStream'
import type {
  AgentAction,
  AgentDecisionOutcome,
  AgentMessage,
  AgentPendingInput,
  AgentRun,
  AgentRunEvent,
  AgentRunEventType,
  AgentSession,
  AgentSessionConfigurationInput,
  AgentStreamStatus,
  AgentTimelineEvent,
  AgentWorkspaceEvent,
} from './types'
import { readLanguagePreference } from '../settings/settingsPreferences'

/** Guards cursor loops against a server that never clears `has_more`. */
const maxRecoveryPages = 50
const pageLimit = 200
/** The streaming buffer is cosmetic; a runaway frame must not grow forever. */
const maxStreamingTextLength = 200_000

/**
 * Text of the final answer still streaming in for one Run, assembled from
 * `run.message_delta` events. The durable ASSISTANT_MESSAGE written at
 * settlement supersedes it, so this is display state only.
 */
type StreamingResponse = {
  runId: string
  text: string
  /** Index the next delta must carry; a gap marks the buffer desynced. */
  nextIndex: number
  desynced: boolean
}

/**
 * Boundaries that can change a sidebar Session's status dot or active-run
 * count. Tool/progress chatter deliberately stays out: the list is a recovery
 * read, not a polling substitute for the Workspace stream.
 */
const sessionIndexBoundaryEvents: ReadonlySet<AgentRunEventType> = new Set([
  'run.created',
  'run.started',
  'run.input_requested',
  'run.input_received',
  'run.action_requested',
  'run.action_decided',
  'run.pause_requested',
  'run.pause_cancelled',
  'run.paused',
  'run.resumed',
  'run.cancel_requested',
  'run.cancelled',
  'run.completed',
  'run.failed',
  'run.manual_repair',
])

export type AgentRunControllerState = {
  session: AgentSession | null
  run: AgentRun | null
  events: AgentTimelineEvent[]
  messages: AgentMessage[]
  pendingInput: AgentPendingInput | null
  action: AgentAction | null
  answerErrors: Record<string, string>
  actionError: string | null
  streamStatus: AgentStreamStatus
  isSubmitting: boolean
  isRestoring: boolean
  isControlPending: boolean
  isAnswering: boolean
  isActionLoading: boolean
  isDecidingAction: boolean
  error: string | null
  /** Advances when any Session crosses a lifecycle boundary in this Workspace. */
  sessionIndexRevision: number
  /** Text still streaming in for the visible Run; null when idle. */
  streamingText: string | null
}

function localText(chinese: string, english: string): string {
  return readLanguagePreference() === 'en-US' ? english : chinese
}

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    if (error.code === 'AGENT_ACTION_PERMISSION_DENIED' || error.status === 403) {
      return localText('当前角色没有执行该 Agent 操作的权限，请联系工作区管理员。', 'Your current role cannot execute this Agent action. Contact a workspace administrator.')
    }
    if (error.code === 'AGENT_ACTION_NOT_FOUND') {
      return localText('待审批操作不存在，或不属于当前工作区。', 'The pending action does not exist or belongs to another workspace.')
    }
    if (error.code === 'AGENT_INPUT_STATE_CONFLICT') {
      return localText('这条追问已经更新，请按最新的问题重新回答。', 'The follow-up questions changed. Answer the latest version.')
    }
    if (error.code === 'AGENT_ACTION_STATE_CONFLICT') {
      return localText('审批状态已经变化，已尝试为你刷新最新状态。', 'The approval state changed. The latest state has been requested.')
    }
    if (error.code === 'AGENT_DECISION_IDEMPOTENCY_CONFLICT') {
      return localText('这次审批请求与先前请求不一致，请刷新后重试。', 'This approval request conflicts with the previous request. Refresh and try again.')
    }
    if (error.status === 409) {
      return localText(`${error.message}（该运行的状态已变化，请刷新后重试）`, 'The run state changed. Refresh and try again.')
    }
    if (error.status === 503) {
      return localText('Agent 暂停接收请求，请稍后重试。', 'The Agent service is not accepting requests. Try again later.')
    }
    return error.message
  }
  if (error instanceof TypeError) return localText('任务服务暂不可用，请稍后重试', 'The task service is unavailable. Try again later.')
  if (error instanceof Error) return error.message
  return localText('发生未知错误', 'An unknown error occurred')
}

async function loadAllRunEvents(
  runId: string,
  afterSequence = 0,
  signal?: AbortSignal,
): Promise<AgentRunEvent[]> {
  const events: AgentRunEvent[] = []
  let cursor = afterSequence
  for (let pageNumber = 0; pageNumber < maxRecoveryPages; pageNumber += 1) {
    const page = await listAgentRunEvents(runId, {
      afterSequence: cursor,
      limit: pageLimit,
      signal,
    })
    events.push(...page.items)
    cursor = Math.max(cursor, page.next_after_sequence)
    if (!page.has_more) return events
  }
  throw new Error(localText('Agent 运行事件过多，无法在安全页数内完成恢复。', 'Too many Agent run events to recover safely.'))
}

async function loadAllSessionMessages(
  sessionId: string,
  afterSequence = 0,
  signal?: AbortSignal,
): Promise<AgentMessage[]> {
  const messages: AgentMessage[] = []
  let cursor = afterSequence
  for (let pageNumber = 0; pageNumber < maxRecoveryPages; pageNumber += 1) {
    const page = await listAgentSessionMessages(sessionId, {
      afterSequence: cursor,
      limit: pageLimit,
      signal,
    })
    messages.push(...page.items)
    cursor = Math.max(cursor, page.next_after_sequence)
    if (!page.has_more) return messages
  }
  throw new Error(localText('Agent 会话消息过多，无法在安全页数内完成恢复。', 'Too many Agent session messages to recover safely.'))
}

export type UseAgentRunOptions = {
  workflowName: string
  workflowVersion: string
  /** Falls back to the workspace the API client is already scoped to. */
  workspaceId?: string | null
  /** A deep-linked Run is restored from the real backend on first load. */
  initialRunId?: string | null
}

/**
 * Owns one visible Agent Session and its latest Run. Writes use HTTP and
 * lifecycle updates use the Workspace WebSocket; HTTP cursor reads are reserved for initial hydration
 * and gap recovery, never polling.
 */
export function useAgentRun({
  workflowName,
  workflowVersion,
  workspaceId: workspaceIdOption,
  initialRunId = null,
}: UseAgentRunOptions) {
  const contextWorkspaceId = getApiRequestContext().workspaceId ?? null
  const workspaceId = workspaceIdOption ?? contextWorkspaceId

  const [session, setSession] = useState<AgentSession | null>(null)
  const [run, setRun] = useState<AgentRun | null>(null)
  const [events, setEvents] = useState<AgentTimelineEvent[]>([])
  const [messages, setMessages] = useState<AgentMessage[]>([])
  const [streaming, setStreaming] = useState<StreamingResponse | null>(null)
  const [action, setAction] = useState<AgentAction | null>(null)
  const [streamStatus, setStreamStatus] = useState<AgentStreamStatus>('idle')
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [isRestoring, setIsRestoring] = useState(false)
  const [isControlPending, setIsControlPending] = useState(false)
  const [isAnswering, setIsAnswering] = useState(false)
  const [isActionLoading, setIsActionLoading] = useState(false)
  const [isDecidingAction, setIsDecidingAction] = useState(false)
  const [answerErrors, setAnswerErrors] = useState<Record<string, string>>({})
  const [actionError, setActionError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [sessionIndexRevision, setSessionIndexRevision] = useState(0)
  /** Workspace that owns the state values above. Used to mask the first render after a prop switch. */
  const [stateWorkspaceId, setStateWorkspaceId] = useState(workspaceId)

  const sessionIdRef = useRef<string | null>(null)
  const runIdRef = useRef<string | null>(null)
  const messageCursorRef = useRef(0)
  const runEventCursorRef = useRef(0)
  const streamRef = useRef<AgentEventStream | null>(null)
  const isMountedRef = useRef(true)
  const submitInFlightRef = useRef(false)
  const controlInFlightRef = useRef(false)
  const answerInFlightRef = useRef(false)
  const decisionInFlightRef = useRef(false)
  const controlRequestKeysRef = useRef(new Map<string, string>())
  const answerRequestKeysRef = useRef(new Map<string, string>())
  const decisionRequestKeysRef = useRef(new Map<string, string>())
  const runRequestKeysRef = useRef(new Map<string, string>())
  /**
   * A newly-created Run can publish Workspace frames before the create request
   * returns its Run id. The Workspace cursor must still advance immediately,
   * but those frames are retained here until the response binds that Run.
   */
  const unboundRunEventsRef = useRef(new Map<string, AgentWorkspaceEvent[]>())
  const actionLoadControllerRef = useRef<AbortController | null>(null)
  const restoreControllerRef = useRef<AbortController | null>(null)
  const lastRestoreKeyRef = useRef<string | null>(null)
  const previousWorkspaceRef = useRef(workspaceId)
  /**
   * Changes in the commit-phase layout effect, before promise continuations or
   * passive cleanup can commit old results. Async work captures both values and
   * may only update state while they still describe the visible Workspace.
   */
  const workspaceIdentityRef = useRef(workspaceId)
  const workspaceGenerationRef = useRef(0)
  const sessionOperationGenerationRef = useRef(0)
  useLayoutEffect(() => {
    if (workspaceIdentityRef.current === workspaceId) return
    workspaceIdentityRef.current = workspaceId
    workspaceGenerationRef.current += 1
    sessionOperationGenerationRef.current += 1
  }, [workspaceId])
  /**
   * The Action this Run is currently waiting on, mirrored into a ref.
   *
   * The Workspace-event handler needs it, and that handler is a dependency of
   * the WebSocket effect — reading the derived value directly would tear down
   * and re-open the socket on every approval boundary.
   */
  const pendingActionIdRef = useRef<string | null>(null)
  /**
   * Opportunistic Action re-reads triggered by boundary events. Several can be
   * in flight for different Actions, so they are aborted as a set whenever the
   * visible Run changes.
   */
  const actionRefreshControllersRef = useRef(new Set<AbortController>())

  const abortActionRefreshes = useCallback(() => {
    for (const controller of actionRefreshControllersRef.current) {
      controller.abort()
    }
    actionRefreshControllersRef.current.clear()
  }, [])

  const isCurrentWorkspace = useCallback((
    generation: number,
    identity: string | null,
  ) => (
    isMountedRef.current
    && workspaceGenerationRef.current === generation
    && workspaceIdentityRef.current === identity
  ), [])

  const runBelongsToWorkspace = useCallback((next: AgentRun) => (
    workspaceIdentityRef.current === null
    || next.workspace_id === workspaceIdentityRef.current
  ), [])

  useEffect(() => {
    isMountedRef.current = true
    return () => {
      isMountedRef.current = false
      actionLoadControllerRef.current?.abort()
      restoreControllerRef.current?.abort()
      abortActionRefreshes()
    }
  }, [abortActionRefreshes])

  const applyRun = useCallback((next: AgentRun) => {
    if (!runBelongsToWorkspace(next)) return
    runIdRef.current = next.run_id
    sessionIdRef.current = next.session_id
    setRun((current) => (
      current?.run_id === next.run_id && current.revision > next.revision
        ? current
        : next
    ))
  }, [runBelongsToWorkspace])

  const applyMessages = useCallback((incoming: AgentMessage[]) => {
    if (incoming.length === 0) return
    setMessages((current) => {
      const merged = mergeAgentMessages(current, incoming)
      messageCursorRef.current = getNextMessageCursor(merged)
      return merged
    })
  }, [])

  const applyEvents = useCallback((incoming: AgentTimelineEvent[]) => {
    if (incoming.length === 0) return
    setEvents((current) => {
      const merged = mergeAgentTimelineEvents(
        current,
        incoming.filter((event) => event.event_type !== 'run.message_delta'),
      )
      /*
       * Deltas never join the visible timeline (they are streaming slices of
       * the final answer, not process rows), but their sequences still advance
       * the run-event cursor so recovery does not re-read them forever.
       */
      runEventCursorRef.current = incoming.reduce(
        (highest, event) => (event.sequence > highest ? event.sequence : highest),
        getNextRunEventCursor(merged),
      )
      return merged
    })
  }, [])

  /**
   * Applies one streaming slice to the visible Run's buffer. Index zero
   * replaces whatever was there before — the provider stream restarted, so a
   * structured-output retry repairs the visible text instead of appending.
   */
  const applyMessageDelta = useCallback((event: AgentWorkspaceEvent) => {
    const text = event.payload.text
    const index = event.payload.delta_index
    if (
      typeof text !== 'string'
      || !text
      || typeof index !== 'number'
      || !Number.isInteger(index)
      || index < 0
    ) return
    setStreaming((current) => {
      if (current && current.runId !== event.run_id) return current
      if (!current || index === 0) {
        return { runId: event.run_id, text, nextIndex: index + 1, desynced: false }
      }
      if (current.desynced) return current
      if (index !== current.nextIndex || current.text.length + text.length > maxStreamingTextLength) {
        // A gap or an overrun means the buffer no longer matches the server's
        // stream; stop painting until the next index-zero restart.
        return { ...current, text: '', desynced: true }
      }
      return {
        runId: event.run_id,
        text: current.text + text,
        nextIndex: index + 1,
        desynced: false,
      }
    })
  }, [])

  /** The durable answer or a terminal status supersedes the streaming buffer. */
  const clearSupersededStreaming = useCallback((event: AgentWorkspaceEvent) => {
    const superseded =
      (event.message !== null && event.message.message_type === 'assistant_message')
      || (event.run !== null && isAgentRunTerminal(event.run.status))
    if (!superseded) return
    setStreaming((current) => (current?.runId === event.run_id ? null : current))
  }, [])

  /** Every valid Workspace event advances the global cursor, even if hidden. */
  const applyWorkspaceEvent = useCallback((event: AgentWorkspaceEvent) => {
    if (!isMountedRef.current || workspaceIdentityRef.current !== workspaceId) return
    if (workspaceId) writeAgentStreamCursor(workspaceId, event.stream_sequence)
    if (sessionIndexBoundaryEvents.has(event.event_type)) {
      setSessionIndexRevision((revision) => revision + 1)
    }
    if (!sessionIdRef.current || event.session_id !== sessionIdRef.current) return

    if (event.event_type === 'run.message_delta') {
      applyMessageDelta(event)
      return
    }

    if (submitInFlightRef.current && event.run_id !== runIdRef.current) {
      const buffered = unboundRunEventsRef.current.get(event.run_id) ?? []
      if (!buffered.some((candidate) => candidate.event_id === event.event_id)) {
        unboundRunEventsRef.current.set(event.run_id, [...buffered, event])
      }
      return
    }

    if (event.message) applyMessages([event.message])
    setRun((current) => mergeWorkspaceEventRun(current, event))
    if (event.run_id === runIdRef.current) {
      applyEvents([toTimelineEventFromWorkspace(event)])
    }
    clearSupersededStreaming(event)
    if (
      event.run_id === runIdRef.current
      && (
        event.event_type === 'run.action_decided'
        || event.event_type === 'run.tool_succeeded'
        || event.event_type === 'run.tool_failed'
      )
    ) {
      const eventActionId = event.payload.action_id
      if (typeof eventActionId === 'string' && eventActionId.trim()) {
        const generation = workspaceGenerationRef.current
        const identity = workspaceId
        const controller = new AbortController()
        actionRefreshControllersRef.current.add(controller)
        void getAgentAction(eventActionId, controller.signal).then((latest) => {
          if (
            controller.signal.aborted
            || !isCurrentWorkspace(generation, identity)
          ) return
          if (runIdRef.current !== latest.run_id) return
          /*
           * These reads are fired by three different boundary events and can
           * settle out of order, so a late reply must never become the visible
           * Action. Two rules keep the approval card and the Run in step:
           *
           * 1. If the Run is already waiting on a *different* Action, drop this
           *    reply outright. Writing the finished predecessor here is what
           *    stranded the card on “已批准” while the Run sat in
           *    waiting_decision — `decideAction` then refused every click and
           *    only a page reload recovered.
           * 2. Otherwise only refresh the Action already on screen, and never
           *    move it backwards to an older version.
           */
          const awaitedActionId = pendingActionIdRef.current
          if (awaitedActionId !== null && awaitedActionId !== latest.action_id) {
            return
          }
          setAction((current) => {
            if (!current) return latest
            if (current.action_id !== latest.action_id) return current
            return current.action_version > latest.action_version ? current : latest
          })
        }).catch(() => {
          // The run snapshot and timeline remain usable if this read races a commit.
        }).finally(() => {
          actionRefreshControllersRef.current.delete(controller)
        })
      }
    }
  }, [
    applyEvents,
    applyMessageDelta,
    applyMessages,
    clearSupersededStreaming,
    isCurrentWorkspace,
    workspaceId,
  ])

  const hydrateRun = useCallback(async (target: AgentRun, signal?: AbortSignal) => {
    const generation = workspaceGenerationRef.current
    const identity = workspaceIdentityRef.current
    if (!runBelongsToWorkspace(target)) return
    const [eventResult, messageResult] = await Promise.allSettled([
      loadAllRunEvents(target.run_id, runEventCursorRef.current, signal),
      loadAllSessionMessages(target.session_id, messageCursorRef.current, signal),
    ])
    if (
      !isCurrentWorkspace(generation, identity)
      || signal?.aborted
      || runIdRef.current !== target.run_id
      || sessionIdRef.current !== target.session_id
    ) return
    if (eventResult.status === 'fulfilled') {
      applyEvents(eventResult.value.map(toTimelineEvent))
    }
    if (messageResult.status === 'fulfilled') applyMessages(messageResult.value)
    if (eventResult.status === 'rejected' && messageResult.status === 'rejected') {
      throw eventResult.reason
    }
  }, [applyEvents, applyMessages, isCurrentWorkspace, runBelongsToWorkspace])

  const reconcileFromHttp = useCallback(async () => {
    const runId = runIdRef.current
    if (!runId) return false
    const generation = workspaceGenerationRef.current
    const identity = workspaceIdentityRef.current
    const snapshot = await getAgentRun(runId)
    if (
      !isCurrentWorkspace(generation, identity)
      || runIdRef.current !== runId
      || snapshot.run_id !== runId
      || !runBelongsToWorkspace(snapshot)
    ) return false
    applyRun(snapshot)
    await hydrateRun(snapshot)
    return isCurrentWorkspace(generation, identity)
  }, [applyRun, hydrateRun, isCurrentWorkspace, runBelongsToWorkspace])

  const recoverWorkspaceEvents = useCallback(async (afterSequence: number) => {
    const generation = workspaceGenerationRef.current
    const identity = workspaceId
    let cursor = afterSequence
    let hasMore = false
    for (let pageNumber = 0; pageNumber < maxRecoveryPages; pageNumber += 1) {
      const result = await listAgentWorkspaceEvents({
        afterSequence: cursor,
        limit: pageLimit,
      })
      if (!isCurrentWorkspace(generation, identity)) return cursor
      for (const event of result.items) applyWorkspaceEvent(event)
      cursor = Math.max(result.next_after_sequence, cursor)
      if (workspaceId) writeAgentStreamCursor(workspaceId, cursor)
      hasMore = result.has_more
      if (!hasMore) break
    }
    if (hasMore) throw new Error(localText('Agent 工作区事件过多，无法在安全页数内完成恢复。', 'Too many Agent workspace events to recover safely.'))
    if (!isCurrentWorkspace(generation, identity)) return cursor
    await reconcileFromHttp()
    return cursor
  }, [applyWorkspaceEvent, isCurrentWorkspace, reconcileFromHttp, workspaceId])

  useEffect(() => {
    if (!workspaceId) return
    const stream = new AgentEventStream({
      workspaceId,
      afterSequence: readAgentStreamCursor(workspaceId),
      onEvent: applyWorkspaceEvent,
      onStatusChange: (status) => {
        if (isMountedRef.current) setStreamStatus(status)
      },
      recover: recoverWorkspaceEvents,
    })
    streamRef.current = stream
    stream.start()
    return () => {
      stream.close()
      streamRef.current = null
    }
  }, [applyWorkspaceEvent, recoverWorkspaceEvents, workspaceId])

  useEffect(() => {
    if (previousWorkspaceRef.current === workspaceId) return
    previousWorkspaceRef.current = workspaceId
    restoreControllerRef.current?.abort()
    actionLoadControllerRef.current?.abort()
    abortActionRefreshes()
    lastRestoreKeyRef.current = null
    sessionIdRef.current = null
    runIdRef.current = null
    messageCursorRef.current = 0
    runEventCursorRef.current = 0
    // Keep ambiguous Run-create receipts across navigation. The signature is
    // scoped by Workspace and Session, so returning to that Session can safely
    // retry with the original key instead of duplicating a Run whose response
    // may merely have been lost.
    controlRequestKeysRef.current.clear()
    answerRequestKeysRef.current.clear()
    decisionRequestKeysRef.current.clear()
    unboundRunEventsRef.current.clear()
    submitInFlightRef.current = false
    controlInFlightRef.current = false
    answerInFlightRef.current = false
    decisionInFlightRef.current = false
    setSession(null)
    setRun(null)
    setEvents([])
    setMessages([])
    setStreaming(null)
    setAction(null)
    setAnswerErrors({})
    setActionError(null)
    setError(null)
    setIsSubmitting(false)
    setIsRestoring(false)
    setIsControlPending(false)
    setIsAnswering(false)
    setIsActionLoading(false)
    setIsDecidingAction(false)
    setStateWorkspaceId(workspaceId)
  }, [abortActionRefreshes, workspaceId])

  const restoreRun = useCallback(async (requestedRunId: string) => {
    const normalizedRunId = requestedRunId.trim()
    if (!normalizedRunId) return false
    if (submitInFlightRef.current) {
      setError(localText('任务正在提交，请等待提交完成后再切换会话。', 'Wait for the task submission to finish before switching sessions.'))
      return false
    }
    const generation = workspaceGenerationRef.current
    const identity = workspaceIdentityRef.current
    const restoreKey = `${identity ?? ''}:${normalizedRunId}`
    if (lastRestoreKeyRef.current === restoreKey && runIdRef.current === normalizedRunId) {
      return true
    }
    const operationGeneration = ++sessionOperationGenerationRef.current

    restoreControllerRef.current?.abort()
    const controller = new AbortController()
    restoreControllerRef.current = controller
    if (runIdRef.current !== normalizedRunId) {
      actionLoadControllerRef.current?.abort()
      abortActionRefreshes()
      sessionIdRef.current = null
      runIdRef.current = null
      messageCursorRef.current = 0
      runEventCursorRef.current = 0
      controlRequestKeysRef.current.clear()
      answerRequestKeysRef.current.clear()
      unboundRunEventsRef.current.clear()
      setSession(null)
      setRun(null)
      setMessages([])
      setEvents([])
      setStreaming(null)
      setAction(null)
      setAnswerErrors({})
      setActionError(null)
    }
    setIsRestoring(true)
    setError(null)
    try {
      const snapshot = await getAgentRun(normalizedRunId, controller.signal)
      if (
        !isCurrentWorkspace(generation, identity)
        || sessionOperationGenerationRef.current !== operationGeneration
        || controller.signal.aborted
        || !runBelongsToWorkspace(snapshot)
      ) return false

      lastRestoreKeyRef.current = restoreKey
      messageCursorRef.current = 0
      runEventCursorRef.current = 0
      setSession(null)
      setMessages([])
      setEvents([])
      setStreaming(null)
      setAction(null)
      setAnswerErrors({})
      setActionError(null)
      applyRun(snapshot)
      await hydrateRun(snapshot, controller.signal)
      return (
        isCurrentWorkspace(generation, identity)
        && sessionOperationGenerationRef.current === operationGeneration
      )
    } catch (caught) {
      if (
        !controller.signal.aborted
        && isCurrentWorkspace(generation, identity)
        && sessionOperationGenerationRef.current === operationGeneration
      ) {
        setError(getErrorMessage(caught))
      }
      return false
    } finally {
      if (
        !controller.signal.aborted
        && isCurrentWorkspace(generation, identity)
        && sessionOperationGenerationRef.current === operationGeneration
      ) setIsRestoring(false)
    }
  }, [abortActionRefreshes, applyRun, hydrateRun, isCurrentWorkspace, runBelongsToWorkspace])

  useEffect(() => {
    let active = true
    // 深链回写（onRunChange → 路由 → initialRunId）会把当前正在跑的 run 再传回来；
    // 它已经是活动 run，不必再恢复一次。
    if (initialRunId && runIdRef.current !== initialRunId) {
      queueMicrotask(() => {
        if (active) void restoreRun(initialRunId)
      })
    }
    return () => {
      active = false
    }
  }, [initialRunId, restoreRun])

  const submit = useCallback(async (
    userMessage: string,
    purpose?: string,
    configuration?: AgentSessionConfigurationInput,
  ) => {
    const validated = validateAgentSubmission(userMessage, purpose)
    if (!validated.ok) {
      setError(validated.errors.userMessage ?? validated.errors.purpose ?? null)
      return null
    }
    if (run && !isAgentRunTerminal(run.status)) {
      setError(localText('当前会话仍有运行中的任务，请先停止或等待它结束。', 'This session still has an active task. Stop it or wait for it to finish.'))
      return null
    }
    if (submitInFlightRef.current) return null

    const generation = workspaceGenerationRef.current
    const identity = workspaceIdentityRef.current
    const operationGeneration = ++sessionOperationGenerationRef.current
    submitInFlightRef.current = true
    setIsSubmitting(true)
    setError(null)
    // Any leftover buffer belongs to the finished previous Run; drop it before
    // frames for the new Run can arrive, never after.
    setStreaming(null)
    try {
      let activeSession = session
      let activeSessionId = session?.session_id ?? run?.session_id ?? null
      const isContinuation = activeSessionId !== null
      if (!activeSessionId) {
        activeSession = await createAgentSession({
          title: validated.value.purpose.slice(0, 60),
          ...(configuration ? { configuration } : {}),
        })
        activeSessionId = activeSession.session_id
      }
      if (
        !isCurrentWorkspace(generation, identity)
        || sessionOperationGenerationRef.current !== operationGeneration
        || (
          activeSession !== null
          && identity !== null
          && activeSession.workspace_id !== identity
        )
      ) return null
      sessionIdRef.current = activeSessionId
      if (activeSession) setSession(activeSession)

      const signature = [
        identity ?? '',
        activeSessionId,
        workflowName,
        workflowVersion,
        validated.value.purpose,
        validated.value.userMessage,
        configuration?.model ?? '',
        configuration?.reasoning_effort ?? '',
        configuration?.permission_mode ?? '',
        configuration?.approval_policy ?? '',
      ].join('|')
      let idempotencyKey = runRequestKeysRef.current.get(signature)
      if (!idempotencyKey) {
        idempotencyKey = createIdempotencyKey('run')
        runRequestKeysRef.current.set(signature, idempotencyKey)
      }
      const created = await createAgentRun(
        activeSessionId,
        {
          workflow_name: workflowName,
          workflow_version: workflowVersion,
          purpose: validated.value.purpose,
          user_message: validated.value.userMessage,
          ...(configuration
            ? {
                mode: configuration.permission_mode,
                model: configuration.model,
                reasoning_effort: configuration.reasoning_effort,
                approval_policy: configuration.approval_policy,
              }
            : {}),
        },
        idempotencyKey,
      )
      if (
        !isCurrentWorkspace(generation, identity)
        || sessionOperationGenerationRef.current !== operationGeneration
        || sessionIdRef.current !== activeSessionId
        || !runBelongsToWorkspace(created)
      ) return null
      // Keep a key only while an ambiguous/failed request may need a safe retry.
      // Once the server returned the Run, the same text is a legitimate later turn.
      runRequestKeysRef.current.delete(signature)
      lastRestoreKeyRef.current = `${identity ?? ''}:${created.run_id}`
      messageCursorRef.current = 0
      runEventCursorRef.current = 0
      controlRequestKeysRef.current.clear()
      answerRequestKeysRef.current.clear()
      setEvents([])
      if (!isContinuation) setMessages([])
      setAction(null)
      setAnswerErrors({})
      setActionError(null)
      setError(null)
      applyRun(created)
      const bufferedEvents = unboundRunEventsRef.current.get(created.run_id) ?? []
      unboundRunEventsRef.current.clear()
      for (const event of bufferedEvents) applyWorkspaceEvent(event)

      /*
       * The create response is only the first committed snapshot. Frames may
       * already have crossed the Workspace stream (and advanced its cursor),
       * so reconcile exactly once from the authoritative Run, event and
       * message HTTP resources. This is recovery at the creation boundary,
       * not polling.
       */
      await reconcileFromHttp().catch(async () => {
        // Preserve partial availability when the snapshot read alone fails.
        await hydrateRun(created).catch(() => undefined)
      })
      if (
        !isCurrentWorkspace(generation, identity)
        || sessionOperationGenerationRef.current !== operationGeneration
        || runIdRef.current !== created.run_id
      ) return null
      return created
    } catch (caught) {
      if (
        isCurrentWorkspace(generation, identity)
        && sessionOperationGenerationRef.current === operationGeneration
      ) setError(getErrorMessage(caught))
      return null
    } finally {
      if (
        isCurrentWorkspace(generation, identity)
        && sessionOperationGenerationRef.current === operationGeneration
      ) {
        submitInFlightRef.current = false
        setIsSubmitting(false)
      }
    }
  }, [
    applyRun,
    applyWorkspaceEvent,
    hydrateRun,
    isCurrentWorkspace,
    reconcileFromHttp,
    run,
    runBelongsToWorkspace,
    session,
    workflowName,
    workflowVersion,
  ])

  const control = useCallback(async (
    controlAction: 'pause' | 'resume' | 'cancel',
    reason?: string,
  ) => {
    const runId = runIdRef.current
    if (!runId || controlInFlightRef.current) return false
    const generation = workspaceGenerationRef.current
    const identity = workspaceIdentityRef.current
    const normalizedReason = reason?.trim() ?? ''
    const signature = JSON.stringify([
      identity ?? '',
      runId,
      controlAction,
      normalizedReason,
    ])
    let idempotencyKey = controlRequestKeysRef.current.get(signature)
    if (!idempotencyKey) {
      idempotencyKey = createIdempotencyKey('control')
      controlRequestKeysRef.current.set(signature, idempotencyKey)
    }
    controlInFlightRef.current = true
    setIsControlPending(true)
    setError(null)
    try {
      const runner = controlAction === 'pause'
        ? pauseAgentRun
        : controlAction === 'resume'
          ? resumeAgentRun
          : cancelAgentRun
      const updated = await runner(
        runId,
        idempotencyKey,
        normalizedReason || undefined,
      )
      controlRequestKeysRef.current.delete(signature)
      if (
        !isCurrentWorkspace(generation, identity)
        || runIdRef.current !== runId
        || !runBelongsToWorkspace(updated)
      ) return false
      applyRun(updated)
      return true
    } catch (caught) {
      if (caught instanceof ApiRequestError && caught.status === 409) {
        controlRequestKeysRef.current.delete(signature)
      }
      if (isCurrentWorkspace(generation, identity)) setError(getErrorMessage(caught))
      return false
    } finally {
      if (isCurrentWorkspace(generation, identity)) {
        controlInFlightRef.current = false
        setIsControlPending(false)
      }
    }
  }, [applyRun, isCurrentWorkspace, runBelongsToWorkspace])

  const runMessages = useMemo(
    () => selectRunMessages(messages, run?.run_id ?? null),
    [messages, run],
  )
  /**
   * The streaming buffer only paints while its Run is the visible one and
   * still active; a terminal status means the durable answer already exists.
   */
  const streamingText = useMemo(() => {
    if (!streaming || streaming.desynced) return null
    if (!run || run.run_id !== streaming.runId || isAgentRunTerminal(run.status)) {
      return null
    }
    return streaming.text.length > 0 ? streaming.text : null
  }, [run, streaming])
  const pendingInput = useMemo(
    () => derivePendingInput(run, runMessages),
    [run, runMessages],
  )
  const pendingActionRef = useMemo(
    () => derivePendingActionRef(run, events),
    [events, run],
  )
  const pendingActionId = pendingActionRef?.action_id ?? null
  const pendingActionVersion = pendingActionRef?.action_version ?? null
  const pendingActionRunId = run?.run_id ?? null

  // Publishes the awaited Action to the Workspace-event handler without making
  // that handler — and therefore the WebSocket — depend on it.
  useEffect(() => {
    pendingActionIdRef.current = pendingActionId
  }, [pendingActionId])

  useEffect(() => {
    if (!pendingActionId || !pendingActionRunId || pendingActionVersion === null) return
    const generation = workspaceGenerationRef.current
    const identity = workspaceIdentityRef.current
    actionLoadControllerRef.current?.abort()
    const controller = new AbortController()
    actionLoadControllerRef.current = controller
    queueMicrotask(() => {
      if (
        controller.signal.aborted
        || !isCurrentWorkspace(generation, identity)
      ) return
      setAction((current) => (
        current?.action_id === pendingActionId
        && current.action_version === pendingActionVersion
          ? current
          : null
      ))
      setIsActionLoading(true)
      setActionError(null)
    })
    void getAgentAction(pendingActionId, controller.signal)
      .then((loaded) => {
        if (
          controller.signal.aborted
          || !isCurrentWorkspace(generation, identity)
        ) return
        if (
          loaded.action_id !== pendingActionId
          || loaded.run_id !== pendingActionRunId
          || loaded.action_version !== pendingActionVersion
        ) {
          throw new Error(localText('待审批操作与当前运行或版本不一致，请刷新后重试。', 'The pending action no longer matches this run version. Refresh and try again.'))
        }
        setAction(loaded)
      })
      .catch((caught) => {
        if (
          controller.signal.aborted
          || !isCurrentWorkspace(generation, identity)
        ) return
        setAction(null)
        setActionError(getErrorMessage(caught))
      })
      .finally(() => {
        if (
          !controller.signal.aborted
          && isCurrentWorkspace(generation, identity)
        ) {
          setIsActionLoading(false)
        }
      })
    return () => controller.abort()
  }, [isCurrentWorkspace, pendingActionId, pendingActionRunId, pendingActionVersion])

  const answer = useCallback(async (answers: Record<string, string>) => {
    const runId = runIdRef.current
    if (!runId || !pendingInput || answerInFlightRef.current) return false
    const validated = validateAgentAnswers(pendingInput.questions, answers)
    if (!validated.ok) {
      setAnswerErrors(validated.errors)
      return false
    }

    const generation = workspaceGenerationRef.current
    const identity = workspaceIdentityRef.current
    const signature = JSON.stringify([
      identity ?? '',
      runId,
      pendingInput.pending_input_id,
      pendingInput.pending_input_version,
      pendingInput.checkpoint_version,
      Object.entries(validated.value).sort(([left], [right]) =>
        left.localeCompare(right)),
    ])
    let idempotencyKey = answerRequestKeysRef.current.get(signature)
    if (!idempotencyKey) {
      idempotencyKey = createIdempotencyKey('answer')
      answerRequestKeysRef.current.set(signature, idempotencyKey)
    }

    answerInFlightRef.current = true
    setIsAnswering(true)
    setAnswerErrors({})
    setError(null)
    try {
      const updated = await submitAgentAnswers(
        runId,
        {
          pending_input_id: pendingInput.pending_input_id,
          pending_input_version: pendingInput.pending_input_version,
          expected_checkpoint_version: pendingInput.checkpoint_version,
          answers: validated.value,
        },
        idempotencyKey,
      )
      if (
        !isCurrentWorkspace(generation, identity)
        || runIdRef.current !== runId
        || !runBelongsToWorkspace(updated)
      ) return false
      answerRequestKeysRef.current.delete(signature)
      applyRun(updated)
      return true
    } catch (caught) {
      if (!isCurrentWorkspace(generation, identity)) return false
      setError(getErrorMessage(caught))
      if (caught instanceof ApiRequestError && caught.code === 'AGENT_INPUT_STATE_CONFLICT') {
        answerRequestKeysRef.current.delete(signature)
        await reconcileFromHttp().catch(() => {
          // The stream may still deliver the latest question.
        })
      }
      return false
    } finally {
      if (isCurrentWorkspace(generation, identity)) {
        answerInFlightRef.current = false
        setIsAnswering(false)
      }
    }
  }, [
    applyRun,
    isCurrentWorkspace,
    pendingInput,
    reconcileFromHttp,
    runBelongsToWorkspace,
  ])

  const decideAction = useCallback(async (
    outcome: Extract<AgentDecisionOutcome, 'approve' | 'deny'>,
    reason?: string,
  ) => {
    const currentRun = run
    const currentAction = action
    if (!currentRun || !currentAction || decisionInFlightRef.current) return false
    if (
      currentRun.status !== 'waiting_decision'
      || currentAction.status !== 'waiting_decision'
      || currentAction.run_id !== currentRun.run_id
      || currentAction.action_id !== pendingActionId
      || currentAction.action_version !== pendingActionVersion
    ) {
      setActionError(localText('待审批操作已经变化，请先刷新最新状态。', 'The pending action changed. Refresh the latest state first.'))
      return false
    }

    const normalizedReason = reason?.trim()
    if (normalizedReason && normalizedReason.length > 1_000) {
      setActionError(localText('审批说明不能超过 1000 个字符。', 'Approval notes cannot exceed 1,000 characters.'))
      return false
    }
    const generation = workspaceGenerationRef.current
    const identity = workspaceIdentityRef.current
    const signature = [
      identity ?? '',
      currentAction.action_id,
      currentAction.action_version,
      currentAction.action_digest,
      outcome,
      normalizedReason ?? '',
    ].join('|')
    let idempotencyKey = decisionRequestKeysRef.current.get(signature)
    if (!idempotencyKey) {
      idempotencyKey = createIdempotencyKey('decision')
      decisionRequestKeysRef.current.set(signature, idempotencyKey)
    }

    decisionInFlightRef.current = true
    setIsDecidingAction(true)
    setActionError(null)
    try {
      const decided = await decideAgentAction(
        currentAction.action_id,
        {
          outcome,
          expected_action_digest: currentAction.action_digest,
          expected_action_version: currentAction.action_version,
          ...(normalizedReason ? { reason: normalizedReason } : {}),
        },
        idempotencyKey,
      )
      if (!isCurrentWorkspace(generation, identity)) return false
      if (
        decided.action_id !== currentAction.action_id
        || decided.run_id !== currentRun.run_id
      ) {
        throw new Error(localText('审批接口返回了与当前请求不一致的操作。', 'The approval response did not match the current request.'))
      }
      setAction(decided)
      void getAgentRun(currentRun.run_id).then((snapshot) => {
        if (
          isCurrentWorkspace(generation, identity)
          && runIdRef.current === snapshot.run_id
          && runBelongsToWorkspace(snapshot)
        ) applyRun(snapshot)
      }).catch(() => {
        // A successful decision is still authoritative; the stream will wake the Run.
      })
      return true
    } catch (caught) {
      if (!isCurrentWorkspace(generation, identity)) return false
      setActionError(getErrorMessage(caught))
      if (
        caught instanceof ApiRequestError
        && (
          caught.code === 'AGENT_ACTION_STATE_CONFLICT'
          || caught.code === 'AGENT_DECISION_IDEMPOTENCY_CONFLICT'
        )
      ) {
        await reconcileFromHttp().catch(() => undefined)
        await getAgentAction(currentAction.action_id)
          .then((latest) => {
            if (
              isCurrentWorkspace(generation, identity)
              && runIdRef.current === currentRun.run_id
              && latest.run_id === currentRun.run_id
              && latest.action_id === currentAction.action_id
            ) {
              setAction(latest)
            }
          })
          .catch(() => undefined)
      }
      return false
    } finally {
      if (isCurrentWorkspace(generation, identity)) {
        decisionInFlightRef.current = false
        setIsDecidingAction(false)
      }
    }
  }, [
    action,
    applyRun,
    isCurrentWorkspace,
    pendingActionId,
    pendingActionVersion,
    reconcileFromHttp,
    run,
    runBelongsToWorkspace,
  ])

  /**
   * Selects a durable Session that has no Run to restore yet. The message read
   * lives here so every consumer observes the same Session/transcript state;
   * workbench adapters must not keep a second cursor or message cache.
   */
  const selectSession = useCallback(async (next: AgentSession) => {
    if (submitInFlightRef.current) {
      setError(localText('任务正在提交，请等待提交完成后再切换会话。', 'Wait for the task submission to finish before switching sessions.'))
      return false
    }
    const generation = workspaceGenerationRef.current
    const identity = workspaceIdentityRef.current
    if (identity !== null && next.workspace_id !== identity) {
      setError(localText('该 Agent 会话不属于当前工作区。', 'This Agent session belongs to another workspace.'))
      return false
    }
    const operationGeneration = ++sessionOperationGenerationRef.current

    restoreControllerRef.current?.abort()
    actionLoadControllerRef.current?.abort()
    abortActionRefreshes()
    const controller = new AbortController()
    restoreControllerRef.current = controller
    lastRestoreKeyRef.current = null
    sessionIdRef.current = next.session_id
    runIdRef.current = null
    messageCursorRef.current = 0
    runEventCursorRef.current = 0
    controlRequestKeysRef.current.clear()
    unboundRunEventsRef.current.clear()
    setSession(next)
    setRun(null)
    setEvents([])
    setMessages([])
    setStreaming(null)
    setAction(null)
    setAnswerErrors({})
    setActionError(null)
    setError(null)
    setIsRestoring(true)
    try {
      const loaded = await loadAllSessionMessages(next.session_id, 0, controller.signal)
      if (
        controller.signal.aborted
        || !isCurrentWorkspace(generation, identity)
        || sessionOperationGenerationRef.current !== operationGeneration
        || sessionIdRef.current !== next.session_id
      ) return false
      messageCursorRef.current = getNextMessageCursor(loaded)
      setMessages(loaded)
      return true
    } catch (caught) {
      if (
        !controller.signal.aborted
        && isCurrentWorkspace(generation, identity)
        && sessionOperationGenerationRef.current === operationGeneration
      ) setError(getErrorMessage(caught))
      return false
    } finally {
      if (
        !controller.signal.aborted
        && isCurrentWorkspace(generation, identity)
        && sessionOperationGenerationRef.current === operationGeneration
      ) setIsRestoring(false)
    }
  }, [abortActionRefreshes, isCurrentWorkspace])

  /** Re-reads the authoritative Run plus any event/message tail. */
  const refreshCurrentRun = useCallback(async () => {
    const generation = workspaceGenerationRef.current
    const identity = workspaceIdentityRef.current
    try {
      return await reconcileFromHttp()
    } catch (caught) {
      if (isCurrentWorkspace(generation, identity)) setError(getErrorMessage(caught))
      return false
    }
  }, [isCurrentWorkspace, reconcileFromHttp])

  /** Opens an empty conversation view without cancelling a background Run. */
  const startNewSession = useCallback(() => {
    if (submitInFlightRef.current) {
      setError(localText('任务正在提交，请等待提交完成后再新建会话。', 'Wait for the task submission to finish before creating a new session.'))
      return false
    }
    sessionOperationGenerationRef.current += 1
    restoreControllerRef.current?.abort()
    actionLoadControllerRef.current?.abort()
    abortActionRefreshes()
    lastRestoreKeyRef.current = null
    sessionIdRef.current = null
    runIdRef.current = null
    messageCursorRef.current = 0
    runEventCursorRef.current = 0
    runRequestKeysRef.current.clear()
    controlRequestKeysRef.current.clear()
    answerRequestKeysRef.current.clear()
    decisionRequestKeysRef.current.clear()
    unboundRunEventsRef.current.clear()
    setSession(null)
    setRun(null)
    setEvents([])
    setMessages([])
    setStreaming(null)
    setAction(null)
    setAnswerErrors({})
    setActionError(null)
    setError(null)
    setIsRestoring(false)
    return true
  }, [abortActionRefreshes])

  const stateMatchesWorkspace = stateWorkspaceId === workspaceId
  const state: AgentRunControllerState = stateMatchesWorkspace
    ? {
        session,
        run,
        events,
        messages,
        pendingInput,
        action,
        answerErrors,
        actionError,
        streamStatus,
        isSubmitting,
        isRestoring,
        isControlPending,
        isAnswering,
        isActionLoading,
        isDecidingAction,
        error,
        sessionIndexRevision,
        streamingText,
      }
    : {
        session: null,
        run: null,
        events: [],
        messages: [],
        pendingInput: null,
        action: null,
        answerErrors: {},
        actionError: null,
        streamStatus: 'idle',
        isSubmitting: false,
        isRestoring: false,
        isControlPending: false,
        isAnswering: false,
        isActionLoading: false,
        isDecidingAction: false,
        error: null,
        sessionIndexRevision: 0,
        streamingText: null,
      }

  return {
    ...state,
    submit,
    restoreRun,
    selectSession,
    refreshCurrentRun,
    control,
    answer,
    decideAction,
    startNewSession,
    /** Kept for callers; navigation never cancels the Run left in the background. */
    reset: startNewSession,
    dismissError: () => setError(null),
    dismissActionError: () => setActionError(null),
  }
}
