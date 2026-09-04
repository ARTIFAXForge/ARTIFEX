import type {
  AgentAction,
  AgentActionStatus,
  AgentInputQuestion,
  AgentMessage,
  AgentPendingInput,
  AgentPendingActionRef,
  AgentRun,
  AgentRunEvent,
  AgentRunStatus,
  AgentStreamRun,
  AgentStreamStatus,
  AgentTimelineEvent,
  AgentWorkspaceEvent,
} from './types.ts'
import { readLanguagePreference, type LanguagePreference } from '../settings/settingsPreferences.ts'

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
const statusLabelsEn: Record<AgentRunStatus, string> = {
  queued: 'Queued', running: 'Running', waiting_input: 'Waiting for input',
  waiting_decision: 'Waiting for approval', paused: 'Paused', completed: 'Completed',
  failed: 'Failed', manual_repair: 'Manual repair required', cancelling: 'Cancelling', cancelled: 'Cancelled',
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

export function getAgentRunStatusLabel(status: string, locale: LanguagePreference = 'zh-CN'): string {
  return (
    (locale === 'en-US' ? statusLabelsEn : statusLabels)[status as AgentRunStatus] ??
    (locale === 'en-US' ? 'Unknown status' : '未知状态')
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

const streamStatusLabels: Record<AgentStreamStatus, string> = {
  idle: '未连接',
  connecting: '连接中',
  open: '实时连接正常',
  reconnecting: '连接已断开，正在重连',
  recovering: '正在补齐断线期间的事件',
  unauthorized: '登录状态已失效，请重新登录',
  forbidden: '当前角色无权订阅该工作区的事件',
  stopped: '实时连接已停止，请刷新页面',
}
const streamStatusLabelsEn: Record<AgentStreamStatus, string> = {
  idle: 'Disconnected', connecting: 'Connecting', open: 'Live connection active',
  reconnecting: 'Connection lost; reconnecting', recovering: 'Recovering missed events',
  unauthorized: 'Session expired; sign in again', forbidden: 'Your role cannot subscribe to workspace events',
  stopped: 'Live connection stopped; refresh the page',
}

export function getAgentStreamStatusLabel(status: AgentStreamStatus, locale: LanguagePreference = 'zh-CN'): string {
  return (locale === 'en-US' ? streamStatusLabelsEn : streamStatusLabels)[status]
    ?? (locale === 'en-US' ? 'Unknown live connection status' : '实时连接状态未知')
}

/** The user only needs telling when the page is no longer live. */
export function isAgentStreamDegraded(status: AgentStreamStatus): boolean {
  return (
    status === 'reconnecting' ||
    status === 'unauthorized' ||
    status === 'forbidden' ||
    status === 'stopped'
  )
}

/**
 * Run pages and stream frames describe the same events from two cursors, so
 * both are normalised before they reach the timeline.
 */
export function toTimelineEvent(event: AgentRunEvent): AgentTimelineEvent {
  return {
    event_id: event.event_id,
    run_id: event.run_id,
    sequence: event.sequence,
    stream_sequence: event.stream_sequence,
    event_type: event.event_type,
    payload: event.payload,
    occurred_at: event.created_at,
  }
}

export function toTimelineEventFromWorkspace(
  event: AgentWorkspaceEvent,
): AgentTimelineEvent {
  return {
    event_id: event.event_id,
    run_id: event.run_id,
    sequence: event.run_sequence,
    stream_sequence: event.stream_sequence,
    event_type: event.event_type,
    payload: event.payload,
    occurred_at: event.occurred_at,
  }
}

/**
 * The same event can arrive twice — once from an HTTP recovery page and once
 * from the socket — so `event_id` is the identity and the run sequence only
 * decides the order.
 */
export function mergeAgentTimelineEvents(
  current: AgentTimelineEvent[],
  incoming: AgentTimelineEvent[],
): AgentTimelineEvent[] {
  if (incoming.length === 0) return current

  const byId = new Map<string, AgentTimelineEvent>()
  for (const event of current) byId.set(event.event_id, event)
  for (const event of incoming) byId.set(event.event_id, event)

  return [...byId.values()].sort((left, right) => (
    left.sequence - right.sequence
  ))
}

export function getNextRunEventCursor(events: AgentTimelineEvent[]): number {
  return events.reduce((highest, event) => (
    event.sequence > highest ? event.sequence : highest
  ), 0)
}

/** The Workspace cursor. Never derive it from a run-level sequence. */
export function getNextStreamCursor(
  events: Pick<AgentTimelineEvent, 'stream_sequence'>[],
  current = 0,
): number {
  return events.reduce((highest, event) => (
    event.stream_sequence > highest ? event.stream_sequence : highest
  ), current)
}

export function mergeAgentMessages(
  current: AgentMessage[],
  incoming: AgentMessage[],
): AgentMessage[] {
  if (incoming.length === 0) return current

  const byId = new Map<string, AgentMessage>()
  for (const message of current) byId.set(message.message_id, message)
  for (const message of incoming) byId.set(message.message_id, message)

  return [...byId.values()].sort((left, right) => (
    left.sequence - right.sequence
  ))
}

export function getNextMessageCursor(messages: AgentMessage[]): number {
  return messages.reduce((highest, message) => (
    message.sequence > highest ? message.sequence : highest
  ), 0)
}

/** Selects suspension-point messages for the latest Run from Session history. */
export function selectRunMessages(
  messages: AgentMessage[],
  runId: string | null,
): AgentMessage[] {
  if (!runId) return []
  return messages.filter((message) => message.run_id === runId)
}

/**
 * A stream event carries a projection of the run, not the whole snapshot. It
 * is applied only to the run it belongs to, and an out-of-order frame is
 * dropped so a late event cannot roll the status backwards.
 */
export function mergeStreamRun(
  current: AgentRun | null,
  projection: AgentStreamRun,
): AgentRun | null {
  if (!current || current.run_id !== projection.run_id) return current
  if (projection.revision < current.revision) return current

  return {
    ...current,
    status: projection.status,
    revision: projection.revision,
    last_event_sequence: projection.last_event_sequence,
  }
}

/**
 * Applies the fields that are intentionally omitted from AgentStreamRun but
 * are present in the event payload. This keeps the suspension identity current
 * without pretending the stream projection is a complete AgentRun snapshot.
 */
export function mergeWorkspaceEventRun(
  current: AgentRun | null,
  event: AgentWorkspaceEvent,
): AgentRun | null {
  const merged = event.run ? mergeStreamRun(current, event.run) : current
  if (!merged || merged.run_id !== event.run_id) return merged

  if (event.event_type === 'run.action_requested') {
    const actionId = readString(event.payload, 'action_id')
    const actionVersion = readInteger(event.payload, 'action_version')
    return actionId && actionVersion !== null
      ? {
          ...merged,
          pending_action_id: actionId,
          pending_action_version: actionVersion,
        }
      : merged
  }
  if (event.event_type === 'run.action_decided') {
    return {
      ...merged,
      pending_action_id: null,
      pending_action_version: null,
    }
  }
  if (event.event_type === 'run.input_received') {
    return {
      ...merged,
      pending_input_id: null,
      pending_input_version: null,
    }
  }
  return merged
}

function readString(source: Record<string, unknown>, key: string): string | null {
  const value = source[key]
  return typeof value === 'string' && value.trim() ? value : null
}

function readInteger(
  source: Record<string, unknown>,
  key: string,
): number | null {
  const value = source[key]
  return typeof value === 'number' && Number.isInteger(value) ? value : null
}

/** User, assistant and system messages all carry their text under `text`. */
export function getAgentMessageText(message: AgentMessage): string | null {
  return readString(message.content, 'text')
}

/**
 * Questions come from the server and are rendered as-is. A malformed entry is
 * dropped rather than rendered blank, because an unlabelled field cannot be
 * answered meaningfully.
 */
export function getAgentInputQuestions(
  message: AgentMessage,
): AgentInputQuestion[] {
  const questions = message.content.questions
  if (!Array.isArray(questions)) return []

  return questions.flatMap((entry) => {
    if (typeof entry !== 'object' || entry === null) return []
    const record = entry as Record<string, unknown>
    const questionId = readString(record, 'question_id')
    const prompt = readString(record, 'prompt')
    if (!questionId || !prompt) return []
    const options = Array.isArray(record.options)
      ? record.options.filter((option): option is string => (
        typeof option === 'string'
      ))
      : []
    return [{ question_id: questionId, prompt, options }]
  })
}

export function getAgentAnswers(message: AgentMessage): Record<string, string> {
  const answers = message.content.answers
  if (typeof answers !== 'object' || answers === null) return {}

  return Object.fromEntries(
    Object.entries(answers as Record<string, unknown>).filter(
      (entry): entry is [string, string] => typeof entry[1] === 'string',
    ),
  )
}

/**
 * Joins the run with the question message it is suspended on. The run says
 * *whether* an answer is wanted; the message carries the suspension point and
 * the versions the server checks — a stream event updates the message but
 * projects only status onto the run, so the run's own pending fields are used
 * as a constraint when present and as a fallback otherwise.
 */
export function derivePendingInput(
  run: AgentRun | null,
  messages: AgentMessage[],
): AgentPendingInput | null {
  if (!run || run.status !== 'waiting_input') return null

  const request = [...messages]
    .reverse()
    .find((message) => (
      message.message_type === 'input_request' &&
      message.pending_input_id !== null &&
      (
        run.pending_input_id === null ||
        message.pending_input_id === run.pending_input_id
      )
    ))
  if (!request?.pending_input_id) return null

  const questions = getAgentInputQuestions(request)
  if (questions.length === 0) return null

  const pendingVersion =
    readInteger(request.content, 'pending_input_version') ?? run.pending_input_version
  const checkpointVersion =
    readInteger(request.content, 'checkpoint_version') ?? run.checkpoint_version
  if (pendingVersion === null || checkpointVersion === null) return null

  return {
    pending_input_id: request.pending_input_id,
    pending_input_version: pendingVersion,
    checkpoint_version: checkpointVersion,
    questions,
  }
}

/**
 * Resolves the immutable Action identity from the authoritative Run snapshot,
 * with a live event as a short bridge until the next snapshot is fetched.
 */
export function derivePendingActionRef(
  run: AgentRun | null,
  events: AgentTimelineEvent[],
): AgentPendingActionRef | null {
  if (!run || run.status !== 'waiting_decision') return null
  if (run.pending_action_id && run.pending_action_version !== null) {
    return {
      action_id: run.pending_action_id,
      action_version: run.pending_action_version,
    }
  }

  for (let index = events.length - 1; index >= 0; index -= 1) {
    const event = events[index]
    if (event.event_type === 'run.action_decided') return null
    if (event.event_type !== 'run.action_requested') continue
    const actionId = readString(event.payload, 'action_id')
    const actionVersion = readInteger(event.payload, 'action_version')
    if (actionId && actionVersion !== null) {
      return { action_id: actionId, action_version: actionVersion }
    }
  }
  return null
}

export type ValidationResult<T> =
  | { ok: true; value: T }
  | { ok: false; errors: Record<string, string> }

/**
 * Mirrors SubmitAgentMessageRequest: every question needs a non-empty answer
 * and the server rejects an answer set that does not cover the question list.
 */
export function validateAgentAnswers(
  questions: AgentInputQuestion[],
  answers: Record<string, string>,
): ValidationResult<Record<string, string>> {
  const english = readLanguagePreference() === 'en-US'
  const errors: Record<string, string> = {}
  const value: Record<string, string> = {}

  for (const question of questions) {
    const answer = (answers[question.question_id] ?? '').trim()
    if (!answer) {
      errors[question.question_id] = english ? 'Answer this question first' : '请先回答该问题'
      continue
    }
    if (answer.length > 20_000) {
      errors[question.question_id] = english ? 'Answers cannot exceed 20,000 characters' : '回答不能超过 20000 个字符'
      continue
    }
    value[question.question_id] = answer
  }

  if (Object.keys(errors).length > 0) return { ok: false, errors }
  return { ok: true, value }
}

const eventLabels: Record<string, string> = {
  'run.created': '运行已创建',
  'run.started': '运行已开始',
  'run.progress': '运行进度更新',
  'run.message_delta': '回复内容生成中',
  'run.tool_called': '开始调用工具',
  'run.tool_result': '收到工具结果',
  'run.retry_scheduled': '已安排重试',
  'run.input_requested': '请求补充信息',
  'run.input_received': '已收到补充信息',
  'run.action_requested': '等待执行审批',
  'run.action_decided': '执行审批已决定',
  'run.tool_succeeded': '工具执行成功',
  'run.tool_failed': '工具执行失败',
  'run.pause_requested': '已请求暂停',
  'run.paused': '运行已暂停',
  'run.pause_cancelled': '暂停请求已撤销',
  'run.resumed': '运行已恢复',
  'run.cancel_requested': '已请求取消',
  'run.cancelled': '运行已取消',
  'run.completed': '运行已完成',
  'run.failed': '运行已失败',
  'run.manual_repair': '需人工修复',
  'run.manual_repair_summary': '已生成修复说明',
}
const eventLabelsEn: Record<string, string> = {
  'run.created': 'Run created', 'run.started': 'Run started', 'run.progress': 'Progress updated',
  'run.message_delta': 'Response streaming', 'run.tool_called': 'Tool call started', 'run.tool_result': 'Tool result received',
  'run.retry_scheduled': 'Retry scheduled', 'run.input_requested': 'Additional input requested',
  'run.input_received': 'Additional input received', 'run.action_requested': 'Execution approval required',
  'run.action_decided': 'Execution approval decided', 'run.tool_succeeded': 'Tool succeeded',
  'run.tool_failed': 'Tool failed', 'run.pause_requested': 'Pause requested', 'run.paused': 'Run paused',
  'run.pause_cancelled': 'Pause request cancelled', 'run.resumed': 'Run resumed',
  'run.cancel_requested': 'Cancellation requested', 'run.cancelled': 'Run cancelled',
  'run.completed': 'Run completed', 'run.failed': 'Run failed',
  'run.manual_repair': 'Manual repair required', 'run.manual_repair_summary': 'Repair summary generated',
}

/**
 * Unknown event types are shown with their raw identifier rather than hidden:
 * the server may add types before the interface knows about them, and dropping
 * them would make the timeline silently incomplete.
 */
export function getAgentEventLabel(
  eventType: string,
  payload?: Record<string, unknown> | null,
  locale: LanguagePreference = 'zh-CN',
): string {
  if (
    eventType === 'run.progress' ||
    eventType === 'run.tool_called' ||
    eventType === 'run.tool_result'
  ) {
    const summary = payload?.summary
    if (typeof summary === 'string' && summary.trim()) return summary.trim()
  }
  return (locale === 'en-US' ? eventLabelsEn : eventLabels)[eventType] ?? eventType
}

export function getAgentEventReason(event: AgentTimelineEvent): string | null {
  const reason = event.payload?.reason
  return typeof reason === 'string' && reason.trim() ? reason.trim() : null
}

export function formatBudgetUsage(run: AgentRun, locale: LanguagePreference = 'zh-CN'): string {
  const { budget_usage: usage, budget_limits: limits } = run
  return locale === 'en-US'
    ? [`Turns ${usage.turns}/${limits.max_turns}`, `Model calls ${usage.llm_requests}/${limits.max_llm_requests}`, `Tool calls ${usage.tool_calls}/${limits.max_tool_calls}`].join(' · ')
    : [`轮次 ${usage.turns}/${limits.max_turns}`, `模型调用 ${usage.llm_requests}/${limits.max_llm_requests}`, `工具调用 ${usage.tool_calls}/${limits.max_tool_calls}`].join(' · ')
}

const actionStatusLabels: Record<AgentActionStatus, string> = {
  waiting_decision: '待审批',
  approved: '已批准',
  denied: '已拒绝',
  executing: '执行中',
  succeeded: '已完成',
  failed: '执行失败',
  invalidated: '已失效',
  manual_repair: '需人工修复',
}
const actionStatusLabelsEn: Record<AgentActionStatus, string> = {
  waiting_decision: 'Awaiting approval', approved: 'Approved', denied: 'Denied',
  executing: 'Executing', succeeded: 'Completed', failed: 'Failed',
  invalidated: 'Invalidated', manual_repair: 'Manual repair required',
}

const actionToolLabels: Record<string, string> = {
  'data_sources.create': '创建数据源',
  'job_postings.import': '导入岗位 JD',
  'graphs.generate_job': '生成岗位能力图谱',
  'matching.create_match': '创建人岗匹配分析',
  'emerging_jobs.generate': '生成并发布新岗位',
}
const actionToolLabelsEn: Record<string, string> = {
  'data_sources.create': 'Create data source',
  'job_postings.import': 'Import job descriptions',
  'graphs.generate_job': 'Generate job capability graph',
  'matching.create_match': 'Create job-candidate match',
  'emerging_jobs.generate': 'Generate and publish new role',
}

const actionFieldLabels: Record<string, string> = {
  name: '名称',
  source_type: '数据源类型',
  base_url: '地址',
  license: '许可',
  trust_level: '可信等级',
  description: '说明',
  source_id: '数据源 ID',
  source: '来源',
  submitted_count: '提交数量',
  total_character_count: '文本总字符数',
  items: '条目',
  job_id: '岗位 ID',
  job_version_id: '岗位版本 ID',
  job_name: '岗位名称',
  version: '版本',
  review_status: '审核状态',
  skill_count: '技能数量',
  resume_id: '简历 ID',
  match_id: '匹配 ID',
  field: '领域',
  region: '地区',
  time_window: '时间范围',
}
const actionFieldLabelsEn: Record<string, string> = {
  name: 'Name', source_type: 'Source type', base_url: 'URL', license: 'License',
  trust_level: 'Trust level', description: 'Description', source_id: 'Source ID',
  source: 'Source', submitted_count: 'Submitted', total_character_count: 'Total characters',
  items: 'Items', job_id: 'Job ID', job_version_id: 'Job version ID', job_name: 'Job name',
  version: 'Version', review_status: 'Review status', skill_count: 'Skills',
  resume_id: 'Resume ID', match_id: 'Match ID', field: 'Field', region: 'Region', time_window: 'Time window',
}

export type AgentActionSummaryRow = {
  key: string
  label: string
  value: string
}

export function getAgentActionStatusLabel(status: AgentActionStatus, locale: LanguagePreference = 'zh-CN'): string {
  return (locale === 'en-US' ? actionStatusLabelsEn : actionStatusLabels)[status] ?? status
}

export function getAgentActionToolLabel(toolName: string, locale: LanguagePreference = 'zh-CN'): string {
  return (locale === 'en-US' ? actionToolLabelsEn : actionToolLabels)[toolName] ?? toolName
}

function formatActionSummaryValue(value: unknown, locale: LanguagePreference): string {
  if (value === null || value === undefined) return locale === 'en-US' ? 'Not provided' : '未提供'
  if (typeof value === 'boolean') return value ? (locale === 'en-US' ? 'Yes' : '是') : (locale === 'en-US' ? 'No' : '否')
  if (typeof value === 'string' || typeof value === 'number') return String(value)
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return String(value)
  }
}

/** Turns the server's safe summary into a readable review list. */
export function getAgentActionSummaryRows(
  action: AgentAction,
  locale: LanguagePreference = 'zh-CN',
): AgentActionSummaryRow[] {
  return Object.entries(action.summary).map(([key, value]) => ({
    key,
    label: (locale === 'en-US' ? actionFieldLabelsEn : actionFieldLabels)[key] ?? key,
    value: formatActionSummaryValue(value, locale),
  }))
}

export type AgentSubmission = {
  purpose: string
  userMessage: string
}

/**
 * Mirrors CreateAgentRunRequest: purpose and user_message are NonEmptyText
 * capped at 20000 characters. The composer sends the same text as both unless
 * the caller supplies a separate purpose.
 */
export function validateAgentSubmission(
  userMessage: string,
  purpose?: string,
): ValidationResult<AgentSubmission> {
  const english = readLanguagePreference() === 'en-US'
  const trimmedMessage = userMessage.trim()
  const trimmedPurpose = (purpose ?? userMessage).trim()

  if (!trimmedMessage) {
    return { ok: false, errors: { userMessage: english ? 'Describe the task for the Agent first' : '请先描述你要交给 Agent 的任务' } }
  }
  if (trimmedMessage.length > 20_000) {
    return { ok: false, errors: { userMessage: english ? 'Task descriptions cannot exceed 20,000 characters' : '任务描述不能超过 20000 个字符' } }
  }
  if (trimmedPurpose.length > 20_000) {
    return { ok: false, errors: { purpose: english ? 'Task goals cannot exceed 20,000 characters' : '任务目标不能超过 20000 个字符' } }
  }

  return {
    ok: true,
    value: { purpose: trimmedPurpose, userMessage: trimmedMessage },
  }
}

export type AgentIdempotencyScope = 'run' | 'answer' | 'control' | 'decision'

/**
 * A stable key per user action. Retrying the same action replays the original
 * result; a different payload under the same key is rejected by the server, so
 * every distinct action gets its own key.
 */
export function createIdempotencyKey(scope: AgentIdempotencyScope): string {
  const suffix =
    typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
  return `artifex-${scope}-${suffix}`
}
