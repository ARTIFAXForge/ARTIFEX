import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiRequestError } from '../../api/client'
import {
  cancelAgentRun,
  createAgentRun,
  createAgentSession,
  getAgentRun,
  listAgentRunEvents,
  pauseAgentRun,
  resumeAgentRun,
} from './api'
import {
  canContinueAgentPolling,
  createIdempotencyKey,
  getAgentPollDelayMs,
  getNextEventCursor,
  mergeAgentRunEvents,
  shouldPollAgentRun,
  validateAgentSubmission,
} from './agentLogic'
import type { AgentRun, AgentRunEvent, AgentSession } from './types'

export type AgentRunControllerState = {
  session: AgentSession | null
  run: AgentRun | null
  events: AgentRunEvent[]
  isSubmitting: boolean
  isControlPending: boolean
  error: string | null
  pollingStopped: boolean
}

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    if (error.status === 403) {
      return '当前角色没有 Agent 运行权限，请联系工作区管理员。'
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
}

/**
 * Owns one Agent session and its most recent run. Events are pulled with the
 * server's `after_sequence` cursor; there is no push channel yet, so the poll
 * runs only while the server can still advance the run on its own.
 */
export function useAgentRun({
  workflowName,
  workflowVersion,
}: UseAgentRunOptions) {
  const [session, setSession] = useState<AgentSession | null>(null)
  const [run, setRun] = useState<AgentRun | null>(null)
  const [events, setEvents] = useState<AgentRunEvent[]>([])
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [isControlPending, setIsControlPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [failureCount, setFailureCount] = useState(0)

  const cursorRef = useRef(0)
  const runIdRef = useRef<string | null>(null)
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
  }, [])

  const pullEvents = useCallback(async (runId: string, signal?: AbortSignal) => {
    const page = await listAgentRunEvents(runId, {
      afterSequence: cursorRef.current,
      signal,
    })
    if (!isMountedRef.current) return
    setEvents((current) => {
      const merged = mergeAgentRunEvents(current, page.items)
      cursorRef.current = Math.max(
        page.next_after_sequence,
        getNextEventCursor(merged),
      )
      return merged
    })
  }, [])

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
        setSession(activeSession)

        const created = await createAgentRun(
          activeSession.session_id,
          {
            workflow_name: workflowName,
            workflow_version: workflowVersion,
            purpose: validated.value.purpose,
            user_message: validated.value.userMessage,
          },
          createIdempotencyKey(),
        )
        if (!isMountedRef.current) return false

        cursorRef.current = 0
        setEvents([])
        setFailureCount(0)
        applyRun(created)
        void pullEvents(created.run_id).catch(() => {
          // The first pull is best effort; the poll below retries it.
        })
        return true
      } catch (caught) {
        if (isMountedRef.current) setError(getErrorMessage(caught))
        return false
      } finally {
        if (isMountedRef.current) setIsSubmitting(false)
      }
    },
    [applyRun, isSubmitting, pullEvents, session, workflowName, workflowVersion],
  )

  const control = useCallback(
    async (
      action: 'pause' | 'resume' | 'cancel',
      reason?: string,
    ) => {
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
        const updated = await runner(runId, reason)
        if (!isMountedRef.current) return false
        applyRun(updated)
        setFailureCount(0)
        void pullEvents(runId).catch(() => {
          // Control already succeeded; the timeline catches up on the next poll.
        })
        return true
      } catch (caught) {
        if (isMountedRef.current) setError(getErrorMessage(caught))
        return false
      } finally {
        if (isMountedRef.current) setIsControlPending(false)
      }
    },
    [applyRun, isControlPending, pullEvents],
  )

  // Cursor poll. Only scheduled while the server is expected to advance the run.
  useEffect(() => {
    if (!run || !shouldPollAgentRun(run)) return
    if (!canContinueAgentPolling(failureCount)) return

    const controller = new AbortController()
    let timer: number | null = null

    const tick = async () => {
      try {
        const refreshed = await getAgentRun(run.run_id, controller.signal)
        if (controller.signal.aborted || !isMountedRef.current) return
        applyRun(refreshed)
        await pullEvents(run.run_id, controller.signal)
        if (controller.signal.aborted || !isMountedRef.current) return
        setFailureCount(0)
      } catch (caught) {
        if (controller.signal.aborted || !isMountedRef.current) return
        if (caught instanceof ApiRequestError && caught.status === 404) {
          setError(getErrorMessage(caught))
          setFailureCount(Number.MAX_SAFE_INTEGER)
          return
        }
        setFailureCount((current) => current + 1)
      }
    }

    timer = window.setTimeout(() => {
      void tick()
    }, getAgentPollDelayMs(failureCount))

    return () => {
      controller.abort()
      if (timer !== null) window.clearTimeout(timer)
    }
  }, [applyRun, failureCount, pullEvents, run])

  const reset = useCallback(() => {
    cursorRef.current = 0
    runIdRef.current = null
    setRun(null)
    setEvents([])
    setError(null)
    setFailureCount(0)
  }, [])

  const state: AgentRunControllerState = {
    session,
    run,
    events,
    isSubmitting,
    isControlPending,
    error,
    pollingStopped:
      run !== null
      && shouldPollAgentRun(run)
      && !canContinueAgentPolling(failureCount),
  }

  return { ...state, submit, control, reset, dismissError: () => setError(null) }
}
