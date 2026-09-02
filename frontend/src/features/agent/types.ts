/** Mirrors SupervisionMode in backend/src/artifex/agent/contracts.py. */
export type SupervisionMode = 'ask_me' | 'review_for_me' | 'full_access'

/** Mirrors ReasoningEffort in backend/src/artifex/core/reasoning.py. */
export type AgentReasoningEffort =
  | 'off'
  | 'minimal'
  | 'low'
  | 'medium'
  | 'high'
  | 'xhigh'
  | 'max'

/** Writable Session policy. The backend currently exposes one safe mode. */
export type AgentPermissionMode = 'ask_me'
export type AgentApprovalPolicy = 'always_ask'

export type AgentSessionConfigurationInput = {
  model: string
  reasoning_effort: AgentReasoningEffort | null
  permission_mode: AgentPermissionMode
  approval_policy: AgentApprovalPolicy
}

export type AgentModelOption = {
  id: string
  label: string
  supported_reasoning_efforts: AgentReasoningEffort[]
}

export type AgentConfigurationCapabilities = {
  default_configuration: AgentSessionConfigurationInput
  available_models: AgentModelOption[]
  permission_modes: AgentPermissionMode[]
  approval_policies: AgentApprovalPolicy[]
}

/** Server-validated, durable settings for one Agent Session. */
export type AgentSessionConfiguration = AgentConfigurationCapabilities & {
  session_id: string
  revision: number
  configuration: AgentSessionConfigurationInput
  updated_at: string
}

/** Mirrors AgentRunStatus in backend/src/artifex/models/agent.py. */
export type AgentRunStatus =
  | 'queued'
  | 'running'
  | 'waiting_input'
  | 'waiting_decision'
  | 'paused'
  | 'completed'
  | 'failed'
  | 'manual_repair'
  | 'cancelling'
  | 'cancelled'

/** Mirrors AgentRunEventType in backend/src/artifex/models/agent.py. */
export type AgentRunEventType =
  | 'run.created'
  | 'run.started'
  | 'run.progress'
  | 'run.message_delta'
  | 'run.tool_called'
  | 'run.tool_result'
  | 'run.retry_scheduled'
  | 'run.input_requested'
  | 'run.input_received'
  | 'run.action_requested'
  | 'run.action_decided'
  | 'run.tool_succeeded'
  | 'run.tool_failed'
  | 'run.pause_requested'
  | 'run.pause_cancelled'
  | 'run.paused'
  | 'run.resumed'
  | 'run.cancel_requested'
  | 'run.cancelled'
  | 'run.completed'
  | 'run.failed'
  | 'run.manual_repair'
  | 'run.manual_repair_summary'

/** System-owned safety limits returned with each Run. */
export type AgentBudget = {
  max_turns: number
  max_llm_requests: number
  max_tool_calls: number
  max_repeated_action: number
}

export type AgentBudgetUsage = {
  turns: number
  llm_requests: number
  input_tokens: number
  output_tokens: number
  tool_calls: number
}

export type AgentNotificationPreferences = {
  desktop: boolean
  web_push: boolean
  email: boolean
  sound: boolean
  tab_badge: boolean
  waiting_input: boolean
  waiting_approval: boolean
  completed: boolean
  failed: boolean
}

export type AgentContextPreferences = {
  history_enabled: boolean
  history_retention_days: number
}

export type AgentWorkbenchPreferences = {
  revision: number
  notifications: AgentNotificationPreferences
  context: AgentContextPreferences
  updated_at: string | null
}

export type UpdateAgentWorkbenchPreferencesInput = Omit<
  AgentWorkbenchPreferences,
  'revision' | 'updated_at'
> & { expected_revision: number }

export type AgentNotificationKind =
  | 'waiting_input'
  | 'waiting_approval'
  | 'completed'
  | 'failed'

export type AgentNotification = {
  notification_id: string
  run_id: string
  session_id: string
  kind: AgentNotificationKind
  source_event_sequence: number
  title: string
  body: string
  read_at: string | null
  created_at: string
}

export type AgentNotificationPage = {
  items: AgentNotification[]
  unread_count: number
}

export type AgentNotificationDeliveryCapabilities = {
  web_push_enabled: boolean
  web_push_public_key: string | null
  email_enabled: boolean
}

export type AgentPushSubscriptionInput = {
  endpoint: string
  keys: { p256dh: string; auth: string }
}

export type AgentPushSubscriptionState = {
  subscription_id: string | null
  active: boolean
}

export type AgentSession = {
  session_id: string
  workspace_id: string
  created_by_actor_id: string
  title: string | null
  created_at: string
  updated_at: string
  /** Optional while an older API process may still serve a rolling deployment. */
  pinned_at?: string | null
  archived_at?: string | null
}

export type AgentRun = {
  run_id: string
  session_id: string
  supervision_session_id: string
  workspace_id: string
  created_by_actor_id: string
  workflow_name: string
  workflow_version: string
  purpose: string
  requested_mode: SupervisionMode
  effective_mode: SupervisionMode
  requested_reasoning_effort: AgentReasoningEffort | null
  effective_reasoning_effort: AgentReasoningEffort | null
  /** Optional during rolling deployment so an older API remains readable. */
  requested_model?: string | null
  effective_model?: string | null
  approval_policy?: AgentApprovalPolicy
  status: AgentRunStatus
  revision: number
  command_sequence: number
  last_event_sequence: number
  /**
   * The run snapshot is authoritative for the suspension point. An answer is
   * only accepted while these still match what the server holds, so the
   * composer reads them from here rather than from the question message.
   */
  pending_input_id: string | null
  pending_input_version: number | null
  pending_action_id: string | null
  pending_action_version: number | null
  checkpoint_version: number | null
  budget_limits: AgentBudget
  budget_usage: AgentBudgetUsage
  terminal_reason: string | null
  error_code: string | null
  created_at: string
  updated_at: string
}

/** Mirrors AgentActionStatus in backend/src/artifex/models/agent_action.py. */
export type AgentActionStatus =
  | 'waiting_decision'
  | 'approved'
  | 'denied'
  | 'executing'
  | 'succeeded'
  | 'failed'
  | 'invalidated'
  | 'manual_repair'

export type AgentDecisionSource = 'human' | 'ai' | 'policy'
export type AgentDecisionOutcome = 'approve' | 'deny' | 'escalate' | 'abstain'

/** Safe, server-projected Action data. Raw tool arguments are never returned. */
export type AgentAction = {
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
  summary: Record<string, unknown>
  current_decision_id: string | null
  current_decision_source: AgentDecisionSource | null
  current_decision_outcome: AgentDecisionOutcome | null
  created_at: string
  updated_at: string
}

export type AgentMessageRole = 'user' | 'assistant' | 'system'

export type AgentMessageType =
  | 'user_message'
  | 'assistant_message'
  | 'system_message'
  | 'input_request'
  | 'input_response'

export type AgentInputQuestion = {
  question_id: string
  prompt: string
  /** Empty when the server wants free text rather than a choice. */
  options: string[]
}

export type AgentMessage = {
  message_id: string
  session_id: string
  run_id: string | null
  sequence: number
  role: AgentMessageRole
  message_type: AgentMessageType
  content_schema_version: string
  /** Shape depends on message_type; read it through agentLogic helpers. */
  content: Record<string, unknown>
  pending_input_id: string | null
  created_at: string
}

export type AgentMessagePage = {
  items: AgentMessage[]
  after_sequence: number
  next_after_sequence: number
  has_more: boolean
}

/**
 * Run-level events keep their own `sequence`; `stream_sequence` is the
 * Workspace-wide cursor and the only one the event stream can resume from.
 */
export type AgentRunEvent = {
  event_id: string
  run_id: string
  sequence: number
  stream_sequence: number
  event_type: AgentRunEventType
  payload: Record<string, unknown>
  created_at: string
}

export type AgentRunEventPage = {
  items: AgentRunEvent[]
  after_sequence: number
  next_after_sequence: number
  has_more: boolean
}

/** The run projection carried by a Workspace event; not a full AgentRun. */
export type AgentStreamRun = {
  run_id: string
  session_id: string
  status: AgentRunStatus
  revision: number
  last_event_sequence: number
}

export type AgentWorkspaceEvent = {
  event_id: string
  stream_sequence: number
  session_id: string
  run_id: string
  run_sequence: number
  event_type: AgentRunEventType
  run: AgentStreamRun | null
  message: AgentMessage | null
  payload: Record<string, unknown>
  occurred_at: string
}

export type AgentWorkspaceEventPage = {
  items: AgentWorkspaceEvent[]
  after_sequence: number
  next_after_sequence: number
  has_more: boolean
  head_sequence: number
}

/**
 * Run and Workspace events describe the same thing from two cursors. The
 * timeline normalises both so a restored page and a live frame render alike.
 */
export type AgentTimelineEvent = {
  event_id: string
  run_id: string
  sequence: number
  stream_sequence: number
  event_type: AgentRunEventType
  payload: Record<string, unknown>
  occurred_at: string
}

export const AGENT_STREAM_SCHEMA_VERSION = 'artifex-agent-stream/1.0'

export type AgentStreamReadyFrame = {
  type: 'connection.ready'
  schema_version: string
  connection_id: string
  generation: number
  workspace_id: string
  head_sequence: number
  heartbeat_interval_ms: number
}

export type AgentStreamEventFrame = {
  type: 'agent.event'
  schema_version: string
  event: AgentWorkspaceEvent
}

export type AgentStreamHeartbeatFrame = {
  type: 'connection.heartbeat'
  schema_version: string
  head_sequence: number
  sent_at: string
}

export type AgentStreamResyncFrame = {
  type: 'connection.resync_required'
  schema_version: string
  reason: string
  requested_after_sequence: number
  available_from_sequence: number
  head_sequence: number
}

export type AgentStreamFrame =
  | AgentStreamReadyFrame
  | AgentStreamEventFrame
  | AgentStreamHeartbeatFrame
  | AgentStreamResyncFrame

export type AgentStreamStatus =
  | 'idle'
  | 'connecting'
  | 'open'
  | 'reconnecting'
  /** Replaying missed events over HTTP before the socket may reopen. */
  | 'recovering'
  | 'unauthorized'
  | 'forbidden'
  /** Reconnecting would not help; the page needs a reload or new credentials. */
  | 'stopped'

export type CreateAgentSessionInput = {
  title?: string
  configuration?: AgentSessionConfigurationInput
}

export type CreateAgentRunInput = {
  workflow_name: string
  workflow_version: string
  purpose: string
  /**
   * The server currently constrains this to `ask_me`; the other two modes exist
   * in the contract but are not accepted by the create endpoint yet.
   */
  mode?: 'ask_me'
  model?: string | null
  reasoning_effort?: AgentReasoningEffort | null
  approval_policy?: AgentApprovalPolicy
  user_message: string
}

export type SubmitAgentAnswersInput = {
  pending_input_id: string
  pending_input_version: number
  expected_checkpoint_version: number
  answers: Record<string, string>
}

export type SubmitAgentActionDecisionInput = {
  outcome: 'approve' | 'deny'
  expected_action_digest: string
  expected_action_version: number
  reason?: string
}

export type AgentPendingActionRef = {
  action_id: string
  action_version: number
}

/** The suspension point the composer answers, joined from run and message. */
export type AgentPendingInput = {
  pending_input_id: string
  pending_input_version: number
  checkpoint_version: number
  questions: AgentInputQuestion[]
}

/**
 * Task-track projection of a Run. Deliberately smaller than `AgentRun`: the
 * list endpoint cannot answer the suspension point, so those fields are absent
 * rather than null. Read the full run with `getAgentRun` before acting on it.
 */
export type AgentRunSummary = {
  run_id: string
  session_id: string
  workflow_name: string
  workflow_version: string
  purpose: string
  status: AgentRunStatus
  last_event_sequence: number
  budget_usage: AgentBudgetUsage
  terminal_reason: string | null
  error_code: string | null
  started_at: string | null
  finished_at: string | null
  created_at: string
  updated_at: string
}

export type AgentSessionSummary = {
  session_id: string
  workspace_id: string
  created_by_actor_id: string
  title: string | null
  run_count: number
  /** Non-terminal runs; drives the design's 运行中 grouping. */
  active_run_count: number
  latest_run: AgentRunSummary | null
  created_at: string
  updated_at: string
  /** Optional while an older API process may still serve a rolling deployment. */
  pinned_at?: string | null
  archived_at?: string | null
}

export type AgentSessionPage = {
  items: AgentSessionSummary[]
  /** Opaque. Echo it back verbatim; never parse or construct one. */
  next_cursor: string | null
  has_more: boolean
}

/**
 * Offset-paginated Run history for one Session. The backend retains the
 * `after_sequence` field name for compatibility, but its value is a zero-based
 * row offset rather than a durable Run or event sequence.
 */
export type AgentRunPage = {
  items: AgentRunSummary[]
  after_sequence: number
  next_after_sequence: number
  has_more: boolean
}

/** Components the server proves live before it will accept a durable Run. */
export type AgentRuntimeComponent =
  | 'agent_worker'
  | 'postgres_checkpointer'
  | 'run_lease'

/**
 * Server-owned readiness proof. `accepts_runs` is only true after every live
 * probe passed, and flips back to false if the worker exits mid-process, so a
 * client can disable the composer instead of letting the user earn a 503.
 */
export type AgentRuntimeReadiness = {
  accepts_runs: boolean
  missing_components: AgentRuntimeComponent[]
  checked_at: string
  backend_version: string
  node: string
  components: AgentRuntimeComponentStatus[]
}

export type AgentRuntimeComponentStatus = {
  component: AgentRuntimeComponent
  ready: boolean
  checked_at: string
  version: string | null
  reason_code: string | null
  detail: string | null
}

export type AgentLatency = {
  p50: number | null
  p95: number | null
  p99: number | null
}

/** Aggregated operational metrics for the local Agent runtime. */
export type AgentObservationSummary = {
  total_records: number
  total_requests: number
  total_input_tokens: number
  total_output_tokens: number
  total_cache_read_tokens: number
  total_cache_write_tokens: number
  latency_ms: AgentLatency
  cache_hit_rate: number | null
  empty_result_rate: number | null
  success_rate: number | null
  expert_intervention_rate: number | null
  accepted_count: number
  total_cost_rmb: number
  cost_per_accepted_rmb: number | null
}

export type AgentRolloutStage = 'shadow' | SupervisionMode

/** Workspace-specific release stage read from the offline rollout plane. */
export type AgentRolloutState = {
  workspace_id: string
  stage: AgentRolloutStage
  updated_at: string
  updated_by: string | null
  reason: string | null
}

/** Entities an approved tool produced, projected from its durable receipt. */
export type AgentRunArtifactKind =
  | 'emerging_role_analysis'
  | 'job_graph'
  | 'match_report'
  | 'job_posting_import'
  | 'data_source'

export type AgentRunArtifactRelation = 'job' | 'job_version' | 'resume'

export type AgentRunArtifactLink = {
  relation: AgentRunArtifactRelation
  target_id: string
}

export type AgentRunArtifact = {
  artifact_kind: AgentRunArtifactKind
  artifact_id: string
  invocation_id: string
  action_id: string
  tool_name: string
  tool_version: string
  /** Whitelisted scalars only; raw tool output is never sent. */
  attributes: Record<string, unknown>
  links: AgentRunArtifactLink[]
  produced_at: string
}

export type AgentRunArtifactList = {
  items: AgentRunArtifact[]
}

export type ListAgentSessionsOptions = {
  cursor?: string | null
  limit?: number
  archived?: boolean
  signal?: AbortSignal
}

export type ListAgentSessionRunsOptions = {
  /** Zero-based row offset despite the backend query parameter name. */
  afterSequence?: number
  limit?: number
  signal?: AbortSignal
}

export type ListAgentRunArtifactsOptions = {
  limit?: number
  signal?: AbortSignal
}

export type ListAgentRunEventsOptions = {
  afterSequence?: number
  limit?: number
  signal?: AbortSignal
}

export type ListAgentMessagesOptions = {
  afterSequence?: number
  limit?: number
  signal?: AbortSignal
}

export type ListAgentWorkspaceEventsOptions = {
  afterSequence?: number
  limit?: number
  signal?: AbortSignal
}
