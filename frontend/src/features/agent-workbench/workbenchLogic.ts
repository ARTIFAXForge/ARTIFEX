import type { EvolutionTimeWindow } from './artifactApi'
import type {
  AgentRunArtifact,
  AgentRunArtifactKind,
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

/** Local calendar date; the contract's TimeWindow is a `date`, not an instant. */
function toIsoDate(value: Date): string {
  const month = String(value.getMonth() + 1).padStart(2, '0')
  const day = String(value.getDate()).padStart(2, '0')
  return `${value.getFullYear()}-${month}-${day}`
}

function shiftDays(from: Date, days: number): Date {
  const next = new Date(from)
  next.setDate(next.getDate() + days)
  return next
}

/** Days per window. Both stay well inside MAX_EVOLUTION_WINDOW_DAYS (366). */
const evolutionWindowDays = 90

/**
 * Two adjacent, equal-length, non-overlapping quarters ending today.
 *
 * The server rejects overlapping windows and caps the baseline-start to
 * current-end span, so these defaults are chosen to satisfy both rather than
 * to be configurable: the workbench has no window picker, and inventing one
 * would put a scheduling decision in a panel with no data to inform it.
 */
export function buildDefaultEvolutionWindows(now: Date = new Date()): {
  baseline_window: EvolutionTimeWindow
  current_window: EvolutionTimeWindow
} {
  const currentEnd = now
  const currentStart = shiftDays(currentEnd, -(evolutionWindowDays - 1))
  const baselineEnd = shiftDays(currentStart, -1)
  const baselineStart = shiftDays(baselineEnd, -(evolutionWindowDays - 1))
  return {
    baseline_window: {
      start: toIsoDate(baselineStart),
      end: toIsoDate(baselineEnd),
    },
    current_window: {
      start: toIsoDate(currentStart),
      end: toIsoDate(currentEnd),
    },
  }
}

/** Which artifact tab an artifact kind opens. */
const artifactKindTabs: Record<AgentRunArtifactKind, AgentArtifactTab> = {
  // These three carry no entity link, so every job-scoped tab would be empty
  // for them. They render their own whitelisted attributes instead of
  // borrowing 岗位定义 and lighting up a tab that can never load.
  emerging_role_analysis: 'output',
  job_posting_import: 'output',
  data_source: 'output',
  job_graph: 'graph',
  match_report: 'match',
}

export type AgentArtifactTab =
  | 'definition'
  | 'graph'
  | 'evidence'
  | 'changes'
  | 'match'
  | 'output'

export const agentArtifactTabLabels: Record<AgentArtifactTab, string> = {
  definition: '岗位定义',
  graph: '能力图谱',
  evidence: '证据溯源',
  changes: '变更记录',
  match: '匹配报告',
  output: '运行产出',
}

export const agentArtifactTabOrder: AgentArtifactTab[] = [
  'definition',
  'graph',
  'evidence',
  'changes',
  'match',
  'output',
]

export function getArtifactTabForKind(
  kind: AgentRunArtifactKind,
): AgentArtifactTab {
  return artifactKindTabs[kind]
}

const artifactKindLabels: Record<AgentRunArtifactKind, string> = {
  emerging_role_analysis: '新兴岗位分析',
  job_graph: '岗位能力图谱',
  match_report: '匹配报告',
  job_posting_import: '岗位导入任务',
  data_source: '数据源',
}

export function getArtifactKindLabel(kind: AgentRunArtifactKind): string {
  return artifactKindLabels[kind]
}

/**
 * The job this Run touched, if any. Artifacts carry explicit links, so this is
 * a lookup rather than a guess; a Run with no job-linked artifact returns null
 * and the job-scoped tabs stay empty.
 */
export function findLinkedJobId(artifacts: AgentRunArtifact[]): string | null {
  // The endpoint returns artifacts oldest-first. A Run that regenerates a graph
  // for job A and then job B must bind to B, so scan from the newest end.
  for (let index = artifacts.length - 1; index >= 0; index -= 1) {
    const link = artifacts[index].links.find((entry) => entry.relation === 'job')
    if (link) return link.target_id
  }
  return null
}

/** Newest artifact of a kind; the endpoint orders oldest-first. */
export function findArtifactByKind(
  artifacts: AgentRunArtifact[],
  kind: AgentRunArtifactKind,
): AgentRunArtifact | null {
  for (let index = artifacts.length - 1; index >= 0; index -= 1) {
    if (artifacts[index].artifact_kind === kind) return artifacts[index]
  }
  return null
}

/**
 * Server-whitelisted attribute rows for the artifact kinds that carry no
 * entity link.
 *
 * `attributes` is the projection in `backend/src/artifex/agent/artifacts.py`:
 * bounded scalars only, and a field the Tool did not return is simply absent.
 * Fields are listed here in display order rather than read back in object key
 * order, and an absent field is skipped instead of being padded with a dash —
 * the panel must not imply the server sent a value it did not.
 */
const artifactAttributeFields: Record<
  AgentRunArtifactKind,
  ReadonlyArray<readonly [string, string]>
> = {
  emerging_role_analysis: [
    ['analysis_version', '算法版本'],
    ['listed_count', '在招岗位样本'],
    ['novel_count', '新颖岗位'],
    ['cluster_count', '聚类数'],
    ['candidate_count', '候选岗位'],
    ['novelty_threshold', '新颖度阈值'],
    ['min_cluster_members', '最小簇成员数'],
  ],
  job_posting_import: [
    ['status', '状态'],
    ['submitted_count', '提交条数'],
    ['accepted_count', '接受'],
    ['rejected_count', '拒绝'],
  ],
  data_source: [
    ['name', '名称'],
    ['source_type', '类型'],
    ['trust_level', '可信级别'],
    ['status', '状态'],
  ],
  job_graph: [
    ['job_version_id', '岗位版本'],
    ['status', '状态'],
  ],
  match_report: [
    ['algorithm_version', '算法版本'],
    ['match_level', '匹配等级'],
    ['matched_skill_count', '命中技能'],
    ['missing_skill_count', '技能缺口'],
    ['advantage_skill_count', '加分技能'],
  ],
}

/** Wire values the backend emits verbatim; an unknown one falls back to itself. */
const artifactValueLabels: Record<string, string> = {
  succeeded: '成功',
  failed: '失败',
  queued: '排队中',
  running: '执行中',
  pending: '待处理',
  active: '启用',
  inactive: '停用',
  high: '高',
  medium: '中',
  low: '低',
}

export type AgentArtifactAttributeRow = {
  key: string
  label: string
  value: string
}

function formatArtifactValue(value: unknown): string | null {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return Number.isInteger(value) ? String(value) : value.toFixed(2)
  }
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (typeof value === 'string' && value) {
    return artifactValueLabels[value] ?? value
  }
  return null
}

/**
 * Rows for one artifact's whitelisted attributes, in declared display order.
 * Returns an empty list when the Tool returned none of them.
 */
export function describeArtifactAttributes(
  artifact: AgentRunArtifact,
): AgentArtifactAttributeRow[] {
  const rows: AgentArtifactAttributeRow[] = []
  for (const [key, label] of artifactAttributeFields[artifact.artifact_kind]) {
    if (!(key in artifact.attributes)) continue
    const value = formatArtifactValue(artifact.attributes[key])
    if (value === null) continue
    rows.push({ key, label, value })
  }
  return rows
}

/**
 * The artifacts the 运行产出 tab renders: the kinds that link to no entity, so
 * their whitelisted attributes are the only thing the server can show for
 * them. Newest last, matching the endpoint's oldest-first ordering.
 */
export function selectUnlinkedArtifacts(
  artifacts: AgentRunArtifact[],
): AgentRunArtifact[] {
  return artifacts.filter(
    (artifact) => getArtifactTabForKind(artifact.artifact_kind) === 'output',
  )
}

/**
 * Tabs that have something real to show for this Run. A tab is offered only
 * when the data behind it can actually be fetched.
 */
export function getAvailableArtifactTabs(
  artifacts: AgentRunArtifact[],
): AgentArtifactTab[] {
  const tabs = new Set<AgentArtifactTab>()
  const jobId = findLinkedJobId(artifacts)

  for (const artifact of artifacts) {
    tabs.add(getArtifactTabForKind(artifact.artifact_kind))
  }
  if (jobId) {
    tabs.add('definition')
    tabs.add('graph')
    tabs.add('evidence')
    tabs.add('changes')
  }

  return agentArtifactTabOrder.filter((tab) => tabs.has(tab))
}
