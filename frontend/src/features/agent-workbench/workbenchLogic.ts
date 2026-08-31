/*
 * 显式 `.ts` 后缀：这个模块的纯函数单测由 `node --test` 直接跑
 * （`--experimental-strip-types`，没有打包器的扩展名补全），值导入必须写全。
 * 同目录里的 `agent/api.ts` 是同样的原因。
 */
import { getAgentEventLabel, getAgentMessageText } from '../agent/agentLogic.ts'
import type {
  AgentMessage,
  AgentMessageType,
  AgentRunEventType,
  AgentRunStatus,
  AgentSessionSummary,
  AgentTimelineEvent,
} from '../agent/types.ts'

export type WorkbenchLanguage = 'zh-CN' | 'en-US'

/**
 * Chinese labels for the tools the runtime actually registers. Mirrors
 * `_TOOL_ACTIONS` in backend/src/artifex/agent/progress.py; a tool missing
 * here falls back to its wire name rather than being hidden.
 */
const toolLabels: Record<string, string> = {
  'data_sources.create': '数据源创建',
  'data_sources.search': '数据源检索',
  'ecosystem.trends': '技术生态趋势查询',
  'emerging_jobs.analyze': '新兴岗位发现分析',
  'emerging_jobs.candidates': '新兴岗位候选查询',
  'evaluations.get': '评测运行结果查询',
  'fields.search': '职业领域检索',
  'graphs.generate_job': '岗位知识图谱生成',
  'graphs.get_field': '职业领域图谱查询',
  'graphs.get_job': '岗位技能图谱查询',
  'imports.status': '岗位导入进度查询',
  'job_postings.import': '岗位描述导入',
  'jobs.evolution.get': '岗位能力演化查询',
  'jobs.quality': '岗位质量评分查询',
  'jobs.search': '岗位检索',
  'jobs.status': '岗位在招状态查询',
  'learning_paths.get': '学习路径与进度查询',
  'matching.create_match': '人岗匹配分析',
  'matching.search': '已有匹配结果查询',
  'recommendations.get': '能力提升建议查询',
  'resumes.profile': '简历技能画像查询',
  'resumes.search': '已解析简历检索',
  'skills.search': '技能词典与别名检索',
  'source_discovery.runs': '数据源发现任务查询',
  'web.search': '公开网页搜索',
}

const toolLabelsEnglish: Record<string, string> = {
  'data_sources.create': 'Create data source',
  'data_sources.search': 'Search data sources',
  'ecosystem.trends': 'Query technology trends',
  'emerging_jobs.analyze': 'Analyze emerging roles',
  'emerging_jobs.candidates': 'Query emerging role candidates',
  'evaluations.get': 'Query evaluation results',
  'fields.search': 'Search career fields',
  'graphs.generate_job': 'Generate role knowledge graph',
  'graphs.get_field': 'Query career field graph',
  'graphs.get_job': 'Query role skill graph',
  'imports.status': 'Query role import progress',
  'job_postings.import': 'Import job description',
  'jobs.evolution.get': 'Query role capability evolution',
  'jobs.quality': 'Query role quality score',
  'jobs.search': 'Search roles',
  'jobs.status': 'Query hiring status',
  'learning_paths.get': 'Query learning path progress',
  'matching.create_match': 'Analyze candidate-role match',
  'matching.search': 'Search existing matches',
  'recommendations.get': 'Query growth recommendations',
  'resumes.profile': 'Query resume skill profile',
  'resumes.search': 'Search parsed resumes',
  'skills.search': 'Search skill dictionary',
  'source_discovery.runs': 'Query source discovery runs',
  'web.search': 'Search the public web',
}

export function getAgentToolLabel(
  toolName: string,
  language: WorkbenchLanguage = 'zh-CN',
): string {
  return (language === 'en-US' ? toolLabelsEnglish : toolLabels)[toolName] ?? toolName
}

/**
 * The runtime's `ProgressPhase` vocabulary, in the order a Run traverses it.
 * The backend has no plan/step concept, so this fixed phase list — not an
 * invented step count — is what the execution-phase block renders.
 */
export const agentRunPhases = [
  'planning',
  'tool',
  'waiting',
  'finalizing',
] as const

export type AgentRunPhase = (typeof agentRunPhases)[number]

const phaseLabels: Record<AgentRunPhase | 'error', string> = {
  planning: '规划中',
  tool: '调用工具取证',
  waiting: '等待人工确认',
  finalizing: '整理结论',
  error: '执行失败',
}

const phaseLabelsEnglish: Record<AgentRunPhase | 'error', string> = {
  planning: 'Planning',
  tool: 'Gathering evidence with tools',
  waiting: 'Waiting for confirmation',
  finalizing: 'Preparing the response',
  error: 'Execution failed',
}

export function getAgentPhaseLabel(
  phase: string,
  language: WorkbenchLanguage = 'zh-CN',
): string {
  const labels = language === 'en-US' ? phaseLabelsEnglish : phaseLabels
  return labels[phase as AgentRunPhase | 'error'] ?? phase
}

function readString(payload: Record<string, unknown>, key: string): string | null {
  const value = payload[key]
  return typeof value === 'string' && value ? value : null
}

function readNumber(payload: Record<string, unknown>, key: string): number | null {
  const value = payload[key]
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function readBoolean(payload: Record<string, unknown>, key: string): boolean {
  return payload[key] === true
}

function readStringArray(
  payload: Record<string, unknown>,
  key: string,
): string[] {
  const value = payload[key]
  if (!Array.isArray(value)) return []
  return value.filter((entry): entry is string => typeof entry === 'string')
}

export type AgentPhaseState = 'done' | 'current' | 'pending' | 'failed'

export type AgentPhaseRow = {
  phase: AgentRunPhase | 'error'
  label: string
  state: AgentPhaseState
  /** The newest server-authored summary for this phase, if any. */
  summary: string | null
}

/**
 * Derive the execution-phase block from `run.progress` events.
 *
 * The server emits a phase plus a bounded summary, never a step count, so a
 * phase the Run has not reached renders as pending rather than as a fabricated
 * "step N of M".
 */
export function deriveAgentPhaseRows(
  events: AgentTimelineEvent[],
  runStatus: AgentRunStatus | null,
  language: WorkbenchLanguage = 'zh-CN',
): AgentPhaseRow[] {
  const summaries = new Map<string, string>()
  let latestPhase: string | null = null

  for (const event of events) {
    if (event.event_type !== 'run.progress') continue
    const phase = readString(event.payload, 'phase')
    if (!phase) continue
    latestPhase = phase
    const summary = readString(event.payload, 'summary')
    if (summary) summaries.set(phase, summary)
  }

  const failed = latestPhase === 'error' || runStatus === 'failed'
  const terminal = isTerminalRunStatus(runStatus)
  const reachedIndex = latestPhase
    ? agentRunPhases.indexOf(latestPhase as AgentRunPhase)
    : -1

  return agentRunPhases.map((phase, index) => {
    let state: AgentPhaseState = 'pending'
    if (failed && index === reachedIndex) state = 'failed'
    else if (terminal && !failed) state = 'done'
    else if (reachedIndex >= 0 && index < reachedIndex) state = 'done'
    else if (index === reachedIndex) state = 'current'

    return {
      phase,
      label: getAgentPhaseLabel(phase, language),
      state,
      summary: summaries.get(phase) ?? null,
    }
  })
}

export function countCompletedPhases(rows: AgentPhaseRow[]): number {
  return rows.filter((row) => row.state === 'done').length
}

export type AgentToolCallStatus =
  | 'started'
  | 'succeeded'
  | 'failed'
  | 'denied'
  | 'invalid'
  | 'waiting_human'
  | 'waiting_ai'

export type AgentToolCall = {
  callId: string
  toolName: string
  toolVersion: string | null
  /** Null until the matching `run.tool_result` arrives. */
  status: AgentToolCallStatus | null
  riskLevel: number | null
  inputDigest: string | null
  outputDigest: string | null
  errorCode: string | null
  actionId: string | null
  approvalRequired: boolean
  /** Sorted keys of a dict output; the values themselves are never sent. */
  resultKeys: string[]
  summary: string | null
  startedAt: string
  finishedAt: string | null
  durationMs: number | null
  startedSequence: number
}

/**
 * Fold `run.tool_called` / `run.tool_result` pairs into one card per call.
 *
 * Duration is the gap between the two events because the server publishes no
 * duration field. A call whose result has not arrived stays open with a null
 * status so the UI can show it as running rather than silently dropping it.
 */
export function deriveAgentToolCalls(
  events: AgentTimelineEvent[],
  language: WorkbenchLanguage = 'zh-CN',
): AgentToolCall[] {
  const byCallId = new Map<string, AgentToolCall>()
  const order: string[] = []

  for (const event of events) {
    const isCall = event.event_type === 'run.tool_called'
    const isResult = event.event_type === 'run.tool_result'
    if (!isCall && !isResult) continue

    const callId = readString(event.payload, 'call_id')
    if (!callId) continue

    if (isCall) {
      if (!byCallId.has(callId)) order.push(callId)
      byCallId.set(callId, {
        callId,
        toolName: readString(event.payload, 'tool_name') ?? (language === 'en-US' ? 'Unknown tool' : '未知工具'),
        toolVersion: readString(event.payload, 'tool_version'),
        status: null,
        riskLevel: readNumber(event.payload, 'risk_level'),
        inputDigest: readString(event.payload, 'input_digest'),
        outputDigest: null,
        errorCode: null,
        actionId: readString(event.payload, 'action_id'),
        approvalRequired: readBoolean(event.payload, 'approval_required'),
        resultKeys: [],
        summary: readString(event.payload, 'summary'),
        startedAt: event.occurred_at,
        finishedAt: null,
        durationMs: null,
        startedSequence: event.sequence,
      })
      continue
    }

    const existing = byCallId.get(callId)
    // A result without its call means the page joined mid-run; render it
    // anyway rather than hiding a tool the Agent really ran.
    const base: AgentToolCall = existing ?? {
      callId,
      toolName: readString(event.payload, 'tool_name') ?? (language === 'en-US' ? 'Unknown tool' : '未知工具'),
      toolVersion: readString(event.payload, 'tool_version'),
      status: null,
      riskLevel: readNumber(event.payload, 'risk_level'),
      inputDigest: null,
      outputDigest: null,
      errorCode: null,
      actionId: null,
      approvalRequired: false,
      resultKeys: [],
      summary: null,
      startedAt: event.occurred_at,
      finishedAt: null,
      durationMs: null,
      startedSequence: event.sequence,
    }
    if (!existing) order.push(callId)

    const finishedAt = event.occurred_at
    const startedMs = Date.parse(base.startedAt)
    const finishedMs = Date.parse(finishedAt)
    const durationMs =
      Number.isFinite(startedMs) && Number.isFinite(finishedMs)
        ? Math.max(0, finishedMs - startedMs)
        : null

    byCallId.set(callId, {
      ...base,
      status:
        (readString(event.payload, 'status') as AgentToolCallStatus | null) ??
        base.status,
      riskLevel: readNumber(event.payload, 'risk_level') ?? base.riskLevel,
      outputDigest: readString(event.payload, 'output_digest'),
      errorCode: readString(event.payload, 'error_code'),
      actionId: readString(event.payload, 'action_id') ?? base.actionId,
      approvalRequired:
        readBoolean(event.payload, 'approval_required') || base.approvalRequired,
      resultKeys: readStringArray(event.payload, 'result_keys'),
      summary: readString(event.payload, 'summary') ?? base.summary,
      finishedAt,
      durationMs: existing ? durationMs : null,
    })
  }

  return order
    .map((callId) => byCallId.get(callId))
    .filter((call): call is AgentToolCall => call !== undefined)
}

const toolCallStatusLabels: Record<AgentToolCallStatus, string> = {
  started: '执行中',
  succeeded: '成功',
  failed: '失败',
  denied: '已驳回',
  invalid: '已失效',
  waiting_human: '等待人工审批',
  waiting_ai: '等待自动复核',
}

const toolCallStatusLabelsEnglish: Record<AgentToolCallStatus, string> = {
  started: 'Running',
  succeeded: 'Succeeded',
  failed: 'Failed',
  denied: 'Denied',
  invalid: 'Invalidated',
  waiting_human: 'Waiting for approval',
  waiting_ai: 'Waiting for automated review',
}

export function getAgentToolCallStatusLabel(
  status: AgentToolCallStatus | null,
  language: WorkbenchLanguage = 'zh-CN',
): string {
  const labels = language === 'en-US'
    ? toolCallStatusLabelsEnglish
    : toolCallStatusLabels
  return status ? labels[status] ?? status : language === 'en-US' ? 'Running' : '执行中'
}

export function formatToolDuration(durationMs: number | null): string | null {
  if (durationMs === null) return null
  if (durationMs < 1000) return `${durationMs}ms`
  return `${(durationMs / 1000).toFixed(1)}s`
}

const terminalRunStatuses = new Set<AgentRunStatus>([
  'completed',
  'failed',
  'manual_repair',
  'cancelled',
])

export function isTerminalRunStatus(status: AgentRunStatus | null): boolean {
  return status !== null && terminalRunStatuses.has(status)
}

export type AgentTaskDotKind = 'running' | 'waiting' | 'done' | 'failed'

export function getAgentTaskDotKind(
  status: AgentRunStatus | null,
): AgentTaskDotKind {
  if (status === null) return 'done'
  if (status === 'waiting_input' || status === 'waiting_decision') {
    return 'waiting'
  }
  if (status === 'failed' || status === 'manual_repair') return 'failed'
  if (terminalRunStatuses.has(status)) return 'done'
  return 'running'
}

export type AgentTaskGroupId = 'active' | 'today' | 'yesterday' | 'earlier'

export type AgentTaskGroup = {
  id: AgentTaskGroupId
  label: string
  sessions: AgentSessionSummary[]
}

function startOfLocalDay(value: Date): number {
  return new Date(
    value.getFullYear(),
    value.getMonth(),
    value.getDate(),
  ).getTime()
}

/**
 * Group the task track the way the design does: live runs first, then by
 * calendar day. Empty groups are dropped so the rail never shows a header
 * with nothing under it.
 */
export function groupAgentSessions(
  sessions: AgentSessionSummary[],
  now: Date = new Date(),
): AgentTaskGroup[] {
  const today = startOfLocalDay(now)
  const yesterday = today - 86_400_000
  const buckets: Record<AgentTaskGroupId, AgentSessionSummary[]> = {
    active: [],
    today: [],
    yesterday: [],
    earlier: [],
  }

  for (const session of sessions) {
    if (session.active_run_count > 0) {
      buckets.active.push(session)
      continue
    }
    const updated = Date.parse(session.updated_at)
    if (!Number.isFinite(updated)) {
      buckets.earlier.push(session)
      continue
    }
    const day = startOfLocalDay(new Date(updated))
    if (day >= today) buckets.today.push(session)
    else if (day >= yesterday) buckets.yesterday.push(session)
    else buckets.earlier.push(session)
  }

  return (
    [
      { id: 'active', label: `运行中 · ${buckets.active.length}` },
      { id: 'today', label: '今天' },
      { id: 'yesterday', label: '昨天' },
      { id: 'earlier', label: '更早' },
    ] as const
  )
    .map((group) => ({ ...group, sessions: buckets[group.id] }))
    .filter((group) => group.sessions.length > 0)
}

export function getAgentSessionTitle(
  session: AgentSessionSummary,
  language: WorkbenchLanguage = 'zh-CN',
): string {
  const title = session.title?.trim()
  if (title) return title
  const purpose = session.latest_run?.purpose.trim()
  if (purpose) return purpose
  return language === 'en-US' ? 'Untitled task' : '未命名任务'
}

/** `mm:ss`, or `h:mm:ss` past an hour. Never negative. */
export function formatElapsed(milliseconds: number): string {
  const total = Math.max(0, Math.floor(milliseconds / 1000))
  const seconds = total % 60
  const minutes = Math.floor(total / 60) % 60
  const hours = Math.floor(total / 3600)
  const pad = (value: number) => String(value).padStart(2, '0')
  return hours > 0
    ? `${hours}:${pad(minutes)}:${pad(seconds)}`
    : `${pad(minutes)}:${pad(seconds)}`
}

export function formatClockTime(
  value: string,
  language: WorkbenchLanguage = 'zh-CN',
): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleTimeString(language, {
    hour: '2-digit',
    minute: '2-digit',
  })
}

/**
 * The meta line under a task title. A live run shows elapsed time; a finished
 * one shows when it ended. Runs that never started show neither.
 */
export function describeSessionMeta(
  session: AgentSessionSummary,
  now: Date = new Date(),
  language: WorkbenchLanguage = 'zh-CN',
): string {
  const run = session.latest_run
  if (!run) return language === 'en-US' ? 'No runs yet' : '尚无运行'

  if (!isTerminalRunStatus(run.status)) {
    const startedAt = run.started_at ?? run.created_at
    const started = Date.parse(startedAt)
    const elapsed = Number.isFinite(started)
      ? formatElapsed(now.getTime() - started)
      : null
    const calls = run.budget_usage.tool_calls
    const parts = [language === 'en-US' ? `${calls} tools` : `工具 ${calls}`]
    if (elapsed) parts.push(elapsed)
    return parts.join(' · ')
  }

  const finishedAt = run.finished_at ?? run.updated_at
  const label =
    run.status === 'completed'
      ? language === 'en-US' ? 'Completed' : '完成'
      : run.status === 'cancelled'
        ? language === 'en-US' ? 'Cancelled' : '已取消'
        : run.status === 'failed'
          ? language === 'en-US' ? 'Failed' : '失败'
          : language === 'en-US' ? 'Needs repair' : '待修复'
  return `${label} · ${formatClockTime(finishedAt, language)}`
}

/* ────────────────────────────────────────────────────────────────────
 * 以下是对话式工作台新增的推导。上面那些（工具卡合成、阶段推导、会话分组、
 * 计时格式化）保持原样——它们描述的是后端契约，不是某一版界面。
 * ──────────────────────────────────────────────────────────────────── */

/** 转录里的一条。process 是活运行的执行过程块，没有对应的消息。 */
export type TranscriptItem =
  | { kind: 'user'; key: string; message: AgentMessage }
  | { kind: 'assistant'; key: string; message: AgentMessage }
  | { kind: 'system'; key: string; message: AgentMessage }
  | { kind: 'question'; key: string; message: AgentMessage }
  | { kind: 'answer'; key: string; message: AgentMessage }
  | { kind: 'process'; key: string }

const transcriptKinds: Record<AgentMessageType, TranscriptItem['kind'] | null> =
  {
    user_message: 'user',
    assistant_message: 'assistant',
    system_message: 'system',
    input_request: 'question',
    input_response: 'answer',
  }

/**
 * 把一个 Session 的消息流排成转录。
 *
 * 会话可以有多个 Run（同 Session 续聊），消息列表本身就是跨 Run 的完整记录，
 * 所以转录直接按 `sequence` 排，不按 Run 切段——读者看到的是一条连续的对话。
 *
 * 执行过程块只有一个，插在**可见 Run** 的第一条 assistant 回答之前；那条回答
 * 还没到就挂在末尾。这就是「用户气泡 → 收起的执行过程 → 回答」的读法：过程
 * 是回答的注脚，不是独立的一段。
 *
 * 事件流只覆盖可见 Run，所以更早的 Run 只有消息、没有过程块——这是诚实的：
 * 那些事件确实还没取回来，切到那个 Run 才会有。
 */
export function buildTranscript(
  messages: AgentMessage[],
  visibleRunId: string | null,
  hasProcess: boolean,
): TranscriptItem[] {
  const ordered = [...messages].sort((left, right) => left.sequence - right.sequence)
  const items: TranscriptItem[] = []
  let processPlaced = false

  for (const message of ordered) {
    const kind = transcriptKinds[message.message_type] ?? null
    if (kind === null) continue

    if (
      hasProcess &&
      !processPlaced &&
      kind === 'assistant' &&
      message.run_id === visibleRunId
    ) {
      items.push({ kind: 'process', key: 'process' })
      processPlaced = true
    }

    // 纯文本类消息没有正文就不占位；追问与回答由各自的内容渲染，不看 text。
    if (
      (kind === 'user' || kind === 'assistant' || kind === 'system') &&
      !getAgentMessageText(message)
    ) {
      continue
    }
    items.push({ kind, key: message.message_id, message } as TranscriptItem)
  }

  if (hasProcess && !processPlaced) {
    items.push({ kind: 'process', key: 'process' })
  }
  return items
}

/** 运行轨迹账本里的一行。 */
export type TrajectoryRowKind =
  | 'system'
  | 'user'
  | 'message'
  | 'tool'
  | 'context'

export type TrajectoryRow = {
  key: string
  index: number
  kind: TrajectoryRowKind
  /** 类型标签上的短词。 */
  tag: string
  /** 主文本，一行内省略。 */
  text: string
  /** 右侧第一列：数量类指标（工具耗时、结果字段数）。 */
  metric: string | null
  /** 右侧第二列：时钟。 */
  time: string
  /** 相对第一条事件的毫秒偏移，供「相对时间」开关使用。 */
  offsetMs: number | null
  eventType: AgentRunEventType
}

const trajectoryKinds: Partial<Record<AgentRunEventType, TrajectoryRowKind>> = {
  'run.created': 'system',
  'run.started': 'system',
  'run.progress': 'context',
  'run.tool_called': 'tool',
  'run.tool_result': 'tool',
  'run.tool_succeeded': 'tool',
  'run.tool_failed': 'tool',
  'run.retry_scheduled': 'context',
  'run.input_requested': 'user',
  'run.input_received': 'user',
  'run.action_requested': 'user',
  'run.action_decided': 'user',
  'run.pause_requested': 'system',
  'run.pause_cancelled': 'system',
  'run.paused': 'system',
  'run.resumed': 'system',
  'run.cancel_requested': 'system',
  'run.cancelled': 'system',
  'run.completed': 'message',
  'run.failed': 'message',
  'run.manual_repair': 'message',
  'run.manual_repair_summary': 'message',
}

const trajectoryTags: Record<TrajectoryRowKind, string> = {
  system: '系统',
  user: '人工',
  message: '结论',
  tool: '工具',
  context: '上下文',
}

const trajectoryTagsEnglish: Record<TrajectoryRowKind, string> = {
  system: 'System',
  user: 'Human',
  message: 'Result',
  tool: 'Tool',
  context: 'Context',
}

const eventLabelsEnglish: Record<string, string> = {
  'run.created': 'Run created',
  'run.started': 'Run started',
  'run.progress': 'Progress updated',
  'run.message': 'Message',
  'run.input_requested': 'Input requested',
  'run.input_received': 'Input received',
  'run.decision_requested': 'Approval requested',
  'run.decision_received': 'Decision received',
  'run.tool_called': 'Tool called',
  'run.tool_result': 'Tool result',
  'run.tool_failed': 'Tool failed',
  'run.pause_requested': 'Pause requested',
  'run.paused': 'Run paused',
  'run.resumed': 'Run resumed',
  'run.cancel_requested': 'Cancellation requested',
  'run.cancelled': 'Run cancelled',
  'run.completed': 'Run completed',
  'run.failed': 'Run failed',
  'run.manual_repair': 'Manual repair required',
}

/**
 * 把事件流投影成账本行。
 *
 * 每条事件一行，不做折叠——轨迹页存在的意义就是「按发生顺序看到全部」，
 * 折叠的视图在对话页已经有了。未登记的事件类型归到 `system` 并原样显示
 * 类型名，而不是丢掉：服务端可能先于界面加新类型，静默丢弃会让账本不完整。
 */
export function buildTrajectoryRows(
  events: AgentTimelineEvent[],
  language: WorkbenchLanguage = 'zh-CN',
): TrajectoryRow[] {
  const ordered = [...events].sort((left, right) => left.sequence - right.sequence)
  const first = ordered.length > 0 ? Date.parse(ordered[0]!.occurred_at) : Number.NaN

  return ordered.map((event, index) => {
    const kind = trajectoryKinds[event.event_type] ?? 'system'
    const occurred = Date.parse(event.occurred_at)
    const toolName = readString(event.payload, 'tool_name')
    const summary = readString(event.payload, 'summary')
    const phase = readString(event.payload, 'phase')
    const status = readString(event.payload, 'status')
    const reason = readString(event.payload, 'reason')
    const errorCode = readString(event.payload, 'error_code')

    const head =
      kind === 'tool' && toolName
        ? `${getAgentToolLabel(toolName, language)}${status ? ` · ${getAgentToolCallStatusLabel(status as AgentToolCallStatus, language)}` : ''}`
        : phase
          ? getAgentPhaseLabel(phase, language)
          : language === 'en-US'
            ? eventLabelsEnglish[event.event_type] ?? event.event_type
            : getAgentEventLabel(event.event_type, event.payload)

    const detail = summary ?? reason ?? errorCode ?? null
    const resultKeys = readStringArray(event.payload, 'result_keys')

    return {
      key: event.event_id,
      index: index + 1,
      kind,
      tag: (language === 'en-US' ? trajectoryTagsEnglish : trajectoryTags)[kind],
      text: detail ? `${head} · ${detail}` : head,
      metric: resultKeys.length > 0
        ? language === 'en-US' ? `${resultKeys.length} fields` : `${resultKeys.length} 字段`
        : null,
      time: formatClockTime(event.occurred_at, language),
      offsetMs:
        Number.isFinite(first) && Number.isFinite(occurred)
          ? Math.max(0, occurred - first)
          : null,
      eventType: event.event_type,
    }
  })
}

/** `mm:ss.mmm` 形式的相对偏移，账本的「相对时间」列用。 */
export function formatOffset(offsetMs: number | null): string {
  if (offsetMs === null) return '—'
  const total = Math.floor(offsetMs / 1000)
  const millis = offsetMs % 1000
  const seconds = total % 60
  const minutes = Math.floor(total / 60)
  const pad = (value: number, width = 2) => String(value).padStart(width, '0')
  return `${pad(minutes)}:${pad(seconds)}.${pad(millis, 3)}`
}

/**
 * 一次运行的一句话状态，用在回合状态行上。
 *
 * 优先说最近一条进度摘要——它是服务端自己写的、关于此刻在做什么的说明；
 * 没有摘要时退回阶段名，再退回运行状态。
 */
export function describeRunActivity(
  events: AgentTimelineEvent[],
  status: AgentRunStatus | null,
  language: WorkbenchLanguage = 'zh-CN',
): string {
  for (let index = events.length - 1; index >= 0; index -= 1) {
    const event = events[index]!
    if (event.event_type !== 'run.progress') continue
    const summary = readString(event.payload, 'summary')
    const phase = readString(event.payload, 'phase')
    if (summary) return summary
    if (phase) return getAgentPhaseLabel(phase, language)
    break
  }
  if (language === 'en-US') {
    if (status === 'queued') return 'Queued'
    if (status === 'waiting_input') return 'Waiting for your input'
    if (status === 'waiting_decision') return 'Waiting for your approval'
    if (status === 'paused') return 'Paused'
    if (status === 'cancelling') return 'Cancelling'
    return 'Thinking'
  }
  if (status === 'queued') return '正在排队'
  if (status === 'waiting_input') return '等待你的补充信息'
  if (status === 'waiting_decision') return '等待你的审批'
  if (status === 'paused') return '已暂停'
  if (status === 'cancelling') return '正在取消'
  return '正在思考'
}
