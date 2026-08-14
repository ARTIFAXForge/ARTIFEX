import type { AgentRun, AgentRunEvent, AgentRunStatus } from './types.ts'

const statusLabels: Record<AgentRunStatus, string> = {
  queued: '排队中',
  running: '执行中',
  waiting_input: '等待补充信息',
  waiting_decision: '等待人工决策',
  paused: '已暂停',
  completed: '已完成',
  failed: '已失败',
  manual_repair: '需人工修复',
  cancelling: '取消中',
  cancelled: '已取消',
}

const terminalStatuses = new Set<AgentRunStatus>([
  'completed',
  'failed',
  'cancelled',
  'manual_repair',
])

/** Statuses where the server is still expected to advance the run on its own. */
const activeStatuses = new Set<AgentRunStatus>([
  'queued',
  'running',
  'cancelling',
])

export function getAgentRunStatusLabel(status: string): string {
  return (
    statusLabels[status as AgentRunStatus] ??
    `未知状态（${status || '空值'}）`
  )
}

export function getAgentRunStatusClassName(status: string): string {
  if (terminalStatuses.has(status as AgentRunStatus)) {
    return status === 'completed' ? 'done' : 'stopped'
  }
  if (activeStatuses.has(status as AgentRunStatus)) return 'active'
  if (status in statusLabels) return 'waiting'
  return 'unknown'
}

export function isAgentRunTerminal(status: string): boolean {
  return terminalStatuses.has(status as AgentRunStatus)
}

export function canPauseAgentRun(run: AgentRun | null): boolean {
  if (!run) return false
  return run.status === 'queued' || run.status === 'running'
}

export function canResumeAgentRun(run: AgentRun | null): boolean {
  if (!run) return false
  return run.status === 'paused'
}

export function canCancelAgentRun(run: AgentRun | null): boolean {
  if (!run) return false
  return !isAgentRunTerminal(run.status) && run.status !== 'cancelling'
}

/**
 * Polling only continues while the server is expected to move the run forward.
 * A paused run or one waiting on a human sits still until the user acts, so
 * polling it would be pure noise.
 */
export function shouldPollAgentRun(run: AgentRun | null): boolean {
  if (!run) return false
  return activeStatuses.has(run.status)
}

/** Backs off after consecutive failures instead of hammering a broken service. */
export function getAgentPollDelayMs(failureCount: number): number {
  if (failureCount <= 0) return 2_000
  return Math.min(2_000 * 2 ** failureCount, 30_000)
}

export function canContinueAgentPolling(failureCount: number): boolean {
  return failureCount < 5
}

/**
 * Events arrive as cursor pages and may repeat after a retry. Merging by
 * sequence keeps the timeline append-only and gap-free.
 */
export function mergeAgentRunEvents(
  current: AgentRunEvent[],
  incoming: AgentRunEvent[],
): AgentRunEvent[] {
  if (incoming.length === 0) return current

  const bySequence = new Map<number, AgentRunEvent>()
  for (const event of current) bySequence.set(event.sequence, event)
  for (const event of incoming) bySequence.set(event.sequence, event)

  return [...bySequence.values()].sort((left, right) => (
    left.sequence - right.sequence
  ))
}

export function getNextEventCursor(events: AgentRunEvent[]): number {
  return events.reduce((highest, event) => (
    event.sequence > highest ? event.sequence : highest
  ), 0)
}

const eventLabels: Record<string, string> = {
  'run.created': '运行已创建',
  'run.pause_requested': '已请求暂停',
  'run.paused': '运行已暂停',
  'run.pause_cancelled': '暂停请求已撤销',
  'run.resumed': '运行已恢复',
  'run.cancel_requested': '已请求取消',
  'run.cancelled': '运行已取消',
}

/**
 * Unknown event types are shown with their raw identifier rather than hidden:
 * the server may add types before the interface knows about them, and dropping
 * them would make the timeline silently incomplete.
 */
export function getAgentEventLabel(eventType: string): string {
  return eventLabels[eventType] ?? eventType
}

export function getAgentEventReason(event: AgentRunEvent): string | null {
  const reason = event.payload?.reason
  return typeof reason === 'string' && reason.trim() ? reason.trim() : null
}

export function formatBudgetUsage(run: AgentRun): string {
  const { budget_usage: usage, budget_limits: limits } = run
  return [
    `轮次 ${usage.turns}/${limits.max_turns}`,
    `模型调用 ${usage.llm_requests}/${limits.max_llm_requests}`,
    `工具调用 ${usage.tool_calls}/${limits.max_tool_calls}`,
  ].join(' · ')
}

export type AgentSubmission = {
  purpose: string
  userMessage: string
}

export type ValidationResult<T> =
  | { ok: true; value: T }
  | { ok: false; errors: Record<string, string> }

/**
 * Mirrors CreateAgentRunRequest: purpose and user_message are NonEmptyText
 * capped at 20000 characters. The composer sends the same text as both unless
 * the caller supplies a separate purpose.
 */
export function validateAgentSubmission(
  userMessage: string,
  purpose?: string,
): ValidationResult<AgentSubmission> {
  const trimmedMessage = userMessage.trim()
  const trimmedPurpose = (purpose ?? userMessage).trim()

  if (!trimmedMessage) {
    return { ok: false, errors: { userMessage: '请先描述你要交给 Agent 的任务' } }
  }
  if (trimmedMessage.length > 20_000) {
    return { ok: false, errors: { userMessage: '任务描述不能超过 20000 个字符' } }
  }
  if (trimmedPurpose.length > 20_000) {
    return { ok: false, errors: { purpose: '任务目标不能超过 20000 个字符' } }
  }

  return {
    ok: true,
    value: { purpose: trimmedPurpose, userMessage: trimmedMessage },
  }
}

/**
 * A stable key per submission attempt, so retrying the same submit returns the
 * original run instead of creating a duplicate.
 */
export function createIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) {
    return `artifex-run-${crypto.randomUUID()}`
  }
  return `artifex-run-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
}
