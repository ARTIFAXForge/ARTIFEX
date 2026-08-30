import type {
  AgentRunStatus,
  AgentSessionSummary,
  AgentTimelineEvent,
} from '../agent/types'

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

export function getAgentToolLabel(toolName: string): string {
  return toolLabels[toolName] ?? toolName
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

export function getAgentPhaseLabel(phase: string): string {
  return phaseLabels[phase as AgentRunPhase | 'error'] ?? phase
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
      label: phaseLabels[phase],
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
        toolName: readString(event.payload, 'tool_name') ?? '未知工具',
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
      toolName: readString(event.payload, 'tool_name') ?? '未知工具',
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

export function getAgentToolCallStatusLabel(
  status: AgentToolCallStatus | null,
): string {
  return status ? toolCallStatusLabels[status] ?? status : '执行中'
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

export function getAgentSessionTitle(session: AgentSessionSummary): string {
  const title = session.title?.trim()
  if (title) return title
  const purpose = session.latest_run?.purpose.trim()
  if (purpose) return purpose
  return '未命名任务'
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

export function formatClockTime(value: string): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleTimeString('zh-CN', {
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
): string {
  const run = session.latest_run
  if (!run) return '尚无运行'

  if (!isTerminalRunStatus(run.status)) {
    const startedAt = run.started_at ?? run.created_at
    const started = Date.parse(startedAt)
    const elapsed = Number.isFinite(started)
      ? formatElapsed(now.getTime() - started)
      : null
    const calls = run.budget_usage.tool_calls
    const parts = [`工具 ${calls}`]
    if (elapsed) parts.push(elapsed)
    return parts.join(' · ')
  }

  const finishedAt = run.finished_at ?? run.updated_at
  const label =
    run.status === 'completed'
      ? '完成'
      : run.status === 'cancelled'
        ? '已取消'
        : run.status === 'failed'
          ? '失败'
          : '待修复'
  return `${label} · ${formatClockTime(finishedAt)}`
}
