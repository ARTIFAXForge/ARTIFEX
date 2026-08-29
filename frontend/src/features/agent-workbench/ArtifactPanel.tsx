import { useCallback, useEffect, useMemo, useState } from 'react'
import { ApiRequestError } from '../../api/client'
import { getMatch } from '../candidate-workflow/api'
import type { MatchDetail } from '../candidate-workflow/types'
import { GraphCanvas } from '../graphs/GraphCanvas'
import { getJobGraph } from '../graphs/api'
import type { JobGraphData, JsonObject } from '../graphs/types'
import { getJob } from '../jobs/api'
import type { JobDetail } from '../jobs/api'
import type { AgentRunArtifact } from '../agent/types'
import {
  describeEvolutionEvent,
  getEvolutionChangeOp,
  getEvolutionEventLabel,
  getLatestJobEvolution,
  getRequirementLevelLabel,
  type JobEvolution,
} from './artifactApi'
import { adaptJobGraph } from './jobGraphAdapter'
import {
  agentArtifactTabLabels,
  agentArtifactTabOrder,
  describeArtifactAttributes,
  findArtifactByKind,
  findLinkedJobId,
  formatClockTime,
  getArtifactKindLabel,
  getAvailableArtifactTabs,
  selectUnlinkedArtifacts,
  type AgentArtifactTab,
} from './workbenchLogic'

export type ArtifactPanelProps = {
  artifacts: AgentRunArtifact[]
  isLoadingArtifacts: boolean
  artifactError: string | null
  activeTab: AgentArtifactTab
  hasRun: boolean
  reviewer: string
  canDecide: boolean
  onTabChange: (tab: AgentArtifactTab) => void
  onRetryArtifacts: () => void
  /** Runs one capability-evolution analysis for the job this run is bound to. */
  onAnalyzeEvolution: (jobId: string) => Promise<void>
  onApproveEvolution: (input: {
    jobId: string
    evolutionId: string
    approvedCandidateIds: string[]
    rejectedCandidateIds: string[]
    reviewNote: string | null
  }) => Promise<void>
}

type Loadable<T> =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'ready'; data: T }
  | { status: 'error'; message: string }

/**
 * The analyse endpoint's own failure vocabulary. `EVOLUTION_NOT_READY` is the
 * common one and is not a fault: the job simply has too little JD evidence in
 * the chosen windows yet.
 */
function analysisMessageOf(error: unknown): string {
  if (error instanceof ApiRequestError) {
    if (error.code === 'EVOLUTION_NOT_READY') {
      return '该岗位在最近两个季度的 JD 证据还不够跑一次演化分析。先导入更多岗位描述后再试。'
    }
    if (error.code === 'EVOLUTION_SEMANTIC_REVIEW_UNAVAILABLE') {
      return '语义复核服务当前不可用，演化分析未启动。稍后重试。'
    }
    if (error.code === 'EVOLUTION_INPUT_CHANGED') {
      return '分析输入在提交期间发生变化，请重试。'
    }
    if (error.status === 403) return '当前角色没有触发能力演化分析的权限。'
    if (error.status === 404) return '岗位不存在或已被归档。'
    return error.message
  }
  return error instanceof Error ? error.message : '演化分析启动失败'
}

function messageOf(error: unknown): string {
  if (error instanceof ApiRequestError) {
    if (error.status === 403) return '当前角色没有查看该资源的权限。'
    if (error.status === 404) return '资源不存在或已被归档。'
    return error.message
  }
  return error instanceof Error ? error.message : '读取失败'
}

type Settled<T> =
  | { stamp: string; status: 'ready'; data: T }
  | { stamp: string; status: 'error'; message: string }

/**
 * Fetch once per (key, reload) stamp.
 *
 * Loading is *derived* from the settled result not matching the current stamp
 * rather than written at the top of the effect, so a re-key never costs an
 * extra synchronous render pass.
 */
function useLoadable<T>(
  key: string | null,
  load: (signal: AbortSignal) => Promise<T>,
  reloadToken: number,
): [Loadable<T>, () => void] {
  const [settled, setSettled] = useState<Settled<T> | null>(null)
  const [localToken, setLocalToken] = useState(0)
  const stamp = key === null ? null : `${key}::${reloadToken}::${localToken}`

  useEffect(() => {
    if (stamp === null) return
    const controller = new AbortController()
    load(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setSettled({ stamp, status: 'ready', data })
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setSettled({ stamp, status: 'error', message: messageOf(error) })
      })
    return () => controller.abort()
    // Every loader is a useCallback keyed on the same value as `key`, so it is
    // stable for a given stamp.
  }, [stamp, load])

  if (stamp === null) return [{ status: 'idle' }, () => setLocalToken((v) => v + 1)]
  if (settled?.stamp !== stamp) {
    return [{ status: 'loading' }, () => setLocalToken((v) => v + 1)]
  }
  const view: Loadable<T> =
    settled.status === 'ready'
      ? { status: 'ready', data: settled.data }
      : { status: 'error', message: settled.message }
  return [view, () => setLocalToken((v) => v + 1)]
}

function LoadFrame<T>({
  state,
  onRetry,
  empty,
  children,
}: {
  state: Loadable<T>
  onRetry: () => void
  empty: string
  children: (data: T) => React.ReactNode
}) {
  if (state.status === 'idle') {
    return (
      <div className="aw-empty">
        <span className="aw-empty__text">{empty}</span>
      </div>
    )
  }
  if (state.status === 'loading') {
    return (
      <div className="aw-skeleton__stack" aria-hidden="true">
        <div className="aw-skeleton aw-skeleton--line" style={{ width: '40%' }} />
        <div className="aw-skeleton aw-skeleton--card" />
        <div className="aw-skeleton aw-skeleton--line" />
      </div>
    )
  }
  if (state.status === 'error') {
    return (
      <div className="aw-notice aw-notice--error" role="alert">
        <span className="aw-notice__title">读取失败</span>
        <span>{state.message}</span>
        <div className="aw-actionrow">
          <button className="aw-btn aw-btn--small" type="button" onClick={onRetry}>
            重试
          </button>
        </div>
      </div>
    )
  }
  return <>{children(state.data)}</>
}

function readGraphString(value: JsonObject | null, key: string): string | null {
  if (!value) return null
  const entry = value[key]
  return typeof entry === 'string' && entry ? entry : null
}

function DefinitionTab({ job }: { job: JobDetail }) {
  return (
    <>
      <div className="aw-section">
        <div className="aw-artifact__title-row">
          <span className="aw-artifact__title">{job.job_name}</span>
          <span
            className={`aw-statuschip${job.status === 'published' ? ' aw-statuschip--solid' : ''}`}
          >
            {job.status === 'published' ? '已发布' : `${job.status} · 待人工确认`}
          </span>
        </div>
        <div className="aw-metarow">
          <span>版本 v{job.version}</span>
          <span>领域 {job.field_name || job.field}</span>
          <span>职级 {job.level}</span>
          <span>置信度 {job.confidence.toFixed(2)}</span>
          <span>技能 {job.required_skills.length + job.preferred_skills.length}</span>
        </div>
      </div>

      {job.core_responsibilities.length > 0 && (
        <div className="aw-section">
          <span className="aw-section__label">核心职责</span>
          <div className="aw-bullets">
            {job.core_responsibilities.map((item, index) => (
              <div className="aw-bullet" key={index}>
                <span>{item}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {job.required_skills.length > 0 && (
        <div className="aw-section">
          <div className="aw-sectionhead">
            <span className="aw-section__label">必备技能</span>
            <span className="aw-sectionhead__rule" aria-hidden="true" />
            <span className="aw-sectionhead__count">数字 = 证据条数</span>
          </div>
          <div className="aw-skills">
            {job.required_skills.map((skill) => (
              <span className="aw-skill" key={skill.skill_id}>
                {skill.skill_name}
                <span className="aw-skill__count">{skill.evidence_ids.length}</span>
              </span>
            ))}
          </div>
        </div>
      )}

      {job.preferred_skills.length > 0 && (
        <div className="aw-section">
          <span className="aw-section__label">加分技能</span>
          <div className="aw-skills">
            {job.preferred_skills.map((skill) => (
              <span
                className={`aw-skill aw-skill--bonus${
                  skill.evidence_ids.length <= 1 ? ' aw-skill--tentative' : ''
                }`}
                key={skill.skill_id}
              >
                {skill.skill_name}
                <span className="aw-skill__count">
                  {skill.evidence_ids.length <= 1
                    ? `${skill.evidence_ids.length} · 待确认`
                    : skill.evidence_ids.length}
                </span>
              </span>
            ))}
          </div>
        </div>
      )}

      {job.application_scenarios.length > 0 && (
        <div className="aw-section">
          <span className="aw-section__label">典型行业应用场景</span>
          <div className="aw-cardgrid">
            {job.application_scenarios.map((scenario, index) => (
              <div className="aw-minicard" key={index}>
                <span className="aw-minicard__title" title={scenario}>
                  {scenario}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </>
  )
}

/**
 * 1c 全景图谱：直接复用 `features/graphs/GraphCanvas`，而不是另画一个只读文本
 * 列表。画布自带筛选器、逐层展开、节点详情与「表格」视图（关系列表的无障碍
 * 等价物），所以这里不再重复渲染一份技能行。
 */
function GraphTab({
  graph,
  producedAt,
}: {
  graph: JobGraphData
  producedAt: string
}) {
  const { snapshot, droppedNodeCount } = useMemo(
    () => adaptJobGraph(graph, producedAt),
    [graph, producedAt],
  )
  const jobName = readGraphString(graph.job, 'name') ?? '岗位图谱'

  return (
    <>
      <div className="aw-section">
        <div className="aw-artifact__title-row">
          <span className="aw-artifact__title">{jobName}</span>
          <span className="aw-statuschip aw-statuschip--solid">能力图谱</span>
        </div>
        <div className="aw-metarow">
          <span>技能关系 {graph.skills.length}</span>
          <span>证据边 {graph.evidences.length}</span>
          {graph.field && (
            <span>领域 {readGraphString(graph.field, 'name') ?? '—'}</span>
          )}
        </div>
      </div>

      {droppedNodeCount > 0 && (
        <div className="aw-notice" role="status">
          <span className="aw-notice__title">部分节点未纳入画布</span>
          <span>
            有 {droppedNodeCount} 个节点缺少业务标识，无法稳定连边，已从图中排除。
          </span>
        </div>
      )}

      {snapshot.nodes.length <= 1 ? (
        <div className="aw-empty">
          <span className="aw-empty__text">
            该岗位在图谱中还没有技能关系。图谱在岗位图谱生成时写入。
          </span>
        </div>
      ) : (
        <div className="aw-section aw-graphframe">
          <GraphCanvas
            snapshot={snapshot}
            colorMode="technology"
            allowColorModeSwitch
            allowDisclosureModeSwitch
          />
        </div>
      )}
    </>
  )
}

function EvidenceTab({ graph }: { graph: JobGraphData }) {
  if (graph.evidences.length === 0) {
    return (
      <div className="aw-empty">
        <span className="aw-empty__text">
          该岗位当前没有可展示的证据边。证据在岗位图谱构建时写入。
        </span>
      </div>
    )
  }

  return (
    <div className="aw-section">
      <div className="aw-sectionhead">
        <span className="aw-section__label">证据溯源</span>
        <span className="aw-sectionhead__rule" aria-hidden="true" />
        <span className="aw-sectionhead__count">{graph.evidences.length} 条</span>
      </div>
      <div className="aw-changes">
        {graph.evidences.map((edge, index) => {
          // 投影写入的正文字段是 text_span（命中片段）与 source_text（上下文原文），
          // 见 database/neo4j/queries/replace_job_projection.cypher:82-84。
          const text =
            readGraphString(edge.evidence, 'text_span') ??
            readGraphString(edge.evidence, 'source_text')
          const evidenceId = readGraphString(edge.evidence, 'evidence_id')
          const url = readGraphString(edge.evidence, 'url')
          const sourceName =
            readGraphString(edge.source, 'name') ??
            readGraphString(edge.evidence, 'source_type')
          return (
            <div className="aw-change" key={evidenceId ?? index}>
              <span className="aw-change__op" aria-hidden="true">
                ·
              </span>
              <span className="aw-change__body">
                <span className="aw-change__name" title={evidenceId ?? undefined}>
                  {sourceName ?? '未知来源'}
                </span>
                <span className="aw-change__note">{text ?? '（该证据没有正文片段）'}</span>
                {url && (
                  <a
                    className="aw-change__note"
                    href={url}
                    target="_blank"
                    rel="noreferrer noopener"
                  >
                    查看原文 ↗
                  </a>
                )}
              </span>
            </div>
          )
        })}
      </div>
    </div>
  )
}

function ChangesTab({
  evolution,
  selection,
  canDecide,
  onToggle,
}: {
  evolution: JobEvolution
  selection: Record<string, 'approved' | 'rejected'>
  canDecide: boolean
  onToggle: (candidateId: string, decision: 'approved' | 'rejected') => void
}) {
  const added = evolution.events.filter((e) => e.event_type === 'ITEM_ADDED').length
  const removed = evolution.events.filter(
    (e) => e.event_type === 'ITEM_REMOVED',
  ).length
  const modified = evolution.events.length - added - removed
  const pending = evolution.candidates.filter((c) => c.decision === 'pending')

  return (
    <>
      <div className="aw-section">
        <div className="aw-artifact__title-row">
          <span className="aw-artifact__title">{evolution.job_name}</span>
          <span className="aw-statuschip">
            {evolution.ready ? `${evolution.status} · 待人工裁决` : '分析尚未就绪'}
          </span>
        </div>
        <div className="aw-metarow">
          <span>+{added}</span>
          <span>~{modified}</span>
          <span>−{removed}</span>
          {evolution.current_window && (
            <span>
              {evolution.current_window.start} → {evolution.current_window.end}
            </span>
          )}
          {evolution.analysis_version && <span>{evolution.analysis_version}</span>}
        </div>
      </div>

      {evolution.events.length === 0 ? (
        <div className="aw-empty">
          <span className="aw-empty__text">本次分析没有产生能力项变更。</span>
        </div>
      ) : (
        <div className="aw-section">
          <span className="aw-section__label">变更记录</span>
          <div className="aw-changes">
            {evolution.events.map((event) => {
              const op = getEvolutionChangeOp(event.event_type)
              const modifier =
                op === '+' ? 'add' : op === '−' ? 'remove' : 'modify'
              return (
                <div
                  className={`aw-change aw-change--${modifier}`}
                  key={`${event.item_id}:${event.event_type}`}
                >
                  <span className="aw-change__op" aria-hidden="true">
                    {op}
                  </span>
                  <span className="aw-change__body">
                    <span className="aw-change__name">{event.name}</span>
                    <span className="aw-change__note">
                      {getEvolutionEventLabel(event.event_type)} ·{' '}
                      {describeEvolutionEvent(event)}
                    </span>
                  </span>
                  <span className="aw-change__stat">
                    {event.confidence.toFixed(2)}
                  </span>
                </div>
              )
            })}
          </div>
        </div>
      )}

      {pending.length > 0 && (
        <div className="aw-section">
          <div className="aw-sectionhead">
            <span className="aw-section__label">逐项裁决</span>
            <span className="aw-sectionhead__rule" aria-hidden="true" />
            <span className="aw-sectionhead__count">
              {Object.keys(selection).length} / {pending.length}
            </span>
          </div>
          <div className="aw-changes">
            {pending.map((candidate) => {
              const decision = selection[candidate.candidate_id]
              return (
                <div className="aw-change" key={candidate.candidate_id}>
                  <span className="aw-change__op" aria-hidden="true">
                    {decision === 'approved' ? '✓' : decision === 'rejected' ? '×' : '·'}
                  </span>
                  <span className="aw-change__body">
                    <span className="aw-change__name">{candidate.name}</span>
                    <span className="aw-change__note">
                      {getRequirementLevelLabel(candidate.requirement_level)} ·{' '}
                      {candidate.trend_state} · 置信 {candidate.confidence.toFixed(2)}
                      {candidate.publishable ? '' : ' · 未达发布阈值'}
                    </span>
                  </span>
                  <span className="aw-actionrow">
                    <button
                      className={`aw-btn aw-btn--small${decision === 'approved' ? ' aw-btn--primary' : ''}`}
                      type="button"
                      disabled={!canDecide}
                      onClick={() => onToggle(candidate.candidate_id, 'approved')}
                    >
                      采纳
                    </button>
                    <button
                      className={`aw-btn aw-btn--small${decision === 'rejected' ? ' aw-btn--strong' : ''}`}
                      type="button"
                      disabled={!canDecide}
                      onClick={() => onToggle(candidate.candidate_id, 'rejected')}
                    >
                      忽略
                    </button>
                  </span>
                </div>
              )
            })}
          </div>
        </div>
      )}
    </>
  )
}

/** Mirrors `DimensionScores`; unknown keys fall back to their wire name. */
const dimensionLabels: Record<string, string> = {
  required_skills: '必备技能',
  preferred_skills: '加分技能',
  project_experience: '项目经验',
  domain_experience: '领域经验',
}

function MatchTab({ match }: { match: MatchDetail }) {
  const dimensions = Object.entries(match.dimension_scores ?? {}).filter(
    (entry): entry is [string, number] => typeof entry[1] === 'number',
  )
  const overall = Math.round(match.overall_score * 100)

  return (
    <>
      <div className="aw-score">
        <div>
          <span className="aw-section__label">总匹配度</span>
          <div>
            <span className="aw-score__value">{overall}</span>
            <span className="aw-score__unit">%</span>
          </div>
        </div>
        <div className="aw-score__bar">
          <div className="aw-meter">
            <div className="aw-meter__fill" style={{ width: `${overall}%` }} />
          </div>
          <div className="aw-metarow">
            <span>等级 {match.match_level}</span>
            <span>命中 {match.matched_skills.length}</span>
            <span>缺口 {match.missing_skills.length}</span>
            <span>加分 {match.advantage_skills.length}</span>
          </div>
        </div>
      </div>

      {dimensions.length > 0 && (
        <div className="aw-section">
          <span className="aw-section__label">维度匹配</span>
          <div className="aw-dims">
            {dimensions.map(([name, score]) => {
              const percent = Math.round(score * 100)
              const tone =
                percent >= 85
                  ? 'var(--aw-g11)'
                  : percent >= 70
                    ? 'var(--aw-g10)'
                    : percent >= 50
                      ? 'var(--aw-g9)'
                      : 'var(--aw-g6)'
              return (
                <div className="aw-dim" key={name}>
                  <div className="aw-dim__row">
                    <span>{dimensionLabels[name] ?? name}</span>
                    <span className="aw-dim__value">{percent}%</span>
                  </div>
                  <div className="aw-dim__track">
                    <div
                      className="aw-dim__fill"
                      style={{ width: `${percent}%`, background: tone }}
                    />
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      )}

      {match.missing_skills.length > 0 && (
        <div className="aw-section">
          <span className="aw-section__label">技能缺口</span>
          <div className="aw-changes">
            {match.missing_skills.map((skill) => (
              <div className="aw-change aw-change--add" key={skill.skill_id}>
                <span className="aw-change__op" aria-hidden="true">
                  −
                </span>
                <span className="aw-change__body">
                  <span className="aw-change__name">{skill.skill_name}</span>
                  <span className="aw-change__note">{skill.reason}</span>
                </span>
                <span className="aw-change__stat">
                  重要度 {Math.round(skill.importance * 100)}%
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {match.advantage_skills.length > 0 && (
        <div className="aw-section">
          <span className="aw-section__label">加分项</span>
          <div className="aw-skills">
            {match.advantage_skills.map((skill, index) => (
              <span className="aw-skill aw-skill--bonus" key={index}>
                {skill.skill_name}
              </span>
            ))}
          </div>
        </div>
      )}
    </>
  )
}

/**
 * The artifact kinds that link to no entity: an emerging-role analysis run, a
 * JD import task, and a data source.
 *
 * There is no job to open for these, so every job-scoped tab would be empty.
 * Their server-whitelisted `attributes` — counts, status, name — are the whole
 * result, and this view renders exactly those and nothing inferred.
 */
function OutputTab({ artifacts }: { artifacts: AgentRunArtifact[] }) {
  return (
    <div className="aw-section">
      <div className="aw-sectionhead">
        <span className="aw-section__label">本次运行产出</span>
        <span className="aw-sectionhead__rule" aria-hidden="true" />
        <span className="aw-sectionhead__count">{artifacts.length} 项</span>
      </div>
      <div className="aw-cardgrid aw-cardgrid--wide">
        {artifacts.map((artifact) => {
          const rows = describeArtifactAttributes(artifact)
          return (
            <div className="aw-outputcard" key={artifact.invocation_id}>
              <div className="aw-artifact__title-row">
                <span className="aw-artifact__title">
                  {getArtifactKindLabel(artifact.artifact_kind)}
                </span>
                <span className="aw-statuschip">
                  {artifact.tool_name}@{artifact.tool_version}
                </span>
              </div>
              <div className="aw-metarow">
                <span title={artifact.artifact_id}>
                  标识 {artifact.artifact_id}
                </span>
                <span>产出于 {formatClockTime(artifact.produced_at)}</span>
              </div>
              {rows.length === 0 ? (
                <span className="aw-empty__text">
                  该工具本次没有返回可展示的摘要字段。
                </span>
              ) : (
                <div className="aw-toolcard__body" style={{ padding: 0 }}>
                  {rows.map((row) => (
                    <div className="aw-toolcard__row" key={row.key}>
                      <span>{row.label}</span>
                      <span>{row.value}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}

/**
 * The only in-product way to produce a capability-evolution analysis.
 *
 * It writes an analysis run, so it is gated on `catalog.edit` and never
 * reachable from an Agent turn; a role without that permission is told why the
 * control is closed rather than being shown a button that 403s.
 */
function AnalysisTrigger({
  hasResult,
  canDecide,
  isRunning,
  error,
  onRun,
}: {
  hasResult: boolean
  canDecide: boolean
  isRunning: boolean
  error: string | null
  onRun: () => void
}) {
  return (
    <div className="aw-section">
      {error && (
        <div className="aw-notice aw-notice--error" role="alert">
          <span className="aw-notice__title">演化分析启动失败</span>
          <span>{error}</span>
        </div>
      )}
      <div className="aw-actionrow">
        <span className="aw-composer__hint">
          {canDecide
            ? '分析比对最近两个季度的 JD 证据，结果仍需逐项人工裁决后才写入图谱。'
            : '当前角色没有触发能力演化分析的权限。'}
        </span>
        <span className="aw-decisionbar__spacer" />
        <button
          className="aw-btn aw-btn--small"
          type="button"
          disabled={!canDecide || isRunning}
          onClick={onRun}
        >
          {isRunning
            ? '分析中…'
            : hasResult
              ? '重新跑一次演化分析'
              : '跑一次演化分析'}
        </button>
      </div>
    </div>
  )
}

export function ArtifactPanel({
  artifacts,
  isLoadingArtifacts,
  artifactError,
  activeTab,
  hasRun,
  reviewer,
  canDecide,
  onTabChange,
  onRetryArtifacts,
  onAnalyzeEvolution,
  onApproveEvolution,
}: ArtifactPanelProps) {
  const jobId = useMemo(() => findLinkedJobId(artifacts), [artifacts])
  const matchArtifact = useMemo(
    () => findArtifactByKind(artifacts, 'match_report'),
    [artifacts],
  )
  const unlinkedArtifacts = useMemo(
    () => selectUnlinkedArtifacts(artifacts),
    [artifacts],
  )
  const graphArtifact = useMemo(
    () => findArtifactByKind(artifacts, 'job_graph'),
    [artifacts],
  )
  const availableTabs = useMemo(
    () => getAvailableArtifactTabs(artifacts),
    [artifacts],
  )
  const [reloadToken, setReloadToken] = useState(0)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [analysis, setAnalysis] = useState<{
    jobId: string | null
    isRunning: boolean
    error: string | null
  }>({ jobId: null, isRunning: false, error: null })
  const analysisError = analysis.jobId === jobId ? analysis.error : null
  const isAnalyzing = analysis.jobId === jobId && analysis.isRunning

  /**
   * Adjudication belongs to one job/match pair. Scoping the map by that pair
   * makes a switch to another run start from an empty selection without an
   * effect having to reset it.
   */
  const scope = `${jobId ?? ''}|${matchArtifact?.artifact_id ?? ''}`
  const [decisionState, setDecisionState] = useState<{
    scope: string
    selection: Record<string, 'approved' | 'rejected'>
    error: string | null
  }>({ scope, selection: {}, error: null })
  const selection = decisionState.scope === scope ? decisionState.selection : {}
  const decisionError =
    decisionState.scope === scope ? decisionState.error : null

  const loadJob = useCallback(
    (signal: AbortSignal) => getJob(jobId as string, signal),
    [jobId],
  )
  const loadGraph = useCallback(
    (signal: AbortSignal) => getJobGraph(jobId as string, signal),
    [jobId],
  )
  /*
   * 「该岗位还没跑过演化分析」是新工作区里最常见的正常状态，不是故障。
   * 后端用 404 表达它，这里折成 null，由 ChangesTab 渲染空态——否则每一个
   * 有岗位链接的 Run 打开「变更记录」都会看到一条红色读取失败和一个永远
   * 点不通的重试按钮。
   */
  const loadEvolution = useCallback(
    (signal: AbortSignal) =>
      getLatestJobEvolution(jobId as string, signal).catch(
        (error: unknown): JobEvolution | null => {
          if (error instanceof ApiRequestError && error.status === 404) return null
          throw error
        },
      ),
    [jobId],
  )
  const loadMatch = useCallback(
    (signal: AbortSignal) =>
      getMatch(matchArtifact?.artifact_id as string, signal),
    [matchArtifact?.artifact_id],
  )

  const needsJob = activeTab === 'definition' && jobId ? jobId : null
  const needsGraph =
    (activeTab === 'graph' || activeTab === 'evidence') && jobId ? jobId : null
  const needsEvolution = activeTab === 'changes' && jobId ? jobId : null
  const needsMatch =
    activeTab === 'match' && matchArtifact ? matchArtifact.artifact_id : null

  const [job, retryJob] = useLoadable(needsJob, loadJob, reloadToken)
  const [graph, retryGraph] = useLoadable(needsGraph, loadGraph, reloadToken)
  const [evolution, retryEvolution] = useLoadable(
    needsEvolution,
    loadEvolution,
    reloadToken,
  )
  const [match, retryMatch] = useLoadable(needsMatch, loadMatch, reloadToken)

  const evolutionData = evolution.status === 'ready' ? evolution.data : null
  const pendingCandidates =
    evolutionData?.candidates.filter((c) => c.decision === 'pending') ?? []
  const approvedIds = pendingCandidates
    .filter((c) => selection[c.candidate_id] === 'approved')
    .map((c) => c.candidate_id)
  const rejectedIds = pendingCandidates
    .filter((c) => selection[c.candidate_id] === 'rejected')
    .map((c) => c.candidate_id)
  const canCommit =
    canDecide &&
    !isSubmitting &&
    evolutionData !== null &&
    evolutionData.evolution_id !== null &&
    approvedIds.length + rejectedIds.length > 0

  /**
   * `reject` must never carry approvals. Writing a candidate into the graph is
   * irreversible and becomes the next baseline, so a control labelled 驳回 has
   * to submit rejections only — even when the reviewer also ticked 采纳 rows.
   */
  /**
   * The 「能力动态更新」 intent opens on 变更记录, and the Agent only carries the
   * read-only `jobs.evolution.get` tool — so in a workspace that has never been
   * analysed this tab could only ever show an empty state. This is the one
   * control that produces the data, and it is deliberately operator-driven: it
   * writes an analysis run, so no Agent turn reaches it.
   */
  async function runAnalysis() {
    if (!jobId || isAnalyzing) return
    setAnalysis({ jobId, isRunning: true, error: null })
    try {
      await onAnalyzeEvolution(jobId)
      setAnalysis({ jobId, isRunning: false, error: null })
      // Never assume a result: re-read `evolution/latest` and render whatever
      // the server now has, including "still not ready".
      setReloadToken((value) => value + 1)
    } catch (error) {
      setAnalysis({ jobId, isRunning: false, error: analysisMessageOf(error) })
    }
  }

  async function commit(mode: 'approve' | 'reject' | 'all') {
    if (!evolutionData?.evolution_id || !jobId) return
    setIsSubmitting(true)
    setDecisionState({ scope, selection, error: null })
    try {
      await onApproveEvolution({
        jobId,
        evolutionId: evolutionData.evolution_id,
        approvedCandidateIds:
          mode === 'all'
            ? pendingCandidates.map((c) => c.candidate_id)
            : mode === 'approve'
              ? approvedIds
              : [],
        rejectedCandidateIds: mode === 'approve' ? [] : rejectedIds,
        reviewNote: null,
      })
      setDecisionState({ scope, selection: {}, error: null })
      setReloadToken((value) => value + 1)
    } catch (error) {
      setDecisionState({ scope, selection, error: messageOf(error) })
    } finally {
      setIsSubmitting(false)
    }
  }

  const decisionNote = !hasRun
    ? '尚未选择任务。'
    : artifacts.length === 0
      ? 'Agent 只产出草案；本次运行还没有可写入图谱的工件。'
      : evolutionData?.evolution_id
        ? `裁决人 ${reviewer} · 已选 ${approvedIds.length} 采纳 / ${rejectedIds.length} 忽略`
        : '当前工件没有待裁决项；写入图谱的动作只在能力变更分析上开放。'

  return (
    <section className="aw-artifact" aria-label="工件面板">
      {/*
        A row of dead grey tabs reads as a broken control rather than as "this
        run produced nothing", so the row only appears once a Run is loaded.
        Before that the panel says where to start instead.
      */}
      {hasRun ? (
        <div className="aw-artifact__tabs" role="tablist">
          {agentArtifactTabOrder.map((tab) => {
            const enabled = availableTabs.includes(tab)
            return (
              <button
                key={tab}
                role="tab"
                type="button"
                className={`aw-tab${tab === activeTab ? ' is-selected' : ''}`}
                aria-selected={tab === activeTab}
                disabled={!enabled}
                title={
                  enabled
                    ? undefined
                    : `本次运行没有产出${agentArtifactTabLabels[tab]}`
                }
                onClick={() => onTabChange(tab)}
              >
                {agentArtifactTabLabels[tab]}
              </button>
            )
          })}
          <span className="aw-toolcard__spacer" />
        </div>
      ) : (
        <div className="aw-artifact__tabs">
          <span className="aw-label-mono">工件面板</span>
        </div>
      )}

      <div className="aw-artifact__scroll">
        {isLoadingArtifacts && (
          <div className="aw-skeleton__stack" aria-hidden="true">
            <div className="aw-skeleton aw-skeleton--line" style={{ width: '30%' }} />
            <div className="aw-skeleton aw-skeleton--card" />
          </div>
        )}

        {artifactError && (
          <div className="aw-notice aw-notice--error" role="alert">
            <span className="aw-notice__title">工件引用读取失败</span>
            <span>{artifactError}</span>
            <div className="aw-actionrow">
              <button
                className="aw-btn aw-btn--small"
                type="button"
                onClick={onRetryArtifacts}
              >
                重试
              </button>
            </div>
          </div>
        )}

        {!isLoadingArtifacts && !artifactError && artifacts.length === 0 && (
          <div className="aw-empty">
            <span className="aw-empty__text">
              {hasRun
                ? '本次运行还没有产出工件。只读工具不写入任何实体，因此不会出现在这里；等待 Agent 完成一次需要审批的写入操作后，工件会自动出现。'
                : '选择左侧任务或下达一条指令后，Agent 产出的岗位定义、图谱与报告会显示在这里。'}
            </span>
          </div>
        )}

        {artifacts.length > 0 && (
          <>
            <div className="aw-chiprow">
              {artifacts.map((artifact) => (
                <span className="aw-chip" key={artifact.invocation_id}>
                  {getArtifactKindLabel(artifact.artifact_kind)} ·{' '}
                  {artifact.artifact_id}
                </span>
              ))}
            </div>

            {activeTab === 'definition' && (
              <LoadFrame
                state={job}
                onRetry={retryJob}
                empty="本次运行没有关联到岗位。"
              >
                {(data) => <DefinitionTab job={data} />}
              </LoadFrame>
            )}

            {activeTab === 'graph' && (
              <LoadFrame
                state={graph}
                onRetry={retryGraph}
                empty="本次运行没有关联到岗位图谱。"
              >
                {(data) => (
                  <GraphTab
                    graph={data}
                    producedAt={graphArtifact?.produced_at ?? ''}
                  />
                )}
              </LoadFrame>
            )}

            {activeTab === 'evidence' && (
              <LoadFrame
                state={graph}
                onRetry={retryGraph}
                empty="本次运行没有关联到可溯源的岗位。"
              >
                {(data) => <EvidenceTab graph={data} />}
              </LoadFrame>
            )}

            {activeTab === 'changes' && (
              <LoadFrame
                state={evolution}
                onRetry={retryEvolution}
                empty="本次运行没有关联到能力演化分析。"
              >
                {(data) => (
                  <>
                    {data === null ? (
                      <div className="aw-empty">
                        <span className="aw-empty__text">
                          该岗位还没有能力演化分析结果。跑一次能力演化分析后，
                          变更清单与逐项裁决会出现在这里。
                        </span>
                      </div>
                    ) : (
                      <ChangesTab
                        evolution={data}
                        selection={selection}
                        canDecide={canDecide}
                        onToggle={(candidateId, decision) => {
                          const next = { ...selection }
                          if (next[candidateId] === decision) {
                            delete next[candidateId]
                          } else {
                            next[candidateId] = decision
                          }
                          setDecisionState({ scope, selection: next, error: null })
                        }}
                      />
                    )}
                    <AnalysisTrigger
                      hasResult={data !== null}
                      canDecide={canDecide}
                      isRunning={isAnalyzing}
                      error={analysisError}
                      onRun={() => void runAnalysis()}
                    />
                  </>
                )}
              </LoadFrame>
            )}

            {activeTab === 'match' && (
              <LoadFrame
                state={match}
                onRetry={retryMatch}
                empty="本次运行没有产出匹配报告。"
              >
                {(data) => <MatchTab match={data} />}
              </LoadFrame>
            )}

            {activeTab === 'output' && <OutputTab artifacts={unlinkedArtifacts} />}
          </>
        )}

        {decisionError && (
          <div className="aw-notice aw-notice--error" role="alert">
            <span className="aw-notice__title">裁决提交失败</span>
            <span>{decisionError}</span>
          </div>
        )}
      </div>

      <div className="aw-decisionbar">
        <span className="aw-decisionbar__note" title={decisionNote}>
          {decisionNote}
        </span>
        <span className="aw-decisionbar__spacer" />
        <button
          className="aw-btn"
          type="button"
          disabled={!canCommit || rejectedIds.length === 0}
          onClick={() => void commit('reject')}
        >
          驳回所选
        </button>
        <button
          className="aw-btn aw-btn--strong"
          type="button"
          disabled={
            !canDecide ||
            isSubmitting ||
            !evolutionData?.evolution_id ||
            pendingCandidates.length === 0
          }
          onClick={() => void commit('all')}
        >
          全部采纳
        </button>
        <button
          className="aw-btn aw-btn--primary"
          type="button"
          disabled={!canCommit || approvedIds.length === 0}
          onClick={() => void commit('approve')}
        >
          {isSubmitting ? '提交中…' : '采纳并写入图谱'}
        </button>
      </div>
    </section>
  )
}
