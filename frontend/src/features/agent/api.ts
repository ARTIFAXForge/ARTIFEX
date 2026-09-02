import { apiRequest } from '../../api/client.ts'
import type {
  AgentAction,
  AgentConfigurationCapabilities,
  AgentMessagePage,
  AgentObservationSummary,
  AgentNotification,
  AgentNotificationDeliveryCapabilities,
  AgentNotificationPage,
  AgentPushSubscriptionInput,
  AgentPushSubscriptionState,
  AgentRun,
  AgentRunArtifactList,
  AgentRunEventPage,
  AgentRunPage,
  AgentRolloutState,
  AgentRuntimeReadiness,
  AgentSessionConfiguration,
  AgentSessionConfigurationInput,
  AgentSession,
  AgentSessionPage,
  AgentWorkspaceEventPage,
  AgentWorkbenchPreferences,
  CreateAgentRunInput,
  CreateAgentSessionInput,
  ListAgentMessagesOptions,
  ListAgentRunArtifactsOptions,
  ListAgentRunEventsOptions,
  ListAgentSessionRunsOptions,
  ListAgentSessionsOptions,
  ListAgentWorkspaceEventsOptions,
  SubmitAgentAnswersInput,
  SubmitAgentActionDecisionInput,
  UpdateAgentWorkbenchPreferencesInput,
} from './types.ts'

const sessionsPath = '/agent/sessions'
const observationPath = '/agent/operations/observation'
const readinessPath = '/agent/operations/readiness'
const rolloutPath = '/agent/operations/rollout'
const runsPath = '/agent/runs'
const workspaceEventsPath = '/agent/events'
const actionsPath = '/agent/actions'
const configurationPath = '/agent/configuration'
const preferencesPath = '/agent/preferences'
const notificationsPath = '/agent/notifications'
const notificationCapabilitiesPath = '/agent/notification-delivery-capabilities'
const pushSubscriptionPath = '/agent/push-subscription'

function buildCursorQuery(
  afterSequence: number | undefined,
  limit: number | undefined,
): string {
  return new URLSearchParams({
    after_sequence: String(afterSequence ?? 0),
    limit: String(limit ?? 100),
  }).toString()
}

export function buildRunEventsPath(
  runId: string,
  options: ListAgentRunEventsOptions = {},
): string {
  const query = buildCursorQuery(options.afterSequence, options.limit)
  return `${runsPath}/${encodeURIComponent(runId)}/events?${query}`
}

export function buildSessionMessagesPath(
  sessionId: string,
  options: ListAgentMessagesOptions = {},
): string {
  const query = buildCursorQuery(options.afterSequence, options.limit)
  return `${sessionsPath}/${encodeURIComponent(sessionId)}/messages?${query}`
}

export function buildSessionRunsPath(
  sessionId: string,
  options: ListAgentSessionRunsOptions = {},
): string {
  const query = buildCursorQuery(options.afterSequence, options.limit)
  return `${sessionsPath}/${encodeURIComponent(sessionId)}/runs?${query}`
}

export function buildRunArtifactsPath(
  runId: string,
  options: ListAgentRunArtifactsOptions = {},
): string {
  const query = new URLSearchParams({ limit: String(options.limit ?? 50) })
  return `${runsPath}/${encodeURIComponent(runId)}/artifacts?${query.toString()}`
}

export function buildSessionConfigurationPath(sessionId: string): string {
  return `${sessionsPath}/${encodeURIComponent(sessionId)}/configuration`
}

export function buildWorkspaceEventsPath(
  options: ListAgentWorkspaceEventsOptions = {},
): string {
  const query = buildCursorQuery(options.afterSequence, options.limit)
  return `${workspaceEventsPath}?${query}`
}

export function buildSessionsPath(
  options: ListAgentSessionsOptions = {},
): string {
  const query = new URLSearchParams({ limit: String(options.limit ?? 30) })
  // The server rejects a cursor it did not mint, so only forward a real one.
  if (options.cursor) query.set('cursor', options.cursor)
  if (options.archived) query.set('archived', 'true')
  return `${sessionsPath}?${query.toString()}`
}

export function buildSessionLifecyclePath(
  sessionId: string,
  action: 'pin' | 'unpin' | 'archive' | 'unarchive',
): string {
  return `${sessionsPath}/${encodeURIComponent(sessionId)}/${action}`
}

export function buildRunControlPath(
  runId: string,
  action: 'pause' | 'resume' | 'cancel',
): string {
  return `${runsPath}/${encodeURIComponent(runId)}/${action}`
}

export function buildAgentActionPath(actionId: string): string {
  return `${actionsPath}/${encodeURIComponent(actionId)}`
}

export function buildAgentActionDecisionPath(actionId: string): string {
  return `${buildAgentActionPath(actionId)}/decision`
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

/** Workspace defaults and the model allowlist used before a Session exists. */
export function getAgentConfiguration(
  signal?: AbortSignal,
): Promise<AgentConfigurationCapabilities> {
  return apiRequest<AgentConfigurationCapabilities>(configurationPath, { signal })
}

export function getAgentSessionConfiguration(
  sessionId: string,
  signal?: AbortSignal,
): Promise<AgentSessionConfiguration> {
  return apiRequest<AgentSessionConfiguration>(
    buildSessionConfigurationPath(sessionId),
    { signal },
  )
}

export function updateAgentSessionConfiguration(
  sessionId: string,
  input: Partial<AgentSessionConfigurationInput>,
  expectedRevision: number,
  signal?: AbortSignal,
): Promise<AgentSessionConfiguration> {
  return apiRequest<AgentSessionConfiguration>(
    buildSessionConfigurationPath(sessionId),
    {
      method: 'PATCH',
      body: JSON.stringify({
        expected_revision: expectedRevision,
        configuration: input,
      }),
      signal,
    },
  )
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

export function getAgentWorkbenchPreferences(
  signal?: AbortSignal,
): Promise<AgentWorkbenchPreferences> {
  return apiRequest<AgentWorkbenchPreferences>(preferencesPath, { signal })
}

export function updateAgentWorkbenchPreferences(
  input: UpdateAgentWorkbenchPreferencesInput,
  signal?: AbortSignal,
): Promise<AgentWorkbenchPreferences> {
  return apiRequest<AgentWorkbenchPreferences>(preferencesPath, {
    method: 'PUT',
    body: JSON.stringify(input),
    signal,
  })
}

export function listAgentNotifications(
  options: { unreadOnly?: boolean; limit?: number; signal?: AbortSignal } = {},
): Promise<AgentNotificationPage> {
  const query = new URLSearchParams({
    unread_only: String(options.unreadOnly ?? true),
    limit: String(options.limit ?? 50),
  })
  return apiRequest<AgentNotificationPage>(
    `${notificationsPath}?${query.toString()}`,
    { signal: options.signal },
  )
}

export function markAgentNotificationRead(
  notificationId: string,
  signal?: AbortSignal,
): Promise<AgentNotification> {
  return apiRequest<AgentNotification>(
    `${notificationsPath}/${encodeURIComponent(notificationId)}/read`,
    { method: 'PATCH', signal },
  )
}

export function getAgentNotificationDeliveryCapabilities(
  signal?: AbortSignal,
): Promise<AgentNotificationDeliveryCapabilities> {
  return apiRequest<AgentNotificationDeliveryCapabilities>(
    notificationCapabilitiesPath,
    { signal },
  )
}

export function upsertAgentPushSubscription(
  input: AgentPushSubscriptionInput,
  signal?: AbortSignal,
): Promise<AgentPushSubscriptionState> {
  return apiRequest<AgentPushSubscriptionState>(pushSubscriptionPath, {
    method: 'PUT',
    body: JSON.stringify(input),
    signal,
  })
}

export function disableAgentPushSubscription(
  endpoint: string,
  signal?: AbortSignal,
): Promise<AgentPushSubscriptionState> {
  return apiRequest<AgentPushSubscriptionState>(`${pushSubscriptionPath}/disable`, {
    method: 'POST',
    body: JSON.stringify({ endpoint }),
    signal,
  })
}

export function listAgentRunArtifacts(
  runId: string,
  options: ListAgentRunArtifactsOptions = {},
): Promise<AgentRunArtifactList> {
  return apiRequest<AgentRunArtifactList>(
    buildRunArtifactsPath(runId, options),
    { signal: options.signal },
  )
}

export function getAgentAction(
  actionId: string,
  signal?: AbortSignal,
): Promise<AgentAction> {
  return apiRequest<AgentAction>(buildAgentActionPath(actionId), { signal })
}

/**
 * Records a human decision for the exact immutable Action projection shown in
 * the UI. A 202 response means the Run was queued for wake-up; it does not mean
 * the tool has already finished.
 */
export function decideAgentAction(
  actionId: string,
  input: SubmitAgentActionDecisionInput,
  idempotencyKey: string,
  signal?: AbortSignal,
): Promise<AgentAction> {
  return apiRequest<AgentAction>(buildAgentActionDecisionPath(actionId), {
    method: 'POST',
    headers: { 'Idempotency-Key': idempotencyKey },
    body: JSON.stringify(input),
    signal,
  })
}

/**
 * Task-track history. The list is a recovery read, not a live feed: run state
 * still arrives on the Workspace WebSocket.
 */
/**
 * Whether the server will accept a durable Run right now. This is a live
 * readiness proof, not configuration: it flips to false when the Agent worker
 * exits, and the workbench disables its composer rather than letting a submit
 * fail with 503.
 */
export function getAgentRuntimeReadiness(
  signal?: AbortSignal,
): Promise<AgentRuntimeReadiness> {
  return apiRequest<AgentRuntimeReadiness>(readinessPath, { signal })
}

export function getAgentObservationSummary(
  signal?: AbortSignal,
): Promise<AgentObservationSummary> {
  return apiRequest<AgentObservationSummary>(observationPath, { signal })
}

export function getAgentRolloutState(
  signal?: AbortSignal,
): Promise<AgentRolloutState> {
  return apiRequest<AgentRolloutState>(rolloutPath, { signal })
}

export function listAgentSessions(
  options: ListAgentSessionsOptions = {},
): Promise<AgentSessionPage> {
  return apiRequest<AgentSessionPage>(buildSessionsPath(options), {
    signal: options.signal,
  })
}

function changeAgentSessionLifecycle(
  sessionId: string,
  action: 'pin' | 'unpin' | 'archive' | 'unarchive',
  signal?: AbortSignal,
): Promise<AgentSession> {
  return apiRequest<AgentSession>(buildSessionLifecyclePath(sessionId, action), {
    method: 'POST',
    signal,
  })
}

export function pinAgentSession(
  sessionId: string,
  signal?: AbortSignal,
): Promise<AgentSession> {
  return changeAgentSessionLifecycle(sessionId, 'pin', signal)
}

export function unpinAgentSession(
  sessionId: string,
  signal?: AbortSignal,
): Promise<AgentSession> {
  return changeAgentSessionLifecycle(sessionId, 'unpin', signal)
}

export function archiveAgentSession(
  sessionId: string,
  signal?: AbortSignal,
): Promise<AgentSession> {
  return changeAgentSessionLifecycle(sessionId, 'archive', signal)
}

export function unarchiveAgentSession(
  sessionId: string,
  signal?: AbortSignal,
): Promise<AgentSession> {
  return changeAgentSessionLifecycle(sessionId, 'unarchive', signal)
}

export function listAgentSessionRuns(
  sessionId: string,
  options: ListAgentSessionRunsOptions = {},
): Promise<AgentRunPage> {
  return apiRequest<AgentRunPage>(buildSessionRunsPath(sessionId, options), {
    signal: options.signal,
  })
}

export function listAgentSessionMessages(
  sessionId: string,
  options: ListAgentMessagesOptions = {},
): Promise<AgentMessagePage> {
  return apiRequest<AgentMessagePage>(
    buildSessionMessagesPath(sessionId, options),
    { signal: options.signal },
  )
}

export function listAgentRunEvents(
  runId: string,
  options: ListAgentRunEventsOptions = {},
): Promise<AgentRunEventPage> {
  return apiRequest<AgentRunEventPage>(buildRunEventsPath(runId, options), {
    signal: options.signal,
  })
}

/**
 * Workspace-level recovery. Used for the first load and after the stream asks
 * for a resync; the live channel is the WebSocket, never a poll of this.
 */
export function listAgentWorkspaceEvents(
  options: ListAgentWorkspaceEventsOptions = {},
): Promise<AgentWorkspaceEventPage> {
  return apiRequest<AgentWorkspaceEventPage>(buildWorkspaceEventsPath(options), {
    signal: options.signal,
  })
}

/**
 * Answers a suspension point. The server rejects the payload unless the
 * pending input and checkpoint still match the run, so the caller must send
 * the versions it rendered the questions from.
 */
export function submitAgentAnswers(
  runId: string,
  input: SubmitAgentAnswersInput,
  idempotencyKey: string,
  signal?: AbortSignal,
): Promise<AgentRun> {
  return apiRequest<AgentRun>(
    `${runsPath}/${encodeURIComponent(runId)}/messages`,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': idempotencyKey },
      body: JSON.stringify(input),
      signal,
    },
  )
}

function controlRun(
  runId: string,
  action: 'pause' | 'resume' | 'cancel',
  idempotencyKey: string,
  reason?: string,
  signal?: AbortSignal,
): Promise<AgentRun> {
  const trimmed = reason?.trim()
  return apiRequest<AgentRun>(buildRunControlPath(runId, action), {
    method: 'POST',
    headers: { 'Idempotency-Key': idempotencyKey },
    body: JSON.stringify(trimmed ? { reason: trimmed } : {}),
    signal,
  })
}

export function pauseAgentRun(
  runId: string,
  idempotencyKey: string,
  reason?: string,
  signal?: AbortSignal,
): Promise<AgentRun> {
  return controlRun(runId, 'pause', idempotencyKey, reason, signal)
}

export function resumeAgentRun(
  runId: string,
  idempotencyKey: string,
  reason?: string,
  signal?: AbortSignal,
): Promise<AgentRun> {
  return controlRun(runId, 'resume', idempotencyKey, reason, signal)
}

export function cancelAgentRun(
  runId: string,
  idempotencyKey: string,
  reason?: string,
  signal?: AbortSignal,
): Promise<AgentRun> {
  return controlRun(runId, 'cancel', idempotencyKey, reason, signal)
}

export type {
  AgentAction,
  AgentConfigurationCapabilities,
  AgentBudget,
  AgentBudgetUsage,
  AgentLatency,
  AgentMessage,
  AgentMessagePage,
  AgentObservationSummary,
  AgentRun,
  AgentRunArtifact,
  AgentRunArtifactKind,
  AgentRunArtifactLink,
  AgentRunArtifactList,
  AgentRunArtifactRelation,
  AgentRunEvent,
  AgentRunEventPage,
  AgentRunPage,
  AgentRolloutStage,
  AgentRolloutState,
  AgentRunStatus,
  AgentRunSummary,
  AgentSession,
  AgentSessionConfiguration,
  AgentSessionConfigurationInput,
  AgentSessionPage,
  AgentSessionSummary,
  AgentWorkspaceEvent,
  AgentWorkspaceEventPage,
  CreateAgentRunInput,
  CreateAgentSessionInput,
  ListAgentMessagesOptions,
  ListAgentRunArtifactsOptions,
  ListAgentRunEventsOptions,
  ListAgentSessionRunsOptions,
  ListAgentSessionsOptions,
  ListAgentWorkspaceEventsOptions,
  SubmitAgentAnswersInput,
  SubmitAgentActionDecisionInput,
  SupervisionMode,
} from './types.ts'
