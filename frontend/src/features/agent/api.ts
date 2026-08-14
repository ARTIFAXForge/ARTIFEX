import { apiRequest } from '../../api/client.ts'
import type {
  AgentRun,
  AgentRunEventPage,
  AgentSession,
  CreateAgentRunInput,
  CreateAgentSessionInput,
  ListAgentRunEventsOptions,
} from './types.ts'

const sessionsPath = '/agent/sessions'
const runsPath = '/agent/runs'

export function buildRunEventsPath(
  runId: string,
  options: ListAgentRunEventsOptions = {},
): string {
  const query = new URLSearchParams({
    after_sequence: String(options.afterSequence ?? 0),
    limit: String(options.limit ?? 100),
  })
  return `${runsPath}/${encodeURIComponent(runId)}/events?${query.toString()}`
}

export function buildRunControlPath(
  runId: string,
  action: 'pause' | 'resume' | 'cancel',
): string {
  return `${runsPath}/${encodeURIComponent(runId)}/${action}`
}

export function createAgentSession(
  input: CreateAgentSessionInput = {},
  signal?: AbortSignal,
): Promise<AgentSession> {
  return apiRequest<AgentSession>(sessionsPath, {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  })
}

/**
 * The server requires an Idempotency-Key so a retried submit re-reads the
 * original run instead of starting a second one. The caller owns the key so it
 * survives a retry of the same user action.
 */
export function createAgentRun(
  sessionId: string,
  input: CreateAgentRunInput,
  idempotencyKey: string,
  signal?: AbortSignal,
): Promise<AgentRun> {
  return apiRequest<AgentRun>(
    `${sessionsPath}/${encodeURIComponent(sessionId)}/runs`,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': idempotencyKey },
      body: JSON.stringify({ mode: 'ask_me', ...input }),
      signal,
    },
  )
}

export function getAgentRun(
  runId: string,
  signal?: AbortSignal,
): Promise<AgentRun> {
  return apiRequest<AgentRun>(`${runsPath}/${encodeURIComponent(runId)}`, {
    signal,
  })
}

export function listAgentRunEvents(
  runId: string,
  options: ListAgentRunEventsOptions = {},
): Promise<AgentRunEventPage> {
  return apiRequest<AgentRunEventPage>(buildRunEventsPath(runId, options), {
    signal: options.signal,
  })
}

function controlRun(
  runId: string,
  action: 'pause' | 'resume' | 'cancel',
  reason?: string,
  signal?: AbortSignal,
): Promise<AgentRun> {
  const trimmed = reason?.trim()
  return apiRequest<AgentRun>(buildRunControlPath(runId, action), {
    method: 'POST',
    body: JSON.stringify(trimmed ? { reason: trimmed } : {}),
    signal,
  })
}

export function pauseAgentRun(
  runId: string,
  reason?: string,
  signal?: AbortSignal,
): Promise<AgentRun> {
  return controlRun(runId, 'pause', reason, signal)
}

export function resumeAgentRun(
  runId: string,
  reason?: string,
  signal?: AbortSignal,
): Promise<AgentRun> {
  return controlRun(runId, 'resume', reason, signal)
}

export function cancelAgentRun(
  runId: string,
  reason?: string,
  signal?: AbortSignal,
): Promise<AgentRun> {
  return controlRun(runId, 'cancel', reason, signal)
}

export type {
  AgentBudget,
  AgentBudgetUsage,
  AgentRun,
  AgentRunEvent,
  AgentRunEventPage,
  AgentRunStatus,
  AgentSession,
  CreateAgentRunInput,
  CreateAgentSessionInput,
  ListAgentRunEventsOptions,
  SupervisionMode,
} from './types.ts'
