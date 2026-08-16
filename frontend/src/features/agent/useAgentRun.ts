import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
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
  derivePendingInput,
  getNextMessageCursor,
  getNextStreamCursor,
  mergeAgentMessages,
  mergeAgentTimelineEvents,
  mergeStreamRun,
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
  AgentActionStatus,
  AgentMessage,
  AgentPendingInput,
  AgentRun,
  AgentSession,
  AgentStreamStatus,
  AgentTimelineEvent,
  AgentWorkspaceEvent,
} from './types'

/** Guards the recovery loop against a server that never clears `has_more`. */
const maxRecoveryPages = 50

export type AgentRunControllerState = {
  session: AgentSession | null
  run: AgentRun | null
  events: AgentTimelineEvent[]
  messages: AgentMessage[]
  pendingInput: AgentPendingInput | null
  action: AgentAction | null
  answerErrors: Record<string, string>
  streamStatus: AgentStreamStatus
  isSubmitting: boolean
  isControlPending: boolean
  isAnswering: boolean
  isDeciding: boolean
  error: string | null
}

function readEventString(
  payload: Record<string, unknown>,
  key: string,
): string | null {
  const value = payload[key]
  return typeof value === 'string' && value.trim() ? value : null
}

function readEventInteger(
  payload: Record<string, unknown>,
  key: string,
): number | null {
  const value = payload[key]
  return typeof value === 'number' && Number.isInteger(value) ? value : null
}

function actionStatusForEvent(
  eventType: AgentWorkspaceEvent['event_type'],
  payload: Record<string, unknown>,
): AgentActionStatus | null {
  const status = readEventString(payload, 'status')
  if (
    status === 'waiting_decision' ||
    status === 'approved' ||
    status === 'denied' ||
    status === 'executing' ||
    status === 'succeeded' ||
    status === 'failed' ||
    status === 'invalidated' ||
    status === 'manual_repair'
  ) {
    return status
  }
  if (eventType === 'run.tool_succeeded') return 'succeeded'
  if (eventType === 'run.tool_failed') return 'failed'
  if (eventType === 'run.action_decided') {
    return readEventString(payload, 'decision_outcome') === 'approve'
      ? 'approved'
      : 'denied'
  }
  return null
}

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    if (error.code === 'AGENT_ACTION_PERMISSION_DENIED') {
      return '当前角色没有 data.manage，无法提交 Agent Action 决策。'
    }
    if (error.code === 'AGENT_ACTION_STATE_CONFLICT') {
      return '该 Action 已被其他决策更新，请刷新运行后重试。'
    }
    if (error.status === 403) {
      return '当前角色没有 Agent 运行权限，请联系工作区管理员。'
    }
    if (error.code === 'AGENT_INPUT_STATE_CONFLICT') {
      return '这条追问已经更新，请按最新的问题重新回答。'
    }
    if (error.status === 409) {
      return `${error.message}（该运行的状态已变化，请刷新后重试）`
    }
    if (error.status === 503) {
      return 'Agent 暂停接收新的运行，请稍后重试。'
    }
    return `${error.message}（${error.code}）`
  }
  if (error instanceof TypeError) {
    return '无法连接 Agent 服务，请确认后端服务已启动'
  }
  if (error instanceof Error) return error.message
  return '发生未知错误'
}

export type UseAgentRunOptions = {
  workflowName: string
  workflowVersion: string
  /** Falls back to the workspace the API client is already scoped to. */
  workspaceId?: string | null
}

/**
 * Owns one Agent session and its most recent run. State is advanced by the
 * Workspace event stream; HTTP is used to write, to load the first snapshot
 * and to repair a gap the stream reports. Nothing here polls.
 */
export function useAgentRun({
  workflowName,
  workflowVersion,
  workspaceId: workspaceIdOption,
}: UseAgentRunOptions) {
  const contextWorkspaceId = getApiRequestContext().workspaceId ?? null
  const workspaceId = workspaceIdOption ?? contextWorkspaceId

  const [session, setSession] = useState<AgentSession | null>(null)
  const [run, setRun] = useState<AgentRun | null>(null)
  const [action, setAction] = useState<AgentAction | null>(null)
  const [events, setEvents] = useState<AgentTimelineEvent[]>([])
  const [messages, setMessages] = useState<AgentMessage[]>([])
  const [streamStatus, setStreamStatus] = useState<AgentStreamStatus>('idle')
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [isControlPending, setIsControlPending] = useState(false)
  const [isAnswering, setIsAnswering] = useState(false)
  const [isDeciding, setIsDeciding] = useState(false)
  const [answerErrors, setAnswerErrors] = useState<Record<string, string>>({})
  const [error, setError] = useState<string | null>(null)

  const sessionIdRef = useRef<string | null>(null)
  const runIdRef = useRef<string | null>(null)
  const messageCursorRef = useRef(0)
  const streamRef = useRef<AgentEventStream | null>(null)
  const isMountedRef = useRef(true)

  useEffect(() => {
    isMountedRef.current = true
    return () => {
      isMountedRef.current = false
    }
  }, [])

  const applyRun = useCallback((next: AgentRun) => {
    runIdRef.current = next.run_id
    setRun(next)
    setAction((current) => (
      current &&
      current.run_id === next.run_id &&
      current.action_id === next.pending_action_id
        ? current
        : null
    ))
  }, [])

  const applyMessages = useCallback((incoming: AgentMessage[]) => {
    if (incoming.length === 0) return
    setMessages((current) => {
      const merged = mergeAgentMessages(current, incoming)
      messageCursorRef.current = getNextMessageCursor(merged)
      return merged
    })
  }, [])

  /**
   * The stream is Workspace-wide: it also carries runs this console is not
   * showing, so every frame is filtered down to the session and run on screen
   * before it touches the page.
   */
  const applyWorkspaceEvent = useCallback((event: AgentWorkspaceEvent) => {
    if (!isMountedRef.current) return
    if (!sessionIdRef.current || event.session_id !== sessionIdRef.current) return

    if (event.message) applyMessages([event.message])
    if (event.run) {
      setRun((current) => (event.run ? mergeStreamRun(current, event.run) : current))
    }
    if (event.run_id === runIdRef.current) {
      setEvents((current) => (
        mergeAgentTimelineEvents(current, [toTimelineEventFromWorkspace(event)])
      ))

      const actionId = readEventString(event.payload, 'action_id')
      if (event.event_type === 'run.action_requested' && actionId) {
        const actionVersion = readEventInteger(event.payload, 'action_version')
        setRun((current) => {
          if (!current || current.run_id !== event.run_id) return current
          if (event.run && event.run.revision < current.revision) return current
          const projected = event.run
            ? mergeStreamRun(current, event.run)
            : current
          if (!projected) return current
          return {
            ...projected,
            status: 'waiting_decision',
            pending_action_id: actionId,
            pending_action_version: actionVersion,
          }
        })
      } else if (actionId) {
        const nextStatus = actionStatusForEvent(event.event_type, event.payload)
        if (nextStatus) {
          setAction((current) => (
            current && current.action_id === actionId
              ? {
                  ...current,
                  status: nextStatus,
                  current_decision_id:
                    readEventString(event.payload, 'decision_id') ??
                    current.current_decision_id,
                  current_decision_source:
                    (readEventString(event.payload, 'decision_source') as
                      | AgentAction['current_decision_source']) ??
                    current.current_decision_source,
                  current_decision_outcome:
                    (readEventString(event.payload, 'decision_outcome') as
                      | AgentAction['current_decision_outcome']) ??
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
            current && current.run_id === event.run_id &&
            current.pending_action_id === actionId
              ? (() => {
                  const projected = event.run
                    ? mergeStreamRun(current, event.run)
                    : current
                  return projected
                    ? {
                        ...projected,
                        pending_action_id: null,
                        pending_action_version: null,
                      }
                    : current
                })()
              : current
          ))
        }
      }
    }

    const cursorWorkspaceId = workspaceId
    if (cursorWorkspaceId) {
      writeAgentStreamCursor(cursorWorkspaceId, event.stream_sequence)
    }
  }, [applyMessages, workspaceId])

  useEffect(() => {
    const actionId = run?.pending_action_id
    if (!actionId || run.status !== 'waiting_decision') return
    if (action?.action_id === actionId && action.run_id === run.run_id) return
    let active = true
    void getAgentAction(actionId)
      .then((loaded) => {
        if (active && isMountedRef.current) setAction(loaded)
      })
      .catch((caught) => {
        if (active && isMountedRef.current) setError(getErrorMessage(caught))
      })
    return () => {
      active = false
    }
  }, [action, run?.pending_action_id, run?.run_id, run?.status])

  /**
   * Reads the authoritative snapshot after a gap. Events older than the
   * server's retention window can be gone for good, so the run and the message
   * log are re-read rather than reconstructed from the timeline.
   */
  const reconcileFromHttp = useCallback(async () => {
    const runId = runIdRef.current
    const sessionId = sessionIdRef.current
    if (runId) {
      const snapshot = await getAgentRun(runId)
      if (!isMountedRef.current) return
      applyRun(snapshot)
    }
    if (sessionId) {
      const page = await listAgentSessionMessages(sessionId, {
        afterSequence: messageCursorRef.current,
      })
      if (!isMountedRef.current) return
      applyMessages(page.items)
    }
  }, [applyMessages, applyRun])

  const recoverWorkspaceEvents = useCallback(async (afterSequence: number) => {
    let cursor = afterSequence
    for (let page = 0; page < maxRecoveryPages; page += 1) {
      const result = await listAgentWorkspaceEvents({ afterSequence: cursor })
      if (!isMountedRef.current) return cursor
      for (const event of result.items) applyWorkspaceEvent(event)
      cursor = Math.max(result.next_after_sequence, cursor)
      if (!result.has_more) break
    }
    await reconcileFromHttp()
    return cursor
  }, [applyWorkspaceEvent, reconcileFromHttp])

  useEffect(() => {
    // Without a workspace there is nothing to subscribe to; the previous
    // stream's cleanup has already reported itself idle.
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

  /**
   * First load for a run. The stream is already connected, but a frame can
   * land before the create response returns, so the timeline and the message
   * log are read once from their own cursors. They are settled independently:
   * one failing read must not discard what the other already returned.
   */
  const hydrateRun = useCallback(async (created: AgentRun) => {
    const [eventResult, messageResult] = await Promise.allSettled([
      listAgentRunEvents(created.run_id),
      listAgentSessionMessages(created.session_id),
    ])
    if (!isMountedRef.current) return

    if (eventResult.status === 'fulfilled') {
      const timeline = eventResult.value.items.map(toTimelineEvent)
      setEvents((current) => mergeAgentTimelineEvents(current, timeline))
      streamRef.current?.setCursor(getNextStreamCursor(timeline))
    }
    if (messageResult.status === 'fulfilled') {
      applyMessages(messageResult.value.items)
    }
  }, [applyMessages])

  const submit = useCallback(
    async (userMessage: string, purpose?: string) => {
      const validated = validateAgentSubmission(userMessage, purpose)
      if (!validated.ok) {
        setError(validated.errors.userMessage ?? validated.errors.purpose ?? null)
        return false
      }

      if (isSubmitting) return false
      setIsSubmitting(true)
      setError(null)

      try {
        const activeSession = session ?? (await createAgentSession({
          title: validated.value.purpose.slice(0, 60),
        }))
        if (!isMountedRef.current) return false
        sessionIdRef.current = activeSession.session_id
        setSession(activeSession)

        const created = await createAgentRun(
          activeSession.session_id,
          {
            workflow_name: workflowName,
            workflow_version: workflowVersion,
            purpose: validated.value.purpose,
            user_message: validated.value.userMessage,
          },
          createIdempotencyKey('run'),
        )
        if (!isMountedRef.current) return false

        setEvents([])
        setAction(null)
        setAnswerErrors({})
        applyRun(created)
        void hydrateRun(created).catch(() => {
          // Best effort: the stream still delivers everything after this point.
        })
        return true
      } catch (caught) {
        if (isMountedRef.current) setError(getErrorMessage(caught))
        return false
      } finally {
        if (isMountedRef.current) setIsSubmitting(false)
      }
    },
    [
      applyRun,
      hydrateRun,
      isSubmitting,
      session,
      workflowName,
      workflowVersion,
    ],
  )

  const control = useCallback(
    async (action: 'pause' | 'resume' | 'cancel', reason?: string) => {
      const runId = runIdRef.current
      if (!runId || isControlPending) return false
      setIsControlPending(true)
      setError(null)
      try {
        const runner =
          action === 'pause'
            ? pauseAgentRun
            : action === 'resume'
              ? resumeAgentRun
              : cancelAgentRun
        const updated = await runner(runId, createIdempotencyKey('control'), reason)
        if (!isMountedRef.current) return false
        applyRun(updated)
        return true
      } catch (caught) {
        if (isMountedRef.current) setError(getErrorMessage(caught))
        return false
      } finally {
        if (isMountedRef.current) setIsControlPending(false)
      }
    },
    [applyRun, isControlPending],
  )

  const runMessages = useMemo(
    () => selectRunMessages(messages, run?.run_id ?? null),
    [messages, run],
  )
  const pendingInput = useMemo(
    () => derivePendingInput(run, runMessages),
    [run, runMessages],
  )

  const answer = useCallback(
    async (answers: Record<string, string>) => {
      const runId = runIdRef.current
      if (!runId || !pendingInput || isAnswering) return false

      const validated = validateAgentAnswers(pendingInput.questions, answers)
      if (!validated.ok) {
        setAnswerErrors(validated.errors)
        return false
      }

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
          createIdempotencyKey('answer'),
        )
        if (!isMountedRef.current) return false
        applyRun(updated)
        return true
      } catch (caught) {
        if (!isMountedRef.current) return false
        setError(getErrorMessage(caught))
        if (
          caught instanceof ApiRequestError &&
          caught.code === 'AGENT_INPUT_STATE_CONFLICT'
        ) {
          // The suspension point moved. Re-read it so the form re-renders at
          // the version the server will actually accept.
          await reconcileFromHttp().catch(() => {
            // The stream will deliver the new question anyway.
          })
        }
        return false
      } finally {
        if (isMountedRef.current) setIsAnswering(false)
      }
    },
    [applyRun, isAnswering, pendingInput, reconcileFromHttp],
  )

  const decide = useCallback(
    async (outcome: 'approve' | 'deny', reason?: string) => {
      const runId = runIdRef.current
      const currentAction = action
      if (!runId || !currentAction || isDeciding) return false

      setIsDeciding(true)
      setError(null)
      try {
        const updated = await decideAgentAction(
          currentAction.action_id,
          {
            outcome,
            expected_action_digest: currentAction.action_digest,
            expected_action_version: currentAction.action_version,
            ...(reason?.trim() ? { reason: reason.trim() } : {}),
          },
          createIdempotencyKey('decision'),
        )
        if (!isMountedRef.current) return false
        setAction(updated)
        const refreshed = await getAgentRun(runId)
        if (!isMountedRef.current) return false
        applyRun(refreshed)
        return true
      } catch (caught) {
        if (isMountedRef.current) setError(getErrorMessage(caught))
        return false
      } finally {
        if (isMountedRef.current) setIsDeciding(false)
      }
    },
    [action, applyRun, isDeciding],
  )

  const reset = useCallback(() => {
    runIdRef.current = null
    setRun(null)
    setAction(null)
    setEvents([])
    setAnswerErrors({})
    setError(null)
  }, [])

  const state: AgentRunControllerState = {
    session,
    run,
    events,
    messages: runMessages,
    pendingInput,
    action,
    answerErrors,
    streamStatus,
    isSubmitting,
    isControlPending,
    isAnswering,
    isDeciding,
    error,
  }

  return {
    ...state,
    submit,
    control,
    answer,
    decide,
    reset,
    dismissError: () => setError(null),
  }
}
