import { apiRequest } from '../../api/client'

/**
 * Reads the artifact panel needs that no feature module exposes yet.
 *
 * Everything else the panel shows comes from the existing feature APIs
 * (`jobs.getJob`, `graphs.getJobGraph`, `candidate-workflow.getMatch`); only
 * the job-evolution read is added here, scoped to this feature so the shared
 * jobs module stays untouched while the resume workstream is editing nearby.
 */

/** Mirrors `EvolutionEventData` in the runtime contract. */
export type EvolutionEvent = {
  event_type: string
  item_type: string
  item_id: string
  name: string
  before_requirement_level: string
  after_requirement_level: string
  before_trend_state: string
  after_trend_state: string
  scope: string
  confidence: number
  reason_codes: string[]
}

/** Mirrors `CapabilityCandidate` in the runtime contract. */
export type CapabilityCandidate = {
  candidate_id: string
  item_type: 'skill' | 'derived_capability'
  item_id: string
  name: string
  requirement_level: 'core' | 'common' | 'optional' | 'excluded'
  trend_state:
    | 'emerging'
    | 'rising'
    | 'established'
    | 'stable'
    | 'declining'
    | 'obsolete'
  scope: 'exact_role' | 'child_specialization' | 'context_only' | 'parent_generalized'
  confidence: number
  publishable: boolean
  decision: 'pending' | 'approved' | 'rejected'
  details: Record<string, unknown>
}

export type EvolutionTimeWindow = {
  start: string
  end: string
}

/** Mirrors `EvolutionData` in the runtime contract. */
export type JobEvolution = {
  evolution_id: string | null
  job_id: string
  job_name: string
  baseline_window: EvolutionTimeWindow | null
  current_window: EvolutionTimeWindow | null
  analysis_version: string | null
  profile_hash: string | null
  ready: boolean
  diagnostics: Record<string, unknown>
  events: EvolutionEvent[]
  candidates: CapabilityCandidate[]
  applied_profile_version_id: string | null
  status: string
}

export function getLatestJobEvolution(
  jobId: string,
  signal?: AbortSignal,
): Promise<JobEvolution> {
  return apiRequest<JobEvolution>(
    `/jobs/${encodeURIComponent(jobId)}/evolution/latest`,
    { signal },
  )
}

export type AnalyzeEvolutionInput = {
  baseline_window: EvolutionTimeWindow
  current_window: EvolutionTimeWindow
  source_ids: string[]
}

export type EvolutionAnalysisTask = {
  task_id: string
  status: string
}

/**
 * Kick off one capability-evolution analysis for a job.
 *
 * The Agent only carries the read-only `jobs.evolution.get` tool, so without
 * this control the 「能力动态更新」 intent could never produce a change list in
 * a workspace that had not been analysed by some other route. Returns the
 * server's accepted task; the caller re-reads `evolution/latest` afterwards
 * rather than assuming a result.
 */
export function analyzeJobEvolution(
  jobId: string,
  input: AnalyzeEvolutionInput,
  signal?: AbortSignal,
): Promise<EvolutionAnalysisTask> {
  return apiRequest<EvolutionAnalysisTask>(
    `/jobs/${encodeURIComponent(jobId)}/evolution/analyze`,
    {
      method: 'POST',
      body: JSON.stringify(input),
      signal,
    },
  )
}

export type ApproveEvolutionInput = {
  reviewer: string
  approved_candidate_ids: string[]
  rejected_candidate_ids: string[]
  review_note: string | null
}

/**
 * Commit a human adjudication of one evolution analysis.
 *
 * This is the only write the workbench performs on the graph, and it is
 * per-candidate: the Agent never reaches it, and nothing is written without an
 * explicit approved/rejected list from the operator.
 */
export function approveJobEvolution(
  jobId: string,
  evolutionId: string,
  input: ApproveEvolutionInput,
  signal?: AbortSignal,
): Promise<Record<string, unknown>> {
  return apiRequest<Record<string, unknown>>(
    `/jobs/${encodeURIComponent(jobId)}/evolution/${encodeURIComponent(evolutionId)}/approve`,
    {
      method: 'POST',
      body: JSON.stringify(input),
      signal,
    },
  )
}

/**
 * `+ ~ −` for a change row. The design forbids colour semantics, so the symbol
 * plus border style is the only signal. An unrecognised event type falls back
 * to the modify glyph rather than being hidden.
 */
export function getEvolutionChangeOp(eventType: string): '+' | '~' | '−' {
  if (eventType === 'ITEM_ADDED') return '+'
  if (eventType === 'ITEM_REMOVED') return '−'
  return '~'
}

const evolutionEventLabels: Record<string, string> = {
  ITEM_ADDED: '新增能力项',
  ITEM_REMOVED: '移除能力项',
  ITEM_PROMOTED: '要求提升',
  ITEM_DEMOTED: '要求下调',
  ITEM_REPLACED: '能力项替换',
  ITEM_MERGED: '能力项合并',
  ITEM_SPLIT: '能力项拆分',
  ITEM_DECLINING: '热度下降',
}

export function getEvolutionEventLabel(eventType: string): string {
  return evolutionEventLabels[eventType] ?? eventType
}

const requirementLevelLabels: Record<string, string> = {
  core: '必备',
  common: '常见',
  optional: '加分',
  excluded: '已排除',
}

export function getRequirementLevelLabel(level: string): string {
  return requirementLevelLabels[level] ?? level
}

/**
 * A one-line change note built only from fields the server actually returned.
 * When a level or trend did not move, that half is omitted rather than padded.
 */
export function describeEvolutionEvent(event: EvolutionEvent): string {
  const parts: string[] = []
  if (event.before_requirement_level !== event.after_requirement_level) {
    parts.push(
      `${getRequirementLevelLabel(event.before_requirement_level)} → ${getRequirementLevelLabel(event.after_requirement_level)}`,
    )
  }
  if (event.before_trend_state !== event.after_trend_state) {
    parts.push(`${event.before_trend_state} → ${event.after_trend_state}`)
  }
  if (event.reason_codes.length > 0) {
    parts.push(event.reason_codes.join(' · '))
  }
  return parts.join('；') || getEvolutionEventLabel(event.event_type)
}
