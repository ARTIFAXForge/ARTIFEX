/** Mirrors SupervisionMode in backend/src/artifex/agent/contracts.py. */
export type SupervisionMode = 'ask_me' | 'review_for_me' | 'full_access'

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

/** Mirrors AgentBudget; the server applies these defaults when omitted. */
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

export type AgentSession = {
  session_id: string
  workspace_id: string
  created_by_actor_id: string
  title: string | null
  created_at: string
  updated_at: string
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
  status: AgentRunStatus
  revision: number
  command_sequence: number
  last_event_sequence: number
  budget_limits: AgentBudget
  budget_usage: AgentBudgetUsage
  terminal_reason: string | null
  error_code: string | null
  created_at: string
  updated_at: string
}

export type AgentRunEvent = {
  event_id: string
  run_id: string
  sequence: number
  event_type: string
  payload: Record<string, unknown>
  created_at: string
}

export type AgentRunEventPage = {
  items: AgentRunEvent[]
  after_sequence: number
  next_after_sequence: number
  has_more: boolean
}

export type CreateAgentSessionInput = {
  title?: string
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
  user_message: string
  budget?: Partial<AgentBudget>
}

export type ListAgentRunEventsOptions = {
  afterSequence?: number
  limit?: number
  signal?: AbortSignal
}
