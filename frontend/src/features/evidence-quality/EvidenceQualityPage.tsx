import { Fragment, useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  BadgeCheck,
  CircleAlert,
  CircleHelp,
  FileCheck2,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  TriangleAlert,
} from 'lucide-react'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
} from '../../components/workspace/ResourceWorkspace'
import {
  getJob,
  type GeneratedJobQualityScores,
  type JobDetail,
  type JobQualityScores,
  type ReviewStatus,
} from '../jobs/api.ts'
import { getJobEvidenceQuality, getJobQualityReasons } from './api'
import {
  citationStatusLabels,
  claimTypeLabels,
  duplicateClassificationLabels,
  evidenceStatusLabels,
  evidenceStatusTones,
  findingSeverityLabels,
  formatEvidenceDateTime,
  formatEvidenceField,
  formatEvidenceLevel,
  formatEvidenceRatio,
  formatEvidenceScore,
  formatEvidenceSourceType,
  formatRequirementType,
  formatTrustLevel,
  formatJdScore,
  freshnessLabels,
  getFindingDimensionLabel,
  getFindingGuidance,
  getReportAssessmentCoverage,
  getSafeSourceUrl,
  jdQualityMissingDimensionLabels,
  jdQualityStatusLabels,
  jdQualityStatusTones,
  presentJdQualityDimensions,
  presentEvidenceDimensions,
  presentEvidenceQualityError,
  type EvidenceQualityErrorPresentation,
} from './presentation'
import type {
  EvidenceAssessmentStatus,
  EvidenceQualityJobContext,
  EvidenceQualityReport,
  JobQualityContentRelation,
  JobQualityReasonDimensionDetail,
  JobQualityReasonDimensionKey,
  JobQualityReasons,
} from './types'
import './EvidenceQualityPage.css'

type EvidenceQualityPageProps = {
  jobId: string
  onBack: () => void
}

type PageState =
  | { status: 'loading'; requestKey: string }
  | { status: 'success'; requestKey: string; data: EvidenceQualityReport }
  | { status: 'generated'; requestKey: string; data: JobDetail }
  | { status: 'error'; requestKey: string; error: EvidenceQualityErrorPresentation }

function StatusIcon({ status }: { status: EvidenceAssessmentStatus }) {
  if (status === 'reliable') return <BadgeCheck size={18} aria-hidden="true" />
  if (status === 'review_required') return <TriangleAlert size={18} aria-hidden="true" />
  if (status === 'insufficient_evidence') return <CircleAlert size={18} aria-hidden="true" />
  return <CircleHelp size={18} aria-hidden="true" />
}

function AssessmentStatus({ status }: { status: EvidenceAssessmentStatus }) {
  return (
    <span className={`evidence-quality-status evidence-quality-status--${evidenceStatusTones[status]}`}>
      <StatusIcon status={status} />
      {evidenceStatusLabels[status]}
    </span>
  )
}

function JdScoreStatus({
  status,
}: {
  status: JobQualityScores['score_status']
}) {
  const Icon = status === 'scored'
    ? BadgeCheck
    : status === 'not_assessed'
      ? CircleHelp
      : TriangleAlert
  const tone = jdQualityStatusTones[status]

  return (
    <span className={`evidence-quality-status evidence-quality-status--${tone}`}>
      <Icon size={18} aria-hidden="true" />
      {jdQualityStatusLabels[status]}
    </span>
  )
}

const observedStatusLabels: Record<JobQualityScores['observed_status'], string> = {
  active: '在招',
  inactive: '未在招',
  closed: '已关闭',
  unknown: '未知',
}

const jobStatusLabels: Record<ReviewStatus, string> = {
  draft: '草稿',
  needs_review: '待审核',
  approved: '已批准',
  rejected: '已驳回',
  published: '已发布',
  archived: '已归档',
}

function formatScoreField(
  field: string | null | undefined,
  fieldName: string | null | undefined,
): string {
  const normalizedField = field?.trim() ?? ''
  const normalizedName = fieldName?.trim() ?? ''
  const candidate = normalizedName && normalizedName !== normalizedField
    ? normalizedName
    : normalizedField
  if (!candidate) return '未提供'

  const formatted = formatEvidenceField(candidate)
  return formatted !== candidate || /[\u3400-\u9fff]/u.test(candidate)
    ? formatted
    : '未提供'
}

function formatScoreLevel(value: string | null | undefined): string {
  if (!value) return '未提供'
  const formatted = formatEvidenceLevel(value)
  return formatted === value ? '未提供' : formatted
}

function formatScoreStatus(value: string | null | undefined): string {
  return value ? jobStatusLabels[value as ReviewStatus] ?? '未提供' : '未提供'
}

const jdReasonSeverityLabels = {
  info: '提示',
  minor: '轻微问题',
  major: '主要问题',
  critical: '严重问题',
} as const

const jdReasonSourceLabels = {
  rule: '规则',
  llm: '模型评估',
  status_classifier: '状态判断',
  human: '人工复核',
} as const

const jdContentRelationLabels = {
  UNIQUE_WITHIN_CORPUS: '跨源未见复用',
  EXACT_CONTENT_DUPLICATE: '核心内容完全一致',
  SAME_POSTING_REPOST: '同岗位重复发布',
  REVISION_OF: '内容修订关系',
  TEMPLATE_SIMILAR_TO: '同企业内容复用',
  CONTENT_DERIVED_FROM_CANDIDATE: '跨岗位内容复用',
  UNRELATED: '无关内容',
  INCONCLUSIVE: '高相似但方向未定',
} as const

const jdContentRelationDirectionLabels = {
  current_is_source: '当前 JD 发布时间更早',
  current_is_derived: '当前 JD 发布时间更晚',
  undirected: '无法确认来源方向',
} as const

function JdContentRelationPosting({
  label,
  relation,
  side,
}: {
  label: string
  relation: JobQualityContentRelation
  side: 'current' | 'counterpart'
}) {
  const posting = relation[side]
  const evidence = side === 'current'
    ? relation.current_evidence
    : relation.counterpart_evidence
  const safeSourceUrl = getSafeSourceUrl(posting.source_url)
  const sourceTypeLabel = formatEvidenceSourceType(posting.source_type)

  return (
    <section className="jd-content-relation__posting" aria-label={label}>
      <span className="jd-content-relation__posting-label">{label}</span>
      <strong>{posting.title}</strong>
      {posting.company && <small>{posting.company}</small>}
      <dl>
        <div>
          <dt>来源</dt>
          <dd>
            {safeSourceUrl ? (
              <a href={safeSourceUrl} target="_blank" rel="noopener noreferrer">
                {posting.source_name}
              </a>
            ) : posting.source_name}
            {sourceTypeLabel !== posting.source_name && <small>{sourceTypeLabel}</small>}
          </dd>
        </div>
        <div>
          <dt>发布时间</dt>
          <dd>{formatEvidenceDateTime(posting.published_at)}</dd>
        </div>
        <div>
          <dt>采集时间</dt>
          <dd>{formatEvidenceDateTime(posting.collected_at)}</dd>
        </div>
      </dl>
      {evidence.length > 0 ? (
        <div className="jd-content-relation__evidence">
          <span>匹配原文</span>
          {evidence.map((item, index) => (
            <blockquote key={`${side}-${index}`}>{item.text}</blockquote>
          ))}
        </div>
      ) : (
        <p className="jd-score-panel__reason-muted">未返回可展示的匹配原文。</p>
      )}
    </section>
  )
}

function JdContentRelations({
  detail,
}: {
  detail: JobQualityReasonDimensionDetail
}) {
  return (
    <section className="jd-content-relations" aria-label="跨源内容复用证据">
      <div className="jd-content-relations__heading">
        <div>
          <strong>跨源内容复用证据</strong>
          <p>同一数据源内的重复、重发和版本记录只做去重治理，不判定为内容复用风险。</p>
        </div>
        <span>{detail.relation_total} 组</span>
      </div>
      {detail.relations.length === 0 ? (
        <p className="jd-score-panel__reason-muted">本次语料快照未检出可展示的跨数据源高相似关系。</p>
      ) : (
        <div className="jd-content-relations__list">
          {detail.relations.map((relation, index) => (
            <article
              className="jd-content-relation"
              key={`${relation.counterpart.source_name}-${relation.counterpart.title}-${index}`}
            >
              <div className="jd-content-relation__heading">
                <div>
                  <strong>{jdContentRelationLabels[relation.relation_type]}</strong>
                  <span>{jdContentRelationDirectionLabels[relation.direction]}</span>
                </div>
                <span>{relation.status === 'auto_supported' ? '规则已支持' : '来源方向未确认'}</span>
              </div>
              <p>{relation.explanation}</p>
              <dl className="jd-content-relation__metrics">
                <div><dt>匹配片段占比</dt><dd>{formatEvidenceRatio(relation.copied_span_ratio)}</dd></div>
                <div><dt>5-gram 重合</dt><dd>{formatEvidenceRatio(relation.ngram_jaccard)}</dd></div>
                <div><dt>语义召回</dt><dd>{formatEvidenceRatio(relation.semantic_similarity)}</dd></div>
                <div><dt>时间方向置信度</dt><dd>{formatEvidenceRatio(relation.chronology_confidence)}</dd></div>
                <div><dt>模板内容占比</dt><dd>{formatEvidenceRatio(relation.template_overlap_ratio)}</dd></div>
                <div><dt>方向性复用风险</dt><dd>{formatJdScore(relation.directional_derivation_risk_score)}</dd></div>
              </dl>
              <div className="jd-content-relation__comparison">
                <JdContentRelationPosting label="当前 JD" relation={relation} side="current" />
                <JdContentRelationPosting label="对照 JD" relation={relation} side="counterpart" />
              </div>
            </article>
          ))}
        </div>
      )}
      {detail.relation_has_more && (
        <p className="jd-score-panel__reason-muted">还有更多跨源关系，本次仅显示当前页。</p>
      )}
    </section>
  )
}

type JdReasonDetailCacheEntry = {
  cacheKey: string
  detail: JobQualityReasonDimensionDetail
}

type JdReasonPanelState = {
  requestKey: string
  summary: JobQualityReasons | null
  error: string | null
}

function JdScorePanel({
  jobId,
  report,
  scores,
  compact = false,
}: {
  jobId: string
  report: EvidenceQualityReport
  scores: JobQualityScores | null | undefined
  compact?: boolean
}) {
  const scoreEvaluationId = scores?.snapshot_evaluation_id ?? null
  const reasonRequestKey = `${jobId}:${scoreEvaluationId ?? 'none'}`
  const [reasonState, setReasonState] = useState<JdReasonPanelState>(() => ({
    requestKey: reasonRequestKey,
    summary: null,
    error: null,
  }))
  const [expandedDimension, setExpandedDimension] = useState<JobQualityReasonDimensionKey | null>(null)
  const [detailsByDimension, setDetailsByDimension] = useState<
    Partial<Record<JobQualityReasonDimensionKey, JdReasonDetailCacheEntry>>
  >({})
  const [loadingDimension, setLoadingDimension] = useState<JobQualityReasonDimensionKey | null>(null)
  const detailRequestRef = useRef<AbortController | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    detailRequestRef.current?.abort()
    detailRequestRef.current = null

    void getJobQualityReasons(jobId, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) {
          setReasonState({ requestKey: reasonRequestKey, summary: data, error: null })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setReasonState({
            requestKey: reasonRequestKey,
            summary: null,
            error: error instanceof Error ? error.message : '评分原因暂时无法读取。',
          })
        }
      })

    return () => {
      controller.abort()
      detailRequestRef.current?.abort()
    }
  }, [jobId, reasonRequestKey])

  const isCurrentJobState = reasonState.requestKey === reasonRequestKey
  const reasonSummary = isCurrentJobState ? reasonState.summary : null
  const reasonError = isCurrentJobState ? reasonState.error : null
  const visibleExpandedDimension = isCurrentJobState ? expandedDimension : null
  const visibleLoadingDimension = isCurrentJobState ? loadingDimension : null
  const dimensions = presentJdQualityDimensions(scores)
  const overallScore = scores?.jd_overall_score ?? null
  const snapshotScore = scores?.jd_snapshot_quality_score ?? null
  const headlineScore = overallScore ?? snapshotScore
  const headlineLabel = overallScore === null && snapshotScore !== null
    ? 'JD 快照分'
    : 'JD 综合分'
  const scoreStatus = scores?.score_status ?? 'not_assessed'
  const context: EvidenceQualityJobContext | undefined = report.job_context
  const reasonCacheBase = reasonSummary
    ? `${reasonSummary.job_version_id}:${reasonSummary.evaluation_id ?? 'none'}`
    : null

  const loadDimensionDetail = (dimension: JobQualityReasonDimensionKey) => {
    if (isCurrentJobState && expandedDimension === dimension) {
      detailRequestRef.current?.abort()
      setExpandedDimension(null)
      setLoadingDimension(null)
      return
    }

    setExpandedDimension(dimension)
    const cached = detailsByDimension[dimension]
    if (cached && reasonCacheBase && cached.cacheKey === reasonCacheBase) return

    detailRequestRef.current?.abort()
    const controller = new AbortController()
    detailRequestRef.current = controller
    setLoadingDimension(dimension)

    void getJobQualityReasons(jobId, {
      dimension,
      limit: 10,
      offset: 0,
      includeEvidence: true,
      signal: controller.signal,
    })
      .then((data) => {
        if (controller.signal.aborted) return
        if (data.detail) {
          setDetailsByDimension((current) => ({
            ...current,
            [dimension]: {
              cacheKey: `${data.job_version_id}:${data.evaluation_id ?? 'none'}`,
              detail: data.detail,
            },
          }))
        }
        setLoadingDimension(null)
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setLoadingDimension(null)
          setReasonState({
            requestKey: reasonRequestKey,
            summary: reasonSummary,
            error: error instanceof Error ? error.message : '评分原因暂时无法读取。',
          })
        }
      })
  }

  return (
    <section className="jd-score-panel" aria-labelledby="jd-score-heading">
      <div className="jd-score-panel__summary">
        <div className="evidence-quality-section-heading">
          <div>
            <span className="jd-score-panel__eyebrow">JD 质量模型</span>
            <h2 id="jd-score-heading">JD 综合评分</h2>
          </div>
          <JdScoreStatus status={scoreStatus} />
        </div>

        <div
          className="jd-score-panel__headline"
          aria-label={`${headlineLabel} ${formatJdScore(headlineScore)}`}
        >
          <span className="jd-score-panel__headline-label">{headlineLabel}</span>
          <div className="jd-score-panel__headline-value">
            <strong>{formatJdScore(headlineScore)}</strong>
            <span>/ 100</span>
          </div>
        </div>
        <p className="jd-score-panel__interpretation">
          {scores
            ? scoreStatus === 'expired'
              ? '综合分已过期，分项结果仍可复核。'
              : scoreStatus === 'partial'
                ? `缺少${scores.missing_dimensions.map((dimension) => jdQualityMissingDimensionLabels[dimension]).join('、')}数据，综合分暂不生成。`
                : '五维分数齐全，可用于后续抽取与治理。'
            : '尚无可用评分。'}
        </p>

        <dl className="jd-score-panel__meta">
          <div>
            <dt>领域</dt>
            <dd>{formatScoreField(context?.field ?? report.scope.field, context?.field_name)}</dd>
          </div>
          <div>
            <dt>层级</dt>
            <dd>{formatScoreLevel(context?.level ?? report.scope.level)}</dd>
          </div>
          <div>
            <dt>状态</dt>
            <dd>{formatScoreStatus(context?.status)}</dd>
          </div>
          <div>
            <dt>发布时间</dt>
            <dd>
              <time dateTime={context?.published_at ?? undefined}>
                {formatEvidenceDateTime(context?.published_at ?? null)}
              </time>
            </dd>
          </div>
          <div>
            <dt>更新时间</dt>
            <dd>
              <time dateTime={context?.updated_at ?? undefined}>
                {formatEvidenceDateTime(context?.updated_at ?? null)}
              </time>
            </dd>
          </div>
          <div>
            <dt>静态快照分</dt>
            <dd>{formatJdScore(scores?.jd_snapshot_quality_score)}</dd>
          </div>
          <div>
            <dt>评分时间</dt>
            <dd>{formatEvidenceDateTime(scores?.score_as_of ?? null)}</dd>
          </div>
          <div>
            <dt>有效至</dt>
            <dd>{formatEvidenceDateTime(scores?.valid_until ?? null)}</dd>
          </div>
          <div>
            <dt>岗位状态观察</dt>
            <dd>{scores ? observedStatusLabels[scores.observed_status] : '未提供'}</dd>
          </div>
        </dl>
      </div>

      <div className="jd-score-panel__breakdown">
        <div className="jd-score-panel__breakdown-heading">
          <h3>评分构成</h3>
          {!compact && <p>综合分权重固定为 20% / 30% / 20% / 15% / 15%。</p>}
        </div>
        <div className="jd-score-panel__dimensions" role="list">
          {dimensions.map((dimension) => {
            const summary = reasonSummary?.dimensions.find(
              (item) => item.key === dimension.reasonKey,
            )
            const isExpanded = visibleExpandedDimension === dimension.reasonKey
            const cached = detailsByDimension[dimension.reasonKey]
            const detail = cached && reasonCacheBase && cached.cacheKey === reasonCacheBase
              ? cached.detail
              : null
            const detailId = `jd-quality-reason-${dimension.reasonKey}`

            return (
              <div className="jd-score-panel__dimension" key={dimension.key} role="listitem">
                <button
                  className="jd-score-panel__dimension-toggle"
                  type="button"
                  aria-expanded={isExpanded}
                  aria-controls={detailId}
                  onClick={() => loadDimensionDetail(dimension.reasonKey)}
                >
                  <span className="jd-score-panel__dimension-name">
                    <strong>{dimension.label}</strong>
                    <span>{dimension.weight}</span>
                  </span>
                  <strong className="jd-score-panel__dimension-value">
                    {formatJdScore(dimension.value)}
                  </strong>
                  <span className="jd-score-panel__dimension-action">
                    {isExpanded ? '收起评分原因' : '查看评分原因'}
                  </span>
                </button>
              <div className="jd-score-panel__meter-wrap">
                <div
                  className="jd-score-panel__meter"
                  role="progressbar"
                  aria-label={`${dimension.label} ${formatJdScore(dimension.value)}`}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  {...(dimension.value === null
                    ? { 'aria-valuetext': '未评分' }
                    : { 'aria-valuenow': dimension.value })}
                >
                  <span style={{ inlineSize: `${dimension.value ?? 0}%` }} />
                </div>
                <small>{summary?.summary ?? dimension.description}</small>
              </div>
                {isExpanded && (
                  <div
                    className="jd-score-panel__reason-detail"
                    id={detailId}
                    role="region"
                    aria-label={`${dimension.label}评分原因`}
                  >
                    {visibleLoadingDimension === dimension.reasonKey && (
                      <p className="jd-score-panel__reason-muted">正在加载评分原因与证据原文…</p>
                    )}
                    {visibleLoadingDimension !== dimension.reasonKey && detail && (
                      <>
                        <p className="jd-score-panel__reason-summary">{detail.summary}</p>
                        <div className="jd-score-panel__subscores" aria-label={`${dimension.label}子项评分`}>
                          {detail.subscores.map((subscore) => (
                            <div key={subscore.key}>
                              <span>{subscore.label}</span>
                              <strong>{formatJdScore(subscore.score)}</strong>
                              <small>{subscore.weight}%</small>
                            </div>
                          ))}
                        </div>
                        {detail.key === 'content_independence' && (
                          <JdContentRelations detail={detail} />
                        )}
                        {detail.findings.length === 0 ? (
                          <p className="jd-score-panel__reason-muted">该维度没有需要单独说明的问题项。</p>
                        ) : (
                          <div className="jd-score-panel__findings">
                            {detail.findings.map((finding) => (
                              <article key={finding.finding_id}>
                                <div className="jd-score-panel__finding-heading">
                                  <strong>{jdReasonSeverityLabels[finding.severity]}</strong>
                                  <span>{jdReasonSourceLabels[finding.source]}</span>
                                </div>
                                <p>{finding.detail}</p>
                                {finding.remediation && (
                                  <small>建议：{finding.remediation}</small>
                                )}
                                {finding.evidence.length > 0 ? (
                                  <div className="jd-score-panel__finding-evidence">
                                    <span>证据原文</span>
                                    {finding.evidence.map((evidence, index) => (
                                      <blockquote key={`${finding.finding_id}-${index}`}>
                                        {evidence.text}
                                      </blockquote>
                                    ))}
                                  </div>
                                ) : finding.evidence_available ? (
                                  <small className="jd-score-panel__reason-muted">该原因有证据引用，但暂未返回可展示原文。</small>
                                ) : null}
                              </article>
                            ))}
                          </div>
                        )}
                        {detail.has_more && (
                          <p className="jd-score-panel__reason-muted">还有更多原因项，可继续展开查看。</p>
                        )}
                      </>
                    )}
                    {visibleLoadingDimension !== dimension.reasonKey && !detail && (
                      <p className="jd-score-panel__reason-muted">
                        {reasonError ?? '当前没有可展示的评分原因。'}
                      </p>
                    )}
                  </div>
                )}
            </div>
            )
          })}
        </div>
        {reasonError && !visibleExpandedDimension && (
          <p className="jd-score-panel__reason-muted">评分原因暂时无法读取。</p>
        )}
      </div>
    </section>
  )
}

function GeneratedJobScorePanel({ job }: { job: JobDetail }) {
  const quality: GeneratedJobQualityScores | null = job.generated_quality
  const basis = quality?.generation_basis
  const direction = basis?.direction ?? readLegacyGeneratedDirection(job.change_reason)
  const metrics = quality?.metrics
  const dimensions = quality ? [
    { label: '综合评分', value: quality.overall_score },
    { label: '内容完整度', value: quality.content_detail_score },
    { label: '技能结构', value: quality.skill_profile_score },
    { label: '方向匹配', value: quality.direction_alignment_score },
  ] : []
  const allSkills = [...job.required_skills, ...job.preferred_skills]
  const responsibilityCount = metrics?.responsibility_count ?? job.core_responsibilities.length
  const scenarioCount = metrics?.scenario_count ?? job.application_scenarios.length
  const requiredSkillCount = metrics?.required_skill_count ?? job.required_skills.length
  const preferredSkillCount = metrics?.preferred_skill_count ?? job.preferred_skills.length
  const skillCategoryCount = metrics?.skill_category_count
    ?? new Set(allSkills.map((skill) => skill.category)).size

  return (
    <div className="generated-quality-view">
      <section className="generated-quality-summary" aria-labelledby="generated-quality-score-heading">
        <div className="generated-quality-summary__heading">
          <div>
            <span className="generated-quality-badge">
              <Sparkles size={15} aria-hidden="true" />
              AI 生成
            </span>
            <h2 id="generated-quality-score-heading">评分结果</h2>
          </div>
          <p>{quality
            ? '从内容、技能和目标方向三个方面检查岗位是否完整清晰。'
            : '该岗位尚未生成质量评分，下方仍可查看生成依据。'}</p>
        </div>
        {quality ? (
          <div className="generated-quality-scores" role="list" aria-label="生成岗位评分">
            {dimensions.map((dimension) => (
              <div className="generated-quality-score-item" key={dimension.label} role="listitem">
                <span>{dimension.label}</span>
                <strong>{formatJdScore(dimension.value)}</strong>
                <div
                  className="generated-quality-score-meter"
                  role="progressbar"
                  aria-label={`${dimension.label} ${formatJdScore(dimension.value)}`}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={dimension.value}
                >
                  <span style={{ inlineSize: `${Math.min(100, Math.max(0, dimension.value))}%` }} />
                </div>
              </div>
            ))}
          </div>
        ) : (
          <p className="generated-quality-summary__empty">尚未评分</p>
        )}
      </section>

      <section className="generated-quality-reasons" aria-labelledby="generated-quality-reasons-heading">
        <div className="evidence-quality-section-heading">
          <div>
            <h2 id="generated-quality-reasons-heading">为什么这样生成</h2>
          </div>
        </div>
        <dl className="generated-quality-reason-list">
          {direction && (
            <div>
              <dt>目标方向</dt>
              <dd>{direction}</dd>
            </div>
          )}
          {basis?.summary && (
            <div>
              <dt>生成说明</dt>
              <dd>{basis.summary}</dd>
            </div>
          )}
          <div>
            <dt>岗位结构</dt>
            <dd>
              由 {responsibilityCount} 项核心职责和 {scenarioCount} 个应用场景组成，明确岗位的工作范围。
            </dd>
          </div>
          <div>
            <dt>技能配置</dt>
            <dd>
              包含 {requiredSkillCount} 项必备技能、{preferredSkillCount} 项加分技能，覆盖 {skillCategoryCount} 类能力。
            </dd>
          </div>
          {metrics && (
            <div>
              <dt>方向匹配</dt>
              <dd>
                岗位内容覆盖目标方向的 {Math.round(metrics.direction_term_coverage * 100)}%，方向相关技能占 {Math.round(metrics.direction_aligned_skill_ratio * 100)}%。
              </dd>
            </div>
          )}
          {basis && basis.reference_job_names.length > 0 && (
            <div>
              <dt>参考岗位</dt>
              <dd>{basis.reference_job_names.join('、')}</dd>
            </div>
          )}
        </dl>
      </section>

      {basis && basis.skill_rationales.length > 0 && (
        <section className="generated-quality-skills" aria-labelledby="generated-quality-skills-heading">
          <div className="evidence-quality-section-heading">
            <div>
              <h2 id="generated-quality-skills-heading">技能选择</h2>
            </div>
            <span>{basis.skill_rationales.length} 项</span>
          </div>
          <div className="generated-quality-skill-list" role="list">
            {basis.skill_rationales.map((skill) => (
              <article className="generated-quality-skill" key={`${skill.name}-${skill.requirement_type}`} role="listitem">
                <div className="generated-quality-skill__name">
                  <strong>{skill.name}</strong>
                  <span>{skill.requirement_type === 'required' ? '必备' : '加分'}</span>
                </div>
                <p>{skill.reason}</p>
              </article>
            ))}
          </div>
        </section>
      )}
    </div>
  )
}

function readLegacyGeneratedDirection(changeReason: string | null): string | null {
  const prefix = '自然语言岗位生成直接发布 ['
  if (!changeReason?.startsWith(prefix)) return null
  const separatorIndex = changeReason.indexOf(']:')
  if (separatorIndex < 0) return null
  return changeReason.slice(separatorIndex + 2).trim() || null
}

export function EvidenceQualityPage({
  jobId,
  onBack,
}: EvidenceQualityPageProps) {
  const [requestVersion, setRequestVersion] = useState(0)
  const currentRequestKey = `${jobId}:${requestVersion}`
  const [state, setState] = useState<PageState>(() => ({
    status: 'loading',
    requestKey: currentRequestKey,
  }))
  const requestSequenceRef = useRef(0)

  useEffect(() => {
    const controller = new AbortController()
    const requestSequence = requestSequenceRef.current + 1
    requestSequenceRef.current = requestSequence
    const requestKey = `${jobId}:${requestVersion}`

    void (async () => {
      const job = await getJob(jobId, controller.signal)
      if (
        controller.signal.aborted
        || requestSequenceRef.current !== requestSequence
      ) return

      if (
        job.generated_quality
        || readLegacyGeneratedDirection(job.change_reason)
      ) {
        setState({ status: 'generated', requestKey, data: job })
        return
      }

      const data = await getJobEvidenceQuality(jobId, controller.signal)
      if (
        !controller.signal.aborted
        && requestSequenceRef.current === requestSequence
      ) {
        setState({ status: 'success', requestKey, data })
      }
    })()
      .catch((error: unknown) => {
        if (
          !controller.signal.aborted
          && requestSequenceRef.current === requestSequence
        ) {
          setState({
            status: 'error',
            requestKey,
            error: presentEvidenceQualityError(error),
          })
        }
      })

    return () => controller.abort()
  }, [jobId, requestVersion])

  const visibleState: PageState = state.requestKey === currentRequestKey
    ? state
    : { status: 'loading', requestKey: currentRequestKey }
  const report = visibleState.status === 'success' ? visibleState.data : null
  const generatedJob = visibleState.status === 'generated' ? visibleState.data : null
  const isFallbackReport = report?.report_mode === 'job_detail_fallback'
  const dimensions = report ? presentEvidenceDimensions(report) : []
  const evidenceExcerpts = report
    ? [...new Map(report.evidence_excerpts.map((excerpt) => [excerpt.evidence_id, excerpt])).values()]
    : []
  const evidenceBySegment = new Map(
    evidenceExcerpts.map((excerpt) => [excerpt.segment_id, excerpt]),
  )
  const fallbackClaimEvidence = report && isFallbackReport
    ? report.claim_support.map((claim) => ({
      claim,
      excerpts: [...new Map(
        claim.valid_segment_ids
          .map((segmentId) => evidenceBySegment.get(segmentId))
          .filter((excerpt) => excerpt !== undefined)
          .map((excerpt) => [excerpt.evidence_id, excerpt]),
      ).values()],
    }))
    : []

  return (
    <section
      className="resource-page evidence-quality-page"
      aria-labelledby="evidence-quality-heading"
    >
      <ResourcePageHeader
        icon={ShieldCheck}
        headingId="evidence-quality-heading"
        eyebrow="JD 评分"
        title={report || generatedJob
          ? `${report?.job_name ?? generatedJob?.job_name}的 JD 评分`
          : '岗位 JD 评分'}
        actions={(
          <button className="rw-button evidence-quality-back" type="button" onClick={onBack}>
            <ArrowLeft size={17} aria-hidden="true" />
            返回岗位详情
          </button>
        )}
      />

      {visibleState.status === 'loading' && (
        <ResourceFeedback tone="loading" title="正在读取 JD 评分与证据对照">
          正在读取岗位评分和证据原文。
        </ResourceFeedback>
      )}

      {visibleState.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title={visibleState.error.title}
          action={visibleState.error.retryable ? (
            <button
              className="rw-button"
              type="button"
              onClick={() => setRequestVersion((version) => version + 1)}
            >
              <RefreshCw size={16} aria-hidden="true" />
              重新加载
            </button>
          ) : undefined}
        >
          <p>{visibleState.error.message}</p>
          {!visibleState.error.retryable && (
            <button className="rw-button rw-button--quiet" type="button" onClick={onBack}>
              关闭并返回岗位详情
            </button>
          )}
        </ResourceFeedback>
      )}

      {report && (
        <>
          <JdScorePanel
            jobId={jobId}
            report={report}
            scores={report.jd_quality}
            compact={isFallbackReport}
          />

          {isFallbackReport ? (
            <section className="evidence-quality-section" aria-labelledby="evidence-originals-heading">
              <div className="evidence-quality-section-heading">
                <div>
                  <h2 id="evidence-originals-heading">证据原文</h2>
                </div>
                <span>{evidenceExcerpts.length} 个片段</span>
              </div>
              {fallbackClaimEvidence.length === 0 ? (
                <ResourceEmpty
                  headingLevel={3}
                  title="暂无证据原文"
                  description="当前岗位没有返回可展示的证据原文。"
                />
              ) : (
                <div className="evidence-quality-claim-pairs" aria-label="事实与证据对应关系">
                  {fallbackClaimEvidence.map(({ claim, excerpts }) => (
                    <article className="evidence-quality-claim-pair" key={claim.claim_id}>
                      <div className="evidence-quality-claim-pair__claim">
                        <span>{claimTypeLabels[claim.claim_type]}</span>
                        {claim.requirement_type && (
                          <small>{formatRequirementType(claim.requirement_type)}</small>
                        )}
                        <strong>
                          {claim.claim_type === 'field'
                            ? formatEvidenceField(claim.text)
                            : claim.claim_type === 'level'
                              ? formatEvidenceLevel(claim.text)
                              : claim.text || '未提供文本'}
                        </strong>
                      </div>
                      <div className="evidence-quality-claim-pair__evidence">
                        {excerpts.length === 0 ? (
                          <span className="evidence-quality-claim-pair__empty">暂无对应证据原文</span>
                        ) : (
                          excerpts.map((excerpt) => (
                            <blockquote key={excerpt.evidence_id}>
                              {excerpt.source_text || excerpt.text_span}
                            </blockquote>
                          ))
                        )}
                      </div>
                    </article>
                  ))}
                </div>
              )}
            </section>
          ) : (
            <>
          <div className="evidence-quality-comparison-intro">
            <h2>证据对照</h2>
          </div>

          <div className="evidence-quality-workspace">
            <section className="evidence-quality-overview" aria-labelledby="quality-overview-heading">
              <div className="evidence-quality-overview__summary">
                <div className="evidence-quality-section-heading">
                  <div>
                    <h2 id="quality-overview-heading">证据对照结论</h2>
                    <p>{report.summary.headline}</p>
                    <p>{report.summary.source_statement}</p>
                  </div>
                  <AssessmentStatus status={report.status} />
                </div>
                <dl className="evidence-quality-scope">
                  <div>
                    <dt>领域 / 层级</dt>
                    <dd>{formatEvidenceField(report.scope.field) || '未提供'} / {formatEvidenceLevel(report.scope.level) || '未提供'}</dd>
                  </div>
                  <div>
                    <dt>对照岗位（不含当前）</dt>
                    <dd>{report.scope.peer_job_count} 个岗位</dd>
                  </div>
                  <div>
                    <dt>评估文档</dt>
                    <dd>{report.scope.evaluated_document_count} / {report.scope.document_count} 份</dd>
                  </div>
                  <div>
                    <dt>评估来源 / 全部来源</dt>
                    <dd>{report.scope.evaluated_source_count} / {report.scope.source_count} 个</dd>
                  </div>
                  <div>
                    <dt>生成时间</dt>
                    <dd>{formatEvidenceDateTime(report.generated_at)}</dd>
                  </div>
                  <div>
                    <dt>评估覆盖</dt>
                    <dd>{getReportAssessmentCoverage(report)}</dd>
                  </div>
                </dl>
              </div>
              <div
                className="evidence-quality-score"
                aria-label={`证据策略分 ${formatEvidenceScore(report.overall_score)}`}
              >
                <span>证据策略分</span>
                <strong>{formatEvidenceScore(report.overall_score)}</strong>
                <p>{report.policy.score_interpretation}</p>
                <small>该分数衡量证据覆盖与治理策略执行，不是事实正确率。</small>
              </div>
            </section>

            <aside className="evidence-quality-boundary" aria-label="核验边界">
                <FileCheck2 size={19} aria-hidden="true" />
                <div>
                  <strong>尚未进行语义核验</strong>
                  <p>引用完整不等于事实正确，仍需结合原文复核。</p>
                </div>
            </aside>

            {dimensions.length > 0 && (
              <section className="evidence-quality-section" aria-labelledby="quality-dimensions-heading">
                <div className="evidence-quality-section-heading">
                  <div>
                    <h2 id="quality-dimensions-heading">证据对照维度</h2>
                  </div>
                </div>
                <div className="evidence-quality-dimensions" role="list">
                  {dimensions.map((dimension) => (
                    <article className="evidence-quality-dimension" key={dimension.key} role="listitem">
                      <div className="evidence-quality-dimension__name">
                        <h3>{dimension.label}</h3>
                        <AssessmentStatus status={dimension.status} />
                      </div>
                      <strong className="evidence-quality-dimension__score">
                        {dimension.keyValue}
                      </strong>
                      <p>{dimension.summary}</p>
                      <dl>
                        {dimension.metrics.map((metric) => (
                          <div key={metric.label}><dt>{metric.label}</dt><dd>{metric.value}</dd></div>
                        ))}
                      </dl>
                    </article>
                  ))}
                </div>
              </section>
            )}

          <section className="evidence-quality-section" aria-labelledby="claim-support-heading">
            <div className="evidence-quality-section-heading">
              <div>
                <h2 id="claim-support-heading">原子事实支持清单</h2>
                <p>覆盖标题、领域、层级、定义、职责、技能和场景。引用完整性不代表已完成事实核验。</p>
              </div>
              <span>{report.claim_support.length} 条 · {evidenceExcerpts.length} 个片段</span>
            </div>
            {evidenceExcerpts.length > 0 && (
              <div className="evidence-quality-originals" aria-label="证据原文">
                <div className="evidence-quality-originals__heading">
                  <strong>证据原文</strong>
                  <span>{evidenceExcerpts.length} 个片段</span>
                </div>
                <ul>
                  {evidenceExcerpts.map((excerpt) => (
                    <li key={excerpt.evidence_id}>
                      <blockquote>{excerpt.source_text || excerpt.text_span}</blockquote>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {report.claim_support.length === 0 ? (
              <ResourceEmpty
                headingLevel={3}
                title="暂无可检查的原子事实"
                description="当前岗位版本没有返回原子事实支持记录，引用完整性尚不可评估。"
              />
            ) : (
              <div className="evidence-quality-table-wrap">
                <table className="evidence-quality-table evidence-quality-table--claims">
                  <thead>
                    <tr>
                      <th scope="col">原子事实</th>
                      <th scope="col">引用完整性</th>
                      <th scope="col">引用计数</th>
                      <th scope="col">独立支持</th>
                      <th scope="col">技能要求</th>
                      <th scope="col">语义核验</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.claim_support.map((claim) => {
                      const excerpts = report.evidence_excerpts.filter((excerpt) =>
                        claim.valid_segment_ids.includes(excerpt.segment_id),
                      )
                      return (
                        <Fragment key={claim.claim_id}>
                          <tr>
                            <th scope="row" data-label="原子事实">
                              <strong>{claimTypeLabels[claim.claim_type]}</strong>
                              <p>{claim.text || '未提供文本'}</p>
                            </th>
                            <td data-label="引用完整性">
                              <strong>{citationStatusLabels[claim.citation_status]}</strong>
                            </td>
                            <td data-label="引用计数">
                              {claim.valid_evidence_count}/{claim.referenced_evidence_count} 条有效
                            </td>
                            <td data-label="独立支持">
                              {claim.claim_type === 'skill'
                                ? `${claim.independent_support_count} 个来源组`
                                : '仅技能事实计算'}
                            </td>
                            <td data-label="技能要求">
                              {formatRequirementType(claim.requirement_type)}
                              {claim.claim_type === 'skill' && (
                                <small>
                                  必需 {claim.required_support_count} / 优选 {claim.preferred_support_count}
                                  {claim.requirement_conflict ? '，存在冲突' : ''}
                                </small>
                              )}
                            </td>
                            <td data-label="语义核验">未核验</td>
                          </tr>
                          <tr className="evidence-quality-table__detail-row">
                            <td colSpan={6}>
                              <details>
                                <summary>
                                  查看证据原文（{excerpts.length} 个有效片段）
                                </summary>
                                <div className="evidence-quality-claim-evidence">
                                  <div className="evidence-quality-excerpts">
                                    <strong>引用原文</strong>
                                    {excerpts.length === 0 ? (
                                      <p>没有可回溯的有效证据片段。</p>
                                    ) : (
                                      <ul>
                                        {excerpts.map((excerpt) => (
                                          <li key={excerpt.evidence_id}>
                                            <blockquote>{excerpt.source_text || excerpt.text_span}</blockquote>
                                          </li>
                                        ))}
                                      </ul>
                                    )}
                                  </div>
                                </div>
                              </details>
                            </td>
                          </tr>
                        </Fragment>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="evidence-quality-section" aria-labelledby="source-ledger-heading">
            <div className="evidence-quality-section-heading">
              <div>
                <h2 id="source-ledger-heading">来源台账</h2>
              </div>
              <span>{report.sources.length} 份原始文档</span>
            </div>
            {report.sources.length === 0 ? (
              <ResourceEmpty
                headingLevel={3}
                title="没有可展示的来源"
                description="当前成果没有返回来源台账，因此交叉佐证与时效不能判定为通过。"
              />
            ) : (
              <div className="evidence-quality-table-wrap">
                <table className="evidence-quality-table evidence-quality-table--sources">
                  <thead>
                    <tr>
                      <th scope="col">来源</th>
                      <th scope="col">类型与配置等级</th>
                      <th scope="col">发布时间</th>
                      <th scope="col">时效</th>
                      <th scope="col">重复判定</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.sources.map((source) => {
                      const safeSourceUrl = getSafeSourceUrl(source.source_url)
                      return (
                        <tr key={source.raw_posting_id}>
                          <th scope="row" data-label="来源">
                            {safeSourceUrl ? (
                              <a href={safeSourceUrl} target="_blank" rel="noopener noreferrer">{source.source_name}</a>
                            ) : <strong>{source.source_name}</strong>}
                            {source.company && <span>{source.company}</span>}
                          </th>
                          <td data-label="类型与配置等级">
                            <span>{formatEvidenceSourceType(source.source_type)}</span>
                            <strong>{formatTrustLevel(source.trust_level)}</strong>
                          </td>
                          <td data-label="发布时间">
                            {formatEvidenceDateTime(source.published_at)}
                            <small>采集：{formatEvidenceDateTime(source.collected_at)}</small>
                          </td>
                          <td data-label="时效">{freshnessLabels[source.freshness]}</td>
                          <td data-label="重复判定">
                            {duplicateClassificationLabels[source.duplicate_classification]}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="evidence-quality-section" aria-labelledby="quality-findings-heading">
            <div className="evidence-quality-section-heading">
              <div>
                <h2 id="quality-findings-heading">问题与行动建议</h2>
              </div>
              <span>{report.findings.length} 项</span>
            </div>
            {report.findings.length === 0 ? (
              <ResourceEmpty
                headingLevel={3}
                title="没有返回问题项"
                description="没有问题项不等于事实已核验，请继续遵循本成果的策略边界。"
              />
            ) : (
              <ol className="evidence-quality-findings">
                {report.findings.map((finding, index) => (
                  <li key={`${finding.code}-${index}`} className={`evidence-quality-finding evidence-quality-finding--${finding.severity}`}>
                    <div>
                      <span>{findingSeverityLabels[finding.severity]}</span>
                      <h3>{finding.title}</h3>
                      <p>{finding.detail}</p>
                    </div>
                    <dl>
                      <div><dt>检查维度</dt><dd>{getFindingDimensionLabel(finding)}</dd></div>
                      <div><dt>关联对象</dt><dd>{finding.claim_ids.length} 条事实 / {finding.raw_posting_ids.length} 文档</dd></div>
                      <div><dt>建议</dt><dd>{getFindingGuidance(finding)}</dd></div>
                    </dl>
                  </li>
                ))}
              </ol>
            )}
          </section>

          </div>
            </>
          )}
        </>
      )}

      {generatedJob && <GeneratedJobScorePanel job={generatedJob} />}
    </section>
  )
}
