import { useCallback } from 'react'

import { isAgentRunTerminal } from '../../agent/agentLogic'
import { useAgentRun } from '../../agent/useAgentRun'
import type {
  AgentSession,
  AgentSessionConfigurationInput,
  AgentSessionSummary,
} from '../../agent/types'

export type UseWorkbenchSessionOptions = {
  workflowName: string
  workflowVersion: string
  workspaceId?: string | null
  initialRunId?: string | null
}

function toSession(summary: AgentSessionSummary): AgentSession {
  return {
    session_id: summary.session_id,
    workspace_id: summary.workspace_id,
    created_by_actor_id: summary.created_by_actor_id,
    title: summary.title,
    created_at: summary.created_at,
    updated_at: summary.updated_at,
  }
}

/**
 * Harness-facing names for the single Agent controller.
 *
 * `useAgentRun` is the sole owner of Session identity, transcript, cursors,
 * idempotency keys and Workspace switching. Keeping this adapter deliberately
 * thin prevents the UI shell from drifting into a second conversation state
 * machine.
 */
export function useWorkbenchSession({
  workflowName,
  workflowVersion,
  workspaceId,
  initialRunId = null,
}: UseWorkbenchSessionOptions) {
  const agent = useAgentRun({
    workflowName,
    workflowVersion,
    workspaceId,
    initialRunId,
  })
  const {
    dismissError,
    restoreRun,
    selectSession,
    startNewSession,
    submit,
  } = agent

  const sessionId = agent.session?.session_id ?? agent.run?.session_id ?? null
  const live = agent.run !== null && !isAgentRunTerminal(agent.run.status)

  const send = useCallback((
    text: string,
    configuration?: AgentSessionConfigurationInput,
  ) => submit(text, undefined, configuration), [submit])

  const openSession = useCallback(async (summary: AgentSessionSummary) => {
    if (live) {
      startNewSession()
      return false
    }
    if (summary.latest_run !== null) {
      return restoreRun(summary.latest_run.run_id)
    }
    return selectSession(toSession(summary))
  }, [live, restoreRun, selectSession, startNewSession])

  return {
    agent,
    sessionId,
    transcript: agent.messages,
    isLoadingTranscript: agent.isRestoring,
    isSending: agent.isSubmitting,
    sendError: agent.error,
    dismissSendError: dismissError,
    live,
    send,
    openSession,
    startNewSession,
  }
}
